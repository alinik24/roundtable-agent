"""Per-stream metric accumulator for the ASR benchmark harness (PR-2).

Aggregates a normalized :class:`~meeting_stack.evalkit.events.SpeechEvent` stream
into the documented benchmark metrics. Only metrics that can be *measured* from the
event stream are computed here; RTF/VRAM/CPU are recorded only when provided by an
external probe (``note_utilization``) and otherwise stay ``None`` — never guessed.
"""
from __future__ import annotations

from typing import Any

from .events import EventKind, SpeechEvent


class MetricAccumulator:
    __slots__ = (
        "_source_kind", "_first_interim", "_first_stable", "_last_final",
        "_end", "_latencies", "_committed", "_duplicates", "_retractions",
        "_backlog", "_rtf", "_vram", "_cpu", "_end_latencies", "_invalid_end_latencies",
    )

    def __init__(self):
        self._source_kind = "microphone"
        self._first_interim: int | None = None
        self._first_stable: int | None = None
        self._last_final: int | None = None
        self._end: int | None = None
        self._latencies: list[int] = []
        self._committed: dict[int, str] = {}      # start_ms -> last committed text
        self._duplicates = 0
        self._retractions = 0
        self._backlog: list[int] = []
        self._rtf: float | None = None
        self._vram: float | None = None
        self._cpu: float | None = None
        self._end_latencies: list[int] = []
        self._invalid_end_latencies = 0

    def ingest(self, ev: SpeechEvent) -> None:
        self._source_kind = ev.source_kind
        if ev.kind == EventKind.CAPTURE:
            self._source_kind = ev.source_kind
        elif ev.kind == EventKind.INTERIM:
            if self._first_interim is None:
                self._first_interim = ev.ts_ms
        elif ev.kind == EventKind.FINAL:
            if self._first_stable is None:
                self._first_stable = ev.ts_ms
            self._last_final = ev.ts_ms
            if ev.start_ms is not None:
                self._latencies.append(ev.ts_ms - ev.start_ms)
                prev = self._committed.get(ev.start_ms)
                # Snapshot resends do not create new recognition-delay samples.
                if prev != ev.text:
                    if ev.end_ms is not None and ev.start_ms <= ev.end_ms <= ev.ts_ms:
                        self._end_latencies.append(ev.ts_ms - ev.end_ms)
                    else:
                        self._invalid_end_latencies += 1
                if prev is not None and prev == ev.text:
                    self._duplicates += 1
                elif prev is not None and prev != ev.text:
                    self._retractions += 1
                self._committed[ev.start_ms] = ev.text
        elif ev.kind == EventKind.END:
            self._end = ev.ts_ms

    def sample_backlog(self, queued: int) -> None:
        self._backlog.append(max(0, int(queued)))

    def note_utilization(self, rtf: float | None = None, vram_gb: float | None = None,
                         cpu_peak_pct: float | None = None) -> None:
        if rtf is not None:
            self._rtf = float(rtf)
        if vram_gb is not None:
            self._vram = float(vram_gb)
        if cpu_peak_pct is not None:
            self._cpu = float(cpu_peak_pct)

    def _p(self, values: list[int], q: float) -> int | None:
        if not values:
            return None
        ordered = sorted(values)
        idx = min(len(ordered) - 1, int(round((q / 100.0) * (len(ordered) - 1))))
        return ordered[idx]

    def summary(self) -> dict[str, Any]:
        return {
            "source_kind": self._source_kind,
            "first_interim_ms": self._first_interim,
            "first_stable_turn_ms": self._first_stable,
            "finalization_ms": (self._end - self._last_final)
                                if (self._end is not None and self._last_final is not None)
                                else None,
            "commit_latency_p50": self._p(self._latencies, 50),
            "commit_latency_p95": self._p(self._latencies, 95),
            "commit_latency_samples": len(self._latencies),
            "commit_end_latency_p50": self._p(self._end_latencies, 50),
            "commit_end_latency_p95": self._p(self._end_latencies, 95),
            "commit_end_latency_samples": len(self._end_latencies),
            "invalid_end_latency_samples": self._invalid_end_latencies,
            "semantic_turn_latency_ms": None,
            "latency_reference": "Legacy commit_latency measures age from content start; commit_end_latency measures delay after audio end. Final snapshots do not establish semantic turn completion.",
            "retractions": self._retractions,
            "duplicate_commits": self._duplicates,
            "backlog_p95": self._p(self._backlog, 95),
            "backlog_samples": len(self._backlog),
            "rtf": self._rtf,
            "vram_gb": self._vram,
            "cpu_peak_pct": self._cpu,
        }
