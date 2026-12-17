"""WLK adapter for SpeechBackendV2 (PR-3).

Normalizes WhisperLiveKit's native wire frames (the shapes the /asr proxy relays:
``lines`` committed segments, ``buffer_transcription`` interim, ``ready_to_stop``)
into the canonical :class:`~meeting_stack.speech.contract.SpeechEventV2` vocabulary.
``source_kind`` and ``capture_id`` come from the capture context, never from WLK.
"""
from __future__ import annotations

from typing import Any

from meeting_stack.evalkit.events import timestamp_ms
from meeting_stack.speech.contract import SpeechEventV2, normalize_speaker_label


def map_wlk_frame(frame: dict, *, cap: dict[str, Any], backend: str,
                  backend_revision: str) -> list[SpeechEventV2]:
    """Map one WLK wire frame into canonical speech events."""
    if not isinstance(frame, dict):
        return []
    source_kind = cap.get("source_kind", "microphone")
    capture_id = cap.get("capture_id", "")

    ftype = frame.get("type")
    if ftype == "ready_to_stop":
        return [SpeechEventV2(type="Endpoint", source_kind=source_kind,
                              capture_id=capture_id, backend=backend,
                              backend_revision=backend_revision)]

    # Interim text (WLK buffer_transcription) delivered without committed lines.
    if "buffer_transcription" in frame and not frame.get("lines"):
        text = (frame.get("buffer_transcription") or "").strip()
        # Empty interim content carries no transcript information; emit nothing
        # rather than an empty InterimTranscript (which would violate the contract).
        if not text:
            return []
        return [SpeechEventV2(
            type="InterimTranscript", text=text,
            source_kind=source_kind, capture_id=capture_id,
            language=frame.get("language"), is_final=False,
            backend=backend, backend_revision=backend_revision)]

    # Committed segments -> FinalTranscript per line.
    if frame.get("lines"):
        events = []
        for line in frame["lines"]:
            if not isinstance(line, dict):
                continue
            try:
                start_ms = timestamp_ms(line["start"]) if line.get("start") is not None else None
                end_ms = timestamp_ms(line["end"]) if line.get("end") is not None else None
            except (KeyError, ValueError):
                start_ms = end_ms = None
            if not (line.get('text') or '').strip():continue
            speaker = line.get("speaker", "unknown")
            native_speaker = None if speaker == "unknown" or speaker == "" else str(speaker)
            events.append(SpeechEventV2(
                type="FinalTranscript", text=line.get("text", "") or "",
                source_kind=source_kind, capture_id=capture_id,
                start_ms=start_ms, end_ms=end_ms,
                language=line.get("language") or frame.get("language"),
                speaker_cluster=normalize_speaker_label(speaker), is_final=True,
                backend=backend, backend_revision=backend_revision,
                extra={"native_speaker_label": native_speaker,"native_line":line},
            ))
        return events

    if frame.get("type") == "error" or frame.get("error"):
        return [SpeechEventV2(type="BackendError", text=str(frame.get("error") or "error"),
                              source_kind=source_kind, capture_id=capture_id,
                              backend=backend, backend_revision=backend_revision)]

    return []


class WLKBackend:
    """Adapter that turns a frame iterator into a canonical event stream."""

    def __init__(self, *, cap: dict[str, Any], backend: str = "whisperlivekit",
                 backend_revision: str = "0.2.26"):
        self.cap = cap
        self.backend = backend
        self.backend_revision = backend_revision

    def translate(self, frame: dict) -> list[SpeechEventV2]:
        return map_wlk_frame(frame, cap=self.cap, backend=self.backend,
                             backend_revision=self.backend_revision)
