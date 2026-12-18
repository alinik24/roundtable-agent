"""Score AMI manual word intervals after inference, without reading reference text into ASR."""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import re
import math
import unicodedata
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


def unicode_tokens(text):
    # Keep English, German and Persian words. Persian Arabic-form yeh/kaf
    # and zero-width non-joiners have equivalent common orthographies.
    text = unicodedata.normalize('NFKC', text).casefold()
    text = text.translate(str.maketrans({'ي': 'ی', 'ك': 'ک', '\u200c': '', '\u0640': ''}))
    text = ''.join(char for char in text if not ('\u064b' <= char <= '\u065f'))
    return re.findall(r'[^\W_]+', text, flags=re.UNICODE)


def words(rows, *, multilingual=False):
    by_speaker = defaultdict(list)
    sequence = []
    for _, _, speaker, word in sorted(rows, key=lambda x: x[0]):
        tokens = unicode_tokens(word) if multilingual else re.findall('[a-z0-9]+', word.lower())
        if tokens:
            by_speaker[speaker].extend(tokens)
            sequence.extend(tokens)
    return list(by_speaker.values()), sequence


def score(ref, hyp, *, multilingual=False):
    speakers, expected = words(ref,multilingual=multilingual)
    clusters, actual = words(hyp,multilingual=multilingual)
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


def rttm_rows(path):
    rows = []
    for line in path.read_text(encoding='utf-8-sig').splitlines():
        if line.startswith('SPEAKER '):
            fields = line.split()
            start = float(fields[3])
            rows.append((start, start+float(fields[4]), fields[7]))
    return rows


def diarization_error(reference_rttm, hypothesis_rttm):
    """10 ms frame-center DER, zero collar, including overlap and silence."""
    events = defaultdict(list)
    labels = [set(), set()]
    for lane, rows in enumerate((reference_rttm, hypothesis_rttm)):
        for start, end, speaker in rows:
            if not (math.isfinite(start) and math.isfinite(end) and 0 <= start < end <= 14400):
                raise ValueError('Invalid diarization interval')
            first, last = math.ceil(start*100-.5), math.ceil(end*100-.5)
            if first < last:
                labels[lane].add(speaker)
                events[first].append((lane, speaker, 1))
                events[last].append((lane, speaker, -1))
    ref_labels, hyp_labels = map(sorted, labels)
    if max(len(ref_labels), len(hyp_labels)) > 16:
        raise ValueError('Unexpected speaker count')
    active = [defaultdict(int), defaultdict(int)]
    overlap_counts = defaultdict(int)
    denominator = missed = false_alarm = potential_match = 0
    previous = 0
    for frame, changes in sorted(events.items()):
        duration = frame-previous
        expected, actual = active
        denominator += len(expected)*duration
        missed += max(0,len(expected)-len(actual))*duration
        false_alarm += max(0,len(actual)-len(expected))*duration
        potential_match += min(len(expected),len(actual))*duration
        for ref in expected:
            for hyp in actual:
                overlap_counts[ref,hyp] += duration
        for lane, speaker, delta in changes:
            active[lane][speaker] += delta
            if not active[lane][speaker]:
                del active[lane][speaker]
        previous = frame
    if not denominator:
        raise ValueError('Reference has no speaker time')
    matched = 0
    if hyp_labels:
        costs = [[-overlap_counts[ref, hyp] for hyp in hyp_labels] for ref in ref_labels]
        row, col = linear_sum_assignment(costs)
        matched = -sum(costs[i][j] for i,j in zip(row,col))
    confused = potential_match-matched
    return {'der': (missed+false_alarm+confused)/denominator, 'der_missed': missed/denominator,
            'der_false_alarm': false_alarm/denominator, 'der_speaker_confusion': confused/denominator,
            'der_reference_speaker_seconds': denominator/100, 'der_collar_seconds': 0, 'der_overlap_included': True}


def json_words(path):
    data = json.loads(path.read_text(encoding='utf-8-sig'))
    return [(w['start'],w['end'],str(w.get('speaker','unknown')),w['word']) for w in data['words']]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive', type=Path)
    parser.add_argument('hypothesis', type=Path)
    parser.add_argument('--meeting', default='ES2004a')
    parser.add_argument('--rttm', type=Path)
    parser.add_argument('--reference-json', action='store_true', help='First input is timed reference words JSON, not AMI zip')
    parser.add_argument('--multilingual', action='store_true', help='Unicode normalization for multilingual word scoring')
    parser.add_argument('--reference-rttm', type=Path, help='Full reference speaker activity for zero-collar DER')
    args = parser.parse_args()
    ref = json_words(args.archive) if args.reference_json else reference(args.archive, args.meeting)
    rows = json_words(args.hypothesis)
    report = score(ref, rows, multilingual=args.multilingual)
    if args.rttm:
        activity = rttm_rows(args.rttm)
        report.update(overlap(ref, activity))
        if args.reference_rttm:
            report.update(diarization_error(rttm_rows(args.reference_rttm), activity))
    elif args.reference_rttm:
        parser.error('--reference-rttm requires --rttm')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
