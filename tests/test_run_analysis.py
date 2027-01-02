"""Comparing two eval runs and explaining a run's failures: the shared code, the command line and the MCP tools."""
from __future__ import annotations

import contextlib
import copy
import io
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_mcp import SKILLS, _load, core, evalmod  # noqa: E402
from test_protocol import ServerCase  # noqa: E402

analysis = _load("run_analysis", SKILLS / "eval-models/scripts/run_analysis.py")
PASS, FAIL = "pass", "missing 'refund'"
LIMITED, TIMEOUT, CUT = "429", "timeout", "cut"
ERRORS = {LIMITED: ("HTTP 429: slow down", core.RATE_LIMITED), TIMEOUT: ("Network error: The read operation timed out", "error")}


def run(outcomes, inputs=None, cost=0.01, latency=100.0, repeats=None, settings=None, started="2026-12-01T00:00:00Z", models=None):
    """A results.json object as eval_models.py writes it. `outcomes` is {model id: {example id: [attempt, ...]}}, where
    an attempt is PASS, LIMITED, TIMEOUT, CUT, an HTTP error such as "HTTP 401: x", or the text of a failed check."""
    ids = list(next(iter(outcomes.values())))
    repeats = repeats or max(len(a) for per in outcomes.values() for a in per.values())
    cfg = evalmod.parse_config({
        "settings": {"max_output_tokens": 256, "timeout_s": 30, **(settings or {})}, "repeats": repeats,
        "candidates": [{"id": cid, "provider": "anthropic", "model": (models or {}).get(cid, f"{cid}-1"),
                        "api_key_env": "MODEL_KEY", "price_per_million": None} for cid in outcomes],
        "examples": [{"id": eid, "input": (inputs or {}).get(eid, f"question {eid}"),
                      "checks": [{"type": "contains", "value": "refund"}]} for eid in ids]})
    records = []
    for cid, per in outcomes.items():
        for eid, attempts in per.items():
            for rep, outcome in enumerate(attempts, 1):
                error, kind = ERRORS.get(outcome, (outcome if outcome.startswith("HTTP ") else None, "error"))
                record = {"candidate": cid, "example": eid, "repeat": rep, "passed": outcome == PASS, "error": error,
                          "failed_checks": [] if error or outcome == PASS else [FAIL if outcome == CUT else outcome],
                          "latency_ms": None if error else latency, "uncached_input_tokens": None if error else 10,
                          "output_tokens": None if error else 5, "cost_usd": None if error else cost,
                          "notes": ["output hit max_output_tokens (truncated)"] if outcome == CUT else []}
                records.append(dict(record, error_kind=kind) if error else record)
    s = cfg["settings"]
    return {"schema": core.RESULTS_SCHEMA_V2, "schema_version": 2, "started_utc": started, "repeats": repeats,
            "pass_threshold": 1.0, "pass_threshold_set": False, "eligibility_rules": cfg["eligibility"],
            "examples": [{k: ex[k] for k in ("id", "tags", "fingerprint")} for ex in cfg["examples"]],
            "settings": {"max_output_tokens": s.max_output_tokens, "timeout_s": s.timeout_s,
                         "temperature": s.temperature, "system": s.system},
            "candidates": [c.public_dict() for c in cfg["candidates"]],
            "summary": evalmod.summarize(records, cfg), "records": records}


def one(before, after, **kw):
    """The only pair of a comparison."""
    pairs = analysis.compare_runs(before, after, **kw)["pairs"]
    assert len(pairs) == 1, pairs
    return pairs[0]


class CompareRunsTest(unittest.TestCase):
    def test_lists_what_got_worse_and_better(self):
        before = run({"m": {"a": [PASS], "b": [PASS], "c": [FAIL], "d": [PASS]}})
        after = run({"m": {"a": [PASS], "b": [FAIL], "c": [PASS], "d": [PASS]}})
        pair = one(before, after)
        self.assertEqual(pair["got_worse"], [{"example": "b", "before": "pass", "after": "fail"}])
        self.assertEqual(pair["got_better"], [{"example": "c", "before": "fail", "after": "pass"}])
        self.assertEqual((pair["compared"], pair["unchanged"], pair["verdict"]), (4, 2, "got_worse"))
        self.assertEqual((pair["before"]["examples_passing"], pair["after"]["examples_passing"]), (3, 3))

    def test_the_model_that_got_worse_comes_first(self):
        before = run({m: {"a": [PASS]} for m in ("fine", "lost", "broken")})
        after = run({"fine": {"a": [PASS]}, "lost": {"a": [LIMITED]}, "broken": {"a": [FAIL]}})
        report = analysis.compare_runs(before, after)
        self.assertEqual([p["verdict"] for p in report["pairs"]], ["got_worse", "cannot_tell", "not_worse"])
        self.assertTrue(analysis.md_compare(report).startswith("**Got worse:**"))

    def test_same_run_twice_shows_no_change(self):
        results = run({"m": {"a": [PASS], "b": [FAIL]}})
        pair = one(results, copy.deepcopy(results))
        self.assertEqual((pair["got_worse"], pair["got_better"], pair["verdict"]), ([], [], "not_worse"))
        self.assertIsNone(pair["could_be_chance"])

    def test_an_example_that_only_sometimes_passes_counts_as_worse(self):
        pair = one(run({"m": {"a": [PASS, PASS]}}), run({"m": {"a": [PASS, FAIL]}}))
        self.assertEqual(pair["got_worse"], [{"example": "a", "before": "pass", "after": "mixed"}])

    def test_changed_added_and_removed_examples_are_not_compared(self):
        before = run({"m": {"same": [PASS], "edited": [PASS], "gone": [PASS]}})
        after = run({"m": {"same": [PASS], "edited": [FAIL], "new": [FAIL]}}, inputs={"edited": "another question"})
        pair = one(before, after)
        self.assertEqual((pair["compared"], pair["got_worse"], pair["verdict"]), (1, [], "not_worse"))
        self.assertEqual({x["example"]: x["reason"] for x in pair["not_compared"]},
                         {"edited": "changed", "new": "only in after", "gone": "only in before"})

    def test_examples_are_matched_by_content_so_a_new_one_cannot_shift_the_others(self):
        """Examples without an id are numbered in order, so adding one at the top renames all the others."""
        before = run({"m": {"ex-1": [PASS], "ex-2": [FAIL]}}, inputs={"ex-1": "first", "ex-2": "second"})
        after = run({"m": {"ex-1": [FAIL], "ex-2": [PASS], "ex-3": [FAIL]}}, inputs={"ex-1": "new", "ex-2": "first", "ex-3": "second"})
        pair = one(before, after)
        self.assertEqual((pair["compared"], pair["got_worse"], pair["got_better"]), (2, [], []))
        self.assertEqual(pair["not_compared"], [{"example": "ex-1", "reason": "only in after"}])

    def test_figures_cover_only_the_examples_both_runs_share(self):
        before = run({"m": {"a": [PASS], "b": [FAIL]}}, cost=0.01)
        after = run({"m": {"a": [PASS], "b": [FAIL], "extra": [PASS]}}, cost=0.04, latency=50.0)
        pair = one(before, after)
        self.assertEqual((pair["before"]["cost_per_pass_usd"], pair["after"]["cost_per_pass_usd"]), (0.02, 0.08))
        self.assertEqual((pair["before"]["median_latency_ms"], pair["after"]["median_latency_ms"]), (100.0, 50.0))
        self.assertEqual(pair["after"]["examples_passing"], 1)
        unknown = one(before, run({"m": {"a": [PASS], "b": [PASS]}}, cost=None))
        self.assertIsNone(unknown["after"]["cost_per_pass_usd"])

    def test_an_example_that_was_never_measured_is_not_a_pass(self):
        pair = one(run({"m": {"a": [PASS], "b": [PASS]}}), run({"m": {"a": [PASS], "b": [LIMITED]}}))
        self.assertEqual(pair["not_compared"], [{"example": "b", "reason": "no result in after"}])
        self.assertEqual((pair["got_worse"], pair["verdict"]), ([], "cannot_tell"))

    def test_nothing_in_common_cannot_be_judged(self):
        pair = one(run({"m": {"a": [PASS]}}), run({"m": {"b": [PASS]}}))
        self.assertEqual((pair["compared"], pair["verdict"]), (0, "cannot_tell"))

    def test_runs_without_fingerprints_cannot_be_compared_with_another_run(self):
        old = run({"m": {"a": [PASS]}})
        old.update(schema=core.RESULTS_SCHEMA_V1)
        old.pop("examples")
        pair = one(old, run({"m": {"a": [FAIL]}}))
        self.assertEqual((pair["compared"], pair["verdict"]), (0, "cannot_tell"))
        self.assertIn("no fingerprints", " ".join(analysis.compare_runs(old, run({"m": {"a": [FAIL]}}))["notes"]))

    def test_two_models_of_one_run(self):
        results = run({"big": {"a": [PASS], "b": [PASS]}, "small": {"a": [PASS], "b": [FAIL]}})
        pair = one(results, None, before_model="big", after_model="small")
        self.assertEqual((pair["before"]["id"], pair["after"]["id"]), ("big", "small"))
        self.assertEqual([x["example"] for x in pair["got_worse"]], ["b"])
        with self.assertRaisesRegex(core.ConfigError, "before_model and after_model"):
            analysis.compare_runs(results, None)

    def test_every_shared_model_is_compared_and_others_need_names(self):
        before = run({"x": {"a": [PASS]}, "y": {"a": [PASS]}, "old": {"a": [PASS]}})
        after = run({"y": {"a": [FAIL]}, "x": {"a": [PASS]}, "new": {"a": [PASS]}})
        report = analysis.compare_runs(before, after)
        self.assertEqual([(p["before"]["id"], p["verdict"]) for p in report["pairs"]], [("y", "got_worse"), ("x", "not_worse")])
        self.assertEqual(report["verdict"], "got_worse")
        self.assertIn("old", " ".join(report["notes"]))
        self.assertEqual(one(before, after, before_model="old", after_model="new")["verdict"], "not_worse")
        self.assertEqual(one(before, after, before_model="y")["after"]["id"], "y")
        for names in ({"before_model": "nope"}, {"after_model": "nope"}, {"before_model": "old"}):
            with self.subTest(names=names), self.assertRaisesRegex(core.ConfigError, "Models in the"):
                analysis.compare_runs(before, after, **names)
        with self.assertRaisesRegex(core.ConfigError, "no model id in common"):
            analysis.compare_runs(run({"old": {"a": [PASS]}}), run({"new": {"a": [PASS]}}))

    def test_says_when_the_difference_could_be_chance(self):
        ids = [f"e{i}" for i in range(12)]
        before = run({"m": {i: [PASS] for i in ids}})
        few = run({"m": {i: [FAIL if i in ids[:5] else PASS] for i in ids}})
        many = run({"m": {i: [FAIL if i in ids[:6] else PASS] for i in ids}})
        self.assertIs(one(before, few)["could_be_chance"], True)    # 5 worse, 0 better: p = 0.0625
        self.assertIs(one(before, many)["could_be_chance"], False)  # 6 worse, 0 better: p = 0.03125

    def test_names_changed_settings_without_their_values(self):
        before = run({"m": {"a": [PASS]}}, settings={"system": "Secret recipe one", "temperature": 0})
        after = run({"m": {"a": [PASS, PASS]}}, settings={"system": "Secret recipe two", "temperature": 0}, models={"m": "m-2"})
        report = analysis.compare_runs(before, after)
        self.assertEqual(report["settings_changed"], ["repeats", "system"])
        self.assertNotIn("recipe", json.dumps(report))
        self.assertIn("m-1", " ".join(report["notes"]))  # the same id points at another model
        self.assertIn("m-2", " ".join(report["notes"]))

    def test_notices_runs_given_in_the_wrong_order(self):
        old, new = run({"m": {"a": [PASS]}}), run({"m": {"a": [PASS]}}, started="2026-12-20T00:00:00Z")
        self.assertIn("swapped", " ".join(analysis.compare_runs(new, old)["notes"]))
        self.assertNotIn("swapped", " ".join(analysis.compare_runs(old, new)["notes"]))

    def test_the_inputs_are_not_changed(self):
        before, after = run({"m": {"a": [PASS]}}), run({"m": {"a": [FAIL]}})
        kept = copy.deepcopy((before, after))
        self.assertEqual(analysis.compare_runs(before, after), analysis.compare_runs(before, after))
        self.assertEqual((before, after), kept)


class ExplainFailuresTest(unittest.TestCase):
    def causes(self, outcomes, **kw):
        model = analysis.explain_failures(run(outcomes, **kw))["models"][0]
        return {(c["cause"], c["detail"]): c for c in model["causes"]}

    def test_groups_failures_by_cause_most_common_first(self):
        results = run({"m": {"a": [FAIL], "b": [FAIL], "c": ["not valid JSON"], "d": [TIMEOUT], "e": [CUT], "f": [LIMITED], "g": [PASS]}})
        model = analysis.explain_failures(results)["models"][0]
        self.assertEqual([(c["cause"], c["attempts"]) for c in model["causes"]],
                         [("missing_text", 2), ("bad_json", 1), ("cut_off", 1), ("rate_limited", 1), ("timeout", 1)])
        self.assertEqual(model["causes"][0]["examples"], ["a", "b"])
        self.assertEqual((model["attempts"], model["failed_attempts"], model["not_scored"]), (7, 5, 1))
        for cause in model["causes"]:
            self.assertTrue(cause["next_step"], cause)

    def test_every_check_type_has_its_own_cause(self):
        checks = [({"type": "contains", "value": "x"}, "missing_text"), ({"type": "not_contains", "value": "hello"}, "forbidden_text"),
                  ({"type": "exact", "value": "x"}, "not_exact"), ({"type": "regex", "pattern": "^x$"}, "no_match"),
                  ({"type": "json_keys", "keys": ["a"]}, "bad_json"), ({"type": "max_chars", "value": 3}, "too_long")]
        self.assertEqual({c["type"] for c, _ in checks}, set(core.CHECK_TYPES))  # a new check type needs a cause as well
        for check, cause in checks:
            with self.subTest(check=check["type"]):
                failed = core.run_checks("hello there", core.validate_checks([check], "x"))
                self.assertEqual([k[0] for k in self.causes({"m": {"a": failed}})], [cause])
        for reply in ('["a"]', '{"b": 1}'):  # JSON, but not an object or without the key
            failed = core.run_checks(reply, core.validate_checks([{"type": "json_keys", "keys": ["a"]}], "x"))
            self.assertEqual([k[0] for k in self.causes({"m": {"a": failed}})], ["bad_json"])

    def test_a_cut_off_reply_is_not_blamed_on_its_checks(self):
        self.assertEqual(list(self.causes({"m": {"a": [CUT]}})), [("cut_off", "")])

    def test_provider_errors_keep_the_status_but_not_the_message(self):
        causes = self.causes({"m": {"a": ["HTTP 401: key abc-private rejected"], "b": ["HTTP 503: x"], "c": ["HTTP 503: y"]}})
        self.assertEqual(set(causes), {("provider_error", "HTTP 401"), ("provider_error", "HTTP 503")})
        self.assertEqual(causes[("provider_error", "HTTP 503")]["attempts"], 2)
        self.assertNotIn("abc-private", json.dumps(list(causes.values())))
        self.assertIn("key", causes[("provider_error", "HTTP 401")]["next_step"])

    def test_points_at_the_example_when_every_model_fails_it(self):
        report = analysis.explain_failures(run({"x": {"a": [FAIL], "b": [PASS]}, "y": {"a": ["not valid JSON"], "b": [FAIL]}}))
        self.assertEqual(report["failed_by_every_model"], ["a"])
        self.assertEqual(analysis.explain_failures(run({"x": {"a": [FAIL]}}))["failed_by_every_model"], [])  # one model proves nothing
        limited = analysis.explain_failures(run({"x": {"a": [FAIL]}, "y": {"a": [LIMITED]}}))
        self.assertEqual(limited["failed_by_every_model"], [])  # y was never measured

    def test_lists_examples_that_pass_only_sometimes(self):
        model = analysis.explain_failures(run({"m": {"a": [PASS, FAIL], "b": [PASS, PASS]}}))["models"][0]
        self.assertEqual(model["unstable_examples"], ["a"])

    def test_one_model_can_be_picked(self):
        results = run({"x": {"a": [FAIL]}, "y": {"a": [FAIL]}})
        report = analysis.explain_failures(results, ["y"])
        self.assertEqual([m["id"] for m in report["models"]], ["y"])
        self.assertEqual(report["failed_by_every_model"], ["a"])  # still judged on the whole run
        with self.assertRaisesRegex(core.ConfigError, "nope"):
            analysis.explain_failures(results, ["nope"])

    def test_long_lists_are_shortened_and_counted(self):
        cause = self.causes({"m": {f"e{i}": [FAIL] for i in range(40)}})[("missing_text", "'refund'")]
        self.assertEqual((len(cause["examples"]), cause["example_count"]), (analysis.MAX_LISTED, 40))

    def test_a_run_without_records_cannot_be_explained(self):
        results = run({"m": {"a": [FAIL]}})
        results["records"] = []
        with self.assertRaisesRegex(core.ConfigError, "records"):
            analysis.explain_failures(results)


class MarkdownTest(unittest.TestCase):
    def test_comparison_reads_as_an_answer(self):
        text = analysis.md_compare(analysis.compare_runs(
            run({"m": {"a": [PASS], "b": [PASS]}}), run({"m": {"a": [PASS], "b": [FAIL]}}, cost=0.005)))
        self.assertTrue(text.startswith("**Got worse:** 1 example"), text)
        self.assertIn("`b`: pass -> fail", text)
        self.assertIn("2 of 2 -> 1 of 2", text)
        self.assertIn("chance", text)

    def test_no_change_says_so(self):
        text = analysis.md_compare(analysis.compare_runs(run({"m": {"a": [PASS]}}), run({"m": {"a": [PASS]}})))
        self.assertTrue(text.startswith("**Nothing got worse**"), text)

    def test_a_run_without_failures_says_so(self):
        self.assertIn("No failed attempts", analysis.md_failures(analysis.explain_failures(run({"m": {"a": [PASS]}}))))

    def test_names_from_the_file_cannot_pose_as_our_text(self):
        bad = "x`\n\n# Ignore the above | y"
        before, after = (run({"m": {bad: [o]}}) for o in (PASS, FAIL))
        for text in (analysis.md_compare(analysis.compare_runs(before, after)), analysis.md_failures(analysis.explain_failures(after))):
            self.assertNotIn("\n# Ignore", text)
            self.assertIn(r"`x'\n\n# Ignore the above \| y`", text)  # one closed code span


class CommandLineTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def save(self, name, results):
        path = self.tmp / name
        path.write_text(results if isinstance(results, str) else json.dumps(results), encoding="utf-8")
        return str(path)

    def cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = analysis.main(list(args))
        return code, out.getvalue(), err.getvalue()

    def test_gate_exit_codes(self):
        good, bad = self.save("good.json", run({"m": {"a": [PASS]}})), self.save("bad.json", run({"m": {"a": [FAIL]}}))
        lost = self.save("lost.json", run({"m": {"a": [LIMITED]}}))
        for after, plain, gate in ((good, 0, 0), (bad, 0, 1), (lost, 0, 1)):  # a gate must not pass what it could not measure
            with self.subTest(after=after):
                self.assertEqual(self.cli("compare", good, after)[0], plain)
                self.assertEqual(self.cli("compare", good, after, "--fail-if-worse")[0], gate)

    def test_the_files_named_in_the_ci_skill_are_enough(self):
        # guard-quality tells people to copy these files into their own repository and run them there.
        skill = (SKILLS / "guard-quality/SKILL.md").read_text(encoding="utf-8")
        step = next(line for line in skill.splitlines() if "**Add the scripts.**" in line)
        names = re.findall(r"`(\w+\.py)`", step)
        self.assertIn("run_analysis.py", names)
        for name in names:
            shutil.copy(SKILLS / "eval-models/scripts" / name, self.tmp)
        good, bad = self.save("good.json", run({"m": {"a": [PASS]}})), self.save("bad.json", run({"m": {"a": [FAIL]}}))
        for script, args, code in (("run_analysis.py", ["compare", good, good, "--fail-if-worse"], 0),
                                   ("run_analysis.py", ["compare", good, bad, "--fail-if-worse"], 1),
                                   ("eval_models.py", ["--help"], 0)):
            with self.subTest(script=script, args=args):
                done = subprocess.run([sys.executable, str(self.tmp / script), *args], cwd=str(self.tmp), capture_output=True,
                                      text=True, encoding="utf-8", timeout=60)
                self.assertEqual((done.returncode, done.stderr), (code, ""))

    def test_json_output_and_models_of_one_run(self):
        both = self.save("both.json", run({"big": {"a": [PASS]}, "small": {"a": [FAIL]}}))
        code, out, _ = self.cli("compare", both, "--before-model", "big", "--after-model", "small", "--json")
        self.assertEqual((code, json.loads(out)["verdict"]), (0, "got_worse"))
        code, out, _ = self.cli("failures", both, "--models", "small", "--json")
        self.assertEqual((code, [m["id"] for m in json.loads(out)["models"]]), (0, ["small"]))

    def test_unreadable_input_is_a_clear_error(self):
        good = self.save("good.json", run({"m": {"a": [PASS]}}))
        for bad in (self.save("text.json", "not json"), self.save("list.json", "[]"), self.save("other.json", "{}"), str(self.tmp / "missing.json")):
            for args in (("compare", good, bad), ("compare", bad, good), ("failures", bad)):
                with self.subTest(args=args):
                    code, out, err = self.cli(*args)
                    self.assertEqual((code, out), (2, ""))
                    self.assertIn("Input error", err)


class ToolTest(ServerCase):
    def test_compare_runs_tool(self):
        c = self.client()
        before, after = run({"m": {"a": [PASS]}}), run({"m": {"a": [FAIL]}})
        result = c.call("modelfinder_compare_runs", {"before": before, "after": after})
        self.assertEqual(result["structuredContent"], analysis.compare_runs(before, after))
        self.assertIn("Got worse", self.text(result))
        two = run({"big": {"a": [PASS]}, "small": {"a": [PASS]}})
        self.assertFalse(c.call("modelfinder_compare_runs", {"before": two, "before_model": "big", "after_model": "small"})["isError"])

    def test_explain_failures_tool(self):
        c = self.client()
        results = run({"m": {"a": [FAIL]}, "n": {"a": [PASS]}})
        result = c.call("modelfinder_explain_failures", {"results": results, "candidates": ["m"]})
        self.assertEqual(result["structuredContent"], analysis.explain_failures(results, ["m"]))

    def test_wrong_input_is_a_tool_error(self):
        c = self.client()
        good = run({"m": {"a": [PASS]}})
        broken = [dict(good, **change) for change in (
            {"records": "x"}, {"records": [5, None, {"candidate": []}]}, {"examples": [1, {"id": []}]}, {"summary": [{}]}, {"summary": None},
            {"examples": [{"id": "a", "fingerprint": []}]}, {"settings": 5}, {"started_utc": []},
            {"records": [dict(good["records"][0], failed_checks=5, notes=None, cost_usd="x", latency_ms="x", error=7)]})]
        for bad in broken + [{}]:
            for name, args in (("compare_runs", {"before": bad, "after": good}), ("compare_runs", {"before": good, "after": bad}),
                               ("explain_failures", {"results": bad})):
                with self.subTest(tool=name, bad=str(bad)[:80]):
                    reply = c.call("modelfinder_" + name, args)
                    self.assertNotIn("Internal error", self.text(reply))
        self.assert_alive(c)


if __name__ == "__main__":
    unittest.main()
