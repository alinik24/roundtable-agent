"""SpeechBackendV2 layer (PR-3).

Backend-neutral canonical event contract plus adapters (WLK today, NeMo later) that
normalize native output into the canonical vocabulary. Keep this package import-light
and side-effect free.
"""
from meeting_stack.speech.contract import (
    SPEECH_EVENT_VOCABULARY,
    SpeechEventV2,
    is_control_event,
    normalize_speaker_label,
    validate_event,
)
from meeting_stack.speech.backends import available_backends, translate_frame, translate_stream
from meeting_stack.speech.bridge import v2_to_evalkit
from meeting_stack.speech.nemo import NeMoBackend, map_nemo_frame
from meeting_stack.speech.wlk import WLKBackend, map_wlk_frame

__all__ = [
    "SPEECH_EVENT_VOCABULARY", "SpeechEventV2", "validate_event",
    "is_control_event", "normalize_speaker_label",
    "WLKBackend", "map_wlk_frame", "NeMoBackend", "map_nemo_frame",
    "v2_to_evalkit", "available_backends", "translate_frame", "translate_stream",
]
