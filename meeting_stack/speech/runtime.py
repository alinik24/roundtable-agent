"""Opt-in local NeMo-Speech.cpp bridge; preserves the browser's encoded /asr wire."""
from __future__ import annotations
import asyncio
import contextlib
import json
import shutil
from contextlib import asynccontextmanager
from urllib.parse import urlsplit
from websockets.asyncio.client import connect
from .backends import translate_frame
from .nemo import map_nemo_frame
from .contract import validate_event

V3_REVISION = 'nemo-speech.cpp/v0.3.1;asr=ea30d66debe3740a08b573244286791d423d6b3e;diar=52a432672732425e4c19765b9fec9b5810e6f4ba'

def wire_time(ms: int) -> str:
    hours,remaining=divmod(ms,3600000)
    minutes,remaining=divmod(remaining,60000)
    return f'{hours}:{minutes:02d}:{remaining/1000:06.3f}'

class NativeConnection:
    flush_timeout = 120
    flush_guard = None
    expired = False

    async def _expire_flush(self):
        await asyncio.sleep(self.flush_timeout)
        self.expired = True
        await self.socket.close(code=1011, reason='speech finalization timed out')

    def __init__(self, socket, decoder, cap):
        self.socket,self.decoder,self.cap=socket,decoder,cap
        self.lines=[];self.partial='';self.flushing=False
        self.pump=asyncio.create_task(self._pump())

    async def _pump(self):
        try:
            while chunk:=await self.decoder.stdout.read(3200):
                await self.socket.send(chunk)
            code=await self.decoder.wait()
            if code:raise RuntimeError(f'audio decoder failed ({code})')
            if self.flushing:await self.socket.send(json.dumps({'type':'input_audio_buffer.commit'}))
        except Exception:
            await self.socket.close(code=1011,reason='audio decoder failed')
            raise

    async def send(self, data):
        if self.flushing:raise RuntimeError('audio received after final flush')
        if not data:
            self.flushing=True
            self.decoder.stdin.close()
            self.flush_guard = asyncio.create_task(self._expire_flush())
            return
        self.decoder.stdin.write(data)
        await self.decoder.stdin.drain()

    def __aiter__(self):return self._messages()

    async def _messages(self):
        yield json.dumps({'type':'config','useAudioWorklet':False,'backend':'nemo','diarization':True})
        async for raw in self.socket:
            frame=json.loads(raw)
            if self.cap.get('native_v3'):
                events=map_nemo_frame(frame,cap=self.cap,backend='nemotron-3.5-asr',backend_revision=V3_REVISION)
                for event in events:
                    validate_event(event)
            else:
                events=translate_frame('nemo',frame,cap=self.cap)
            previous=len(self.lines)
            changed=False
            for event in events:
                if event.type=='BackendError':raise RuntimeError(event.text)
                if event.type=='InterimTranscript':self.partial+=event.text;changed=True
                elif event.type=='FinalTranscript':
                    if event.start_ms is None or event.end_ms is None:
                        raise ValueError('NeMo did not supply requested word timing')
                    self.lines.append({'start':wire_time(event.start_ms),'end':wire_time(event.end_ms),'text':event.text,'speaker':event.speaker_cluster,'backend':event.backend,'backend_revision':event.backend_revision,'words':event.extra.get('words',[]),'native_event_id':frame.get('event_id')})
                    self.partial='';changed=True
                elif event.type=='Endpoint':
                    if not self.flushing:raise RuntimeError('unexpected runtime end')
                    await self.pump
                    if self.expired:raise TimeoutError('speech finalization timed out')
                    if self.flush_guard:self.flush_guard.cancel()
                    yield json.dumps({'type':'ready_to_stop'})
                    return
            if changed:
                message={'buffer_transcription':self.partial}
                if len(self.lines)>previous:
                    message['lines']=self.lines
                yield json.dumps(message)
        if self.pump.done():await self.pump
        raise RuntimeError('NeMo disconnected without flush')

@asynccontextmanager
async def open_native(url: str, *, cap: dict):
    target=urlsplit(url)
    if (target.hostname not in ('127.0.0.1','localhost','::1') or target.scheme!='ws'
            or target.username is not None or target.query or target.fragment):
        raise ValueError('Native speech must run locally')
    ffmpeg=shutil.which('ffmpeg')
    if not ffmpeg:raise RuntimeError('ffmpeg is required for encoded browser audio')
    async with connect(url,proxy=None,max_size=32*1024*1024,open_timeout=10,ping_timeout=60,close_timeout=5) as socket:
        greeting=json.loads(await asyncio.wait_for(socket.recv(),10))
        if greeting.get('type')!='session.created':raise RuntimeError('NeMo readiness failed')
        await socket.send(json.dumps({'type':'session.update','session':{'sample_rate':16000,'language':'auto','word_timestamps':True,'speaker_diarization':True,'endpointing_ms':800}}))
        response=json.loads(await asyncio.wait_for(socket.recv(),10))
        if response.get('type')!='session.updated':raise RuntimeError('NeMo session setup failed')
        decoder=await asyncio.create_subprocess_exec(ffmpeg,'-hide_banner','-loglevel','error','-protocol_whitelist','pipe','-i','pipe:0','-vn','-f','s16le','-ar','16000','-ac','1','pipe:1',stdin=asyncio.subprocess.PIPE,stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.DEVNULL)
        connection=NativeConnection(socket,decoder,cap)
        try:yield connection
        finally:
            tasks = [connection.pump]
            if connection.flush_guard:
                tasks.append(connection.flush_guard)
            for task in tasks:
                task.cancel()
            if decoder.returncode is None:
                with contextlib.suppress(ProcessLookupError):decoder.kill()
            await asyncio.gather(*tasks,return_exceptions=True)
            # Drain stdout after cancellation so a full pipe cannot stall wait().
            await decoder.communicate()
