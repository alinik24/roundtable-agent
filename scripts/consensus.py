"""Offline English hypothesis alignment. Reads local ASR text only, never a reference."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re


def consensus(texts):
    from rapidfuzz.distance import Levenshtein

    if not 3 <= len(texts) <= 9:
        raise ValueError('Provide three to nine ASR passes')
    sequences = [re.findall('[a-z0-9]+', text.lower()) for text in texts]
    if any(not words or len(words) > 20000 for words in sequences):
        raise ValueError('Expected 1 to 20000 English tokens per pass')
    anchor = sequences[0]
    votes = [Counter([word]) for word in anchor]
    for words in sequences[1:]:
        for op, start, end, other, _ in Levenshtein.opcodes(anchor, words):
            # Do not generate any new positions absent in the first transcript.
            for index in range(start, end):
                votes[index]['' if op == 'delete' else words[other + index - start]] += 1
    chosen = [column.most_common(1)[0][0] for column in votes]
    return dict(text=' '.join(word for word in chosen if word), passes=len(texts),
                changed=sum(a != b for a, b in zip(anchor, chosen)), anchor_words=len(anchor))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    parser.add_argument('passes', nargs='+', type=Path, help='Local JSON files with a text field, anchor first')
    args = parser.parse_args()
    if len(set(p.resolve() for p in args.passes)) != len(args.passes):
        parser.error('Repeated input file')
    result = consensus([json.loads(p.read_text(encoding='utf-8-sig'))['text'] for p in args.passes])
    with args.output.open('x', encoding='utf-8') as out:
        json.dump(result, out)
    print(f"Compared {result['passes']} passes, changed {result['changed']} anchor positions")


if __name__ == '__main__':
    main()
