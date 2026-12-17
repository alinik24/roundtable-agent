"""On-device, source-separated browser speech. No network model calls."""
import asyncio
from functools import lru_cache
from pathlib import Path
import subprocess
from threading import Lock

from .acoustic import SpeakerStream
from .config import PolicyError
from .replay_turns import stamp
from .store import has_capture_consent

_lock = Lock()


@lru_cache(maxsize=1)
def recognizer(directory):
    import sherpa_onnx as sh
    return sh.OfflineRecognizer.from_qwen3_asr(
        conv_frontend=str(directory / 'conv_frontend.onnx'),
        encoder=str(directory / 'encoder.int8.onnx'), decoder=str(directory / 'decoder.int8.onnx'),
        tokenizer=str(directory / 'tokenizer'), num_threads=4)


def split_turns(frames):
    groups = []
    for index, row in enumerate(frames):
        active = [i for i, value in enumerate(row) if value > .5]
        if not active:
            continue
        label = active[0] if len(active) == 1 else -1
        if groups and groups[-1][2] == label and index - groups[-1][1] <= 6:
            groups[-1][1] = index + 1
        else:
            groups.append([index, index + 1, label])
    result = []
    for first, last, label in groups:
        if result and (last-first < 5 or result[-1][1]-result[-1][0] < 5) and first-result[-1][1] <= 3:
            prev = result[-1]
            prev[1] = last
            if prev[2] != label:
                prev[2] = -1
        else:
            result.append([first, last, label])
    return result


class Lane:
    def __init__(self, directory):
        with _lock:
            self.speakers = SpeakerStream(directory / 'sortformer')
            self.model = recognizer(directory / 'qwen')

    def process(self, pcm, offset, lookahead=b""):
        import numpy as np
        frames = self.speakers.push(pcm)
        turns = split_turns(frames)
        lines = []
        for i, (start, end, label) in enumerate(turns):
            # Add acoustic context without advancing the speaker cache or committed timeline.
            a = max(start*2560-11200, turns[i-1][1]*2560 if i else 0)
            b = min(end*2560+11200, turns[i+1][0]*2560 if i+1 < len(turns) else len(pcm))
            sample = pcm[a:b]
            if end == len(frames) and i == len(turns)-1:
                sample += lookahead[:16320]
            if not sample:
                continue
            with _lock:
                stream = self.model.create_stream()
                stream.accept_waveform(16000, np.frombuffer(sample,dtype='<i2').astype('float32')/32768)
                self.model.decode_stream(stream)
                text = stream.result.text.strip()
            if not text:
                continue
            overlap = sum(sum(p>.5 for p in row)>1 for row in frames[start:end])
            speaker = 'unknown' if label < 0 or end-start < 2 else f'speaker_{label}'
            lines.append(dict(text=text, start=stamp(offset+start*.08),
                              end=stamp(offset+min(end*.08,len(pcm)/32000)), speaker=speaker,
                              overlap_frames=overlap, model='local-qwen3-asr', disputed=bool(overlap)))
        return lines


async def decode(ws, directory, store, mid, cap, broker):
    def allowed():
        meeting = store.meeting(mid)
        if meeting.get('closed') or meeting.get('archived') or not has_capture_consent(meeting):
            raise PolicyError('capture_no_longer_allowed')
    allowed()
    lane = await asyncio.to_thread(Lane, Path(directory))
    proc = await asyncio.create_subprocess_exec(
        'ffmpeg', '-nostdin', '-loglevel', 'error', '-protocol_whitelist', 'pipe',
        '-f', 'webm', '-i', 'pipe:0', '-vn', '-ac', '1', '-ar', '16000',
        '-af', 'aresample=16000,aformat=sample_fmts=s16:channel_layouts=mono,highpass=f=90,dynaudnorm=f=150:g=7:m=30', '-f', 's16le', 'pipe:1',
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    async def feed():
        while True:
            data = await ws.receive_bytes()
            if not data:
                proc.stdin.close()
                return
            if len(data) > 2*1024*1024:
                raise PolicyError('audio_frame_too_large')
            proc.stdin.write(data)
            await proc.stdin.drain()

    async def drain():
        committed = 0
        offset = 0
        pending = b''
        window = 100*2560
        while True:
            try:
                block = pending + await proc.stdout.readexactly(window + 16320 - len(pending))
            except asyncio.IncompleteReadError as exc:
                block = pending + exc.partial
            pcm, pending = block[:window], block[window:]
            if not pcm:
                break
            allowed()
            new = await asyncio.to_thread(lane.process, pcm, offset, pending)
            offset += len(pcm)/32000
            allowed()
            if new:
                store.ingest(mid,cap['id'],new,append_at=committed)
                committed += len(new)
                broker.publish(mid)
            await ws.send_json({'type':'progress','committed':committed,'buffer_transcription':''})
        if await proc.wait() or not offset:
            raise PolicyError('audio_decode_failed')

    try:
        await ws.send_json(dict(type='capture',capture_id=cap['id'],source_kind=cap['source_kind']))
        await ws.send_json(dict(type='config',useAudioWorklet=False))
        async with asyncio.TaskGroup() as group:
            group.create_task(feed())
            group.create_task(drain())
        await ws.send_json({'type':'ready_to_stop'})
    finally:
        if proc.returncode is None:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
            await proc.communicate()
