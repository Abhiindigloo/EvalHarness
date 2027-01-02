"""One valid call for each tool, shared by the protocol, security and installed-package tests."""
from __future__ import annotations

from typing import Any, Dict

CANDIDATE = {"id": "small", "provider": "anthropic", "model": "small-1", "api_key_env": "MODEL_KEY",
             "price_per_million": {"input": 1, "output": 5, "source": "https://example.com/pricing", "checked": "2026-12-01"}}
EXAMPLE = {"id": "one", "input": "Classify: refund my order", "checks": [{"type": "contains", "value": "refund"}]}


def results() -> Dict[str, Any]:
    """A small finished eval run, as eval_models.py writes it (results schema v2)."""
    def row(cid: str, rate: float, cost: float) -> Dict[str, Any]:
        return {"id": cid, "model": f"{cid}-1", "provider": "anthropic", "calls": 10, "passed": int(rate * 10), "errors": 0,
                "rate_limited": 0, "pass_rate": rate, "meets_threshold": rate >= 0.8, "median_latency_ms": 100,
                "p95_latency_ms": 200, "total_cost_usd": cost * rate * 10, "cost_per_pass_usd": cost, "cost_known": True}
    records = [{"candidate": cid, "example": f"q{i}", "repeat": 1, "passed": ok, "error": None, "latency_ms": 100,
                "failed_checks": [] if ok else ["missing text: 'refund'"], "cost_usd": 0.001, "notes": []}
               for cid, passes in (("small", 8), ("big", 10)) for i in range(10) for ok in (i < passes,)]
    return {"schema": "model-finder-eval/2", "schema_version": 2, "started_utc": "2026-12-16T00:00:00Z", "repeats": 1,
            "pass_threshold": 0.8, "pass_threshold_set": True, "examples": [],
            "settings": {"max_output_tokens": 256, "timeout_s": 30, "temperature": 0, "system": None},
            "candidates": [dict(CANDIDATE, id=cid, model=f"{cid}-1") for cid in ("small", "big")],
            "summary": [row("small", 0.8, 0.001), row("big", 1.0, 0.03)], "records": records,
            "data_protection": {"personal_data_detected": {}, "outputs_saved": True}}


def calls() -> Dict[str, Dict[str, Any]]:
    """{tool name: valid arguments}. A new dict each time, so a test can change it freely."""
    return {
        "modelfinder_audit_models": {},
        "modelfinder_draft_eval_examples": {},
        "modelfinder_create_eval_config": {"candidates": [dict(CANDIDATE)], "examples": [dict(EXAMPLE)]},
        "modelfinder_validate_eval_config": {"config": {"candidates": [dict(CANDIDATE)], "examples": [dict(EXAMPLE)]}},
        "modelfinder_check_output": {"text": "a refund", "checks": [{"type": "contains", "value": "refund"}]},
        "modelfinder_evidence_report": {"results": results()},
        "modelfinder_compare_runs": {"before": results(), "before_model": "small", "after_model": "big"},
        "modelfinder_explain_failures": {"results": results()},
        "modelfinder_rank_eval_results": {"results": results()},
        "modelfinder_generate_routing": {"results": results()},
        "modelfinder_estimate_cost": {"requests_per_month": 1000, "input_tokens": 100, "output_tokens": 50,
                                      "input_price_per_million": 1, "output_price_per_million": 5},
        "modelfinder_estimate_memory": {"params_b": 7, "bits": 16},
        "modelfinder_scan_sensitive_data": {"text": "nothing private here"},
    }
