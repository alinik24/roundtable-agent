"""Optional loopback Persian speech recognizer using separately obtained GPL model assets."""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import io
from pathlib import Path
import wave

from fastapi import FastAPI, File, Form, HTTPException, UploadFile


MODEL = 'shenava-rizeh-v1.5-int8'
ASSETS = {
    'encoder.int8.onnx': '0ecf11a731d380aacfd771afb046ba94c54865b10ad3fbf34926afc61bc57b5e',
    'decoder.int8.onnx': 'd987918df3aa6c52963d2eb594f8db52a926c1048ed19dbf268b35445a5541f5',
    'joiner.int8.onnx': '056edadcd81211d7bf1d60981f37476a3883615f5754631f3fb15a00feb9e1da',
    'tokens.txt': '40e3b5137639a6573a7633c408379005593958fe45cc17dab8cf817a6c395560',
}
RATE = 16000


def load_recognizer(directory):
    import sherpa_onnx
    for name, digest in ASSETS.items():
        path = directory / name
        with path.open('rb') as asset:
            if hashlib.file_digest(asset, 'sha256').hexdigest() != digest:
                raise ValueError(f'Unexpected model asset: {name}')
    return sherpa_onnx.OfflineRecognizer.from_transducer(
        encoder=str(directory/'encoder.int8.onnx'), decoder=str(directory/'decoder.int8.onnx'),
        joiner=str(directory/'joiner.int8.onnx'), tokens=str(directory/'tokens.txt'),
        num_threads=2, decoding_method='modified_beam_search', max_active_paths=4)


def decode(recognizer, data):
    import numpy as np
    with wave.open(io.BytesIO(data), 'rb') as audio:
        if (audio.getframerate(), audio.getnchannels(), audio.getsampwidth(), audio.getcomptype()) != (RATE,1,2,'NONE'):
            raise ValueError('Expected 16 kHz mono PCM16 WAV')
        count = audio.getnframes()
        if not 0 < count <= 60*RATE:
            raise ValueError('Expected 0–60 seconds of speech')
        pcm = np.frombuffer(audio.readframes(count), dtype='<i2').astype(np.float32)/32768
    segments = []
    start = 0
    while start < count:
        end = min(start + 14*RATE, count)
        if end < count:
            # The export accepts short inputs. Prefer a low-energy split near
            # the end of each chunk instead of cutting speech at a fixed point.
            candidates = range(start+11*RATE, end, RATE//10)
            end = min(candidates, key=lambda offset: float(np.mean(pcm[offset-800:offset+800]**2)))
        chunk = pcm[start:end]
        if np.max(np.abs(chunk), initial=0) > 0.001:
            stream = recognizer.create_stream()
            stream.accept_waveform(RATE, chunk)
            recognizer.decode_stream(stream)
            text = stream.result.text.strip()
            if text:
                # These are audio-window intervals, not word or speaker timestamps.
                segments.append({'start':start/RATE,'end':end/RATE,'text':text,'speaker':'unknown'})
        start = end
    return {'text':' '.join(row['text'] for row in segments), 'duration':count/RATE,
            'language':'fa', 'model':MODEL, 'segments':segments}


def create_app(recognizer):
    app = FastAPI()
    lock = asyncio.Lock()

    @app.get('/health')
    async def health():
        return {'ok':True,'model':MODEL,'language':'fa'}

    @app.post('/v1/audio/transcriptions')
    async def transcribe(file: UploadFile = File(...), model: str = Form(...),
                         response_format: str = Form('json')):
        if model != MODEL or response_format not in ('json','verbose_json'):
            raise HTTPException(400,'Unknown model or format')
        if lock.locked():
            raise HTTPException(429,'Local speech model is busy')
        data = await file.read(60*RATE*2+4097)
        if len(data) > 60*RATE*2+4096:
            raise HTTPException(413,'Speech window too large')
        async with lock:
            try:
                return await asyncio.to_thread(decode, recognizer, data)
            except RuntimeError:
                raise HTTPException(422,'Local recognition failed') from None
            except (ValueError, wave.Error, EOFError):
                raise HTTPException(400,'Expected short mono PCM16 WAV') from None

    return app


def main():
    import uvicorn
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('models',type=Path,help='Directory of separately acquired pinned model assets')
    parser.add_argument('--port',type=int,default=8013,choices=range(1,65536),metavar='PORT')
    args = parser.parse_args()
    uvicorn.run(create_app(load_recognizer(args.models)),host='127.0.0.1',port=args.port,access_log=False)


if __name__ == '__main__':
    main()
