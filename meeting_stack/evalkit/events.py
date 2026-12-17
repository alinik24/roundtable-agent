"""Normalized event stream for the ASR benchmark harness (PR-2).

Every backend's output is reduced to a list of :class:`SpeechEvent` objects so the
scoring and metric layers are backend-agnostic. Nothing here depends on a live model.
"""
from __future__ import annotations

import re
from enum import Enum
from typing import Any


class EventKind(str, Enum):
    CAPTURE = "capture"
    CONTROL = "control"
    INTERIM = "interim"
    FINAL = "final"
    END = "end"
    ERROR = "error"


class SpeechEvent:
    """One normalized unit of an ASR run.

    ``ts_ms`` is monotonic milliseconds since the run started (not wall clock), so
    latency percentiles are comparable across backends.
    """

    __slots__ = ("kind", "text", "start_ms", "end_ms", "word_count",
                 "source_kind", "capture_id", "ts_ms",
                 "speaker_cluster", "is_final", "backend")

    def __init__(self, kind: EventKind, text: str = "", start_ms: int | None = None,
                 end_ms: int | None = None, word_count: int = 0,
                 source_kind: str = "microphone", capture_id: str = "", ts_ms: int = 0,
                 speaker_cluster: str | None = None, is_final: bool = False,
                 backend: str = ""):
        self.kind = EventKind(kind)
        self.text = text or ""
        self.start_ms = start_ms
        self.end_ms = end_ms
        self.word_count = word_count
        self.source_kind = source_kind
        self.capture_id = capture_id
        self.ts_ms = int(ts_ms)
        self.speaker_cluster = speaker_cluster
        self.is_final = is_final
        self.backend = backend

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return (f"SpeechEvent({self.kind.value}, {self.text!r}, [{self.start_ms},{self.end_ms}], "
                f"wc={self.word_count}, src={self.source_kind}, t={self.ts_ms})")

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, SpeechEvent):
            return NotImplemented
        return all(getattr(self, f) == getattr(other, f) for f in self.__slots__)


_TS_RE = re.compile(r"^(?:(\d+):)?(?:(\d+):)?(\d+)(?:\.(\d+))?$")


def timestamp_ms(value: Any) -> int:
    """Convert an HH:MM:SS[.fff] or seconds float/str timestamp to milliseconds.

    Mirrors the canonical store's interpretation so harness events line up with
    stored segments.
    """
    if isinstance(value, bool):
        raise ValueError(f"invalid timestamp: {value!r}")
    if isinstance(value, (int, float)):
        return int(float(value) * 1000)
    text = str(value).strip()
    m = _TS_RE.match(text)
    if not m:
        raise ValueError(f"invalid timestamp: {value!r}")
    h = int(m.group(1)) if m.group(1) else 0
    min_ = int(m.group(2)) if m.group(2) else 0
    sec = int(m.group(3))
    frac = m.group(4)
    ms = int(frac.ljust(3, "0")[:3]) if frac else 0
    return ((h * 3600) + (min_ * 60) + sec) * 1000 + ms


def _count_words(text: str) -> int:
    return len([w for w in text.split() if w.strip(" \t\n.,;:!?\"'()[]{}")])


def _finals_from_lines(lines: list[dict], *, source_kind: str, capture_id: str,
                       ts_ms: int) -> list[SpeechEvent]:
    events: list[SpeechEvent] = []
    for line in lines or []:
        if not isinstance(line, dict):
            continue
        text = line.get("text", "") or ""
        try:
            start_ms = timestamp_ms(line["start"]) if line.get("start") is not None else None
            end_ms = timestamp_ms(line["end"]) if line.get("end") is not None else None
        except (KeyError, ValueError):
            start_ms = end_ms = None
        events.append(SpeechEvent(
            kind=EventKind.FINAL, text=text, start_ms=start_ms, end_ms=end_ms,
            word_count=_count_words(text), source_kind=source_kind,
            capture_id=capture_id, ts_ms=ts_ms,
        ))
    return events


def normalize_frame(frame: dict, *, source_kind: str = "microphone",
                    capture_id: str = "", ts_ms: int = 0) -> list[SpeechEvent]:
    """Map one WS/data frame from a backend into normalized events."""
    if not isinstance(frame, dict):
        return []
    ftype = frame.get("type")
    if ftype == "capture":
        cap = frame.get("capture_id") or capture_id
        src = frame.get("source_kind") or source_kind
        return [SpeechEvent(kind=EventKind.CAPTURE, source_kind=src,
                            capture_id=cap, ts_ms=ts_ms)]
    if ftype == "error" or "error" in frame:
        return [SpeechEvent(kind=EventKind.ERROR, text=str(frame.get("error") or "error"),
                            source_kind=source_kind, capture_id=capture_id, ts_ms=ts_ms)]
    if ftype == "ready_to_stop":
        return [SpeechEvent(kind=EventKind.END, source_kind=source_kind,
                            capture_id=capture_id, ts_ms=ts_ms)]
    # Interim text (e.g. WLK buffer_transcription) and committed lines share this path.
    if "buffer_transcription" in frame and not frame.get("lines"):
        text = frame.get("buffer_transcription", "") or ""
        return [SpeechEvent(kind=EventKind.INTERIM, text=text, word_count=_count_words(text),
                            source_kind=source_kind, capture_id=capture_id, ts_ms=ts_ms)]
    if "lines" in frame:
        return _finals_from_lines(frame["lines"], source_kind=source_kind,
                                  capture_id=capture_id, ts_ms=ts_ms)
    return []
