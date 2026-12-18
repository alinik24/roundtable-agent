import asyncio
import json
import time
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from meeting_stack.research import install_research_routes
from meeting_stack.store import Store
from meeting_stack.transport import record_probe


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


def test_optional_model_synthesis_retains_only_retrieved_citations(tmp_path):
    async def trial():
        store = Store(tmp_path / 'meeting.sqlite3')
        mid = 'test-meeting'
        store.put(mid, 'meeting', {'title': 'Test', 'processing_consent_confirmed': True,
                   'capture_consent_confirmed': True, 'started_at': 0, 'allowed_providers': ['fixture']}, mid)
        cap = store.capture(mid)['id']
        store.ingest(mid, cap, [{'text': 'speech models', 'start': '0:00:00', 'end': '0:00:03'}])
        key = 'fixture::review'
        record_probe(tmp_path, {'model_key': key, 'capability': 'chat', 'at': time.time(), 'ok': True})
        registry = SimpleNamespace(state=tmp_path, runtime={'research_model': key, 'max_context_characters': 18000,
                   'live_timeout_seconds': 10, 'max_output_tokens': 100}, authorize=lambda *a, **k: None)
        class Model:
            async def chat(self, model, messages, **kwargs):
                assert kwargs['allowed_providers'] == ['fixture']
                assert json.loads(messages[1]['content'])['source_leads'][0]['text'] == 'speech models'
                return {'text': '```json\n' + json.dumps({'answer': 'A follow-up question', 'source_ids': [1]}) + '\n```'}
        app = FastAPI()
        install_research_routes(app, store, SimpleNamespace(publish=lambda mid: None), registry=registry, model_client=Model())
        async with AsyncClient(transport=ASGITransport(app=app), base_url='http://127.0.0.1') as client:
            job = (await client.post(f'/api/meetings/{mid}/agents/research', json={'request': 'speech models'})).json()
            async with asyncio.timeout(3):
                while store.get(job['id'], 'job')['status'] != 'completed':
                    await asyncio.sleep(.01)
            result = next(item for item in store.objects(mid, 'review') if item.get('model_key') == key)
            assert result['body'] == 'A follow-up question'
            assert result['input_segment_revisions'] == {store.transcript(mid)[0]['id']: 1}
            assert result['verdict'] == 'insufficient_evidence'
        await app.state.shutdown_agents()
    asyncio.run(trial())


def test_automatic_live_context_uses_stable_speech_and_visual_evidence(tmp_path):
    async def trial():
        store=Store(tmp_path/'meeting.sqlite3'); mid='meeting'
        store.put(mid,'meeting',{'title':'Fixture','processing_consent_confirmed':True,
          'capture_consent_confirmed':True,'started_at':0,'allowed_providers':['fixture']},mid)
        cap=store.capture(mid)['id']; store.ingest(mid,cap,[{'text':'Discuss the architecture','start':'0:00:00','end':'0:00:03'}])
        frame=store.put(mid,'visual_observation',{'body':'Slide architecture diagram','capture_source':'screen','frame_sha256':'test','status':'draft'})
        registry=SimpleNamespace(state=tmp_path,runtime={'automatic_research':True,'research_settle_seconds':.02,'research_auto_interval_seconds':0})
        app=FastAPI()
        class Broker:
            def publish(self,mid): self.notify(mid)
        broker=Broker()
        broker.notify=install_research_routes(app,store,broker,registry=registry)
        broker.notify(mid)
        async with asyncio.timeout(3):
            while not any(j['status']=='completed' for j in store.objects(mid,'job')):await asyncio.sleep(.01)
        jobs=store.objects(mid,'job'); assert len(jobs)==1 and jobs[0]['automatic'] and not jobs[0]['public_web']
        context=jobs[0]['live_context']; assert any(x.get('record_id')==frame['id'] for x in context)
        assert any(x.get('segment_id')==store.transcript(mid)[0]['id'] for x in context)
        broker.notify(mid); await asyncio.sleep(.08); assert len(store.objects(mid,'job'))==1
        await app.state.shutdown_agents()
    asyncio.run(trial())


def test_visual_sources_exclude_stale_transcript_and_unreviewed_drafts(tmp_path):
    from meeting_stack.research import local_matches, source_revisions, visual_sources
    store = Store(tmp_path / 'meeting.sqlite3')
    mid = 'provenance'
    store.put(mid, 'meeting', {'title': 'Fixture', 'processing_consent_confirmed': True,
              'capture_consent_confirmed': True, 'started_at': 0}, mid)
    capture = store.capture(mid)['id']
    line = {'text': 'latency experiment', 'start': '0:00:00', 'end': '0:00:03'}
    store.ingest(mid, capture, [line])
    turn = store.transcript(mid)[0]
    store.put(mid, 'visual_observation', {'body': 'latency target', 'capture_source': 'screen',
              'source_revisions': {turn['id']: turn['revision']}, 'status': 'draft'})
    store.put(mid, 'review', {'body': 'latency invented conclusion', 'status': 'draft'})
    sources = visual_sources(store, mid)
    assert len(sources) == 1 and source_revisions(sources) == {turn['id']: turn['revision']}
    assert not any('invented conclusion' in x['text'] for x in local_matches(store, mid, 'latency'))
    store.ingest(mid, capture, [{**line, 'text': 'revised latency experiment'}])
    assert visual_sources(store, mid) == []


def test_automatic_research_reconsiders_speech_revised_during_settle(tmp_path):
    async def trial():
        store = Store(tmp_path/'meeting.sqlite3')
        mid = 'settle'
        store.put(mid, 'meeting', {'title':'Fixture', 'processing_consent_confirmed':True,
            'capture_consent_confirmed':True, 'started_at':0}, mid)
        cap = store.capture(mid)['id']
        line = {'text':'Unstable phrase', 'start':'0:00:00', 'end':'0:00:03'}
        store.ingest(mid,cap,[line])
        registry=SimpleNamespace(state=tmp_path,runtime={'automatic_research':True,
                                    'research_settle_seconds':.04,'research_auto_interval_seconds':0})
        app=FastAPI()
        class Broker:
            def publish(self,mid): self.notify(mid)
        broker=Broker(); broker.notify=install_research_routes(app,store,broker,registry=registry)
        broker.notify(mid)
        await asyncio.sleep(.01)
        store.ingest(mid,cap,[{**line,'text':'Settled phrase'}]); broker.notify(mid)
        async with asyncio.timeout(3):
            while not any(j['status']=='completed' for j in store.objects(mid,'job')):
                await asyncio.sleep(.01)
        job=next(j for j in store.objects(mid,'job') if j['status']=='completed')
        assert job['live_context'][0]['text']=='Settled phrase'
        assert job['live_context'][0]['revision']==2
        await app.state.shutdown_agents()
    asyncio.run(trial())


def test_contextual_steering_sends_only_explicit_public_search_terms(tmp_path):
    async def trial():
        store=Store(tmp_path/'meeting.sqlite3'); mid='public-steering'
        store.put(mid,'meeting',{'title':'Fixture','processing_consent_confirmed':True,
              'capture_consent_confirmed':True,'started_at':0},mid)
        cap=store.capture(mid)['id']; store.ingest(mid,cap,[{'text':'Discuss our internal project','start':'0:00:00','end':'0:00:03'}])
        requests=[]
        async def search(query):
            requests.append(query)
            return []
        app=FastAPI(); install_research_routes(app,store,SimpleNamespace(publish=lambda _:None),paper_search=search,repo_search=search)
        async with AsyncClient(transport=ASGITransport(app=app),base_url='http://127.0.0.1') as client:
            job=(await client.post(f'/api/meetings/{mid}/agents/research',json={'request':'Connect the internal project to literature','public_web':True,'public_query':'speech recognition'})).json()
            async with asyncio.timeout(3):
                while store.get(job['id'],'job')['status']!='completed':await asyncio.sleep(.01)
            assert requests==['speech recognition','speech recognition']
            assert job['steering_context'][0]['text']=='Discuss our internal project'
        await app.state.shutdown_agents()
    asyncio.run(trial())



def test_spoken_call_on_and_claim_provenance(tmp_path):
    async def trial():
        store = Store(tmp_path/'participant.sqlite3')
        mid, key = 'participant', 'fixture::review'
        store.put(mid, 'meeting', {'title':'Fixture', 'processing_consent_confirmed':True,
                  'capture_consent_confirmed':True, 'started_at':0, 'allowed_providers':['fixture']}, mid)
        cap = store.capture(mid)['id']
        store.ingest(mid, cap, [{'text':'The battery lasts two years.', 'start':'0:00:00', 'end':'0:00:03'},
                                {'text':'TurnCite, wie testen wir das?', 'start':'0:00:04', 'end':'0:00:06'}])
        record_probe(tmp_path, {'model_key':key,'capability':'chat','at':time.time(),'ok':True})
        registry = SimpleNamespace(state=tmp_path, runtime={'research_model':key,'automatic_research':True,
                'research_settle_seconds':.02,'research_auto_interval_seconds':0,'max_context_characters':18000,
                'live_timeout_seconds':10,'max_output_tokens':100}, authorize=lambda *a, **k:None)
        class Model:
            async def chat(self, model, messages, **kwargs):
                inputs = json.loads(messages[1]['content'])
                source = next(x for x in inputs['source_leads'] if 'battery' in x.get('text',''))
                return {'text':json.dumps({'answer':'Laufzeittest mit dokumentierter Last.', 'source_ids':[source['id']],
                    'claims':[{'source_id':source['id'],'quote':'The battery lasts two years.', 'public_query':'battery lifetime testing'},
                              {'source_id':source['id'],'quote':'The battery lasts ten years.', 'public_query':'invented'}]})}
        async def public_search(query):
            pytest.fail('A spoken request must never authorize external public search')
        app = FastAPI()
        broker = SimpleNamespace(publish=lambda _:None)
        notify = install_research_routes(app,store,broker,registry=registry,model_client=Model(),
                                         paper_search=public_search,repo_search=public_search)
        broker.publish = notify
        notify(mid)
        async with asyncio.timeout(3):
            while not any(r.get('addressed_segment_id') for r in store.objects(mid,'review')):
                await asyncio.sleep(.01)
        result = next(r for r in store.objects(mid,'review') if r.get('addressed_segment_id'))
        assert result['body'].startswith('Laufzeittest')
        assert len(result['claim_candidates']) == 1
        assert result['claim_candidates'][0]['revision'] == 1
        assert len(result['input_segment_revisions']) == 2
        notify(mid)
        await asyncio.sleep(.1)
        assert len([j for j in store.objects(mid,'job') if j.get('addressed_segment_id')]) == 1
        await app.state.shutdown_agents()
    asyncio.run(trial())
