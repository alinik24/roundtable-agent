"""Evidence-gated receipt writer for the ASR benchmark harness (PR-2).

A receipt is the single durable artifact of a benchmark run. It never fabricates
acceptance: ``accepted`` is ``True`` only when the caller supplies gates and every
gate passes. Missing metrics and unsupported operators fail the gate with an honest
reason. ``synthetic_audio`` defaults ``true`` and ``physical_audio_tested`` defaults
``false``, so a receipt can never be mistaken for real-speech certification.
"""
from __future__ import annotations

import json
import math
import time
import uuid
from typing import Any
from pathlib import Path

from .replay import RunResult

_OPS = {
    "<": lambda a, b: a < b,
    "<=": lambda a, b: a <= b,
    ">=": lambda a, b: a >= b,
}


def _resolve(path: str, obj: dict) -> Any | None:
    cur: Any = obj
    for part in path.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return None
    return cur


def _eval_gate(gate: dict, payload: dict) -> dict:
    name = gate.get("name", "gate")
    metric = gate.get("metric")
    value = gate.get("value")
    op = gate.get("op", "<=")
    actual = _resolve(metric, payload) if metric else None
    if actual is None:
        return {"name": name, "metric": metric, "value": value, "op": op,
                "passed": False, "reason": _mark_reason(payload, metric)}
    if (type(actual) not in (int,float) or type(value) not in (int,float)
            or not math.isfinite(actual) or not math.isfinite(value)):
        return {"name": name, "metric": metric, "value": value, "op": op,
                "passed": False, "reason": "finite_number_required"}
    if actual<0:
        return {"name": name, "metric": metric, "value": value, "op": op,
                "passed": False, "reason": "nonnegative_measurement_required"}
    fn = _OPS.get(op)
    if fn is None:
        return {"name": name, "metric": metric, "value": value, "op": op,
                "passed": False, "reason": "unsupported_operator"}
    try:
        passed = fn(actual, value)
    except TypeError:
        return {"name": name, "metric": metric, "value": value, "op": op,
                "passed": False, "reason": "incomparable"}
    return {"name": name, "metric": metric, "value": value, "op": op,
            "actual": actual, "passed": passed}


def _mark_reason(payload: dict, metric: str) -> str:
    return "metric_missing" if metric not in payload else "metric_none"


def write_receipt(run_result: RunResult, *, meta: dict,
                  gates: list[dict] | None = None,
                  evidence_dir: str = "evidence") -> Path:
    """Write a JSON receipt and return its path.

    ``meta`` may include ``backend``, ``fixture``, ``source``, ``working_dir``,
    ``synthetic_audio`` (default True) and ``physical_audio_tested`` (default False),
    plus any caller-specific fields.
    """
    reserved={'metrics','score','source_kind','capture_id','duration_s','timestamp','gates','accepted'}
    if reserved.intersection(meta):raise ValueError('reserved receipt metadata key')
    payload = {
        "metrics": run_result.metrics,
        "score": run_result.score,
        "source_kind": run_result.source_kind,
        "capture_id": run_result.capture_id,
        "duration_s": round(run_result.duration_s, 4),
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    payload.update(meta)
    payload.setdefault("synthetic_audio", True)
    payload.setdefault("physical_audio_tested", False)

    gate_results = [_eval_gate(g, payload) for g in (gates or [])]
    payload["gates"] = gate_results
    payload["accepted"] = bool(gate_results) and all(g["passed"] for g in gate_results)

    evidence = Path(evidence_dir)
    evidence.mkdir(parents=True, exist_ok=True)
    slug = (str(payload["timestamp"])[:19] or "run").replace(":", "").replace("T", "_")
    name = f"evalkit_{slug}_{run_result.source_kind}_{uuid.uuid4().hex[:8]}.json"
    path = evidence / name
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return path
