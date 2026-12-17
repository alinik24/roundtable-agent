"""SpeechBackendV2 dispatcher: select a backend adapter by name (PR-3).

The canonical contract is the boundary; adapters are selected through the same
``translate_frame``/``translate_stream`` surface, so backends are interchangeable and
any of them can be scored through the PR-2 evalkit bridge.
"""
from __future__ import annotations

from typing import Any, Iterable

from meeting_stack.speech.contract import SpeechEventV2, validate_event
from meeting_stack.speech.nemo import map_nemo_frame, RUNTIME_REVISION
from meeting_stack.speech.wlk import map_wlk_frame

_BACKENDS = {
    "wlk": {
        "label": "whisperlivekit",
        "revision": "0.2.26",
        "map": map_wlk_frame,
    },
    "nemo": {
        "label": "nemotron-3.5-asr",
        "revision": RUNTIME_REVISION,
        "map": map_nemo_frame,
    },
}


def available_backends() -> list[str]:
    return sorted(_BACKENDS)


def translate_frame(backend: str, frame: dict, *, cap: dict[str, Any]) -> list[SpeechEventV2]:
    """Translate one native frame through the named adapter.

    RIG-015 enforcement point: every canonical event crossing this public dispatcher
    boundary is validated against the SpeechBackendV2 contract. Malformed adapter
    output raises here, so it can never reach evalkit/live consumers.
    """
    spec = _BACKENDS.get(backend)
    if spec is None:
        raise ValueError(f"unknown backend: {backend!r} (have {available_backends()})")
    events = spec["map"](frame, cap=cap, backend=spec["label"], backend_revision=spec["revision"])
    for ev in events:
        validate_event(ev)
    return events


def translate_stream(backend: str, frames: Iterable[dict], *,
                     cap: dict[str, Any]) -> list[SpeechEventV2]:
    """Translate an iterable of native frames into one canonical event stream."""
    out: list[SpeechEventV2] = []
    for frame in frames:
        out.extend(translate_frame(backend, frame, cap=cap))
    return out
