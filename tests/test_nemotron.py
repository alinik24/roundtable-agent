import asyncio
import json

import pytest

from meeting_stack.speech.runtime import NativeConnection, open_native


def test_v3_revision_and_final_only_storage():
    class Fake:
        async def __aiter__(self):
            prefix = 'conversation.item.input_audio_transcription.'
            yield json.dumps(dict(type=prefix+'delta', delta='a'))
            yield json.dumps(dict(type=prefix+'completed', transcript='a b', words=[
                dict(word='a',start=0,end=.2,speaker=1),
                dict(word='b',start=.21,end=.4,speaker=8)]))
            yield json.dumps(dict(type='input_audio_buffer.committed'))
    async def run():
        conn = NativeConnection.__new__(NativeConnection)
        conn.socket = Fake()
        conn.cap = dict(capture_id='fixture',source_kind='system',native_v3=True)
        conn.lines, conn.partial, conn.flushing = [], '', True
        conn.pump = asyncio.create_task(asyncio.sleep(0))
        data = [json.loads(x) async for x in conn]
        assert 'lines' not in data[1] and data[1]['buffer_transcription']=='a'
        assert data[3]['type']=='ready_to_stop'
        assert [x['speaker'] for x in data[2]['lines']] == ['speaker_1','speaker_8']
        assert 'v0.3.1' in data[2]['lines'][0]['backend_revision']
    asyncio.run(run())


def test_unsafe_native_url():
    async def run():
        for url in ('ws://example.invalid/', 'ws://user@127.0.0.1:8002/', 'https://localhost/'):
            with pytest.raises(ValueError):
                async with open_native(url, cap={}):
                    pytest.fail('unexpected connection')
    asyncio.run(run())
