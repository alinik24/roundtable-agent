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
