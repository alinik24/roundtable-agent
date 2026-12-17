"""Replay a local 16 kHz mono WAV into a temporary loopback room and test a separate agent."""
import argparse
import asyncio
import base64
import hashlib
import hmac
import json
import subprocess
import time
import uuid
import wave
from pathlib import Path

import numpy as np
from faster_whisper import WhisperModel
from livekit import rtc


RATE = 16000
FRAME = RATE // 50


def dev_token(room, identity):
    """Only for the upstream loopback development server's documented test credentials."""
    def encode(data):
        return base64.urlsafe_b64encode(data).rstrip(b'=')
    now = int(time.time())
    header = encode(b'{"alg":"HS256","typ":"JWT"}')
    claims = encode(json.dumps({
        'iss': 'devkey', 'sub': identity, 'name': identity, 'nbf': now - 5, 'exp': now + 600,
        'video': {'roomJoin': True, 'room': room, 'canPublish': True, 'canSubscribe': True},
    }).encode())
    message = header + b'.' + claims
    return (message + b'.' + encode(hmac.digest(b'secret', message, 'sha256'))).decode()


def wav_pcm(path):
    with wave.open(str(path), 'rb') as wav:
        if (wav.getframerate(), wav.getnchannels(), wav.getsampwidth()) != (RATE, 1, 2):
            raise ValueError('Expected 16 kHz mono PCM16 WAV')
        return wav.readframes(wav.getnframes())


async def publish(room, pcm, label, subscriber_ready):
    source = rtc.AudioSource(RATE, 1, queue_size_ms=180)
    track = rtc.LocalAudioTrack.create_audio_track(label, source)
    publication = await room.local_participant.publish_track(track)
    try:
        await asyncio.wait_for(subscriber_ready.wait(), timeout=12)
        await asyncio.sleep(.2)
        for offset in range(0, len(pcm), FRAME * 2):
            block = pcm[offset:offset + FRAME * 2].ljust(FRAME * 2, b'\0')
            await source.capture_frame(rtc.AudioFrame(block, RATE, 1, FRAME))
        await source.wait_for_playout()
        await asyncio.sleep(.7)
    finally:
        await room.local_participant.unpublish_track(publication.sid)
        await source.aclose()


def attach_receiver(room, expected_identity, max_seconds):
    ready = asyncio.Event()
    received = bytearray()
    metadata = {}
    tasks = set()

    async def consume(track):
        stream = rtc.AudioStream(track, sample_rate=RATE, num_channels=1, capacity=200, frame_size_ms=20)
        ready.set()
        try:
            async for event in stream:
                if len(received) < max_seconds * RATE * 2:
                    received.extend(event.frame.data.cast('B'))
                    metadata.setdefault('first_frame', time.monotonic())
        finally:
            await stream.aclose()

    @room.on('track_subscribed')
    def subscribed(track, publication, participant):
        if track.kind == rtc.TrackKind.KIND_AUDIO and participant.identity == expected_identity and not tasks:
            metadata.update(identity=participant.identity, track_sid=publication.sid)
            tasks.add(asyncio.create_task(consume(track)))

    return ready, received, metadata, tasks


async def run(args):
    pcm = wav_pcm(args.wav)
    if not 0 < len(pcm) <= 120 * RATE * 2:
        raise ValueError('Choose a nonempty excerpt of at most 120 seconds')
    name = 'roundtable-replay-' + uuid.uuid4().hex[:12]
    sender, agent = rtc.Room(), rtc.Room()
    incoming = attach_receiver(agent, 'Brainstorm replay', 122)
    outgoing = attach_receiver(sender, 'Roundtable AI assistant', 32)
    url = f'ws://127.0.0.1:{args.port}'
    try:
        async with asyncio.timeout(165):
            await sender.connect(url, dev_token(name, 'Brainstorm replay'))
            await agent.connect(url, dev_token(name, 'Roundtable AI assistant'))
            started = time.monotonic()
            await publish(sender, pcm, 'recorded-brainstorming', incoming[0])
            received = bytes(incoming[1])
            if len(received) < len(pcm) * .85:
                raise RuntimeError('Less than 85% of source duration arrived on the agent track')
            inference_started = time.monotonic()
            model = WhisperModel(args.model, device='cpu', compute_type='int8', local_files_only=True, cpu_threads=2)
            segments, info = model.transcribe(np.frombuffer(received, dtype='<i2').astype('float32') / 32768,
                                              beam_size=2, vad_filter=True)
            lines = [{'start': round(segment.start, 3), 'end': round(segment.end, 3), 'text': segment.text.strip()}
                     for segment in segments if segment.text.strip()]
            if not lines:
                raise RuntimeError('The agent received audio but produced no speech segments')
            result = {
                'room': name, 'agent_identity': agent.local_participant.identity,
                'source_identity': incoming[2]['identity'], 'source_track_sid': incoming[2]['track_sid'],
                'input_sha256': hashlib.sha256(args.wav.read_bytes()).hexdigest(),
                'source_seconds': len(pcm) / (RATE * 2), 'received_seconds': len(received) / (RATE * 2),
                'first_media_seconds': round(incoming[2]['first_frame'] - started, 3),
                'batch_transcription_seconds': round(time.monotonic() - inference_started, 3),
                'language': info.language, 'segments': lines, 'reply_media_verified': False,
            }
            if args.reply_wav:
                reply = wav_pcm(args.reply_wav)
                if not 0 < len(reply) <= 30 * RATE * 2:
                    raise ValueError('Choose a nonempty reply of at most 30 seconds')
                await publish(agent, reply, 'approved-assistant-reply', outgoing[0])
                result['reply_media_verified'] = len(outgoing[1]) >= len(reply) * .85
                result['reply_source_identity'] = outgoing[2]['identity']
                if not result['reply_media_verified']:
                    raise RuntimeError('The replay participant did not receive enough reply audio')
            return result
    finally:
        tasks = incoming[3] | outgoing[3]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await asyncio.gather(agent.disconnect(), sender.disconnect())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('wav', type=Path)
    parser.add_argument('--model', required=True, help='An already installed faster-whisper model')
    parser.add_argument('--port', type=int, default=7880)
    parser.add_argument('--reply-wav', type=Path, help='Manually approved local PCM16 reply fixture')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    result = asyncio.run(run(args))
    args.output.parent.mkdir(exist_ok=True, parents=True)
    args.output.write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({key: value for key, value in result.items() if key != 'segments'}))


if __name__ == '__main__':
    main()
