"""Project-local GPU/CPU selection and streaming Whisper decoding policy."""
from __future__ import annotations
import os
import sys
from pathlib import Path

_DLL_HANDLES=[]
if os.name=='nt':
    for directory in (Path(sys.prefix)/'Lib/site-packages/nvidia').glob('*/bin'):
        _DLL_HANDLES.append(os.add_dll_directory(str(directory)))
        os.environ['PATH']=str(directory)+os.pathsep+os.environ.get('PATH','')

import ctranslate2
from faster_whisper import WhisperModel
_NATIVE_WHISPER=ctranslate2.models.Whisper
_NATIVE_TRANSCRIBE=WhisperModel.transcribe

def _configured_whisper(*args,**kwargs):
    device=os.environ.get('MEETING_ASR_DEVICE','auto')
    if device=='auto':
        device='cuda' if ctranslate2.get_cuda_device_count()>0 else 'cpu'
    kwargs['device']=device
    kwargs['compute_type']='int8_float16' if device=='cuda' else 'int8'
    return _NATIVE_WHISPER(*args,**kwargs)

def _stream_transcribe(self,*args,**kwargs):
    # Repeated speculative text must not become a decoding prompt. Language
    # remains automatic on each buffered window, allowing language changes.
    kwargs['condition_on_previous_text']=False
    kwargs['initial_prompt']=None
    kwargs['beam_size']=5
    kwargs['temperature']=0.0
    return _NATIVE_TRANSCRIBE(self,*args,**kwargs)

ctranslate2.models.Whisper=_configured_whisper
WhisperModel.transcribe=_stream_transcribe

if __name__=='__main__':
    from whisperlivekit.cli import main
    main()
