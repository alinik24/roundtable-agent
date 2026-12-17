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

def wire_time(ms: int) -> str:
    hours,remaining=divmod(ms,3600000)
    minutes,remaining=divmod(remaining,60000)
    return f'{hours}:{minutes:02d}:{remaining/1000:06.3f}'

class NativeConnection:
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
            return
        self.decoder.stdin.write(data)
        await self.decoder.stdin.drain()

    def __aiter__(self):return self._messages()

    async def _messages(self):
        yield json.dumps({'type':'config','useAudioWorklet':False,'backend':'nemo','diarization':True})
        async for raw in self.socket:
            frame=json.loads(raw)
            events=translate_frame('nemo',frame,cap=self.cap)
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
                    yield json.dumps({'type':'ready_to_stop'})
                    return
            if changed:yield json.dumps({'lines':self.lines,'buffer_transcription':self.partial})
        if self.pump.done():await self.pump
        raise RuntimeError('NeMo disconnected without flush')

@asynccontextmanager
async def open_native(url: str, *, cap: dict):
    if urlsplit(url).hostname not in ('127.0.0.1','localhost','::1'):
        raise ValueError('Native speech must run locally')
    ffmpeg=shutil.which('ffmpeg')
    if not ffmpeg:raise RuntimeError('ffmpeg is required for encoded browser audio')
    async with connect(url,max_size=32*1024*1024,open_timeout=10,ping_timeout=60) as socket:
        greeting=json.loads(await asyncio.wait_for(socket.recv(),10))
        if greeting.get('type')!='session.created':raise RuntimeError('NeMo readiness failed')
        await socket.send(json.dumps({'type':'session.update','session':{'sample_rate':16000,'language':'auto','word_timestamps':True,'speaker_diarization':True,'endpointing_ms':800}}))
        response=json.loads(await asyncio.wait_for(socket.recv(),10))
        if response.get('type')!='session.updated':raise RuntimeError('NeMo session setup failed')
        decoder=await asyncio.create_subprocess_exec(ffmpeg,'-hide_banner','-loglevel','error','-i','pipe:0','-f','s16le','-ar','16000','-ac','1','pipe:1',stdin=asyncio.subprocess.PIPE,stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.DEVNULL)
        connection=NativeConnection(socket,decoder,cap)
        try:yield connection
        finally:
            connection.pump.cancel()
            if decoder.returncode is None:
                with contextlib.suppress(ProcessLookupError):decoder.kill()
            await decoder.wait()
            await asyncio.gather(connection.pump,return_exceptions=True)
