import asyncio
from collections import deque
from types import SimpleNamespace
import shutil

import pytest

from scripts.native_capture import PCMWindow, RING_BYTES, DeviceLane, receive_messages, run_lane


def test_pcm_window_keeps_exact_latest_minute():
    window = PCMWindow()
    window.append(b'a' * RING_BYTES)
    window.append(b'bc' * 100)
    assert len(window.snapshot()) == RING_BYTES
    assert window.snapshot() == b'a' * (RING_BYTES - 200) + b'bc' * 100


def test_convert_stereo_48khz_to_mono_16khz():
    lane = DeviceLane.__new__(DeviceLane)
    lane.channels = 2
    lane.rate = 48000
    lane.resample_state = None
    lane.ring = PCMWindow()
    lane.pcm_bytes = 0
    data = b'\x00\x01\x00\x03' * 4800
    first = lane.convert(data)
    second = lane.convert(data)
    assert len(first + second) == 6400
    assert first == b'\x00\x02' * 1600
    assert lane.ring.snapshot() == first + second


class Messages:
    def __init__(self, *messages):
        self.messages = deque(messages)

    def __aiter__(self):
        return self

    async def __anext__(self):
        if not self.messages:
            raise StopAsyncIteration
        return self.messages.popleft()


def test_flush_requires_actual_ack():
    async def trial():
        configured, flushed = asyncio.Event(), asyncio.Event()
        await receive_messages(Messages('{"type":"config"}', '{"type":"ready_to_stop"}'), 'system', configured, flushed)
        assert configured.is_set() and flushed.is_set()
        configured, flushed = asyncio.Event(), asyncio.Event()
        with pytest.raises(RuntimeError, match='disconnected'):
            await receive_messages(Messages('{"type":"config"}'), 'system', configured, flushed)
        assert configured.is_set() and not flushed.is_set()
    asyncio.run(trial())


def test_input_overflow_is_explicit():
    import queue
    from threading import Event
    lane = DeviceLane.__new__(DeviceLane)
    lane.api = SimpleNamespace(paInputOverflow=2, paAbort=2, paContinue=0)
    lane.failed = Event()
    lane.frames = queue.Queue(maxsize=1)
    assert lane.callback(b'first', 1, None, 0) == (None, 0)
    assert lane.callback(b'second', 1, None, 0) == (None, 2)
    assert lane.failed.is_set()


@pytest.mark.skipif(not shutil.which('ffmpeg'), reason='FFmpeg unavailable')
def test_native_lanes_use_existing_encoded_wire_and_independent_flush():
    import queue
    from threading import Event
    from websockets.asyncio.server import serve

    class Stream:
        def start_stream(self): pass
        def stop_stream(self): pass
        def close(self): pass
        def is_active(self): return True

    def fake_lane(source):
        lane = DeviceLane.__new__(DeviceLane)
        lane.source = source
        lane.channels = 1
        lane.rate = 16000
        lane.device = {'index': 0}
        lane.default_device = lambda: lane.device
        lane.stream = Stream
        lane.failed = Event()
        lane.frames = queue.Queue()
        lane.ring = PCMWindow()
        lane.resample_state = None
        lane.pcm_bytes = 0
        for _ in range(10):
            lane.frames.put((b'\x11\x01' if source == 'microphone' else b'\x22\x01') * 1600)
        return lane

    async def trial():
        recorded = {}
        async def handler(socket):
            source = socket.request.path.split('source=')[1]
            await socket.send('{"type":"capture","capture_id":"sample"}')
            await socket.send('{"type":"config","useAudioWorklet":false}')
            data = bytearray()
            async for chunk in socket:
                if not chunk:
                    recorded[source] = bytes(data)
                    await socket.send('{"type":"ready_to_stop"}')
                    return
                data.extend(chunk)
        async with serve(handler, '127.0.0.1', 0) as server:
            port = server.sockets[0].getsockname()[1]
            stop = asyncio.Event()
            async def stop_soon():
                await asyncio.sleep(.8)
                stop.set()
            await asyncio.wait_for(asyncio.gather(stop_soon(),
                run_lane(fake_lane('microphone'), 'meeting', port, stop),
                run_lane(fake_lane('system'), 'meeting', port, stop)), timeout=15)
        assert set(recorded) == {'microphone', 'system'}
        assert all(data.startswith(b'\x1aE\xdf\xa3') for data in recorded.values())
        assert recorded['microphone'] != recorded['system']
    asyncio.run(trial())


@pytest.mark.skipif(not shutil.which('ffmpeg'), reason='FFmpeg unavailable')
def test_native_short_recording_refines_after_final_flush(monkeypatch):
    import queue
    from threading import Event
    from websockets.asyncio.server import serve

    class Stream:
        def start_stream(self): pass
        def stop_stream(self): pass
        def close(self): pass
        def is_active(self): return True

    lane = DeviceLane.__new__(DeviceLane)
    lane.source = 'microphone'
    lane.channels = 1
    lane.rate = 16000
    lane.device = {'index': 0}
    lane.default_device = lambda: lane.device
    lane.stream = Stream
    lane.failed = Event()
    lane.frames = queue.Queue()
    lane.ring = PCMWindow()
    lane.resample_state = None
    lane.pcm_bytes = 0
    for _ in range(310):
        lane.frames.put(b'\x11\x01' * 1600)
    saved = []

    async def trial():
        flushed = asyncio.Event()
        async def handler(socket):
            await socket.send('{"type":"capture","capture_id":"sample"}')
            await socket.send('{"type":"config","useAudioWorklet":false}')
            async for chunk in socket:
                if not chunk:
                    flushed.set()
                    await socket.send('{"type":"ready_to_stop"}')
                    return
        async def refine(lane, meeting, port, capture_id, model, start, pcm):
            assert flushed.is_set()
            saved.append((start, len(pcm)))
        monkeypatch.setattr('scripts.native_capture.request_refinement', refine)
        async with serve(handler, '127.0.0.1', 0) as server:
            stop = asyncio.Event()
            port = server.sockets[0].getsockname()[1]
            async def stop_when_fed():
                while lane.pcm_bytes < 31*32000:
                    await asyncio.sleep(.01)
                stop.set()
            await asyncio.wait_for(asyncio.gather(stop_when_fed(),
                run_lane(lane,'meeting',port,stop,'fixture::stt')),timeout=15)
        assert saved == [(0,31*32000)]
    asyncio.run(trial())
