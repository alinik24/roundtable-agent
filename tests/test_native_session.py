import time
from types import SimpleNamespace

from fastapi.testclient import TestClient

from meeting_stack.app import create_app
from meeting_stack.native_session import NativeCapture


def test_native_start_stop_uses_existing_meeting_and_job(tmp_path, monkeypatch):
    monkeypatch.setenv('MEETING_STATE_DIR', str(tmp_path))
    monkeypatch.setattr('meeting_stack.native_session.importlib', SimpleNamespace(util=SimpleNamespace(find_spec=lambda name: True)))
    monkeypatch.setattr('meeting_stack.native_session.shutil', SimpleNamespace(which=lambda name: name))

    async def execute(self, job, port):
        self.update(job, status='running')
        await self.stop_event.wait()
        self.update(job, status='completed')
        self.mid = None

    monkeypatch.setattr(NativeCapture, 'execute', execute)
    app = create_app()
    with TestClient(app, base_url='http://127.0.0.1') as client:
        mid = client.post('/api/meetings', json={'title': 'fixture', 'capture_consent_confirmed': True,
                   'processing_consent_confirmed': False}).json()['id']
        path = f'/api/meetings/{mid}/native-capture'
        job = client.post(path + '/start', json={'sources': ['microphone', 'system']}).json()
        assert job['sources'] == ['microphone', 'system']
        assert client.post(f'/api/meetings/{mid}/close').status_code == 400
        assert client.post(path + '/start', json={'sources': ['microphone']}).status_code == 400
        client.post(path + '/stop', json={})
        deadline = time.monotonic() + 2
        while app.state.store.get(job['id'], 'job')['status'] != 'completed' and time.monotonic() < deadline:
            time.sleep(.02)
        assert app.state.store.get(job['id'], 'job')['status'] == 'completed'
        assert client.post(f'/api/meetings/{mid}/close').status_code == 200
