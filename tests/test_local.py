import asyncio
import json
import httpx
import pytest
from meeting_stack.config import Registry
from meeting_stack.transport import ModelClient, recent_probe
from meeting_stack.setup_local import qualify, CASES

@pytest.mark.parametrize("rotate", [True, False])
def test_local_qualification(tmp_path,monkeypatch,rotate):
    monkeypatch.setenv("MEETING_STATE_DIR",str(tmp_path))
    r=Registry()
    calls=[]
    def handler(req):
        assert req.url.host=="127.0.0.1"
        calls.append(1)
        answer="PROBE_OK" if len(calls)==1 else json.dumps(dict(answer=CASES[len(calls)-2][2],evidence_ids=[]))
        return httpx.Response(200,json=dict(model="other" if rotate and len(calls)>1 else "local",choices=[dict(message=dict(content=answer))]))
    async def trial():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            return await qualify(r,ModelClient(r,http),"ollama","local",False)
    if rotate:
        with pytest.raises(ValueError):asyncio.run(trial())
        assert not recent_probe(r.state,"ollama::local")
        return
    (r.state/"local-chat.json").write_text(json.dumps(asyncio.run(trial())))
    loaded=Registry()
    assert loaded.routes["chat"]=="ollama::local"
    assert recent_probe(r.state,loaded.routes["chat"])
    loaded.authorize(loaded.routes["chat"],"chat",meeting_use=True,meeting_task="chat")

@pytest.mark.parametrize('bad', [
    'http://127.0.0.1:8080@example.invalid/v1','https://example.invalid/v1',
    'http://127.0.0.1:8080/v1?token=sample','http://127.0.0.1:8080#fragment',
    'http://127.0.0.1:0','http://127.0.0.1:invalid','http://localhost:8000',
])
@pytest.mark.parametrize('provider', ['ollama', 'localasr', 'openasr'])
def test_local_endpoints_stay_on_loopback(bad, provider):
    from meeting_stack.config import check_endpoint, PolicyError
    with pytest.raises(PolicyError):
        check_endpoint(provider,bad)


def test_hosted_contract_requires_https():
    from meeting_stack.config import check_endpoint, PolicyError
    check_endpoint('vendor','https://example.invalid/v1')
    with pytest.raises(PolicyError):
        check_endpoint('vendor','http://example.invalid/v1')


def test_browser_isolation(tmp_path, monkeypatch):
    from meeting_stack.app import create_app
    from fastapi.testclient import TestClient
    monkeypatch.setenv('MEETING_STATE_DIR',str(tmp_path))
    with TestClient(create_app(),base_url='http://127.0.0.1') as client:
        assert client.get('/api/models',headers={'origin':'https://example.invalid'}).status_code==403
        response=client.get('/')
        assert '<title>TurnCite</title>' in response.text and '>TurnCite<small' in response.text
        assert client.get('/openapi.json').json()['info']['title'] == 'TurnCite'
        assert response.headers['x-frame-options']=='DENY'
        assert response.headers['referrer-policy']=='no-referrer'
        assert "frame-ancestors 'none'" in response.headers['content-security-policy']


def test_persian_refinement_requires_explicit_provider_consent():
    from meeting_stack.config import Registry, PolicyError
    registry = Registry()
    key = 'localasr::shenava-rizeh-v1.5-int8'
    with pytest.raises(PolicyError, match='provider_not_approved_for_meeting'):
        registry.authorize(key, 'stt', allowed_providers=['ollama'])
    assert registry.authorize(key, 'stt', allowed_providers=['localasr'])['model']=='shenava-rizeh-v1.5-int8'
