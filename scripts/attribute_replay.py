"""Offline speaker attribution for a single replay. No caption or prompt input."""
import argparse
import asyncio
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
import wave

from meeting_stack.speech.turns import align


def read_audio(wav):
    import numpy as np
    with wave.open(str(wav)) as f:
        if (f.getframerate(), f.getnchannels(), f.getsampwidth()) != (16000, 1, 2):
            raise ValueError('Expected mono 16 kHz PCM16')
        return np.frombuffer(f.readframes(f.getnframes()), dtype='<i2').astype('float32') / 32768


def qwen(wav, frames, directory):
    import sherpa_onnx as sh

    samples = read_audio(wav)
    recognizer = sh.OfflineRecognizer.from_qwen3_asr(
        conv_frontend=str(directory / 'conv_frontend.onnx'),
        encoder=str(directory / 'encoder.int8.onnx'), decoder=str(directory / 'decoder.int8.onnx'),
        tokenizer=str(directory / 'tokenizer'), num_threads=4)
    turns = []
    for i, row in enumerate(frames):
        if max(row) < .5:
            continue
        speaker = row.index(max(row))
        if turns and turns[-1][0] == speaker and i - turns[-1][2] <= 7:
            turns[-1][2] = i + 1
        else:
            turns.append([speaker, i, i+1])
    segments = []
    for _, first, end in turns:
        stream = recognizer.create_stream()
        stream.accept_waveform(16000, samples[max(0, first*1280-5600):end*1280+5600])
        recognizer.decode_stream(stream)
        segments.append(dict(start=first*.08, end=end*.08, text=stream.result.text))
    return segments


def diarize(wav, directory):
    import onnxruntime as ort

    samples = read_audio(wav)
    model = directory / 'sortformer.onnx'
    helper = directory / 'sortformer_stream.py'
    for path, digest in [(model, 'b87e1ee58d2c57869ed076de064a10971186a4cbcb099df67e8f84b5867fd62f'),
                         (helper, '15a93a8d7c85ad0f8c6091d8550f087e2e1a3e995b762f1110a798d6e324f625')]:
        with path.open('rb') as f:
            if hashlib.file_digest(f, 'sha256').hexdigest() != digest:
                raise ValueError('Unexpected Sortformer revision')
    spec = importlib.util.spec_from_file_location('_replay_sortformer', helper)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    options = ort.SessionOptions()
    options.intra_op_num_threads = 3
    session = ort.InferenceSession(str(model), options, providers=['CPUExecutionProvider'])
    config = module.SortformerConfig.from_meta(session.get_modelmeta().custom_metadata_map[module.META_KEY])
    names = [x.name for x in session.get_inputs()]

    def step(*args):
        return session.run(None, dict(zip(names, args, strict=True)))

    return module.SortformerStreamer(step, config).run(samples).round(4).tolist()


async def recognize(wav, key, provider, language):
    from meeting_stack.config import Registry
    from meeting_stack.transport import ModelClient
    registry = Registry()
    model = registry.authorize(key, 'stt', allowed_providers=[provider], allow_billed=False)
    client = ModelClient(registry)
    try:
        data = dict(model=model['model'], response_format='verbose_json')
        if language:
            data['language'] = language
        result = await client._request(provider, '/audio/transcriptions', data=data,
                                       files={'file': ('replay.wav', wav.read_bytes(), 'audio/wav')}, timeout=30)
        segments = result.json().get('segments')
        if not segments:
            raise ValueError('Timed ASR segments required')
        return segments
    finally:
        await client.close()


def load(path):
    return json.loads(path.read_text(encoding='utf-8'))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('wav', type=Path)
    parser.add_argument('output', type=Path)
    audio = parser.add_mutually_exclusive_group(required=True)
    audio.add_argument('--runtime', type=Path)
    audio.add_argument('--frames', type=Path)
    parser.add_argument('--qwen', type=Path, help='Local second decode, or primary if no API selected')
    parser.add_argument('--compare', type=Path, help='Hash-bound Qwen replay from a second computer')
    parser.add_argument('--model')
    parser.add_argument('--send-audio-to', help='Explicitly authorize this provider for this WAV')
    parser.add_argument('--language')
    parser.add_argument('--meeting', help='Import as a completed replay in an empty meeting')
    args = parser.parse_args()
    if args.output.exists() or bool(args.send_audio_to) != bool(args.model):
        parser.error('Use a new output file and specify model and destination together')
    if args.compare and (not args.model or args.qwen):
        parser.error('Use --compare only with an API and without --qwen')
    if args.meeting and not (args.model or args.qwen):
        parser.error('Frame extraction only without ASR')
    if args.meeting:
        from meeting_stack.store import Store, new_id, has_capture_consent, has_processing_consent
        from meeting_stack.config import Registry
        store = Store(Registry().state / 'meeting.sqlite3')
        m = store.meeting(args.meeting)
        if (not has_capture_consent(m) or not has_processing_consent(m) or m.get('closed')
                or m.get('archived') or (args.model and args.send_audio_to not in m['allowed_providers'])
                or store.objects(args.meeting, 'capture')):
            parser.error('Need an open, empty meeting with processing and provider approval')
    digest = hashlib.sha256(args.wav.read_bytes()).hexdigest()
    if args.runtime:
        frames = diarize(args.wav, args.runtime)
    else:
        bundle = load(args.frames)
        if bundle['sha256'] != digest:
            parser.error('Speaker frames belong to a different recording')
        frames = bundle['frames']
    second = qwen(args.wav, frames, args.qwen) if args.qwen else None
    if args.compare:
        cached = load(args.compare)
        if cached['sha256'] != digest or cached['model'] != 'local-qwen3-asr':
            parser.error('Comparison must be a local decode of this WAV')
        second = cached['segments']
    if args.model:
        segments = asyncio.run(recognize(args.wav, args.model, args.send_audio_to, args.language))
        lines = align(segments, frames, second)
        result = dict(sha256=digest, model=args.model, lines=lines)
    elif second is not None:
        lines = align(second, frames)
        result = dict(sha256=digest, model='local-qwen3-asr', segments=second, lines=lines)
    else:
        result = dict(sha256=digest, frames=frames)
    with args.output.open('x', encoding='utf-8') as f:
        json.dump(result, f, ensure_ascii=False)
    if args.meeting:
        store.ingest(args.meeting, new_id(), lines, replay_digest=digest)


if __name__ == '__main__':
    main()
