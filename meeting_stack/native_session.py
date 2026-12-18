"""Manage the native capture client from the existing meeting Record control."""
import asyncio
import importlib.util
import shutil
from typing import Literal

from fastapi import Request
from pydantic import BaseModel, ConfigDict, Field

from .config import PolicyError
from .store import has_capture_consent, has_processing_consent
from .transport import recent_probe


class CaptureInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    sources: list[Literal['microphone', 'system']] = Field(min_length=1, max_length=2)
    refinement_model: str | None = Field(default=None, max_length=200)


class NativeCapture:
    def __init__(self, store, broker, registry, active_captures):
        self.store = store
        self.broker = broker
        self.registry = registry
        self.active_captures = active_captures
        self.task = None
        self.mid = None
        self.stop_event = None

    def active(self, mid=None):
        return bool(self.task and not self.task.done() and (mid is None or mid == self.mid))

    def update(self, job, **fields):
        result = self.store.put(job['meeting_id'], 'job', {**job, **fields}, job['id'])
        self.broker.publish(job['meeting_id'])
        return result

    async def execute(self, job, port):
        try:
            import pyaudiowpatch as api
            from scripts.native_capture import DeviceLane, run_lane
            if self.stop_event.is_set():
                self.update(job, status='cancelled')
                return
            with api.PyAudio() as audio:
                lanes = [DeviceLane(audio, api, source) for source in job['sources']]
                self.update(job, status='running')
                async def run(lane):
                    try:
                        return await run_lane(lane, job['meeting_id'], port, self.stop_event,
                                              job.get('refinement_model'))
                    except Exception:
                        self.stop_event.set()
                        raise
                results = await asyncio.gather(*(run(lane) for lane in lanes), return_exceptions=True)
                if any(isinstance(result, BaseException) for result in results):
                    raise RuntimeError('Native audio lane failed')
            self.update(job, status='completed' if all(results) else 'cancelled')
        except asyncio.CancelledError:
            self.update(job, status='interrupted')
            raise
        except Exception:
            self.update(job, status='blocked', error='native_capture_failed_check_devices_and_speech')
        finally:
            self.mid = None
            self.broker.publish(job['meeting_id'])

    def install(self, app):
        @app.get('/api/native-capture')
        async def capability():
            return {'available': bool(importlib.util.find_spec('pyaudiowpatch') and shutil.which('ffmpeg')),
                    'active_meeting_id': self.mid if self.active() else None}

        @app.post('/api/meetings/{mid}/native-capture/start')
        async def start(mid: str, body: CaptureInput, request: Request):
            meeting = self.store.meeting(mid)
            if meeting.get('closed') or meeting.get('archived') or not has_capture_consent(meeting):
                raise PolicyError('recording_consent_required')
            if self.active() or self.active_captures:
                raise PolicyError('capture_already_running')
            if not importlib.util.find_spec('pyaudiowpatch') or not shutil.which('ffmpeg'):
                raise PolicyError('native_capture_requires_pyaudiowpatch_and_ffmpeg')
            refinement_model = body.refinement_model
            if refinement_model is None:
                refinement_model = self.registry.runtime.get('native_refinement_model')
            if body.refinement_model:
                if not has_processing_consent(meeting):
                    raise PolicyError('processing_consent_required')
                self.registry.authorize(refinement_model, 'stt', allowed_providers=meeting['allowed_providers'], allow_billed=False)
                if not recent_probe(self.registry.state, refinement_model, 'stt'):
                    raise PolicyError('refinement_requires_recent_speech_probe')
            self.stop_event = asyncio.Event()
            self.mid = mid
            job = self.store.put(mid, 'job', {'command': 'native_capture', 'status': 'queued',
                                               'sources': list(dict.fromkeys(body.sources)),
                                               'refinement_model': refinement_model or None})
            self.task = asyncio.create_task(self.execute(job, request.scope['server'][1]))
            self.broker.publish(mid)
            return job

        @app.post('/api/meetings/{mid}/native-capture/stop')
        async def stop(mid: str):
            self.store.meeting(mid)
            if self.active(mid):
                self.stop_event.set()
                jobs = [job for job in self.store.objects(mid, 'job') if job.get('command') == 'native_capture']
                if jobs and jobs[-1].get('status') in ('queued', 'running'):
                    self.update(jobs[-1], status='stopping')
            return {'status': 'stopping' if self.active(mid) else 'idle'}

    async def shutdown(self):
        if self.active():
            self.stop_event.set()
            try:
                await asyncio.wait_for(self.task, 15)
            except asyncio.TimeoutError:
                pass
