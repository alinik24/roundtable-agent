import asyncio

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from meeting_stack.research import install_research_routes
from meeting_stack.store import Store


def test_research_branches_and_new_nudges_complete_independently(tmp_path):
    async def trial():
        store = Store(tmp_path / 'meeting.sqlite3')
        mid = 'test-meeting'
        store.put(mid, 'meeting', {'title': 'Test', 'processing_consent_confirmed': True,
                            'capture_consent_confirmed': True, 'started_at': 0}, mid)
        cap = store.capture(mid)['id']
        line = {'text': 'speech models', 'start': '0:00:00', 'end': '0:00:03'}
        store.ingest(mid, cap, [line])
        messages = []
        gate = asyncio.Event()
        async def papers(query):
            messages.append(('paper', query))
            await gate.wait()
            return [{'title': 'Sample paper', 'url': 'https://doi.org/10.0000/example'}]
        async def repos(query):
            messages.append(('repo', query))
            return [{'title': 'example/project', 'url': 'https://github.com/example/project'}]
        class Broker:
            def publish(self, mid):
                pass
        app = FastAPI()
        install_research_routes(app, store, Broker(), paper_search=papers, repo_search=repos)
        async with AsyncClient(transport=ASGITransport(app=app), base_url='http://127.0.0.1') as client:
            first = (await client.post(f'/api/meetings/{mid}/agents/research',
                json={'request': 'speech models', 'public_web': True})).json()
            async def wait_until(predicate):
                async with asyncio.timeout(3):
                    while not predicate():
                        await asyncio.sleep(.01)
            await wait_until(lambda: any(x.get('retrieved_urls') for x in store.objects(mid, 'review')))
            assert store.get(first['id'], 'job')['status'] == 'running'
            await wait_until(lambda: any(x.get('input_segment_revisions') for x in store.objects(mid, 'review')))
            original = next(x for x in store.objects(mid, 'review') if x.get('input_segment_revisions'))
            store.ingest(mid, cap, [{**line, 'text': 'revised speech models'}])
            second = (await client.post(f'/api/meetings/{mid}/agents/research',
                json={'request': 'new steering question', 'public_web': False})).json()
            await wait_until(lambda: store.get(second['id'], 'job')['status'] == 'completed')
            assert ('paper', 'new steering question') not in messages
            assert ('repo', 'new steering question') not in messages
            gate.set()
            await wait_until(lambda: store.get(first['id'], 'job')['status'] == 'completed')
            assert len([x for x in store.objects(mid, 'review') if x['job_id'] == first['id']]) == 3
            assert original['input_segment_revisions'] != {x['id']: x['revision'] for x in store.transcript(mid)}
            assert all(x['verdict'] == 'insufficient_evidence' for x in store.objects(mid, 'review'))
        await app.state.shutdown_agents()
    asyncio.run(trial())
