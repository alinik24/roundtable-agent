"""Score saved workshop outputs after inference. Never sends the reference to a model."""
import argparse
import json
import re
from pathlib import Path
import jiwer
from meeting_stack.captions import parse_captions
from meeting_stack.store import timestamp_ms


def score(reference, windows, seconds):
    rows, _ = parse_captions(reference)
    duration = max(timestamp_ms(row['end']) for row in rows)
    if seconds <= 0 or len(windows) != (duration+seconds*1000-1)//(seconds*1000):
        raise ValueError('Incomplete workshop window count')
    def normalize(text):
        return ' '.join(re.findall('[a-z0-9]+', text.lower()))
    ref = normalize(' '.join(row['text'] for row in rows if '[INAUDIBLE]' not in row['text']))
    result = jiwer.process_words(ref, normalize(' '.join(windows)))
    return dict(reference_words=len(ref.split()), wer=result.wer, substitutions=result.substitutions,
                deletions=result.deletions, insertions=result.insertions,
                excluded_cues=sum('[INAUDIBLE]' in row['text'] for row in rows))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('reference', type=Path)
    parser.add_argument('prefix', type=Path, help='Window files named PREFIX-SECONDS-START.json')
    parser.add_argument('seconds', type=int)
    args = parser.parse_args()
    files = sorted(args.prefix.parent.glob(f'{args.prefix.name}-{args.seconds}-*.json'),
                   key=lambda f:int(f.stem.split('-')[-1]))
    windows = []
    for i, path in enumerate(files):
        if int(path.stem.split('-')[-1]) != i*args.seconds:
            parser.error('Gap or duplicate window')
        windows.append(json.loads(path.read_text(encoding='utf-8'))['text'])
    print(json.dumps(score(args.reference.read_text(encoding='utf-8-sig'),windows,args.seconds)))


if __name__ == '__main__':
    main()
