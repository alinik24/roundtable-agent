"""Replay runner for the ASR benchmark harness (PR-2).

The pure, deterministic path is :func:`consume_frames`: it reduces an iterable of
decoded frames (each a dict) into a :class:`RunResult` carrying normalized events,
the metric summary and a text score against a reference transcript. The live path
(:func:`iter_proxy_frames`) connects to the native ``/asr/{mid}?source=<kind>``
proxy and yields decoded frames; it is exercised only when a live ASR endpoint is
reachable, never in the unit suite.
"""
from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Iterable

try:
    import websockets
    from websockets.asyncio.client import connect as _ws_connect  # type: ignore[attr-defined]
    _HAS_WS = True
except Exception:  # pragma: no cover - optional dep
    _HAS_WS = False

from .events import SpeechEvent, EventKind, normalize_frame
from .metrics import MetricAccumulator
from .scoring import cer, cpwer, tcpwer_report, wer


@dataclass
class RunResult:
    source_kind: str
    capture_id: str
    events: list[SpeechEvent] = field(default_factory=list)
    metrics: dict[str, Any] = field(default_factory=dict)
    score: dict[str, Any] = field(default_factory=dict)
    wall_start: float | None = None
    wall_end: float | None = None
    duration_s: float = 0.0


def _finalize(*, events: list[SpeechEvent], acc: MetricAccumulator, source_kind: str,
              capture_id: str, reference: list[str] | None, wall_start: float | None,
              wall_end: float) -> RunResult:
    reference = reference or []
    ref_lines = reference
    cpw_ref = [reference] if reference else []
    # Snapshot updates revise the same source interval; do not score every resend.
    latest={}
    for index,event in enumerate(events):
        if event.kind.value=='final' and event.text.strip():
            key=(event.capture_id,event.source_kind,event.start_ms if event.start_ms is not None else ('untimed',index))
            latest[key]=event
    finals=list(latest.values())
    hyp_text=[e.text for e in finals]
    wer_hyp=hyp_text or ['']
    cpw_hyp=[]  # Plain reference lines have no speaker attribution.
    tcp = tcpwer_report(cpw_ref, cpw_hyp) if cpw_ref else {"status": "no_reference", "tcpWER": None}
    score = {
        "WER": wer(ref_lines, wer_hyp) if reference else None,
        "CER": cer(ref_lines, wer_hyp) if reference else None,
        "cpWER": None,
        "cpWER_status": "unmeasured_requires_speaker_reference",
        "tcpWER": tcp.get("tcpWER"),
        "tcpWER_status": tcp.get("status", "no_reference"),
    }
    return RunResult(
        source_kind=source_kind, capture_id=capture_id, events=events,
        metrics=acc.summary(), score=score,
        wall_start=wall_start, wall_end=wall_end,
        duration_s=(wall_end - wall_start) if wall_start is not None else 0.0,
    )


def consume_frames(frames: Iterable[dict], *, source_kind: str,
                   reference: list[str] | None = None, capture_id: str = "",
                   wall_start: float | None = None) -> RunResult:
    """Reduce decoded frames into a scored :class:`RunResult` (pure/testable)."""
    acc = MetricAccumulator()
    events: list[SpeechEvent] = []
    wall_start = wall_start if wall_start is not None else time.perf_counter()
    t0 = wall_start
    source_kind = source_kind
    capture_id = capture_id
    first_frame = True
    for frame in frames:
        for ev in normalize_frame(frame, source_kind=source_kind, capture_id=capture_id,
                                  ts_ms=int((time.perf_counter() - t0) * 1000)):
            if first_frame and ev.kind.value == "capture":
                source_kind = ev.source_kind
                capture_id = ev.capture_id
                first_frame = False
            acc.ingest(ev)
            events.append(ev)
    wall_end = time.perf_counter()
    return _finalize(events=events, acc=acc, source_kind=source_kind,
                     capture_id=capture_id, reference=reference,
                     wall_start=wall_start, wall_end=wall_end)


def consume_v2_events(v2_events: list["SpeechEventV2"], *,
                      reference: list[str] | None = None) -> RunResult:
    """Score a sequence of canonical SpeechBackendV2 events through the PR-2 harness.

    Both backend adapters (WLK, NeMo) can be evaluated on identical fixtures/metrics.
    """
    from meeting_stack.speech.bridge import v2_to_evalkit
    acc = MetricAccumulator()
    events: list[SpeechEvent] = []
    wall_start = time.perf_counter()
    source_kind = "microphone"
    capture_id = ""
    for v2 in v2_events:
        ev = v2_to_evalkit(v2)
        # First event that carries a capture id fixes the run context (transcript or
        # control). There is no separate CAPTURE boundary in the canonical stream.
        if capture_id == "" and ev.capture_id:
            capture_id = ev.capture_id
            if ev.source_kind:
                source_kind = ev.source_kind
        acc.ingest(ev)
        events.append(ev)
    wall_end = time.perf_counter()
    return _finalize(events=events, acc=acc, source_kind=source_kind,
                     capture_id=capture_id, reference=reference,
                     wall_start=wall_start, wall_end=wall_end)


async def iter_proxy_frames(asr_url: str, *, mid: str, source: str) -> AsyncIterator[dict]:
    """Yield decoded frames from the native ``/asr`` proxy (live, integration-only).

    ``asr_url`` is the base ``ws://host:port`` of the app proxy, e.g.
    ``ws://127.0.0.1:8765``.
    """
    if not _HAS_WS:
        raise RuntimeError("websockets not installed; live asr proxy replay unavailable")
    from urllib.parse import urlencode
    ws_url = f"{asr_url}/asr/{mid}?{urlencode({'source': source})}"
    async with _ws_connect(ws_url, max_size=32 * 1024 * 1024, open_timeout=10) as ws:
        async for message in ws:
            try:
                yield json.loads(message)
            except (json.JSONDecodeError, TypeError):
                continue


async def run_backend(*, asr_url: str, mid: str, source: str,
                      reference: list[str] | None = None,
                      frames: AsyncIterator[dict] | None = None) -> RunResult:
    """Drive a backend end-to-end and return a scored result.

    ``frames`` overrides live capture (used by tests and fixture replay); otherwise
    :func:`iter_proxy_frames` connects to the live proxy.
    """
    acc_src = source
    if frames is None:
        frames = iter_proxy_frames(asr_url, mid=mid, source=source)
    collected: list[dict] = []
    async for f in frames:
        collected.append(f)
    return consume_frames(collected, source_kind=acc_src, reference=reference)


async def replay_audio(*, audio_path: str, runtime_url: str, backend: str,
                       source: str = 'microphone', reference: list[str] | None = None,
                       timeout: float = 90, server_pid: int | None = None) -> tuple[RunResult, dict]:
    """Paced mono PCM16 WAV through the observed native runtime protocol.

    Readiness precedes the latency clock. WLK receives a WAV header + paced PCM;
    NeMo receives PCM16 after session.update. Only an explicit flush ends a run.
    No microphone, remote data upload, or audio retention is performed here.
    """
    import io, wave, hashlib
    from pathlib import Path
    from dataclasses import replace
    from urllib.parse import urlsplit
    from meeting_stack.speech.backends import translate_frame
    from meeting_stack.speech.bridge import v2_to_evalkit
    if urlsplit(runtime_url).hostname not in ('127.0.0.1','localhost','::1'):
        raise ValueError('speech benchmarks require a local runtime')
    path=Path(audio_path)
    with wave.open(str(path),'rb') as wav:
        if (wav.getnchannels(),wav.getsampwidth(),wav.getframerate())!=(1,2,16000):
            raise ValueError('benchmark requires mono 16kHz PCM16 WAV')
        pcm=wav.readframes(wav.getnframes())
    if not pcm:raise ValueError('empty audio fixture')
    duration=len(pcm)/32000
    header=io.BytesIO()
    with wave.open(header,'wb') as wav:
        wav.setparams((1,2,16000,0,'NONE','not compressed'));wav.writeframes(pcm)
    cap={'capture_id':'benchmark','source_kind':source}
    events=[];native=[];acc=MetricAccumulator();end_sent=None
    sender=None
    resource_samples=[];resource_stop=asyncio.Event()
    async def sample_resources():
        import psutil,subprocess
        process=psutil.Process(server_pid) if server_pid else None
        if process:process.cpu_percent()
        while not resource_stop.is_set():
            sample={}
            try:
                if process:sample.update(cpu_pct=process.cpu_percent(),rss_bytes=process.memory_info().rss)
                output=await asyncio.to_thread(subprocess.run,['nvidia-smi','--query-gpu=memory.used','--format=csv,noheader,nounits'],capture_output=True,text=True,timeout=3)
                if output.returncode==0:sample['whole_gpu_mib']=float(output.stdout.splitlines()[0])
            except (OSError,ValueError,psutil.Error,subprocess.TimeoutExpired) as error:
                sample['error']=type(error).__name__
            resource_samples.append(sample)
            try:await asyncio.wait_for(resource_stop.wait(),1)
            except asyncio.TimeoutError:pass
    monitor=None
    async with _ws_connect(runtime_url,max_size=32*1024*1024,open_timeout=10,ping_timeout=60,origin='http://'+urlsplit(runtime_url).netloc) as ws:
        greeting=json.loads(await asyncio.wait_for(ws.recv(),10))
        proxy=greeting.get('type')=='capture'
        if proxy:
            cap={'capture_id':greeting['capture_id'],'source_kind':greeting['source_kind']}
            greeting=json.loads(await asyncio.wait_for(ws.recv(),10))
        if backend=='nemo' and not proxy:
            if greeting.get('type')!='session.created':raise ValueError('NeMo readiness failed')
            await ws.send(json.dumps({'type':'session.update','session':{'sample_rate':16000,'language':'auto','word_timestamps':True,'speaker_diarization':True,'endpointing_ms':800}}))
            updated=json.loads(await asyncio.wait_for(ws.recv(),10))
            if updated.get('type')!='session.updated':raise ValueError('NeMo configuration failed')
        elif backend=='wlk' or proxy:
            if greeting.get('type')!='config':raise ValueError('WLK readiness failed')
        else:raise ValueError('unsupported runtime')
        start=time.perf_counter()
        async def send():
            nonlocal end_sent
            if (backend=='wlk' or proxy) and not greeting.get('useAudioWorklet'):
                await ws.send(header.getvalue()[:-len(pcm)])
            for offset in range(0,len(pcm),3200):
                await asyncio.sleep(max(0,start+offset/32000-time.perf_counter()))
                await ws.send(pcm[offset:offset+3200])
            await asyncio.sleep(max(0,start+duration-time.perf_counter()))
            end_sent=time.perf_counter()
            await ws.send(json.dumps({'type':'input_audio_buffer.commit'}) if backend=='nemo' and not proxy else b'')
        sender=asyncio.create_task(send())
        monitor=asyncio.create_task(sample_resources())
        try:
            async with asyncio.timeout(duration+timeout):
                async for raw in ws:
                    frame=json.loads(raw);ms=round((time.perf_counter()-start)*1000)
                    native.append({'received_ms':ms,'frame':frame})
                    for ev in translate_frame('wlk' if proxy else backend,frame,cap=cap):
                        ev=replace(ev,extra={**ev.extra,'received_ms':ms})
                        event=v2_to_evalkit(ev);acc.ingest(event);events.append(event)
                        if event.kind==EventKind.ERROR:raise RuntimeError(event.text)
                    if frame.get('type') in ('input_audio_buffer.committed','ready_to_stop'):
                        if end_sent is None:raise RuntimeError('runtime ended before input completed')
                        endpoint_at=time.perf_counter()
                        break
                else:raise RuntimeError('runtime disconnected without final flush')
            await sender
        finally:
            if sender and not sender.done():sender.cancel()
            if sender:await asyncio.gather(sender,return_exceptions=True)
            resource_stop.set()
            if monitor:await monitor
    end=endpoint_at
    result=_finalize(events=events,acc=acc,source_kind=source,capture_id=cap['capture_id'],reference=reference,wall_start=start,wall_end=end)
    result.metrics.update(finalization_ms=round((end-end_sent)*1000),audio_duration_s=duration,paced_wall_ratio=(end-start)/duration,rtf=None)
    for key in ('cpu_pct','rss_bytes','whole_gpu_mib'):
        values=[x[key] for x in resource_samples if key in x]
        result.metrics[key+'_peak']=max(values) if values else None
    # Paced wall/audio ratio includes deliberate waits and is NOT compute RTF.
    meta={'backend':backend,'fixture_sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'paced':True,'synthetic_audio':True,'physical_audio_tested':False,'wire_events':native,'runtime_greeting':greeting,'through_app_proxy':proxy,'completed':True,'resource_scope':'CPU/RSS: specified server process; GPU memory: whole device, includes other apps','resource_errors':[x['error'] for x in resource_samples if 'error' in x]}
    return result,meta
