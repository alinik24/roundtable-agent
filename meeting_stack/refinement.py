"""Audio-backed alternative transcript windows, preserving the live record."""
from __future__ import annotations

import hashlib
import io
import math
import wave

from fastapi import Request

from .config import PolicyError
from .store import has_capture_consent, has_processing_consent
from .transport import TransportError, recent_probe


def wav_bytes(pcm):
    target = io.BytesIO()
    with wave.open(target, 'wb') as audio:
        audio.setparams((1, 2, 16000, 0, 'NONE', 'not compressed'))
        audio.writeframes(pcm)
    return target.getvalue()


def timed_alternatives(response, duration_ms):
    rows = response.get('segments')
    if not isinstance(rows, list) or len(rows) > 500:
        raise PolicyError('refinement_requires_timestamped_segments')
    approximate = response.get('timeline_quality') == 'native_approximate'
    results = []
    for row in rows:
        try:
            start, end = float(row['start']), float(row['end'])
            text = row['text'].strip()
            if not (math.isfinite(start) and math.isfinite(end) and 0 <= start <= end
                    <= duration_ms / 1000 + .05 and (start < end or approximate) and len(text) <= 5000):
                raise ValueError()
        except (KeyError, TypeError, ValueError, AttributeError):
            raise PolicyError('invalid_refinement_segment') from None
        if text:
            start_ms = min(duration_ms, round(start * 1000))
            end_ms = min(duration_ms, round(end * 1000))
            alternative = {'start_ms': start_ms, 'end_ms': end_ms, 'text': text,
                           'speaker_label': str(row.get('speaker', 'unknown'))[:80]}
            if approximate:
                alternative['timing_quality'] = 'native_approximate'
                if start_ms == end_ms:
                    alternative['point_timestamp'] = True
            results.append(alternative)
    return results


def unique_match(alternatives, lines):
    """Only suggest a per-turn correction for a unique near-identical interval."""
    candidates = []
    for alt in alternatives:
        matching = []
        for line in lines:
            overlap = min(alt['end_ms'], line['end_ms']) - max(alt['start_ms'], line['start_ms'])
            if overlap <= 0:
                continue
            if (overlap >= .8 * (alt['end_ms'] - alt['start_ms'])
                    and overlap >= .8 * (line['end_ms'] - line['start_ms'])):
                matching.append(line)
        if len(matching) == 1:
            candidates.append((alt, matching[0]))
    return [(alt, line) for alt, line in candidates
            if sum(other['id'] == line['id'] for _, other in candidates) == 1]


def install_refinement_routes(app, registry, store, broker, client):
    active = set()

    def authorize(mid, capture_id, key):
        meeting = store.meeting(mid)
        capture = store.get(capture_id, 'capture')
        if (capture['meeting_id'] != mid or capture['source_kind'] not in ('microphone', 'system')
                or meeting.get('closed') or meeting.get('archived')
                or not has_capture_consent(meeting) or not has_processing_consent(meeting)):
            raise PolicyError('refinement_capture_not_allowed')
        model = registry.authorize(key, 'stt', allowed_providers=meeting['allowed_providers'], allow_billed=False)
        if not recent_probe(registry.state, key, 'stt'):
            raise PolicyError('refinement_requires_recent_speech_probe')
        return capture, model

    @app.post('/api/meetings/{mid}/captures/{capture_id}/refine')
    async def refine(mid: str, capture_id: str, key: str, start_ms: int, request: Request):
        capture, model = authorize(mid, capture_id, key)
        if capture_id in active or len(active) >= 2:
            raise PolicyError('refinement_already_running')
        if start_ms < 0 or start_ms > 24 * 3600000:
            raise PolicyError('invalid_refinement_start')
        active.add(capture_id)
        try:
            pcm = bytearray()
            async for chunk in request.stream():
                if len(pcm) + len(chunk) > 60 * 32000:
                    raise PolicyError('refinement_window_too_large')
                pcm.extend(chunk)
            if len(pcm) < 30 * 32000 or len(pcm) % 32:
                raise PolicyError('expected_30_to_60_seconds_pcm16')
            duration = len(pcm) // 32
            absolute_start = capture['offset_ms'] + start_ms
            digest = hashlib.sha256(pcm).hexdigest()
            ident = f'refine:{capture_id}:{start_ms}:{digest}:{key}'
            existing = next((item for item in store.objects(mid, 'review') if item['id'] == ident), None)
            if existing:
                return existing
            # Snapshot visible revisions before inference; never apply suggestions to
            # changed turns afterwards. The whole timed alternative remains available.
            lines = [line for line in store.transcript(mid) if line['capture_id'] == capture_id
                     and absolute_start <= line['start_ms'] < line['end_ms'] <= absolute_start + duration]
            try:
                parameters = {'model': model['model'], 'response_format': 'verbose_json'}
                if model.get('speaker_diarization'):
                    parameters['diarize'] = 'true'
                response = await client._request(model['provider'], '/audio/transcriptions', data=parameters,
                    files={'file': ('window.wav', wav_bytes(pcm), 'audio/wav')}, timeout=90,
                    bucket=model.get('bucket', 'default'))
            except TransportError as exc:
                raise PolicyError('refinement_endpoint_' + str(exc)) from None
            try:
                alternatives = timed_alternatives(response.json(), duration)
            except ValueError:
                raise PolicyError('invalid_refinement_response') from None
            authorize(mid, capture_id, key)
            for alt in alternatives:
                alt['start_ms'] += absolute_start
                alt['end_ms'] += absolute_start
            current = {line['id']: line['revision'] for line in store.transcript(mid)}
            reviewed = {(item['segment_id'], item['source_revision']) for item in store.objects(mid, 'correction')
                        if item.get('status') in ('approved', 'rejected')}
            corrected = []
            for alternative, line in unique_match(alternatives, lines):
                if (alternative['text'] == line['text'] or current.get(line['id']) != line['revision']
                        or (line['id'], line['revision']) in reviewed):
                    continue
                correction = store.put(mid, 'correction', {'segment_id': line['id'], 'source_revision': line['revision'],
                    'source_text': line['text'], 'corrected_text': alternative['text'], 'status': 'draft',
                    'model_key': key, 'source': 'audio_backed_refinement', 'audio_window_sha256': digest,
                    'note': 'Timed alternative from the original audio. Speaker labels are window-relative.',
                    'audio_start_ms': alternative['start_ms'], 'audio_end_ms': alternative['end_ms']},
                    f'audio-correction:{line["id"]}:{line["revision"]}:{digest}')
                corrected.append(correction['id'])
            artifact = store.put(mid, 'review', {'body': '\n'.join(alt['text'] for alt in alternatives) or 'No speech returned.',
                'source': 'audio_backed_refinement', 'status': 'draft', 'model_key': key,
                'capture_id': capture_id, 'audio_window_sha256': digest, 'audio_start_ms': absolute_start,
                'audio_end_ms': absolute_start + duration, 'alternatives': alternatives,
                'input_segment_ids': [line['id'] for line in lines],
                'input_segment_revisions': {line['id']: line['revision'] for line in lines},
                'correction_ids': corrected}, ident)
            broker.publish(mid)
            return artifact
        finally:
            active.discard(capture_id)
