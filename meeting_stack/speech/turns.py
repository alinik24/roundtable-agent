"""Align timed recognition with 80 ms Sortformer frames, retaining uncertain speech."""
from difflib import SequenceMatcher
from math import ceil, isfinite
import re


def stamp(seconds):
    minutes, ms = divmod(round(seconds * 1000), 60000)
    return f'{minutes//60}:{minutes%60:02}:{ms/1000:06.3f}'


def timed(rows, duration):
    last = 0
    for row in rows:
        a, b = row['start'], row['end']
        if not (last <= a < b <= duration + .08 and isinstance(row['text'], str)):
            raise ValueError('Invalid ASR interval or text')
        last = a
        if row['text'].strip():
            yield a, b, row['text'].strip()


def align(segments, frames, comparison=None):
    if not frames or any(len(row) != 8 or any(not isfinite(p) or not 0 <= p <= 1 for p in row)
                         for row in frames):
        raise ValueError('Expected eight speaker probabilities per frame')
    duration = len(frames) * .08
    alternatives = list(timed(comparison or [], duration))
    lines = []
    for a, b, text in timed(segments, duration):
        counts = [0] * 8
        active = overlap = 0
        for index in range(int(a/.08), min(len(frames), ceil(b/.08))):
            if not a <= (index+.5)*.08 < b:
                continue
            speakers = [i for i, p in enumerate(frames[index]) if p > .5]
            if speakers:
                active += 1
                if len(speakers) == 1:
                    counts[speakers[0]] += 1
                else:
                    overlap += 1
        winner = counts.index(max(counts))
        share = counts[winner] / max(1, active)
        label = f'speaker_{winner}' if counts[winner] >= 2 and share >= .65 else 'unknown'
        line = dict(start=stamp(a), end=stamp(b), speaker=label, text=text,
                    active_frames=active, overlap_frames=overlap, exclusive_share=round(share, 3))
        if comparison is not None:
            other = ' '.join(s for x, y, s in alternatives if x < b and y > a)
            tokens = [re.findall(r'\w+', s.casefold()) for s in (text, other)]
            ratio = SequenceMatcher(None, *tokens, autojunk=False).ratio()
            line.update(agreement=round(ratio, 3), disputed=not all(tokens) or ratio < .65)
        lines.append(line)
    if not lines:
        raise ValueError('No timestamped speech')
    return lines
