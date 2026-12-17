"""Text-alignment scoring for the ASR benchmark harness (PR-2).

WER/CER use jiwer; cpWER requires MeetEval and is null when unavailable.
tcpWER (time-marked, meeting-aware) is projected to ``meeteval`` but requires
time-aligned word artifacts that only exist once a replay fixture carries per-word
timestamps (a later PR-2 task). Until then it reports an explicit
``unmeasured`` status with a reason and a ``None`` value — never a fabricated number.
"""
from __future__ import annotations

import jiwer

# Normalize references/hypotheses: de-case, collapse whitespace, strip punctuation.
_TRANSFORM = jiwer.Compose([
    jiwer.ToLowerCase(),
    jiwer.RemoveMultipleSpaces(),
    jiwer.Strip(),
    jiwer.RemoveWhiteSpace(replace_by_space=True),
])


def _tokens(lines: list[str]) -> str:
    return " ".join(x for x in lines if x and x.strip())


def wer(reference: list[str], hypothesis: list[str]) -> float:
    ref = _tokens(reference)
    hyp = _tokens(hypothesis)
    if not ref.strip():
        return 0.0
    return float(jiwer.wer(_TRANSFORM(ref), _TRANSFORM(hyp)))


def cer(reference: list[str], hypothesis: list[str]) -> float:
    ref = _tokens(reference)
    hyp = _tokens(hypothesis)
    if not ref.strip():
        return 0.0
    return float(jiwer.cer(_TRANSFORM(ref), _TRANSFORM(hyp)))


def _flatten_speakers(lines: list[list[str]]) -> list[str]:
    return [w for group in lines for w in group if w and w.strip()]


def cpwer(reference: list[list[str]], hypothesis: list[list[str]]) -> float | None:
    """Actual minimum-permutation WER; no mislabeled concatenation fallback."""
    try:
        from meeteval.wer.wer.cp import cp_word_error_rate
    except ImportError:
        return None
    return float(cp_word_error_rate([_TRANSFORM(_tokens(x)) for x in reference],
                                   [_TRANSFORM(_tokens(x)) for x in hypothesis]).error_rate)


def tcpwer_report(reference: list[list[str]], hypothesis: list[list[str]]) -> dict:
    """Meeting-aware, time-marked conversation WER.

    tcpWER requires per-word timestamps aligned to speakers. Word-only input cannot
    produce a truthful tcpWER, so until a time-aligned replay fixture exists we
    report ``{"status": "unmeasured_requires_timestamps", "tcpWER": None}`` rather
    than a fabricated value. A later PR-2 task wires MeetEval against real fixtures.
    """
    return {"status": "unmeasured_requires_timestamps", "tcpWER": None}
