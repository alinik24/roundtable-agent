"""evalkit: normalized ASR benchmark harness (PR-2).

Keep this package import-light and side-effect free so the test suite and the CLI
can use it without requiring a live model, GPU, or MeetEval.
"""
from meeting_stack.evalkit.events import (
    EventKind,
    SpeechEvent,
    normalize_frame,
    timestamp_ms,
)
from meeting_stack.evalkit.metrics import MetricAccumulator
from meeting_stack.evalkit.receipt import write_receipt
from meeting_stack.evalkit.replay import RunResult, consume_frames, consume_v2_events, run_backend
from meeting_stack.evalkit.scoring import cer, cpwer, tcpwer_report, wer

__all__ = [
    "EventKind", "SpeechEvent", "normalize_frame", "timestamp_ms",
    "MetricAccumulator", "RunResult", "consume_frames", "consume_v2_events", "run_backend",
    "write_receipt",
    "cer", "cpwer", "tcpwer_report", "wer",
]
