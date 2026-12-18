"""Project-local GPU/CPU selection and streaming Whisper decoding policy."""
from __future__ import annotations
import os
import sys
import ctypes
import logging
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
    if device in ('auto', 'cuda'):
        available = ctranslate2.get_cuda_device_count()>0
        if available and os.name=='nt':
            try:
                # Device detection alone does not load the native inference libraries.
                for library in ('cudart64_12.dll', 'cublasLt64_12.dll', 'cublas64_12.dll',
                                'cudnn64_9.dll', 'cudnn_ops64_9.dll'):
                    _DLL_HANDLES.append(ctypes.WinDLL(library))
            except OSError:
                available = False
        if not available:
            if device=='cuda':
                raise RuntimeError('CUDA requested but its inference runtime is unavailable')
            logging.getLogger(__name__).warning('CUDA runtime unavailable; using CPU speech inference')
        device='cuda' if available else 'cpu'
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
