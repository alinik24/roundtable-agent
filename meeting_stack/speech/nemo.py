"""Observed NeMo-Speech.cpp v0.1.0 realtime protocol (PCM16 websocket).

Observed on the local CUDA runtime with Nemotron 3.5 ASR and Sortformer v2.
Word confidence is native provenance only, not calibrated speaker confidence.
Legacy guessed segment/interim shapes are intentionally rejected.
"""
from __future__ import annotations
import math
from itertools import groupby
from meeting_stack.speech.contract import SpeechEventV2, normalize_speaker_label

PREFIX = "conversation.item.input_audio_transcription."
RUNTIME_REVISION = "nemo-speech.cpp/v0.1.0;asr=1c8deaecc64b91f034d73e08dd8b64625eb3395d;diar=5240a64075176943f677d30fa2171c780229f341"

def map_nemo_frame(frame: dict, *, cap: dict, backend: str, backend_revision: str) -> list[SpeechEventV2]:
    if not isinstance(frame,dict):
        raise ValueError('NeMo frame must be an object')
    context=dict(source_kind=cap.get('source_kind','microphone'),capture_id=cap.get('capture_id',''),backend=backend,backend_revision=backend_revision)
    kind=frame.get('type')
    extra={'native_frame':frame,'event_id':frame.get('event_id')}
    if kind==PREFIX+'delta':
        text=frame.get('delta','')
        if not isinstance(text,str):raise ValueError('invalid NeMo delta')
        return [SpeechEventV2(type='InterimTranscript',text=text,extra={**extra,'is_delta':True},**context)] if text.strip() else []
    if kind==PREFIX+'completed':
        text=frame.get('transcript','')
        if not isinstance(text,str):raise ValueError('invalid NeMo transcript')
        words=frame.get('words',[])
        if not isinstance(words,list):raise ValueError('invalid NeMo words')
        if not words:
            return [SpeechEventV2(type='FinalTranscript',text=text,is_final=True,speaker_cluster='unknown',extra=extra,**context)] if text.strip() else []
        for word in words:
            if not isinstance(word,dict) or not isinstance(word.get('word'),str):raise ValueError('invalid NeMo word')
            start,end=word.get('start'),word.get('end')
            if any(isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v) for v in (start,end)) or not 0<=start<=end:raise ValueError('invalid NeMo word timing')
        events=[]
        for speaker,group in groupby(words,key=lambda w:normalize_speaker_label(w.get('speaker'))):
            group=list(group);text=' '.join(w['word'] for w in group).strip()
            if not text:continue
            events.append(SpeechEventV2(type='FinalTranscript',text=text,start_ms=round(min(w['start'] for w in group)*1000),end_ms=round(max(w['end'] for w in group)*1000),speaker_cluster=speaker,is_final=True,extra={**extra,'words':group,'native_speaker_label':str(group[0].get('speaker'))},**context))
        return events
    if kind=='input_audio_buffer.committed':
        return [SpeechEventV2(type='Endpoint',extra=extra,**context)]
    if kind=='error':
        return [SpeechEventV2(type='BackendError',text=str(frame.get('error') or 'NeMo error'),extra=extra,**context)]
    if kind in ('session.created','session.updated','input_audio_buffer.cleared'):
        return [SpeechEventV2(type='StreamHealth',extra=extra,**context)]
    raise ValueError(f'unsupported NeMo realtime event: {kind!r}')

class NeMoBackend:
    def __init__(self, *, cap: dict, backend: str='nemotron-3.5-asr',backend_revision: str=RUNTIME_REVISION):
        self.cap,self.backend,self.backend_revision=cap,backend,backend_revision
    def translate(self,frame:dict)->list[SpeechEventV2]:
        return map_nemo_frame(frame,cap=self.cap,backend=self.backend,backend_revision=self.backend_revision)
