from fastapi.testclient import TestClient
from meeting_stack.config import Registry
from meeting_stack.app import create_app

SAMPLE="""WEBVTT

00:00:01.100 --> 00:00:03.900
<v Jo>Test the prototype</v>

00:00:02.500 --> 00:00:05.000
SAM: Which build?
"""


def test_caption_import_is_atomic_and_labelled(tmp_path,monkeypatch):
    monkeypatch.setenv('MEETING_STATE_DIR',str(tmp_path))
    app=create_app(Registry(keys_file=str(tmp_path/'none')))
    with TestClient(app,base_url='http://127.0.0.1') as c:
        def new(consent):
            return c.post('/api/meetings',json=dict(title='test',capture_consent_confirmed=consent,
                processing_consent_confirmed=False,auto_correct_transcript=False)).json()['id']
        mid=new(True)
        path='/api/meetings/'+mid
        assert c.post('/api/meetings/'+new(False)+'/captions',json={'text':SAMPLE}).status_code==400
        for bad in ['bad', SAMPLE.replace('00:00:05.000','00:00:00.001'), SAMPLE+'\ninvalid --> broken\n']:
            assert c.post(path+'/captions',json={'text':bad}).status_code==400
            assert not app.state.store.objects(mid,'capture')
        assert c.post(path+'/captions',json={'text':SAMPLE}).json()['changed']==2
        rows=app.state.store.transcript(mid)
        assert [x['speaker_name'] for x in rows]==['Caption · Jo','Caption · SAM']
        assert rows[0]['start_ms']==1100 and rows[1]['start_ms']==2500
        assert all(x['source_kind']=='captions' and not x['participant_id'] for x in rows)
        assert c.post(path+'/captions',json={'text':SAMPLE}).status_code==400
        assert c.post(path+'/transcript',json=dict(capture_id=rows[0]['capture_id'],lines=[])).status_code==400
        assert len(app.state.store.search('prototype',mid))==1
