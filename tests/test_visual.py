import io
import time
import pytest
from fastapi.testclient import TestClient
from PIL import Image
from meeting_stack.config import Registry
from meeting_stack.app import create_app
from meeting_stack.transport import record_probe
from meeting_stack import visual


@pytest.fixture
def visual_app(tmp_path, monkeypatch):
    monkeypatch.setenv('MEETING_STATE_DIR', str(tmp_path))
    r = Registry(keys_file=str(tmp_path/'none'))
    key = 'ollama::fixture'
    r.runtime['vision_model'] = key
    r.models[key] = dict(provider='ollama', model='fixture', capability='chat', status='reported_working',
                         meeting_benchmark=dict(status='qualified', cases=7, commands=['chat']))
    class Client:
        async def chat(self, model, messages, **kwargs):
            assert model == key and 'tools' not in kwargs
            assert messages[1]['content'][0]['image_url']['url'].startswith('data:image/jpeg;base64,')
            return {'text':'Diagram'}
    app = create_app(r, Client())
    with TestClient(app, base_url='http://127.0.0.1') as client:
        mid = client.post('/api/meetings',json={'title':'Fixture', 'allowed_providers':['ollama'],
            'capture_consent_confirmed':True,'processing_consent_confirmed':True}).json()['id']
        stream = io.BytesIO()
        Image.new('RGB',(100,80),'red').save(stream,'JPEG')
        yield client, f'/api/meetings/{mid}/visual/', stream.getvalue(), r, key, app.state.store, mid


def test_frame_filter_and_limits(visual_app, monkeypatch):
    async def read(_):return 'Title'
    monkeypatch.setattr(visual,'read_text',read)
    client,path,data,*_ = visual_app
    def send(source, body=data):
        return client.post(path+source,content=body,headers={'content-type':'image/jpeg'})
    assert send('screen').json()['text']=='Title'
    assert not send('screen').json()['read']
    assert send('camera').json()['read']
    assert send('image', b'bad').status_code==400
    assert send('image', bytes(1048577)).status_code==413
    assert send('invalid').status_code==415


def test_visual_route_permissions(visual_app):
    client,path,data,r,key,store,mid=visual_app
    def send(model=key):
        return client.post(path+'image',content=data,headers={'content-type':'image/jpeg','x-vision-model':model})
    assert send().status_code==403
    record_probe(r.state,dict(model_key=key,capability='chat',ok=True,at=time.time()))
    assert send('unknown').status_code==403
    assert send().json()['text']=='Diagram'
    store.put(mid,'meeting',{**store.meeting(mid),'processing_consent_confirmed':False},mid)
    assert send().status_code==403
    store.put(mid,'meeting',{**store.meeting(mid),'capture_consent_confirmed':False},mid)
    assert send().status_code==403


def test_changed_visual_context_is_saved_with_lane_and_digest(visual_app, monkeypatch):
    import hashlib
    async def read(_): return 'Project architecture'
    monkeypatch.setattr(visual,'read_text',read)
    client,path,data,r,key,store,mid=visual_app
    headers={'content-type':'image/jpeg','x-store-observation':'1'}
    for source in ('screen','camera'):
        response=client.post(path+source,content=data,headers=headers)
        assert response.status_code==200
        assert response.json()['observation_id']
        assert not client.post(path+source,content=data,headers=headers).json()['read']
    observed=store.objects(mid,'visual_observation')
    assert [item['capture_source'] for item in observed]==['screen','camera']
    assert all(item['frame_sha256']==hashlib.sha256(data).hexdigest() for item in observed)
    store.put(mid,'meeting',{**store.meeting(mid),'processing_consent_confirmed':False},mid)
    client.post(path+'image',content=data,headers=headers)
    assert len(store.objects(mid,'visual_observation'))==2


def test_automatic_changed_frame_uses_qualified_model(visual_app, monkeypatch):
    async def read(_):return 'Title'
    monkeypatch.setattr(visual,'read_text',read)
    client,path,data,r,key,store,mid=visual_app
    r.runtime['automatic_vision']=True
    record_probe(r.state,dict(model_key=key,capability='chat',ok=True,at=time.time()))
    headers={'content-type':'image/jpeg','x-store-observation':'1'}
    response=client.post(path+'screen',content=data,headers=headers)
    assert response.json()['vision_queued']
    deadline=time.monotonic()+2
    while not any(x['source']=='vision_model_draft' for x in store.objects(mid,'visual_observation')) and time.monotonic()<deadline: time.sleep(.02)
    observations=store.objects(mid,'visual_observation')
    assert [item['source'] for item in observations]==['local_visual_ocr','vision_model_draft']
    assert observations[-1]['body']=='Diagram'
    assert not client.post(path+'screen',content=data,headers=headers).json()['read']
    store.put(mid,'meeting',{**store.meeting(mid),'processing_consent_confirmed':False},mid)
    assert not client.post(path+'camera',content=data,headers=headers).json()['vision_queued']
