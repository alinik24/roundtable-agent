"""Bounded real-audio EN/DE/FA code-switch benchmark via a configured STT route."""
import argparse
import asyncio
import hashlib
import json
from pathlib import Path
import subprocess
import time
import wave

import httpx
import jiwer

from meeting_stack.config import Registry
from meeting_stack.transport import ModelClient, TransportError
from scripts.score_ami import unicode_tokens

DATASET = 'Perle-ai/ASR_Code_Switch'


async def prepare(directory, offset, count):
    rows = []
    async with httpx.AsyncClient(timeout=45, follow_redirects=True) as http:
        response = await http.get('https://datasets-server.huggingface.co/rows', params={
            'dataset': DATASET, 'config': 'default', 'split': 'train', 'offset': offset, 'length': count})
        response.raise_for_status()
        for entry in response.json()['rows']:
            row, index = entry['row'], entry['row_idx']
            if not ('German' in row['language_pair'] or 'Persian' in row['language_pair']):
                raise ValueError('Dataset ordering changed; choose the German/Persian-English rows explicitly')
            destination = directory / f'{index}.wav'
            if not destination.exists():
                audio = await http.get(row['audio'][0]['src'])
                audio.raise_for_status()
                subprocess.run(['ffmpeg', '-nostdin', '-loglevel', 'error', '-i', 'pipe:0', '-ac', '1',
                                '-ar', '16000', '-y', str(destination)], input=audio.content, timeout=30, check=True)
            with wave.open(str(destination)) as pcm:
                seconds = pcm.getnframes()/pcm.getframerate()
            rows.append({'id': index, 'pair': 'de-en' if 'German' in row['language_pair'] else 'fa-en',
                         'reference': row['transcript'], 'audio_seconds': seconds,
                         'audio_sha256': hashlib.sha256(destination.read_bytes()).hexdigest()})
    return rows


async def benchmark(args):
    args.directory.mkdir(parents=True, exist_ok=True)
    registry = Registry()
    model = registry.authorize(args.model, 'stt', allow_billed=False)
    client = ModelClient(registry)
    rows = []
    for offset in args.offset:
        rows.extend(await prepare(args.directory, offset, args.count))
    rate = registry.providers[model['provider']].get('requests_per_minute', {}).get(model['bucket'])
    spacing = 60/rate+.2 if rate else 0
    output = []
    try:
        for index, row in enumerate(rows):
            params = {'model': model['model'], 'response_format': 'verbose_json'}
            if args.prompt:
                params['prompt'] = args.prompt
            data = (args.directory / f'{row["id"]}.wav').read_bytes()
            start = time.monotonic()
            try:
                result = await client._request(model['provider'], '/audio/transcriptions', data=params,
                    files={'file': ('sample.wav', data, 'audio/wav')}, timeout=60, bucket=model['bucket'])
                payload = result.json()
                hypothesis = payload.get('text') or ''
                reference = ' '.join(unicode_tokens(row['reference']))
                scored = jiwer.process_words(reference, ' '.join(unicode_tokens(hypothesis)))
                item = {'hypothesis': hypothesis, 'timed': bool(payload.get('segments')), 'elapsed': time.monotonic()-start,
                        'reference_words': len(reference.split()), 'substitutions': scored.substitutions,
                        'deletions': scored.deletions, 'insertions': scored.insertions}
            except TransportError as exc:
                item = {'error': str(exc)}
            output.append({**row, **item})
            (args.directory / 'results.json').write_text(json.dumps(output,ensure_ascii=False,indent=2),encoding='utf-8')
            if item.get('error') and 'rate' in item['error']:
                break
            if index < len(rows)-1 and spacing:
                await asyncio.sleep(spacing)
    finally:
        await client.close()
    for pair in ('de-en','fa-en','all'):
        complete = [x for x in output if 'reference_words' in x and (pair=='all' or x['pair']==pair)]
        expected = [x for x in rows if pair=='all' or x['pair']==pair]
        n = sum(x['reference_words'] for x in complete)
        errors = sum(x['substitutions']+x['deletions']+x['insertions'] for x in complete)
        print(json.dumps({'pair':pair,'completed':len(complete),'expected':len(expected),'reference_words':n,
                          'wer':errors/n if n and len(complete)==len(expected) else None}))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--model', required=True, help='Exact configured, non-billed model key')
    parser.add_argument('--directory', type=Path, required=True, help='Ignored benchmark workspace')
    parser.add_argument('--offset', type=int, action='append', required=True)
    parser.add_argument('--count', type=int, default=5, choices=range(1,21), metavar='1-20')
    parser.add_argument('--prompt', help='Optional generic STT prompt, independent of reference text')
    args = parser.parse_args()
    if any(offset<0 or offset+args.count>1200 for offset in args.offset): parser.error('Invalid dataset offset')
    asyncio.run(benchmark(args))


if __name__ == '__main__':
    main()
