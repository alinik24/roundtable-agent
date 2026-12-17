"""SpeechBackendV2 canonical event contract (PR-3 / PR-3.1).

This is the *public* contract of the speech layer. It is deliberately backend-neutral:
no NVIDIA-, Whisper- or WLK-specific objects leak across it. Backends supply adapters
that normalize their native output into these events.

PR-3.1 hardened ``validate_event`` to enforce the advertised per-type field contract.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

# Canonical event vocabulary. A backend adapter must map its native stream onto these.
SPEECH_EVENT_VOCABULARY = frozenset({
    "SpeechStart",
    "InterimTranscript",
    "FinalTranscript",
    "LanguageUpdate",
    "SpeakerActivity",
    "TurnCandidate",
    "Endpoint",
    "StreamHealth",
    "BackendError",
})

_TRANSCRIPT_TYPES = frozenset({"InterimTranscript", "FinalTranscript"})
_CONTROL_TYPES = frozenset({
    "SpeechStart", "LanguageUpdate", "SpeakerActivity", "TurnCandidate",
    "Endpoint", "StreamHealth",
})


@dataclass(frozen=True)
class SpeechEventV2:
    type: str
    text: str = ""
    # Transcript events carry these fields (see validate_event).
    source_kind: str = "microphone"
    capture_id: str = ""
    start_ms: int | None = None
    end_ms: int | None = None
    language: str | None = None
    speaker_cluster: str | None = None   # anonymous meeting-local label, never identity
    is_final: bool = False
    backend: str = ""
    backend_revision: str = ""
    # Unknown/misc fields are preserved, not dropped (provenance).
    extra: dict[str, Any] = field(default_factory=dict)


_PRIVATE_PREFIX = "_"


def transcript_requires_fields(ev: SpeechEventV2) -> bool:
    return ev.type in _TRANSCRIPT_TYPES


_ANON_SPEAKER = re.compile(r"^(?:speaker_)?(\d+)$")


def normalize_speaker_label(raw: object) -> str:
    """Map a backend-native speaker value to the canonical meeting-local label.

    Canonical values are the anonymous ``speaker_N`` labels (or ``unknown``). A raw
    ``0``/``1`` (WLK) or ``speaker_0``/``speaker_1`` (NeMo) both normalize to
    ``speaker_N``. Anything else — including identity-like names — becomes ``unknown``
    so an anonymous meeting-local label is *never* produced from a real identity.
    """
    if raw is None:
        return "unknown"
    s = str(raw).strip()
    m = _ANON_SPEAKER.match(s)
    if m:
        return f"speaker_{m.group(1)}"
    return "unknown"


def is_control_event(ev: SpeechEventV2) -> bool:
    """True for canonical events that are not ASR transcript output (non-scoring)."""
    return ev.type in _CONTROL_TYPES


def _nonempty(value: str | None) -> bool:
    return bool(value is not None and str(value).strip())


def _has_context(ev: SpeechEventV2) -> bool:
    return _nonempty(ev.source_kind) and _nonempty(ev.capture_id)


def _check_timestamps(ev: SpeechEventV2) -> None:
    start, end = ev.start_ms, ev.end_ms
    if start is None and end is None:
        return  # timing legitimately unknown for some backends
    if start is None or end is None:
        raise ValueError("FinalTranscript requires both start_ms and end_ms, or neither")
    if start < 0 or end < 0:
        raise ValueError("FinalTranscript timestamps must be non-negative")
    if start > end:
        raise ValueError("FinalTranscript requires start_ms <= end_ms")


def validate_event(ev: SpeechEventV2) -> bool:
    """Return True if the event conforms to the canonical contract; raise otherwise.

    Enforces the advertised per-type field contract, not just the vocabulary.
    """
    if ev.type not in SPEECH_EVENT_VOCABULARY:
        raise ValueError(f"unknown SpeechBackendV2 event type: {ev.type!r}")

    if ev.type == "BackendError":
        if not _nonempty(ev.text):
            raise ValueError("BackendError requires non-empty text")
        return True

    # Control (non-scoring) events carry at least capture/source context.
    if ev.type in _CONTROL_TYPES:
        if not _has_context(ev):
            raise ValueError(f"{ev.type} requires non-empty source_kind and capture_id")
        return True

    # Transcript events.
    for field in ("source_kind", "capture_id"):
        if not _nonempty(getattr(ev, field)):
            raise ValueError(f"{ev.type} requires non-empty {field}")
    if not _nonempty(ev.text):
        raise ValueError(f"{ev.type} requires non-empty text")
    if not _nonempty(ev.backend):
        raise ValueError(f"{ev.type} requires non-empty backend")

    if ev.type == "FinalTranscript":
        if not _nonempty(ev.backend_revision):
            raise ValueError("FinalTranscript requires non-empty backend_revision")
        if ev.is_final is not True:
            raise ValueError("FinalTranscript requires is_final == True")
        _check_timestamps(ev)
    elif ev.type == "InterimTranscript":
        if ev.is_final is not False:
            raise ValueError("InterimTranscript requires is_final == False")
    return True
