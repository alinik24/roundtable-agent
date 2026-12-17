"""Compare the first 45 seconds of an English WebRTC workshop replay to publisher cues."""
import argparse
import json
import re
import subprocess
import time
from pathlib import Path

import numpy as np
from faster_whisper import WhisperModel

from meeting_stack.captions import parse_captions
from meeting_stack.evalkit.scoring import cer, wer
from meeting_stack.store import timestamp_ms


def normalize(text):
    return ' '.join(re.findall(r'[a-z0-9]+',text.lower()))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('received',type=Path)
    parser.add_argument('captions',type=Path)
    parser.add_argument('--model',default='base')
    args=parser.parse_args()
    lines,_=parse_captions(args.captions.read_text(encoding='utf-8-sig'))
    reference=normalize(' '.join(x['text'] for x in lines if timestamp_ms(x['end'])<=45000
                                 and '[INAUDIBLE]' not in x['text']))
    if not reference:
        parser.error('No scoreable English cues')
    audio=args.received.resolve(strict=True)
    model=WhisperModel(args.model,device='cpu',compute_type='int8',local_files_only=True,cpu_threads=2)
    for name,effect in [('raw','anull'),('level','highpass=f=90,dynaudnorm=f=150:g=7:m=30'),
                        ('compress','highpass=f=90,acompressor=threshold=0.01:ratio=6:attack=10:release=200:makeup=10,alimiter=limit=0.95')]:
        pcm=subprocess.check_output(['ffmpeg','-nostdin','-v','error','-protocol_whitelist','file',
              '-i',str(audio),'-t','60','-af',effect,'-ac','1','-ar','16000','-f','f32le','-'],timeout=30)
        for vad in (True,False):
            start=time.monotonic()
            segments,_=model.transcribe(np.frombuffer(pcm,dtype='float32'),language='en',vad_filter=vad,beam_size=5)
            hypothesis=normalize(' '.join(x.text for x in segments))
            print(json.dumps(dict(mode=name,vad=vad,seconds=round(time.monotonic()-start,2),
                 wer=round(wer([reference],[hypothesis]),3),cer=round(cer([reference],[hypothesis]),3),
                 words=len(hypothesis.split()),reference_words=len(reference.split()))),flush=True)


if __name__=='__main__':
    main()
