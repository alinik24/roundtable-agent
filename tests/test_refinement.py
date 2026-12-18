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


def test_native_approximate_interjections_are_preserved_without_auto_correction():
    import pytest
    from meeting_stack.config import PolicyError
    from meeting_stack.refinement import timed_alternatives, unique_match
    response={'segments':[{'start':1.2,'end':1.2,'text':'Yes','speaker':'SPEAKER_04'},
                          {'start':1.2,'end':2.8,'text':'Continue','speaker':'SPEAKER_01'}]}
    with pytest.raises(PolicyError, match='invalid_refinement_segment'):
        timed_alternatives(response,30000)
    response['timeline_quality']='native_approximate'
    result=timed_alternatives(response,30000)
    assert result[0]['point_timestamp'] and result[0]['speaker_label']=='SPEAKER_04'
    assert result[0]['start_ms']==result[0]['end_ms']==1200
    assert result[1]['timing_quality']=='native_approximate'
    assert not unique_match(result[:1],[{'id':'one','start_ms':1000,'end_ms':1400}])
