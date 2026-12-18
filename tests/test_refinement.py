import asyncio
import time
from types import SimpleNamespace

import httpx
from fastapi import FastAPI

from meeting_stack.refinement import install_refinement_routes
from meeting_stack.store import Store
from meeting_stack.transport import record_probe


def test_audio_refinement_preserves_live_revision(tmp_path):
    async def trial():
        store = Store(tmp_path / 'meeting.sqlite3')
        mid = 'fixture'
        store.put(mid, 'meeting', {'title': 'Test', 'processing_consent_confirmed': True,
            'capture_consent_confirmed': True, 'started_at': time.time(), 'allowed_providers': ['fixture']}, mid)
        cap = store.capture(mid)['id']
        line = {'text': 'incorrect', 'start': '0:00:00', 'end': '0:00:03'}
        store.ingest(mid, cap, [line])
        key = 'fixture::speech'
        record_probe(tmp_path, {'model_key': key, 'capability': 'stt', 'at': time.time(), 'ok': True})
        registry = SimpleNamespace(state=tmp_path, authorize=lambda *args, **kwargs: {'provider': 'fixture', 'model': 'speech'})
        calls = []
        class Client:
            async def _request(self, provider, path, **kwargs):
                calls.append(kwargs)
                assert kwargs['files']['file'][1][:4] == b'RIFF'
                return httpx.Response(200, json={'segments': [{'text': 'correct', 'start': 0, 'end': 3}]})
        app = FastAPI()
        install_refinement_routes(app, registry, store, SimpleNamespace(publish=lambda mid: None), Client())
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://127.0.0.1') as client:
            path = f'/api/meetings/{mid}/captures/{cap}/refine'
            args = dict(params={'key': key, 'start_ms': 0}, content=b'\0' * 45 * 32000)
            result = await client.post(path, **args)
            assert result.status_code == 200
            data = result.json()
            assert data['source'] == 'audio_backed_refinement'
            assert len(store.objects(mid, 'correction')) == 1
            assert store.objects(mid, 'correction')[0]['corrected_text'] == 'correct'
            assert store.transcript(mid)[0]['text'] == 'incorrect'
            assert store.transcript(mid)[0]['revision'] == 1
            assert (await client.post(path, **args)).json()['id'] == data['id']
            assert len(calls) == 1
    asyncio.run(trial())
