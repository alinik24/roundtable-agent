"""Bridge from canonical SpeechBackendV2 events into the PR-2 evalkit (PR-3).

Lets both backend adapters (WLK, NeMo) be scored through the same fixtures and
metrics as the existing baseline, per the PR-2 harness contract.
"""
from __future__ import annotations

from meeting_stack.evalkit.events import EventKind, SpeechEvent
from meeting_stack.speech.contract import SpeechEventV2

_V2_TO_KIND = {
    "SpeechStart": EventKind.CONTROL,
    "InterimTranscript": EventKind.INTERIM,
    "FinalTranscript": EventKind.FINAL,
    "Endpoint": EventKind.END,
    "BackendError": EventKind.ERROR,
    # Non-scoring control events must NEVER masquerade as transcripts (RIG-014).
    "LanguageUpdate": EventKind.CONTROL,
    "SpeakerActivity": EventKind.CONTROL,
    "TurnCandidate": EventKind.CONTROL,
    "StreamHealth": EventKind.CONTROL,
}


def v2_to_evalkit(v2: SpeechEventV2) -> SpeechEvent:
    """Map a canonical SpeechBackendV2 event into an evalkit SpeechEvent.

    Non-transcript control events map to the explicit ``CONTROL`` kind so they are
    reported in the event stream but never affect transcript latency/WER metrics
    (``MetricAccumulator`` ignores ``CONTROL``). This is RIG-014 hardening.
    """
    kind = _V2_TO_KIND.get(v2.type, EventKind.CONTROL)
    if not v2.text:
        # Only non-scoring control events have empty text; still map them so the
        # accumulator sees the event type boundary (e.g. Endpoint -> END).
        return SpeechEvent(kind=kind, source_kind=v2.source_kind, capture_id=v2.capture_id,
                           speaker_cluster=v2.speaker_cluster, is_final=v2.is_final,
                           backend=v2.backend, ts_ms=v2.extra.get('received_ms',0))
    words = len([w for w in v2.text.split()
                 if w.strip(" \t\n.,;:!?\"'()[]{}")])
    return SpeechEvent(kind=kind, text=v2.text, start_ms=v2.start_ms, end_ms=v2.end_ms,
                       word_count=words, source_kind=v2.source_kind,
                       capture_id=v2.capture_id, speaker_cluster=v2.speaker_cluster,
                       is_final=v2.is_final, backend=v2.backend, ts_ms=v2.extra.get('received_ms',0))
