"""Score AMI manual word intervals after inference, without reading reference text into ASR."""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import re
from xml.etree import ElementTree
from zipfile import ZipFile

import jiwer
from rapidfuzz.distance import Levenshtein
from scipy.optimize import linear_sum_assignment


def reference(archive, meeting):
    rows = []
    with ZipFile(archive) as source:
        for speaker in 'ABCD':
            xml = source.read(f'words/{meeting}.{speaker}.words.xml')
            if b'<!DOCTYPE' in xml or b'<!ENTITY' in xml:
                raise ValueError('Unsupported annotation declaration')
            for w in ElementTree.fromstring(xml).findall('w'):
                if w.get('punc') != 'true' and w.text:
                    rows.append((float(w.attrib['starttime']), float(w.attrib['endtime']), speaker, w.text))
    return rows


def words(rows):
    by_speaker = defaultdict(list)
    sequence = []
    for _, _, speaker, word in sorted(rows, key=lambda x: x[0]):
        tokens = re.findall('[a-z0-9]+', word.lower())
        if tokens:
            by_speaker[speaker].extend(tokens)
            sequence.extend(tokens)
    return list(by_speaker.values()), sequence


def score(ref, hyp):
    speakers, expected = words(ref)
    clusters, actual = words(hyp)
    if not expected or not actual:
        raise ValueError('Missing reference or recognition')
    n = max(len(speakers), len(clusters))
    if n > 16:
        raise ValueError('Unexpected speaker count')
    cost = [[Levenshtein.distance(a, b) for b in clusters + [[]]*(n-len(clusters))]
            for a in speakers + [[]]*(n-len(speakers))]
    row, col = linear_sum_assignment(cost)
    result = jiwer.process_words(' '.join(expected), ' '.join(actual))
    return dict(reference_words=len(expected), recognized_words=len(actual),
                reference_speakers=len(speakers), hypothesis_groups=len(clusters),
                wer=result.wer, substitutions=result.substitutions, deletions=result.deletions,
                insertions=result.insertions,
                cpwer=sum(cost[i][j] for i,j in zip(row,col))/len(expected))


def overlap(ref, activity):
    """Compare simultaneous word activity with RTTM intervals at 10 ms frame centers."""
    import math
    def frames(rows):
        occupied, multi = set(), set()
        per_speaker = defaultdict(set)
        for start, end, speaker, *_ in rows:
            if not 0 <= start <= end <= 14400:
                raise ValueError('Invalid interval')
            per_speaker[speaker].update(range(math.ceil(start*100-.5), math.ceil(end*100-.5)))
        for active in per_speaker.values():
            multi.update(occupied & active)
            occupied.update(active)
        return multi
    expected, actual = frames(ref), frames(activity)
    common = len(expected & actual)
    return dict(word_overlap_seconds=len(expected)/100, detected_overlap_seconds=len(actual)/100,
                overlap_recall=common/len(expected) if expected else None,
                overlap_precision=common/len(actual) if actual else None)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive', type=Path)
    parser.add_argument('hypothesis', type=Path)
    parser.add_argument('--meeting', default='ES2004a')
    parser.add_argument('--rttm', type=Path)
    args = parser.parse_args()
    ref = reference(args.archive, args.meeting)
    data = json.loads(args.hypothesis.read_text(encoding='utf-8-sig'))
    rows = [(w['start'],w['end'],str(w.get('speaker','unknown')),w['word']) for w in data['words']]
    report = score(ref, rows)
    if args.rttm:
        activity = []
        for line in args.rttm.read_text().splitlines():
            if line.startswith('SPEAKER '):
                fields = line.split()
                start = float(fields[3])
                activity.append((start,start+float(fields[4]),fields[7]))
        report.update(overlap(ref, activity))
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
