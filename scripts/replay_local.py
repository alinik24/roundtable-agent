"""Exercise the local app WebSocket with a permitted recording, without calling a provider."""
import argparse
from pathlib import Path
import json
import tempfile
import time
from unittest.mock import patch

from fastapi.testclient import TestClient
from meeting_stack.app import create_app
from meeting_stack.assets import prepare
from meeting_stack.config import Registry


def replay(audio, models):
    prepare(models)
    with tempfile.TemporaryDirectory() as tmp:
        with patch.dict('os.environ', {'MEETING_STATE_DIR': tmp}):
            registry = Registry(keys_file=str(Path(tmp) / 'none'))
        registry.runtime.update(asr_backend='local_turns', speaker_runtime=str(models))
        app = create_app(registry)
        with TestClient(app, base_url='http://127.0.0.1') as client:
            response = client.post('/api/meetings', json=dict(
                title='Local replay', allowed_providers=[], capture_consent_confirmed=True,
                processing_consent_confirmed=False, auto_correct_transcript=False))
            response.raise_for_status()
            mid = response.json()['id']
            start = time.monotonic()
            updates = 0
            with client.websocket_connect(f'ws://127.0.0.1:8765/asr/{mid}?source=system') as ws:
                capture = ws.receive_json()
                if capture['type'] != 'capture' or ws.receive_json()['type'] != 'config':
                    raise RuntimeError('Capture setup failed')
                with audio.open('rb') as stream:
                    while data := stream.read(16384):
                        ws.send_bytes(data)
                ws.send_bytes(b'')
                while True:
                    message = ws.receive_json()
                    if message['type'] == 'ready_to_stop':
                        break
                    if message['type'] != 'progress':
                        raise RuntimeError('Capture interrupted')
                    updates += 1
            rows = app.state.store.transcript(mid)
            if not rows or not app.state.store.get(capture['capture_id'], 'capture')['completed']:
                raise RuntimeError('Empty or incomplete capture')
            return ' '.join(x['text'] for x in rows), dict(
                updates=updates, turns=len(rows), elapsed_seconds=round(time.monotonic()-start, 2),
                disputed_turns=sum(bool(x['source'].get('disputed')) for x in rows),
                anonymous_clusters=len({x['speaker_cluster'] for x in rows} - {'unknown'}),
                last_turn_ms=rows[-1]['end_ms'])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('audio', type=Path, help='Local WebM with Opus audio')
    parser.add_argument('models', type=Path)
    parser.add_argument('--reference', type=Path, help='English reference VTT for post-run scoring only')
    parser.add_argument('--save-pass', type=Path, help='Explicitly save local ASR text to a new private JSON file')
    args = parser.parse_args()
    if args.save_pass and args.save_pass.exists():
        parser.error('Choose an unused output path')
    text, report = replay(args.audio, args.models)
    if args.save_pass:
        with args.save_pass.open('x', encoding='utf-8') as output:
            json.dump(dict(text=text), output)
    if args.reference:
        from scripts.score_session import score
        report.update(score(args.reference.read_text(encoding='utf-8-sig'), [text], 10**9))
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
