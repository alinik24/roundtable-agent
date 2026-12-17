import shutil
import subprocess
import pytest
from fastapi.testclient import TestClient
from meeting_stack.config import Registry
from meeting_stack.app import create_app
from meeting_stack.live_turns import split_turns, Lane


def test_overlap_never_claimed():
    a, b, both = [1,0], [0,1], [1,1]
    assert split_turns([a]*10+[both]*6+[b]*11) == [[0,10,0],[10,16,-1],[16,27,1]]
    assert split_turns([a]*10+[both]*2+[b]*11) == [[0,12,-1],[12,23,1]]
    assert split_turns([[0,0]]*10) == []


@pytest.mark.skipif(not shutil.which('ffmpeg'), reason='requires FFmpeg')
def test_browser_flush(tmp_path, monkeypatch):
    monkeypatch.setenv('MEETING_STATE_DIR', str(tmp_path))
    registry = Registry(keys_file=str(tmp_path/'none'))
    registry.runtime.update(asr_backend='local_turns',speaker_runtime=str(tmp_path))
    monkeypatch.setattr(Lane,'__init__',lambda self,path:None)
    samples=[]
    def mock(self, pcm, offset, lookahead):
        assert len(lookahead) == (16320 if offset == 0 else 0)
        samples.append(len(pcm)//2)
        return [dict(text='tail' if offset else 'begin',start=f'0:00:{offset}',end=f'0:00:{offset+1}',
                     speaker='unknown',overlap_frames=1,disputed=True)]
    monkeypatch.setattr(Lane,'process',mock)
    audio=subprocess.check_output(['ffmpeg','-v','error','-f','lavfi','-i','sine=duration=9',
                                   '-c:a','libopus','-f','webm','pipe:1'])
    app=create_app(registry)
    with TestClient(app,base_url='http://127.0.0.1') as client:
        mid=client.post('/api/meetings',json=dict(title='fixture',consent_confirmed=True,
                 auto_correct_transcript=False,allowed_providers=[])).json()['id']
        with client.websocket_connect('ws://127.0.0.1:8765/asr/'+mid+'?source=system') as ws:
            capture=ws.receive_json()
            assert ws.receive_json()['type']=='config'
            for i in range(0,len(audio),4096):
                ws.send_bytes(audio[i:i+4096])
            ws.send_bytes(b'')
            for _ in range(3):
                message=ws.receive_json()
                assert message['type']!='error'
            assert message['type']=='ready_to_stop'
        assert sum(samples)==144000
        rows=app.state.store.transcript(mid)
        assert [x['text'] for x in rows]==['begin','tail']
        assert all(x['speaker_name']=='Overlapping voices' for x in rows)
        assert app.state.store.get(capture['capture_id'],'capture')['completed']


def test_capture_append_is_ordered_and_keeps_old_revisions(tmp_path):
    from meeting_stack.store import Store
    from meeting_stack.config import PolicyError
    store = Store(tmp_path / 'fixture.db')
    mid = store.put('fixture', 'meeting', dict(started_at=0, capture_consent_confirmed=True), 'fixture')['id']
    cap = store.capture(mid, 'system')['id']
    line = dict(text='hello', start='0:00:00', end='0:00:01')
    store.ingest(mid, cap, [line], append_at=0)
    for index in (0, 2):
        with pytest.raises(PolicyError, match='cursor'):
            store.ingest(mid, cap, [line], append_at=index)
    store.ingest(mid, cap, [dict(line, text='next')], append_at=1)
    assert [(x['source_index'], x['revision']) for x in store.transcript(mid)] == [(0,1),(1,1)]

@pytest.mark.skipif(not shutil.which('ffmpeg'), reason='requires FFmpeg')
def test_private_replay(tmp_path, monkeypatch, capsys):
    import json
    from scripts import replay_local
    monkeypatch.setenv('MEETING_STATE_DIR', str(tmp_path / 'owner'))
    monkeypatch.setattr(replay_local, 'prepare', lambda path: None)
    monkeypatch.setattr(Lane, '__init__', lambda self, path: None)
    monkeypatch.setattr(Lane, 'process', lambda *args: [
        dict(text='private phrase', start='0:00:00', end='0:00:01', speaker='speaker_0')])
    audio = tmp_path / 'test.webm'
    subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','sine=duration=1',
                    '-c:a','libopus',str(audio)], check=True)
    monkeypatch.setattr('sys.argv', ['replay_local', str(audio), str(tmp_path)])
    replay_local.main()
    printed = capsys.readouterr().out
    assert 'private phrase' not in printed
    assert json.loads(printed)['turns'] == 1
    assert not (tmp_path / 'owner').exists()
    output = tmp_path / 'pass.json'
    monkeypatch.setattr('sys.argv', ['replay_local', str(audio), str(tmp_path), '--save-pass', str(output)])
    replay_local.main()
    assert json.loads(output.read_text()) == {'text':'private phrase'}
    with pytest.raises(SystemExit):
        replay_local.main()
