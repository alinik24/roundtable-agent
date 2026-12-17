import asyncio
import httpx
import pytest
from meeting_stack.assets import prepare, SHA
from meeting_stack.config import Registry, PolicyError
from meeting_stack.setup_local import qualify
from meeting_stack.transport import ModelClient, TransportError


def test_reject_modified_assets_without_fetch(tmp_path):
    name = next(iter(SHA))
    file = tmp_path / name
    file.parent.mkdir()
    file.write_bytes(b'changed')
    with pytest.raises(ValueError, match='Unexpected model revision'):
        prepare(tmp_path, download=True)
    assert file.read_bytes() == b'changed'


@pytest.mark.parametrize('name', ['example:cloud', 'example:7b-cloud', 'example-CLOUD:latest'])
def test_local_qualification_rejects_remote_tags(name):
    with pytest.raises(PolicyError):
        asyncio.run(qualify(None, None, 'ollama', name, False))


@pytest.mark.parametrize('status', [200, 307, 401, 429, 500, 'timeout'])
def test_hosted_chat_contract(tmp_path, monkeypatch, status):
    monkeypatch.setenv('MEETING_STATE_DIR', str(tmp_path))
    r = Registry(keys_file=str(tmp_path/'none'))
    r.providers['vendor'] = dict(base_url='https://vendor.invalid/v1', key_env='MOCK_ONLY',
                                 concurrency=1, billed=True)
    r._secrets['MOCK_ONLY'] = 'sentinel'
    r.models['fixture'] = dict(provider='vendor', model='fixture', capability='chat',
                               bucket='default', status='candidate', key='fixture')
    calls = []

    def respond(request):
        calls.append(request)
        assert str(request.url) == 'https://vendor.invalid/v1/chat/completions'
        assert request.headers['authorization'] == 'Bearer sentinel'
        if status == 'timeout':
            raise httpx.ReadTimeout('sentinel')
        if status != 200:
            return httpx.Response(status, text='sentinel', headers={'Location':'https://else.invalid/'})
        return httpx.Response(200, json=dict(model='fixture',choices=[dict(message=dict(content='OK'))]))

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond), follow_redirects=True) as http:
            client = ModelClient(r, http)
            with pytest.raises(PolicyError):
                await client.chat('fixture', [])
            with pytest.raises(PolicyError):
                await client.chat('fixture', [], allowed_providers=[], allow_billed=True)
            assert not calls
            if status == 200:
                assert (await client.chat('fixture', [], allow_billed=True))['text'] == 'OK'
            else:
                with pytest.raises(TransportError) as error:
                    await client.chat('fixture', [], allow_billed=True)
                assert 'sentinel' not in str(error.value)
            assert len(calls) == 1

    asyncio.run(run())
