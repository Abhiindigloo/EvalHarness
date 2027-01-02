#!/usr/bin/env python3
"""Compare two finished eval runs, or explain why attempts in a run failed.

Usage:
  python3 run_analysis.py compare BEFORE.json AFTER.json [--before-model ID] [--after-model ID] [--fail-if-worse]
  python3 run_analysis.py compare RESULTS.json --before-model ID --after-model ID
  python3 run_analysis.py failures RESULTS.json [--models id1,id2]

Reads results.json files written by eval_models.py. Makes no network calls and writes no files. Add --json for the
full result. Model replies and provider error messages are never shown.
Exit codes: 0 success, 1 worse or impossible to tell (only with --fail-if-worse), 2 input error.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import statistics
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mf_core as core  # noqa: E402
from repo_scan import printable  # noqa: E402

MAX_LISTED = 10  # examples named per cause
MAX_CAUSES = 20
MAX_DETAIL_CHARS = 120
CHANCE_LEVEL = 0.05
TRUNCATED_NOTE = "output hit max_output_tokens"  # written by eval_models.py
WORSE, NOT_WORSE, CANNOT_TELL = "got_worse", "not_worse", "cannot_tell"
_RANK = {"fail": 0, "mixed": 1, "pass": 2}


# --------------------------------------------------------------------------
# Reading a run
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class Attempt:
    example: str
    passed: bool
    limited: bool  # HTTP 429: quality was never measured
    error: Optional[str]
    failed_checks: List[str]
    cut_off: bool
    cost: Optional[float]
    latency: Optional[float]


@dataclass
class Run:
    label: str
    models: Dict[str, Optional[str]]  # candidate id -> model name
    examples: Dict[str, Optional[str]]  # example id -> fingerprint
    attempts: Dict[str, List[Attempt]] = field(default_factory=dict)
    stored: Dict[str, Dict[str, str]] = field(default_factory=dict)  # statuses of a file without records

    def statuses(self, model: str) -> Dict[str, str]:
        if not self.attempts:
            return self.stored.get(model, {})
        outcomes: Dict[str, List[bool]] = {}
        for a in self.attempts.get(model, []):
            if not a.limited:
                outcomes.setdefault(a.example, []).append(a.passed)
        return {example: core.example_status(seen) for example, seen in outcomes.items()}


def _items(value: Any, kind: type) -> List[Any]:
    return [v for v in value if isinstance(v, kind)] if isinstance(value, list) else []


def _number(value: Any) -> Optional[float]:
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _attempt(rec: Dict[str, Any]) -> Attempt:
    error = rec.get("error")
    return Attempt(
        example=rec["example"], passed=rec.get("passed") is True and not error, limited=core.is_rate_limited(rec),
        error=(error if isinstance(error, str) else "error") if error else None,
        failed_checks=_items(rec.get("failed_checks"), str),
        cut_off=any(note.startswith(TRUNCATED_NOTE) for note in _items(rec.get("notes"), str)),
        cost=_number(rec.get("cost_usd")), latency=_number(rec.get("latency_ms")))


def read_run(results: Any, label: str) -> Run:
    """The parts of a results.json object used here. Fields of the wrong type are left out, never guessed."""
    try:
        core.results_schema_version(results)
    except core.ConfigError as exc:
        raise core.ConfigError(f"'{label}': {exc}") from None
    rows = [r for r in _items(results.get("summary"), dict) if isinstance(r.get("id"), str)]
    if not rows:
        raise core.ConfigError(f"'{label}' has no model results in its summary; pass the unmodified results.json.")
    records = [r for r in _items(results.get("records"), dict)
               if isinstance(r.get("candidate"), str) and isinstance(r.get("example"), str)]
    examples = {ex["id"]: ex["fingerprint"] if isinstance(ex.get("fingerprint"), str) else None
                for ex in _items(results.get("examples"), dict) if isinstance(ex.get("id"), str)}
    run = Run(label, {r["id"]: r["model"] if isinstance(r.get("model"), str) else None for r in rows},
              examples or {r["example"]: None for r in records})
    for rec in records:
        run.attempts.setdefault(rec["candidate"], []).append(_attempt(rec))
    for row in rows:
        evidence = row.get("evidence")
        per_example = evidence.get("per_example") if isinstance(evidence, dict) else None
        if isinstance(per_example, dict):
            run.stored[row["id"]] = {e: s for e, s in per_example.items() if isinstance(s, str) and s in _RANK}
    return run


# --------------------------------------------------------------------------
# Comparing two runs
# --------------------------------------------------------------------------
def _match_examples(before: Run, after: Run) -> Tuple[List[Tuple[str, str]], List[Dict[str, str]]]:
    """Pairs of (id before, id after) for examples with the same content, and the examples that have no partner.

    The fingerprint decides, not the id: examples without an id are numbered in order, so adding one at the top
    renames all the others, and an edited example keeps its id but is another test."""
    if before is after:
        return [(eid, eid) for eid in after.examples], []
    pool: Dict[str, List[str]] = {}
    for eid, print_ in before.examples.items():
        if print_:
            pool.setdefault(print_, []).append(eid)
    pairs: List[Tuple[str, str]] = []
    for eid, print_ in after.examples.items():
        same = pool.get(print_ or "")
        if same:
            partner = eid if eid in same else same[0]
            same.remove(partner)
            pairs.append((partner, eid))
    left_before = before.examples.keys() - {b for b, _ in pairs}
    left_after = after.examples.keys() - {a for _, a in pairs}
    alone = []
    for eid in after.examples:
        if eid in left_after:
            edited = "changed" if after.examples[eid] and before.examples.get(eid) else "no fingerprint"
            alone.append({"example": eid, "reason": edited if eid in left_before else "only in after"})
    alone += [{"example": e, "reason": "only in before"} for e in before.examples if e in left_before - left_after]
    return pairs, alone


def _figures(run: Run, model: str, examples: List[str], statuses: Dict[str, str]) -> Dict[str, Any]:
    """What one model achieved on the compared examples only, so that added or removed examples change nothing."""
    wanted = set(examples)
    scored = [a for a in run.attempts.get(model, []) if a.example in wanted and not a.limited]
    passes = sum(a.passed for a in scored)
    costs = [a.cost for a in scored]
    known = passes and all(c is not None for c in costs)
    latencies = [a.latency for a in scored if a.latency is not None and not a.error]
    return {"id": model, "model": run.models[model],
            "examples_passing": sum(statuses[e] == "pass" for e in examples),
            "cost_per_pass_usd": round(sum(c for c in costs if c is not None) / passes, 10) if known else None,
            "median_latency_ms": statistics.median(latencies) if latencies else None}


def sign_test(worse: int, better: int) -> Optional[float]:
    """Two-sided exact sign test: how likely a split at least this uneven is when neither side is really better."""
    n = worse + better
    if not n:
        return None
    return min(1.0, 2 * sum(math.comb(n, k) for k in range(min(worse, better) + 1)) / 2 ** n)


def _compare_models(before: Run, after: Run, before_id: str, after_id: str, pairs: List[Tuple[str, str]],
                    alone: List[Dict[str, str]]) -> Dict[str, Any]:
    old, new = before.statuses(before_id), after.statuses(after_id)
    compared: List[Tuple[str, str]] = []
    worse: List[Dict[str, str]] = []
    better: List[Dict[str, str]] = []
    unmeasured: List[Dict[str, str]] = []
    for b, a in pairs:
        missing = [run.label for run, known in ((before, b in old), (after, a in new)) if not known]
        if missing:
            unmeasured.append({"example": a, "reason": f"no result in {' or '.join(missing)}"})
            continue
        compared.append((b, a))
        if old[b] != new[a]:
            change = {"example": a, "before": old[b], "after": new[a], **({"id_before": b} if a != b else {})}
            (worse if _RANK[new[a]] < _RANK[old[b]] else better).append(change)
    p_value = sign_test(len(worse), len(better))
    return {
        "verdict": WORSE if worse else CANNOT_TELL if unmeasured or not compared else NOT_WORSE,
        "before": _figures(before, before_id, [b for b, _ in compared], old),
        "after": _figures(after, after_id, [a for _, a in compared], new),
        "compared": len(compared), "unchanged": len(compared) - len(worse) - len(better),
        "got_worse": worse, "got_better": better, "not_compared": unmeasured + alone,
        "p_value": None if p_value is None else round(p_value, 4),
        "could_be_chance": None if p_value is None else p_value >= CHANCE_LEVEL,
    }


def _pick_models(before: Run, after: Run, before_model: Optional[str], after_model: Optional[str]) -> List[Tuple[str, str]]:
    if before is after and not (before_model and after_model):
        raise core.ConfigError("Pass a second run as 'after', or name before_model and after_model to compare two "
                               "models of one run.")
    if before_model or after_model:
        picked = (before_model or after_model or "", after_model or before_model or "")
        for run, model in zip((before, after), picked):
            if model not in run.models:
                raise core.ConfigError(f"No model {model!r}. Models in the '{run.label}' run: {', '.join(run.models)}.")
        return [picked]
    shared = [(m, m) for m in before.models if m in after.models]
    if not shared:
        raise core.ConfigError("The runs have no model id in common. Name before_model and after_model. Models in the "
                               f"'before' run: {', '.join(before.models)}. Models in the 'after' run: {', '.join(after.models)}.")
    return shared


def _settings(results: Dict[str, Any]) -> Dict[str, Any]:
    settings = results.get("settings")
    return {**(settings if isinstance(settings, dict) else {}), "repeats": results.get("repeats")}


def compare_runs(before: Any, after: Any = None, before_model: Optional[str] = None,
                 after_model: Optional[str] = None) -> Dict[str, Any]:
    """What changed between two runs of the same examples, per model. Without `after`, two models of one run."""
    old = read_run(before, "before")
    new = old if after is None else read_run(after, "after")
    models = _pick_models(old, new, before_model, after_model)
    pairs, alone = _match_examples(old, new)
    compared = [_compare_models(old, new, b, a, pairs, alone) for b, a in models]
    notes: List[str] = []
    for run in (old, new):
        if old is not new and not any(run.examples.values()):
            notes.append(f"The '{run.label}' run has no fingerprints, so its examples cannot be matched with another run. "
                         "Run it again with the current eval_models.py.")
    notes += [f"{span(b)} is a different model in each run: {span(old.models[b])} before, {span(new.models[a])} after."
              for b, a in models if b == a and old is not new and old.models[b] != new.models[a]]
    if not (before_model or after_model):
        for run, other in ((old, new), (new, old)):
            lone = [m for m in run.models if m not in other.models]
            if lone:
                notes.append(f"Only in '{run.label}', so not compared: {_listed(lone)}. To compare two different "
                             "models, name before_model and after_model.")
    changed: List[str] = []
    if old is not new:
        first, second = _settings(before), _settings(after)
        changed = sorted(k for k in {**first, **second} if first.get(k) != second.get(k))
        started = (before.get("started_utc"), after.get("started_utc"))
        if all(isinstance(s, str) for s in started) and started[0] > started[1]:
            notes.append("The 'before' run is newer than the 'after' run. Check that they are not swapped.")
    compared.sort(key=lambda pair: (WORSE, CANNOT_TELL, NOT_WORSE).index(pair["verdict"]))  # the bad news first
    return {"verdict": compared[0]["verdict"],
            "pairs": compared, "settings_changed": changed, "notes": notes,
            "caveat": "This covers these examples and checks only. It does not prove equal quality on other inputs."}


# --------------------------------------------------------------------------
# Explaining failures
# --------------------------------------------------------------------------
_CHECK_CAUSES = (  # how core.run_checks words each failure; the first group, if there is one, is the detail
    (re.compile(r"missing (.*)", re.S), "missing_text"),
    (re.compile(r"contains forbidden (.*)", re.S), "forbidden_text"),
    (re.compile(r"not an exact match"), "not_exact"),
    (re.compile(r"no match for (.*)", re.S), "no_match"),
    (re.compile(r"(/.*/) did not finish", re.S), "slow_pattern"),
    (re.compile(r"(not valid JSON|JSON is not an object|JSON missing keys .*)", re.S), "bad_json"),
    (re.compile(r"longer than (.*)", re.S), "too_long"),
)
_NEXT_STEP = {
    "missing_text": "Read a failing reply. If it says the same in other words, the check is too strict. If not, ask for this text in the prompt.",
    "forbidden_text": "Say in the prompt what must not appear, and check that the text is not also part of good replies.",
    "not_exact": "An exact check fails on any extra word. Ask for the answer only, or use contains or regex.",
    "no_match": "Test the pattern on a failing reply with modelfinder_check_output before changing the prompt.",
    "slow_pattern": "The pattern is too slow, which says nothing about the reply. Simplify it.",
    "bad_json": "Ask for JSON only, name every key, and show one example object in the prompt.",
    "too_long": "State the length limit in the prompt, or raise it if longer replies are fine.",
    "check": "Compare a failing reply with the check.",
    "cut_off": "Raise settings.max_output_tokens or ask for a shorter answer, then run again. The checks saw an unfinished reply.",
    "rate_limited": "This is a quota limit, not a quality result. Run again later, or with fewer models or repeats at a time.",
    "timeout": "Raise settings.timeout_s, or treat the model as too slow for this task.",
    "network": "The provider could not be reached. Check base_url and the connection, then run again.",
    "provider_error": "The provider refused or failed the request. Check its status page, then run again.",
}
_HTTP_STEP = {
    400: "The provider rejected the request. Check that the model accepts these settings.",
    401: "The key was refused. Check the key in the variable named by api_key_env.",
    403: "The key has no access to this model. Check the account's permissions.",
    404: "The model or address does not exist. Check the model ID and base_url; the model may have been retired.",
}


def _error_cause(error: str) -> Tuple[str, str]:
    status = re.match(r"HTTP (\d{3})\b", error)
    if status:
        return "provider_error", f"HTTP {status.group(1)}"
    if "timed out" in error.lower() or "timeout" in error.lower():
        return "timeout", ""
    return ("network", "") if error.startswith("Network error") else ("provider_error", "")


def _check_cause(text: str) -> Tuple[str, str]:
    for pattern, cause in _CHECK_CAUSES:
        found = pattern.match(text)
        if found:
            return cause, found.group(1) if found.groups() else ""
    return "check", text


def _causes(attempt: Attempt) -> List[Tuple[str, str]]:
    """Why one attempt did not pass. An error or an unfinished reply explains its failed checks, so those are left out."""
    if attempt.limited:
        return [("rate_limited", "")]
    if attempt.passed:
        return []
    if attempt.error:
        return [_error_cause(attempt.error)]
    if attempt.cut_off:
        return [("cut_off", "")]
    return sorted({_check_cause(text) for text in attempt.failed_checks}) or [("check", "")]


def _next_step(cause: str, detail: str) -> str:
    if cause == "provider_error" and detail:
        return _HTTP_STEP.get(int(detail[5:]), _NEXT_STEP[cause])
    return _NEXT_STEP[cause]


def _explain_model(run: Run, model: str) -> Dict[str, Any]:
    attempts = run.attempts.get(model, [])
    grouped: Dict[Tuple[str, str], List[str]] = {}
    for attempt in attempts:
        for cause in _causes(attempt):
            grouped.setdefault(cause, []).append(attempt.example)
    ordered = sorted(grouped.items(), key=lambda item: (-len(item[1]), item[0]))
    causes = []
    for (cause, detail), examples in ordered[:MAX_CAUSES]:
        names = list(dict.fromkeys(examples))
        causes.append({"cause": cause, "detail": detail[:MAX_DETAIL_CHARS], "attempts": len(examples),
                       "examples": names[:MAX_LISTED], "example_count": len(names), "next_step": _next_step(cause, detail)})
    return {"id": model, "model": run.models[model], "attempts": len(attempts),
            "failed_attempts": sum(not a.passed and not a.limited for a in attempts),
            "not_scored": sum(a.limited for a in attempts), "causes": causes,
            "more_causes": max(0, len(ordered) - MAX_CAUSES),
            "unstable_examples": [e for e, status in run.statuses(model).items() if status == "mixed"]}


def explain_failures(results: Any, models: Optional[List[str]] = None) -> Dict[str, Any]:
    """Failed attempts per model grouped by cause, and the examples that no model passed."""
    run = read_run(results, "results")
    unknown = [m for m in models or [] if m not in run.models]
    if unknown:
        raise core.ConfigError(f"No model {', '.join(map(repr, unknown))}. Models in this run: {', '.join(run.models)}.")
    if not run.attempts:
        raise core.ConfigError("This file has no per-attempt records, so there is nothing to explain. Pass the unmodified results.json.")
    statuses = [run.statuses(m) for m in run.models]
    hopeless = [e for e in run.examples if len(statuses) > 1 and all(s.get(e) == "fail" for s in statuses)]
    return {"models": [_explain_model(run, m) for m in run.models if not models or m in models],
            "failed_by_every_model": hopeless,
            "caveat": "Causes come from the recorded checks and errors. An attempt that fails several checks is counted under each."}


# --------------------------------------------------------------------------
# Markdown
# --------------------------------------------------------------------------
def span(text: Any) -> str:
    """Text from a file (names, ids, references) as one inert code span: on one line, and unable to close the span
    or a table cell, so it cannot pose as headings, links or instructions of ours."""
    flat = " ".join(printable(str(text)).split())
    return "`" + flat.replace("`", "'").replace("|", "\\|") + "`"


def usd(value: Any) -> str:
    if value is None:
        return "unknown"
    value = round(value, 10)
    return f"${value:.6f}" if 0 < abs(value) < 0.01 else f"${value:,.2f}"


def _listed(names: List[str]) -> str:
    more = len(names) - MAX_LISTED
    return ", ".join(span(n) for n in names[:MAX_LISTED]) + (f" and {more} more" if more > 0 else "")


def _examples(n: int) -> str:
    return f"{n} example{'' if n == 1 else 's'}"


def _change(before: Optional[float], after: Optional[float], show: Callable[[Any], str]) -> str:
    ratio = f" ({(after - before) / before:+.0%})" if before and after is not None else ""
    return f"{show(before)} -> {show(after)}{ratio}"


def _ms(value: Optional[float]) -> str:
    return "unknown" if value is None else f"{value:,.0f} ms"


def _md_pair(pair: Dict[str, Any]) -> List[str]:
    before, after, n = pair["before"], pair["after"], pair["compared"]
    headline = {WORSE: f"**Got worse:** {_examples(len(pair['got_worse']))} of {n} compared",
                NOT_WORSE: f"**Nothing got worse** ({_examples(n)} compared)",
                CANNOT_TELL: f"**Cannot tell:** only {_examples(n)} could be compared"}[pair["verdict"]]
    out = [headline, "", f"- Model: {span(before['id'])} -> {span(after['id'])}",
           f"- Examples passing: {before['examples_passing']} of {n} -> {after['examples_passing']} of {n}",
           f"- Cost per pass: {_change(before['cost_per_pass_usd'], after['cost_per_pass_usd'], usd)}",
           f"- Median latency: {_change(before['median_latency_ms'], after['median_latency_ms'], _ms)}"]
    for title, key in (("Got worse", "got_worse"), ("Got better", "got_better")):
        if pair[key]:
            out += ["", f"{title}:"] + [f"- {span(x['example'])}: {x['before']} -> {x['after']}" for x in pair[key]]
    reasons: Dict[str, List[str]] = {}
    for x in pair["not_compared"]:
        reasons.setdefault(x["reason"], []).append(x["example"])
    if reasons:
        out += ["", "Not compared:"] + [f"- {reason}: {_listed(names)}" for reason, names in reasons.items()]
    if pair["could_be_chance"]:
        out += ["", "This difference could be chance: too few examples changed to call one side better. Read the changed "
                    "examples, and add examples or repeats before deciding."]
    return out


def md_compare(report: Dict[str, Any]) -> str:
    out: List[str] = []
    for pair in report["pairs"]:
        out += ([""] if out else []) + _md_pair(pair)
    if report["settings_changed"]:
        out += ["", f"Settings that differ between the runs: {', '.join(span(s) for s in report['settings_changed'])}."]
    out += [""] + [f"- {note}" for note in report["notes"]] if report["notes"] else []
    return "\n".join(out + ["", report["caveat"]])


def md_failures(report: Dict[str, Any]) -> str:
    out: List[str] = []
    if report["failed_by_every_model"]:
        out += [f"**Check these examples first:** every model failed {_listed(report['failed_by_every_model'])}. "
                "The example or its checks may be wrong, not the models.", ""]
    for m in report["models"]:
        out.append(f"**{span(m['id'])}:** {m['failed_attempts']} of {m['attempts']} attempts failed"
                   + (f", {m['not_scored']} not scored" if m["not_scored"] else "") + ".")
        if not m["causes"]:
            out.append("- No failed attempts.")
        for c in m["causes"]:
            detail = f" {span(c['detail'])}" if c["detail"] else ""
            extra = c["example_count"] - len(c["examples"])
            names = ", ".join(span(e) for e in c["examples"]) + (f" and {extra} more" if extra else "")
            out.append(f"- {c['cause'].replace('_', ' ')}{detail}: {c['attempts']}x in {names}. {c['next_step']}")
        if m["more_causes"]:
            out.append(f"- {m['more_causes']} rarer causes are not shown.")
        if m["unstable_examples"]:
            out.append(f"- Passed only sometimes: {_listed(m['unstable_examples'])}.")
        out.append("")
    return "\n".join(out + [report["caveat"]])


# --------------------------------------------------------------------------
# Command line
# --------------------------------------------------------------------------
def _read(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, RecursionError) as exc:
        raise core.ConfigError(f"{path} is not valid JSON ({type(exc).__name__}).") from None


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    compare = commands.add_parser("compare", help="what changed between two runs, or between two models of one run")
    compare.add_argument("before", type=Path)
    compare.add_argument("after", type=Path, nargs="?")
    compare.add_argument("--before-model")
    compare.add_argument("--after-model")
    compare.add_argument("--fail-if-worse", action="store_true",
                         help="exit with 1 when an example got worse or could not be measured (for CI)")
    failures = commands.add_parser("failures", help="why attempts failed, grouped by cause")
    failures.add_argument("results", type=Path)
    failures.add_argument("--models", help="comma-separated model ids; default all")
    for sub in (compare, failures):
        sub.add_argument("--json", action="store_true", help="print the full result as JSON")
    args = parser.parse_args(argv)
    try:
        if args.command == "compare":
            report = compare_runs(_read(args.before), None if args.after is None else _read(args.after),
                                  args.before_model, args.after_model)
            render = md_compare
        else:
            ids = [m.strip() for m in (args.models or "").split(",") if m.strip()]
            report, render = explain_failures(_read(args.results), ids), md_failures
    except (core.ConfigError, OSError) as exc:
        print(f"Input error: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2) if args.json else render(report))
    return 1 if args.command == "compare" and args.fail_if_worse and report["verdict"] != NOT_WORSE else 0


if __name__ == "__main__":
    sys.exit(main())
