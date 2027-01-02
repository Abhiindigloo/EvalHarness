"""Model Finder test suite. Run: python3 -m unittest discover -s tests -v

End-to-end tests use a local mock server that imitates the OpenAI-compatible,
Anthropic Messages, and Gemini generateContent response shapes. No real
provider is called and no real key is needed.
"""
from __future__ import annotations

import contextlib
import datetime
import importlib.util
import io
import json
import os
import re
import string
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILLS = ROOT / "skills"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(path.parent))
    sys.modules[name] = module
    spec.loader.exec_module(module)  # type: ignore[union-attr]
    return module


core = _load("mf_core", SKILLS / "eval-models/scripts/mf_core.py")
evalmod = _load("eval_models", SKILLS / "eval-models/scripts/eval_models.py")
routemod = _load("make_routing", SKILLS / "route-models/scripts/make_routing.py")
memmod = _load("estimate_memory", SKILLS / "size-local-model/scripts/estimate_memory.py")

GOOD = '{"invoice": "INV-1", "total": 10}'
BAD = "I am not sure."
SECRET = "sk-test-SECRET-value-123"


class MockProvider(BaseHTTPRequestHandler):
    flaky_hits = 0
    seen_auth: list = []

    def log_message(self, *args):  # silence
        pass

    def _send(self, status: int, payload: dict, headers: dict = None):
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        req = json.loads(self.rfile.read(length) or b"{}")
        MockProvider.seen_auth.append(self.headers.get("Authorization") or self.headers.get("x-api-key")
                                      or self.headers.get("x-goog-api-key"))
        if self.path == "/v1/chat/completions":
            model = req["model"]
            prompt = req["messages"][-1]["content"]
            if model == "redirect" or (model == "partial" and "hard" in prompt):
                self.send_response(302)
                self.send_header("Location", "https://example.com/steal")
                self.end_headers()
                return
            if model == "throttled":
                return self._send(429, {"error": "daily quota exhausted"}, {"Retry-After": "0"})
            if model == "broken":
                return self._send(500, {"error": "upstream"}, {"Retry-After": "0"})
            if model == "flaky":
                MockProvider.flaky_hits += 1
                if MockProvider.flaky_hits == 1:
                    return self._send(429, {"error": "slow down"}, {"Retry-After": "0"})
            if model == "wait1":
                MockProvider.flaky_hits += 1
                if MockProvider.flaky_hits == 1:
                    return self._send(429, {"error": "slow down"}, {"Retry-After": "1"})
            if model == "slow":
                time.sleep(1.5)
                try:
                    return self._send(200, {"choices": []})
                except OSError:
                    return None  # the client gave up, as the test intends
            if model == "bignumber":
                body = b'{"choices": [], "n": ' + b"9" * 5000 + b"}"
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return None
            if model == "badshape":
                return self._send(200, {"choices": [{"message": "x"}], "usage": []})
            if model == "halferror":
                self.send_response(500)
                self.send_header("Content-Length", "50")
                self.end_headers()
                self.wfile.write(b"cut")
                self.wfile.flush()
                self.connection.close()
                return None
            if model == "listjson":
                return self._send(200, ["not", "an", "object"])
            text = BAD if (model == "cheap" and "hard" in prompt) else GOOD
            cached = 40 if model == "strong" else 0
            return self._send(200, {
                "choices": [{"message": {"content": text}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 100, "completion_tokens": 20,
                          "prompt_tokens_details": {"cached_tokens": cached}},
            })
        if self.path == "/v1/messages":
            assert self.headers.get("anthropic-version") == core.ANTHROPIC_VERSION
            return self._send(200, {
                "content": [{"type": "thinking", "thinking": "..."}, {"type": "text", "text": GOOD}],
                "usage": {"input_tokens": 100, "output_tokens": 20}, "stop_reason": "end_turn",
            })
        if re.match(r"^/v1beta/models/[^/]+:generateContent$", self.path):
            return self._send(200, {
                "candidates": [{"content": {"parts": [{"text": "plan", "thought": True}, {"text": GOOD}]},
                                "finishReason": "STOP"}],
                "usageMetadata": {"promptTokenCount": 100, "candidatesTokenCount": 20,
                                  "thoughtsTokenCount": 30},
            })
        self._send(404, {"error": "not found"})


class MockServer:
    def __enter__(self):
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), MockProvider)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *exc):
        self.httpd.shutdown()
        self.httpd.server_close()


def price(inp: float, out: float, cached=None) -> dict:
    return {"input": inp, "output": out, "cached_input": cached,
            "source": "https://example.com/pricing", "checked": "2026-10-13"}


def run_quiet(func, args):
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        return func(args)


class ChecksTest(unittest.TestCase):
    def test_check_types(self):
        checks = core.validate_checks([
            {"type": "contains", "value": "inv-1", "ignore_case": True},
            {"type": "json_keys", "keys": ["invoice", "total"]},
            {"type": "regex", "pattern": r"INV-\d"},
            {"type": "not_contains", "value": "sorry"},
            {"type": "max_chars", "value": 100},
        ], "t")
        self.assertEqual(core.run_checks(GOOD, checks), [])
        self.assertEqual(core.run_checks("```json\n" + GOOD + "\n```", checks[1:2]), [])
        self.assertIn("not valid JSON", core.run_checks(BAD, checks[1:2]))
        self.assertEqual(len(core.run_checks("sorry " * 30, checks)), 5)

    def test_invalid_checks(self):
        for bad in ([], [{"type": "eval"}], [{"type": "regex", "pattern": "("}],
                    [{"type": "regex", "pattern": "a" * 501}], [{"type": "max_chars", "value": True}]):
            with self.assertRaises(core.ConfigError):
                core.validate_checks(bad, "t")

    def test_backtracking_regex_is_rejected(self):
        # Python's re has no timeout: a pattern like (a+)+$ could hang a run, the router or the MCP server.
        limit = core.REGEX_PROBE_TIMEOUT_S + 2.0
        for pattern in (r"(a+)+$", r"(a|a)*$", r"(a*)*$", r"(\w+\s?)+$", r"^(x+x+)+y$", r"(\d+)+$", r"^(a|aa)+$",
                        r"(a*){100}$", r"(a*){99999}$", r"((((a*){100}){100}){100}){100}$"):
            started = time.monotonic()
            with self.assertRaisesRegex(core.ConfigError, "exponential time"):
                core.validate_checks([{"type": "regex", "pattern": pattern}], "t")
            self.assertLess(time.monotonic() - started, limit, pattern)
        # How slow these are depends on the Python version; whichever it is, validation must end in time.
        for pattern in (r"(?:(?=a)|(?=a)){100}b", r"(?:(?=a)|(?=a))*b", r"((a|aa){100}){100}$", r"(?=(a*){500})b"):
            started = time.monotonic()
            try:
                core.validate_checks([{"type": "regex", "pattern": pattern}], "t")
            except core.ConfigError:
                pass
            self.assertLess(time.monotonic() - started, limit, pattern)
        for pattern in (r"^INV-\d+$", r'"category":\s*"(billing|refund|bug|other)"', r"\d{4}-\d{2}-\d{2}",
                        r"(yes|no)+", r"^[A-Z][a-z]+( [A-Z][a-z]+)*$", r"^\s*\{.*\}\s*$", r"^(\d+,)*\d+$",
                        r"[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}", r"^([a-z0-9-]+\.)+[a-z]{2,}$", r"(\d{1,3}\.){3}\d{1,3}",
                        r"(a{2}){101}", r"((ab){10}){50}", r"(a|b){200}"):
            self.assertEqual(core.validate_checks([{"type": "regex", "pattern": pattern}], "t")[0]["pattern"], pattern)
        # A probe is only a sample: ^prefix(a+)+$ passes it but backtracks after its prefix. Matching itself is
        # time-limited, so such a reply fails the check instead of hanging the run, the router or the server.
        started = time.monotonic()
        failures = core.run_checks("prefix" + "a" * 30 + "!", [{"type": "regex", "pattern": r"^prefix(a+)+$"}])
        self.assertLess(time.monotonic() - started, core.REGEX_MATCH_TIMEOUT_S + 2.0)
        self.assertEqual(len(failures), 1)
        self.assertIn("did not finish", failures[0])
        self.assertEqual(core.run_checks("yes no", [{"type": "regex", "pattern": r"(yes|no)+"}]), [])  # in a subprocess
        self.assertEqual(len(core.run_checks("maybe", [{"type": "regex", "pattern": r"(yes|no)+"}])), 1)
        # Simple patterns (no repeat around a repeat, alternation, lookaround or backreference) never start a probe.
        with unittest.mock.patch.object(core.subprocess, "run", side_effect=AssertionError("probed")):
            core.validate_checks([{"type": "regex", "pattern": r'^\s*\{"category": "\w+"\}\s*$'}], "t")
            self.assertEqual(core.run_checks('{"category": "bug"}', [{"type": "regex", "pattern": r'"\w+"'}]), [])


class ValidationTest(unittest.TestCase):
    base = {"id": "a", "provider": "openai", "model": "gpt-x", "api_key_env": "OPENAI_API_KEY"}

    def test_rejects_unsafe_config(self):
        cases = [
            {**self.base, "api_key": "sk-123"},
            {**self.base, "base_url": "http://evil.example.com"},
            {**self.base, "base_url": "https://user:pw@api.example.com"},
            {**self.base, "model": "bad model; rm -rf"},
            {**self.base, "api_key_env": "lower-case"},
            {**self.base, "price_per_million": {"input": 1, "output": 2}},  # no source/date
            {**self.base, "price_per_million": {"input": float("inf"), "output": 2,
                                                "source": "x", "checked": "y"}},
            {"id": "b", "provider": "openai_compatible", "model": "m"},  # no base_url
        ]
        for case in cases:
            with self.assertRaises(core.ConfigError, msg=case):
                core.validate_candidate(case, 0)

    def test_allows_loopback_http(self):
        cand = core.validate_candidate({"id": "local", "provider": "openai_compatible", "model": "llama3",
                                        "base_url": "http://localhost:11434/"}, 0)
        self.assertEqual(cand.base_url, "http://localhost:11434")


class CostTest(unittest.TestCase):
    def test_unknown_is_not_zero(self):
        self.assertIsNone(core.compute_cost(core.Usage(100, 0, 20), None))
        self.assertIsNone(core.compute_cost(core.Usage(None, 0, None), core.Price(1, 2, None, "s", "d")))

    def test_cached_tokens_not_double_counted(self):
        p = core.Price(input=2.0, output=10.0, cached_input=0.5, source="s", checked="d")
        cost = core.compute_cost(core.Usage(uncached_input=60, cached_input=40, output=20), p)
        self.assertAlmostEqual(cost, (60 * 2 + 40 * 0.5 + 20 * 10) / 1e6)


class EndToEndTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        MockProvider.flaky_hits = 0
        MockProvider.seen_auth = []
        os.environ.update({"MF_TEST_KEY": SECRET, "MF_ANTHROPIC_KEY": SECRET, "MF_GEMINI_KEY": SECRET})

    def _config(self, url: str) -> Path:
        cfg = {
            "task": "Extract invoice id and total as JSON",
            "settings": {"max_output_tokens": 256, "temperature": 0, "timeout_s": 10},
            "pass_threshold": 0.5,
            "candidates": [
                {"id": "strong", "provider": "openai_compatible", "model": "strong", "base_url": url,
                 "api_key_env": "MF_TEST_KEY", "price_per_million": price(5, 20, 1)},
                {"id": "cheap", "provider": "openai_compatible", "model": "cheap", "base_url": url,
                 "api_key_env": "MF_TEST_KEY", "price_per_million": price(0.1, 0.4)},
                {"id": "claude", "provider": "anthropic", "model": "claude-test", "base_url": url,
                 "api_key_env": "MF_ANTHROPIC_KEY", "price_per_million": None},
                {"id": "gem", "provider": "gemini", "model": "gemini-test", "base_url": url,
                 "api_key_env": "MF_GEMINI_KEY", "price_per_million": price(1, 4)},
            ],
            "examples": [
                {"id": "easy", "input": "easy invoice", "tags": ["extraction", "easy"], "checks": [
                    {"type": "json_keys", "keys": ["invoice", "total"]}, {"type": "contains", "value": "INV-1"}]},
                {"id": "hard", "input": "hard invoice", "tags": ["extraction"], "checks": [
                    {"type": "json_keys", "keys": ["invoice", "total"]}]},
            ],
        }
        path = self.tmp / "config.json"
        path.write_text(json.dumps(cfg))
        return path

    def test_eval_route_and_router(self):
        with MockServer() as srv:
            cfg = self._config(srv.url)
            out = self.tmp / "results"
            self.assertEqual(run_quiet(evalmod.main, [str(cfg), "--out", str(out)]), 0)
            results = json.loads((out / "results.json").read_text(encoding="utf-8"))
            rows = {r["id"]: r for r in results["summary"]}
            self.assertEqual(rows["cheap"]["pass_rate"], 0.5)
            self.assertEqual(rows["strong"]["pass_rate"], 1.0)
            self.assertEqual(results["recommendation"]["cheapest_passing"], "cheap")
            self.assertTrue(results["pass_threshold_set"])  # the config sets pass_threshold 0.5
            self.assertIsNone(rows["cheap"]["latency_bounds_ms"])  # nothing errored, so no range is needed
            self.assertIn("claude", results["recommendation"]["passing_unknown_cost"])
            self.assertIsNone(rows["claude"]["total_cost_usd"])
            # Gemini thinking tokens are billed as output: (100*1 + 50*4)/1e6 per call.
            gem = [r for r in results["records"] if r["candidate"] == "gem"][0]
            self.assertEqual(gem["output_tokens"], 50)
            self.assertAlmostEqual(gem["cost_usd"], 300 / 1e6)
            # Cached tokens split out for the strong model.
            strong = [r for r in results["records"] if r["candidate"] == "strong"][0]
            self.assertEqual((strong["uncached_input_tokens"], strong["cached_input_tokens"]), (60, 40))
            # Anthropic thinking blocks are excluded from text.
            claude = [r for r in results["records"] if r["candidate"] == "claude"][0]
            self.assertEqual(claude["output"], GOOD)
            # Secrets never written to disk.
            for name in ("results.json", "summary.md"):
                self.assertNotIn(SECRET, (out / name).read_text(encoding="utf-8"))
            summary_md = (out / "summary.md").read_text(encoding="utf-8")
            self.assertIn("Cheapest eligible candidate", summary_md)
            # Default eligibility = the classic pass_threshold, so verdicts match meets_threshold.
            self.assertEqual(results["eligibility_rules"], {"min_pass_rate": 0.5})
            self.assertTrue(all((r["eligibility"]["status"] == "eligible") == r["meets_threshold"]
                                for r in results["summary"]))
            # Stricter rules re-applied to the same results: per-tag rule drops 'cheap', require cost makes
            # 'claude' unknown (not eligible), and routing follows the same verdicts.
            strict = {"min_pass_rate": 0.5, "min_tag_pass_rate": {"extraction": 0.9}, "require": ["cost"]}
            verdicts = core.apply_eligibility(results, core.validate_eligibility(strict))
            self.assertEqual({k: v["status"] for k, v in verdicts.items()},
                             {"strong": "eligible", "cheap": "ineligible", "claude": "unknown", "gem": "eligible"})
            self.assertEqual(routemod.build_routing(results, eligibility=strict)[0]["chain"][0]["id"], "gem")

            # Results schema v2: example list with tags and fingerprints, per-example evidence per model.
            self.assertEqual((results["schema"], results["schema_version"], results["repeats"]),
                             ("model-finder-eval/2", 2, 1))
            self.assertEqual([(e["id"], e["tags"]) for e in results["examples"]],
                             [("easy", ["easy", "extraction"]), ("hard", ["extraction"])])
            self.assertTrue(all(re.fullmatch(r"sha256:[0-9a-f]{64}", e["fingerprint"]) for e in results["examples"]))
            ev = rows["cheap"]["evidence"]
            self.assertEqual(ev["per_example"], {"easy": "pass", "hard": "fail"})
            self.assertEqual((ev["unique_examples"], ev["completed_attempts"], ev["example_pass_rate"]), (2, 2, 0.5))
            self.assertEqual(ev["by_tag"]["extraction"]["example_pass_rate"], 0.5)
            self.assertEqual(ev["by_tag"]["easy"]["statuses"]["pass"], 1)
            self.assertEqual(rows["claude"]["evidence"]["missing_measurements"]["cost"], 2)
            self.assertEqual(rows["cheap"]["cost_per_pass_basis"], "passing attempts")
            self.assertIn("## Coverage and evidence", summary_md)
            self.assertIn("2 unique examples, 1 configured repeat, 2 completed attempts", summary_md)
            self.assertIn("| extraction | 2 |", summary_md)

            # Evidence report on a real v2 run: per-tag figures, gaps and verdicts match the stored rows.
            report = core.evidence_report(results)
            self.assertEqual((report["schema_version"], report["unique_examples"], report["configured_repeats"]), (2, 2, 1))
            self.assertEqual(report["tags"], ["easy", "extraction"])
            self.assertEqual(report["fingerprints"], "2 of 2 examples")
            self.assertFalse(any("smoke test" in n for n in report["notes"]))  # counts shown, no size cutoff
            by_id = {c["id"]: c for c in report["candidates"]}
            self.assertEqual(by_id["cheap"]["by_tag"]["extraction"]["example_pass_rate"], 0.5)
            self.assertEqual(by_id["claude"]["evidence_gaps"], "missing cost on 2 attempts")
            self.assertEqual({k: v["eligibility"]["status"] for k, v in by_id.items()},
                             {r["id"]: r["eligibility"]["status"] for r in results["summary"]})
            self.assertEqual(core.evidence_report(results, {"require": ["cost"]}, ["claude"])["candidates"][0]
                             ["eligibility"]["status"], "unknown")
            with self.assertRaises(core.ConfigError):
                core.evidence_report(results, None, ["missing-id"])
            # Records stripped but per-model evidence kept: example rules still get known verdicts, and the note
            # says where the figures come from instead of calling them unknown.
            no_records = dict(results, records=[])
            kept = core.evidence_report(no_records, {"min_example_pass_rate": 0.5})
            self.assertTrue(any("come from the evidence stored" in n for n in kept["notes"]))
            self.assertFalse(any("are unknown" in n for n in kept["notes"]))
            self.assertEqual({c["id"]: c["eligibility"]["status"] for c in kept["candidates"]}["cheap"], "eligible")

            # All-untagged run: the "untagged" group survives in the report (and its markdown).
            plain = dict(results, examples=[dict(e, tags=[]) for e in results["examples"]],
                         summary=[dict(r, evidence=core.example_evidence(results["records"], r["id"],
                                                                         [{"id": "easy", "tags": []}, {"id": "hard", "tags": []}], 1))
                                  for r in results["summary"]])
            plain_report = core.evidence_report(plain)
            self.assertEqual((plain_report["tags"], plain_report["untagged_examples"]), ([], 2))
            self.assertEqual(plain_report["candidates"][0]["by_tag"]["untagged"]["unique_examples"], 2)

            # Version 1 files still load: routing from a v1-labelled copy gives the same chain.
            v1 = dict(results, schema="model-finder-eval/1")
            for key in ("schema_version", "examples", "repeats"):
                v1.pop(key)
            self.assertEqual(routemod.build_routing(v1)[0]["chain"], routemod.build_routing(results)[0]["chain"])
            self.assertEqual(core.results_examples(v1),
                             [{"id": "easy", "tags": [], "fingerprint": None, "tags_known": False},
                              {"id": "hard", "tags": [], "fingerprint": None, "tags_known": False}])

            guards = self.tmp / "guards.json"
            guards.write_text(json.dumps({"checks": [{"type": "json_keys", "keys": ["invoice", "total"]}]}))
            rdir = self.tmp / "routing"
            self.assertEqual(run_quiet(routemod.main, ["--results", str(out / "results.json"),
                                                       "--out", str(rdir), "--guards", str(guards)]), 0)
            routing = json.loads((rdir / "routing.json").read_text(encoding="utf-8"))
            self.assertEqual([c["id"] for c in routing["chain"]], ["cheap", "gem"])  # strong is dominated by gem
            self.assertTrue(any("strong" in n for n in routing["notes"]))
            yaml_text = (rdir / "litellm.config.yaml").read_text(encoding="utf-8")
            self.assertIn('fallbacks: [{"cheap": ["gem"]}]', yaml_text)
            self.assertIn('api_key: "os.environ/MF_TEST_KEY"', yaml_text)
            self.assertNotIn(SECRET, yaml_text + json.dumps(routing))

            router = _load("router", rdir / "router.py")
            plan = router.load_routing(str(rdir / "routing.json"))
            easy = router.route("easy invoice", plan)
            self.assertTrue(easy["ok"])
            self.assertEqual((easy["model_id"], easy["escalated"]), ("cheap", False))
            hard = router.route("hard invoice", plan)
            self.assertTrue(hard["ok"])
            self.assertEqual(hard["model_id"], "gem")
            self.assertTrue(hard["escalated"])
            self.assertIn("not valid JSON", hard["attempts"][0]["reason"])

    def test_retirement_rule_end_to_end(self):
        with MockServer() as srv:
            cfg = json.loads(self._config(srv.url).read_text(encoding="utf-8"))
            cfg["candidates"] = cfg["candidates"][:2]
            lc = lambda day: {"retires_on": day, "source": "https://example.com/deprecations", "checked": "2026-12-01"}
            cfg["candidates"][0]["lifecycle"] = lc("2099-01-01")   # strong: far away
            cfg["candidates"][1]["lifecycle"] = lc("2000-01-01")   # cheap: already retired
            cfg["eligibility"] = {"min_pass_rate": 0.5, "min_days_before_retirement": 90}
            path = self.tmp / "retire.json"
            path.write_text(json.dumps(cfg))
            out = self.tmp / "retire"
            self.assertEqual(run_quiet(evalmod.main, [str(path), "--out", str(out)]), 0)
            results = json.loads((out / "results.json").read_text(encoding="utf-8"))
            rows = {r["id"]: r for r in results["summary"]}
            self.assertEqual(rows["strong"]["lifecycle"]["retires_on"], "2099-01-01")
            self.assertEqual({k: r["eligibility"]["status"] for k, r in rows.items()},
                             {"strong": "eligible", "cheap": "ineligible"})
            self.assertEqual(results["recommendation"]["cheapest_passing"], "strong")
            # The run's date is recorded as judged_on, apart from as_of (which only the user sets).
            stamped = results["eligibility_rules"]["judged_on"]
            self.assertEqual(stamped, results["started_utc"][:10])
            self.assertNotIn("as_of", results["eligibility_rules"])
            # Re-reading the file dates the rule today, in ranking, routing and the coverage report alike.
            today = datetime.datetime.now(datetime.timezone.utc).date().isoformat()
            self.assertEqual(core.resolve_rules(results)["judged_on"], today)
            self.assertIn(f"at least 90 days before retirement (as of {stamped})", (out / "summary.md").read_text(encoding="utf-8"))
            # An explicit as_of is kept as given.
            self.assertEqual(evalmod.stamp_retirement_date({"min_days_before_retirement": 1, "as_of": "2026-01-02"},
                                                           "2026-12-16T00:00:00Z")["as_of"], "2026-01-02")
            self.assertEqual(evalmod.stamp_retirement_date({"min_pass_rate": 0.5}, "2026-12-16T00:00:00Z"),
                             {"min_pass_rate": 0.5})

    def test_rate_limited_run(self):
        with MockServer() as srv:
            cfg = json.loads(self._config(srv.url).read_text(encoding="utf-8"))
            cfg["candidates"] = cfg["candidates"][:2] + [
                {"id": "free", "provider": "openai_compatible", "model": "throttled", "base_url": srv.url,
                 "api_key_env": "MF_TEST_KEY", "price_per_million": price(0, 0)}]
            path = self.tmp / "throttled.json"
            path.write_text(json.dumps(cfg))
            out = self.tmp / "throttled"
            self.assertEqual(run_quiet(evalmod.main, [str(path), "--out", str(out)]), 0)
            results = json.loads((out / "results.json").read_text(encoding="utf-8"))
            free = {r["id"]: r for r in results["summary"]}["free"]
            self.assertEqual((free["calls"], free["rate_limited"], free["errors"], free["passed"]), (2, 2, 0, 0))
            self.assertIsNone(free["total_cost_usd"])
            self.assertEqual(free["evidence"]["rate_limited_attempts"], 2)
            self.assertEqual(free["evidence"]["incomplete_attempts"], 2)
            self.assertEqual(free["eligibility"]["status"], "unknown")  # never "ineligible" for quota alone
            self.assertNotEqual(results["recommendation"]["cheapest_passing"], "free")
            self.assertEqual({r.get("error_kind") for r in results["records"] if r["candidate"] == "free"},
                             {core.RATE_LIMITED})
            md = (out / "summary.md").read_text(encoding="utf-8")
            self.assertIn("## Rate limits", md)
            self.assertIn("free (2 of 2 attempts)", md)
            report = core.evidence_report(results)
            entry = {c["id"]: c for c in report["candidates"]}["free"]
            self.assertEqual(entry["rate_limited_attempts"], 2)
            self.assertIn("rate-limited", entry["evidence_gaps"])

    def test_errored_attempts_store_a_latency_range(self):
        with MockServer() as srv:
            cfg = json.loads(self._config(srv.url).read_text(encoding="utf-8"))
            cfg["candidates"] = cfg["candidates"][:1] + [
                {"id": "partial", "provider": "openai_compatible", "model": "partial", "base_url": srv.url,
                 "api_key_env": "MF_TEST_KEY", "price_per_million": price(0.1, 0.4)}]
            cfg["eligibility"] = {"min_pass_rate": 0.0, "max_p95_ms": 60000, "max_median_ms": 60000}
            path = self.tmp / "partial.json"
            path.write_text(json.dumps(cfg))
            out = self.tmp / "partial"
            self.assertEqual(run_quiet(evalmod.main, [str(path), "--out", str(out)]), 0)
            results = json.loads((out / "results.json").read_text(encoding="utf-8"))
            row = {r["id"]: r for r in results["summary"]}["partial"]
            self.assertEqual(row["errors"], 1)
            ok = [r["latency_ms"] for r in results["records"] if r["candidate"] == "partial" and not r["error"]]
            self.assertEqual(row["latency_bounds_ms"]["p95"], [ok[0], None])  # the error may have taken any time
            self.assertEqual(row["p95_latency_ms"], core.percentile(ok, 0.95))
            reasons = {r["rule"]: r["outcome"] for r in row["eligibility"]["reasons"]}
            self.assertEqual((reasons["max_p95_ms"], reasons["max_median_ms"]), ("unknown", "unknown"))

    def test_retry_redirect_and_dry_run(self):
        with MockServer() as srv:
            settings = core.Settings(max_output_tokens=50, timeout_s=5)
            flaky = core.validate_candidate({"id": "f", "provider": "openai_compatible", "model": "flaky",
                                             "base_url": srv.url, "api_key_env": "MF_TEST_KEY"}, 0)
            self.assertEqual(core.call_model(flaky, "hi", settings).retries, 1)
            for model, kind in (("throttled", core.RATE_LIMITED), ("broken", "error")):
                cand = core.validate_candidate({"id": model, "provider": "openai_compatible", "model": model,
                                                "base_url": srv.url, "api_key_env": "MF_TEST_KEY"}, 0)
                with self.assertRaises(core.ModelCallError) as ctx:
                    core.call_model(cand, "hi", settings)
                self.assertEqual(ctx.exception.kind, kind)
            redir = core.validate_candidate({"id": "r", "provider": "openai_compatible", "model": "redirect",
                                             "base_url": srv.url, "api_key_env": "MF_TEST_KEY"}, 0)
            with self.assertRaises(core.ModelCallError) as ctx:
                core.call_model(redir, "hi", settings)
            self.assertIn("Refused", str(ctx.exception))
            calls_before = len(MockProvider.seen_auth)
            cfg = self._config(srv.url)
            os.environ.pop("MF_GEMINI_KEY")
            self.assertEqual(run_quiet(evalmod.main, [str(cfg), "--dry-run"]), 0)
            self.assertEqual(len(MockProvider.seen_auth), calls_before, "dry run made network calls")
            self.assertEqual(run_quiet(evalmod.main, [str(cfg), "--out", str(self.tmp / "x")]), 2)


class EvidenceTest(unittest.TestCase):
    """Results schema v2: tags, example fingerprints and per-example statuses (1.4.0 contract)."""

    def test_tags_normalised_and_validated(self):
        self.assertEqual(core.validate_tags(["b", "a-1", "b"], "ex"), ["a-1", "b"])
        self.assertEqual(core.validate_tags(None, "ex"), [])
        for bad in (["Upper"], ["has space"], ["billing\n"], ["x" * 32 + "\n"], ["x" * 33], [""], ["untagged"], "extraction", [1],
                    [f"t{i}" for i in range(9)]):
            with self.assertRaises(core.ConfigError, msg=repr(bad)):
                core.validate_tags(bad, "ex")
        self.assertEqual(len(core.validate_tags([f"t{i % 8}" for i in range(20)], "ex")), 8)  # 8 after de-dup

    def test_fingerprint_stable_and_sensitive(self):
        checks = [{"type": "contains", "value": "a", "ignore_case": False}, {"type": "max_chars", "value": 9}]
        base = core.example_fingerprint("line one\nline two", checks, ["x", "y"])
        # json.loads accepts an escaped lone surrogate; the fingerprint must not crash on it.
        lone = json.loads('"a\\ud83d b"')
        self.assertTrue(core.example_fingerprint(lone, [{"type": "contains", "value": lone, "ignore_case": False}], [])
                        .startswith("sha256:"))
        self.assertEqual(base, core.example_fingerprint("  line one\r\nline two\n", list(reversed(checks)), ["y", "x"]))
        self.assertEqual(base, core.example_fingerprint("line one\nline two", checks, ["x", "y"]))
        self.assertNotEqual(base, core.example_fingerprint("line one\nline 2", checks, ["x", "y"]))
        self.assertNotEqual(base, core.example_fingerprint("line one\nline two", checks[:1], ["x", "y"]))
        self.assertNotEqual(base, core.example_fingerprint("line one\nline two", checks, ["x"]))
        # NFC normalisation: precomposed and combining forms of "é" fingerprint the same.
        self.assertEqual(core.example_fingerprint("café", checks, []),
                         core.example_fingerprint("café", checks, []))

    def test_describe_evidence(self):
        ev = {"unique_examples": 3, "configured_repeats": None, "completed_attempts": 4, "incomplete_attempts": None,
              "errored_attempts": 1, "statuses": {"pass": 1, "fail": 1, "mixed": 1, "no_data": 0},
              "missing_measurements": {"cost": 2, "usage": 0, "latency": 1}}
        text = core.describe_evidence(ev)
        self.assertEqual(text["summary"], "3 unique examples, configured repeats unknown, 4 completed attempts. "
                                          "Examples: 1 pass, 1 mixed, 1 fail, 0 no data")
        self.assertEqual(text["gaps"], "1 errored attempt (counted as failures); missing cost on 2 attempts, "
                                       "latency on 1 attempt")
        self.assertEqual(core.describe_evidence(None)["gaps"], "")

    def test_example_status(self):
        self.assertEqual([core.example_status(o) for o in ([True, True], [False], [True, False], [])],
                         ["pass", "fail", "mixed", "no_data"])

    def test_examples_vs_attempts(self):
        def rec(ex, passed, error=None, cost=0.001):
            return {"candidate": "m", "example": ex, "passed": passed, "error": error, "cost_usd": cost,
                    "latency_ms": None if error else 10.0, "uncached_input_tokens": None if error else 5,
                    "output_tokens": None if error else 5}
        records = [rec("a", True), rec("a", True), rec("b", True), rec("b", False),
                   rec("c", False, error="timeout", cost=None), rec("c", True, cost=None),
                   rec("d", True),  # 'd' has one attempt missing: still "pass" on observed attempts
                   {"candidate": "other", "example": "a", "passed": False}]
        examples = [{"id": "a", "tags": ["x"]}, {"id": "b", "tags": ["x", "y"]}, {"id": "c", "tags": []},
                    {"id": "d", "tags": ["y"]}, {"id": "e", "tags": []}]
        ev = core.example_evidence(records, "m", examples, 2)
        self.assertEqual(ev["per_example"], {"a": "pass", "b": "mixed", "c": "mixed", "d": "pass", "e": "no_data"})
        self.assertEqual(ev["statuses"], {"pass": 2, "fail": 0, "mixed": 2, "no_data": 1})
        self.assertEqual((ev["unique_examples"], ev["configured_repeats"], ev["scheduled_attempts"],
                          ev["completed_attempts"], ev["incomplete_attempts"], ev["errored_attempts"]),
                         (5, 2, 10, 7, 3, 1))
        self.assertEqual(ev["example_pass_rate"], 2 / 5)
        self.assertEqual(ev["missing_measurements"], {"cost": 1, "usage": 0, "latency": 0})
        self.assertEqual({t: g["unique_examples"] for t, g in ev["by_tag"].items()},
                         {"untagged": 2, "x": 2, "y": 2})  # 'b' counts in x and y
        self.assertEqual(ev["by_tag"]["y"]["statuses"], {"pass": 1, "fail": 0, "mixed": 1, "no_data": 0})
        # Attempt-level evidence per tag: 'untagged' holds c (1 error, 1 unpriced) and e (no attempts).
        untagged = ev["by_tag"]["untagged"]
        self.assertEqual((untagged["scheduled_attempts"], untagged["completed_attempts"],
                          untagged["incomplete_attempts"], untagged["errored_attempts"]), (4, 2, 2, 1))
        self.assertEqual(untagged["missing_measurements"], {"cost": 1, "usage": 0, "latency": 0})
        self.assertEqual((ev["by_tag"]["y"]["completed_attempts"], ev["by_tag"]["y"]["incomplete_attempts"]), (3, 1))

    def test_rate_limited_attempts_are_not_failures(self):
        ok = {"candidate": "m", "passed": True, "error": None, "cost_usd": 0.001, "latency_ms": 10.0,
              "uncached_input_tokens": 5, "output_tokens": 5}
        limited = {"candidate": "m", "passed": False, "error": "HTTP 429: quota", "error_kind": core.RATE_LIMITED,
                   "cost_usd": None, "latency_ms": None, "uncached_input_tokens": None, "output_tokens": None}
        records = [dict(ok, example="a"), dict(limited, example="a"), dict(limited, example="b"),
                   dict(limited, example="b")]
        ev = core.example_evidence(records, "m", [{"id": "a", "tags": ["x"]}, {"id": "b", "tags": []}], 2)
        self.assertEqual(ev["per_example"], {"a": "pass", "b": "no_data"})
        self.assertEqual((ev["completed_attempts"], ev["incomplete_attempts"], ev["errored_attempts"],
                          ev["rate_limited_attempts"]), (1, 3, 0, 3))
        self.assertEqual(ev["missing_measurements"], {"cost": 0, "usage": 0, "latency": 0})
        self.assertEqual((ev["by_tag"]["x"]["rate_limited_attempts"], ev["by_tag"]["untagged"]["rate_limited_attempts"]),
                         (1, 2))
        self.assertIn("3 rate-limited attempts (HTTP 429; quality not measured, so not counted as failures)",
                      core.describe_evidence(ev)["gaps"])
        # Records without error_kind (v1 files) keep today's meaning: an error is a failure.
        legacy = core.example_evidence([dict(limited, example="a", error_kind=None)], "m", [{"id": "a", "tags": []}], 1)
        self.assertEqual((legacy["errored_attempts"], legacy["rate_limited_attempts"], legacy["per_example"]["a"]),
                         (1, 0, "fail"))

    def test_config_tags_and_fingerprints(self):
        cand = {"id": "c", "provider": "openai_compatible", "model": "m", "base_url": "http://localhost:1"}
        ex = {"id": "e", "input": "hello", "checks": [{"type": "contains", "value": "hi"}]}
        cfg = evalmod.parse_config({"settings": {"max_output_tokens": 10}, "candidates": [cand],
                                    "examples": [dict(ex, tags=["b", "a"]), dict(ex, id="f")]})
        self.assertEqual([e["tags"] for e in cfg["examples"]], [["a", "b"], []])
        self.assertNotEqual(cfg["examples"][0]["fingerprint"], cfg["examples"][1]["fingerprint"])
        with self.assertRaises(core.ConfigError):
            evalmod.parse_config({"settings": {"max_output_tokens": 10}, "candidates": [cand],
                                  "examples": [dict(ex, tags=["Bad Tag"])]})
        # A tag rule must name a tag some example carries; untagged only counts when an example has no tags.
        base = {"settings": {"max_output_tokens": 10}, "candidates": [cand]}
        both = [dict(ex, tags=["a"]), dict(ex, id="f")]
        for tag in ("a", "untagged"):
            evalmod.parse_config(dict(base, examples=both, eligibility={"min_tag_pass_rate": {tag: 0.9}}))
        # No pass-rate rule and no pass_threshold: rejected, neither floorless nor a hidden 100% floor.
        with self.assertRaisesRegex(core.ConfigError, "set pass_threshold in the eval config"):
            evalmod.parse_config(dict(base, examples=both, eligibility={"max_p95_ms": 2000}))
        with self.assertRaises(core.ConfigError):
            evalmod.parse_config(dict(base, examples=both, eligibility={"require": ["latency"]}))
        self.assertFalse(evalmod.parse_config(dict(base, examples=both))["pass_threshold_set"])
        # Ranking and routing keep those stored rules as they are, even though results carry pass_threshold 1.0.
        saved = {"schema": "model-finder-eval/1", "pass_threshold": 1.0, "eligibility_rules": {"max_p95_ms": 2000},
                 "summary": [{"id": "m", "pass_rate": 0.99, "passed": 99, "calls": 100, "p95_latency_ms": 900.0,
                              "median_latency_ms": 500.0}]}
        ranked = core.with_eligibility(saved, None)
        self.assertEqual(ranked["summary"][0]["eligibility"]["status"], "eligible")
        self.assertEqual(ranked["eligibility_rules"], {"max_p95_ms": 2000.0})
        self.assertEqual(core.evidence_report(saved)["candidates"][0]["eligibility"]["status"], "eligible")
        explicit = evalmod.parse_config(dict(base, examples=both, pass_threshold=0.8, eligibility={"max_p95_ms": 2000}))
        self.assertEqual(explicit["eligibility"], {"min_pass_rate": 0.8, "max_p95_ms": 2000.0})
        for examples, tag in ((both, "typo"), ([dict(ex, tags=["a"])], "untagged")):
            with self.assertRaises(core.ConfigError, msg=tag):
                evalmod.parse_config(dict(base, examples=examples, eligibility={"min_tag_pass_rate": {tag: 0.9}}))

    def test_schema_versions(self):
        self.assertEqual(core.results_schema_version({"schema": "model-finder-eval/1"}), 1)
        self.assertEqual(core.results_schema_version({"schema": "model-finder-eval/2"}), 2)
        for bad in ({"schema": "model-finder-eval/3"}, {}, [], None, {"schema": ["x"]}, {"schema": {"a": 1}}):
            with self.assertRaises(core.ConfigError):
                core.results_schema_version(bad)


class EligibilityTest(unittest.TestCase):
    """One evaluator for ranking, routing and CI: known failure -> ineligible, missing evidence -> unknown."""

    EXAMPLES = [{"id": "a", "tags": ["x"]}, {"id": "b", "tags": ["x"]}, {"id": "c", "tags": []}]

    def evidence(self, per_example, attempts, repeats=2, incomplete=0, missing=None):
        return {"per_example": per_example, "attempts_per_example": attempts, "configured_repeats": repeats,
                "scheduled_attempts": 3 * repeats, "incomplete_attempts": incomplete,
                "statuses": {s: list(per_example.values()).count(s) for s in core.EXAMPLE_STATUSES},
                "missing_measurements": missing or {"cost": 0, "usage": 0, "latency": 0}}

    def row(self, **kw):
        base = {"id": "m", "passed": 6, "calls": 6, "pass_rate": 1.0, "cost_known": True,
                "median_latency_ms": 100.0, "p95_latency_ms": 300.0}
        return {**base, **kw}

    def verdict(self, rules, row=None, evidence=None):
        ev = evidence or self.evidence({"a": "pass", "b": "pass", "c": "pass"}, {"a": 2, "b": 2, "c": 2})
        return core.evaluate_eligibility(row or self.row(), core.validate_eligibility(rules), ev, self.EXAMPLES)

    def test_rate_limited_attempts_make_verdict_unknown(self):
        # 2 of 6 attempts rate-limited, all 4 scored attempts passed: quota could still hide failures.
        ev = dict(self.evidence({"a": "pass", "b": "pass", "c": "no_data"}, {"a": 2, "b": 2, "c": 0},
                                incomplete=2), rate_limited_attempts=2)
        verdict = self.verdict({"min_pass_rate": 0.9}, row=self.row(passed=4, calls=6, pass_rate=1.0,
                                                                      rate_limited=2), evidence=ev)
        self.assertEqual(verdict["status"], "unknown")
        self.assertIn("between 66.7% and 100%", verdict["reasons"][0]["detail"])

    def test_rules_validated(self):
        self.assertEqual(core.validate_eligibility({"require": ["latency", "cost", "cost"], "min_pass_rate": 1}),
                         {"min_pass_rate": 1.0, "require": ["cost", "latency"]})
        for bad in ({}, {"min_pass_rate": 1.5}, {"max_p95_ms": 0}, {"require": ["speed"]}, {"typo": 1},
                    {"min_tag_pass_rate": {"Bad Tag": 0.9}}, {"min_tag_pass_rate": {}}, [], None):
            with self.assertRaises(core.ConfigError, msg=repr(bad)):
                core.validate_eligibility(bad)
        self.assertEqual(core.validate_eligibility({"min_tag_pass_rate": {"untagged": 0.5}})["min_tag_pass_rate"],
                         {"untagged": 0.5})

    def test_eligible_ineligible_and_reasons(self):
        ok = self.verdict({"min_pass_rate": 0.9, "max_p95_ms": 500, "require": ["cost", "latency"]})
        self.assertEqual(ok["status"], "eligible")
        self.assertEqual([r["outcome"] for r in ok["reasons"]], ["pass"] * 4)
        slow = self.verdict({"min_pass_rate": 0.9, "max_p95_ms": 200})
        self.assertEqual(slow["status"], "ineligible")
        self.assertIn("p95 latency 300 ms, limit 200 ms", slow["reasons"][1]["detail"])

    def test_known_failure_beats_missing_evidence(self):
        v = self.verdict({"min_pass_rate": 0.9, "require": ["cost"]}, row=self.row(pass_rate=0.5, passed=3, cost_known=False))
        self.assertEqual(v["status"], "ineligible")
        self.assertEqual({r["outcome"] for r in v["reasons"]}, {"fail", "unknown"})

    def test_missing_evidence_is_unknown_never_eligible(self):
        self.assertEqual(self.verdict({"require": ["cost"]}, row=self.row(cost_known=False))["status"], "unknown")
        self.assertEqual(self.verdict({"max_p95_ms": 500}, row=self.row(p95_latency_ms=None))["status"], "unknown")
        gaps = self.evidence({"a": "pass", "b": "pass", "c": "pass"}, {"a": 2, "b": 2, "c": 2},
                             missing={"cost": 0, "usage": 1, "latency": 1})
        self.assertEqual(self.verdict({"max_p95_ms": 500}, evidence=gaps)["status"], "unknown")
        self.assertEqual(self.verdict({"require": ["usage"]}, evidence=gaps)["status"], "unknown")
        self.assertEqual(self.verdict({"min_tag_pass_rate": {"absent": 0.5}})["status"], "unknown")
        no_ev = core.evaluate_eligibility(self.row(), {"min_example_pass_rate": 0.5}, None, self.EXAMPLES)
        self.assertEqual(no_ev["status"], "unknown")

    def retirement(self, retires_on, days=90, as_of="2026-12-15", lifecycle=True):
        row = self.row()
        if lifecycle:
            row["lifecycle"] = {"retires_on": retires_on, "source": "https://example.com/deprecations", "checked": "2026-12-15"}
        return self.verdict({"min_days_before_retirement": days, "as_of": as_of}, row=row)

    def test_retirement_rule(self):
        far = self.retirement("2027-06-30")
        self.assertEqual(far["status"], "eligible")
        self.assertIn("retires 2027-06-30 (197 days from 2026-12-15)", far["reasons"][0]["detail"])
        soon = self.retirement("2027-02-19")
        self.assertEqual(soon["status"], "ineligible")
        self.assertEqual(self.retirement("2027-03-15")["status"], "eligible")  # exactly 90 days
        gone = self.retirement("2026-12-01")
        self.assertEqual(gone["status"], "ineligible")
        self.assertIn("retired 14 days ago", gone["reasons"][0]["detail"])

    def test_retirement_missing_date_is_unknown_and_failure_wins(self):
        self.assertEqual(self.retirement(None, lifecycle=False)["status"], "unknown")

    def test_retirement_dated_row_needs_evidence_too(self):
        # A results row is not validated when read: a date without its source and check date, or in a
        # looser format than the config accepts, is not verified and must not pass.
        src = "https://example.com/deprecations"
        for partial in ({"retires_on": "2099-01-01"}, {"retires_on": "2099-01-01", "source": src},
                        {"retires_on": "2099-01-01", "checked": "2026-12-15"},
                        {"retires_on": "20990101", "source": src, "checked": "2026-12-15"},
                        {"retires_on": "2099-01-01", "source": src, "checked": "2026-12-15", "extra": 1},
                        "2099-01-01"):
            row = dict(self.row(), lifecycle=partial)
            v = self.verdict({"min_days_before_retirement": 90, "as_of": "2026-12-15"}, row=row)
            self.assertEqual(v["status"], "unknown", partial)

    def test_retirement_none_announced_passes_when_verified(self):
        none = self.retirement(None)
        self.assertEqual(none["status"], "eligible")
        self.assertIn("no retirement announced (official page checked 2026-12-15)", none["reasons"][0]["detail"])
        # A results row is not validated, so a bare or half-filled "none announced" must not pass.
        for partial in ({"retires_on": None}, {"retires_on": None, "source": " ", "checked": "2026-12-15"},
                        {"retires_on": None, "source": "https://example.com/d"},
                        {"retires_on": None, "source": "https://example.com/d", "checked": "soon"}):
            row = dict(self.row(), lifecycle=partial)
            v = self.verdict({"min_days_before_retirement": 90, "as_of": "2026-12-15"}, row=row)
            self.assertEqual(v["status"], "unknown", partial)
        ok = {"retires_on": None, "source": "https://example.com/deprecations", "checked": "2026-12-15"}
        self.assertEqual(core.validate_lifecycle(ok, "c"), ok)
        for bad in ({"source": "https://example.com/deprecations", "checked": "2026-12-15"},  # key missing
                    {"retires_on": None, "checked": "2026-12-15"},                           # no source
                    {"retires_on": None, "source": "https://example.com/deprecations"}):     # no check date
            with self.assertRaises(core.ConfigError, msg=bad):
                core.validate_lifecycle(bad, "c")
        row = self.row(pass_rate=0.5, passed=3)
        v = self.verdict({"min_pass_rate": 0.9, "min_days_before_retirement": 30}, row=row)
        self.assertEqual(v["status"], "ineligible")
        self.assertEqual({r["outcome"] for r in v["reasons"]}, {"fail", "unknown"})

    def test_retirement_stored_rules_are_reapplied_to_saved_results(self):
        row = self.row()
        row["lifecycle"] = {"retires_on": "2027-02-19", "source": "https://example.com/d", "checked": "2026-12-15"}
        row["eligibility"] = {"status": "eligible", "reasons": []}  # saved when the model had more time left
        later = {"schema": "model-finder-eval/1", "summary": [row], "eligibility_rules": {"min_days_before_retirement": 30, "as_of": "2027-02-01"}}
        self.assertTrue(core.row_is_eligible(row))
        fresh = core.with_eligibility(later, None)
        self.assertEqual(fresh["summary"][0]["eligibility"]["status"], "ineligible")
        self.assertEqual(later["summary"][0]["eligibility"]["status"], "eligible")  # input not mutated
        self.assertEqual(fresh["eligibility_rules"]["as_of"], "2027-02-01")  # a user-set date is kept
        # A file eval_models.py wrote: judged on its run date then, judged on today's date when re-read.
        old = dict(row, lifecycle=dict(row["lifecycle"], retires_on="2021-06-01"))
        saved = {"schema": "model-finder-eval/1", "summary": [old],
                 "eligibility_rules": {"min_days_before_retirement": 30, "judged_on": "2020-01-01"}}
        today = datetime.datetime.now(datetime.timezone.utc).date().isoformat()
        reread = core.with_eligibility(saved, None)
        self.assertEqual(reread["summary"][0]["eligibility"]["status"], "ineligible")
        self.assertEqual(reread["eligibility_rules"]["judged_on"], today)
        self.assertEqual(saved["eligibility_rules"]["judged_on"], "2020-01-01")  # input not mutated
        report = core.evidence_report(saved)
        self.assertEqual(report["candidates"][0]["eligibility"]["status"], "ineligible")  # agrees with ranking
        at_run = core.evaluate_eligibility(old, saved["eligibility_rules"], None, self.EXAMPLES)
        self.assertEqual(at_run["status"], "eligible")  # what the run itself saw on its own date
        # Rules given now without as_of are judged today too, whatever judged_on they carry.
        given = core.with_eligibility(saved, {"min_pass_rate": 0.0, "min_days_before_retirement": 30, "judged_on": "2020-01-01"})
        self.assertEqual(given["summary"][0]["eligibility"]["status"], "ineligible")
        # Other stored rules are applied again too and give the same verdict as the saved one.
        plain = {"schema": "model-finder-eval/1", "summary": [row], "eligibility_rules": {"min_pass_rate": 0.5}}
        self.assertEqual(core.with_eligibility(plain, None)["summary"][0]["eligibility"]["status"], "eligible")
        # A file with no rules and no pass_threshold keeps its recorded verdicts.
        bare = {"schema": "model-finder-eval/1", "summary": [row]}
        self.assertIs(core.with_eligibility(bare, None), bare)

    def test_rule_set_must_check_something(self):
        for empty in ({"require": []},):
            with self.assertRaises(core.ConfigError, msg=repr(empty)):
                core.validate_eligibility(empty)
        self.assertEqual(core.validate_eligibility({"min_pass_rate": 0.9, "require": []}),
                         {"min_pass_rate": 0.9, "require": []})

    def v2_without_verdicts(self):
        # Two scheduled repeats, one completed and passing; saved before verdicts were stored.
        rec = {"candidate": "m", "example": "a", "passed": True, "cost_usd": 0.001, "uncached_input_tokens": 5,
               "output_tokens": 5, "latency_ms": 100.0}
        ev = core.example_evidence([rec], "m", [{"id": "a", "tags": [], "fingerprint": "f"}], 2)
        self.assertEqual((ev["scheduled_attempts"], ev["completed_attempts"]), (2, 1))
        row = self.row(passed=1, calls=1, pass_rate=1.0, meets_threshold=True, evidence=ev)
        return {"schema": "model-finder-eval/2", "schema_version": 2, "repeats": 2, "pass_threshold": 1.0,
                "examples": [{"id": "a", "tags": [], "fingerprint": "f"}], "summary": [row]}

    def test_ranking_and_evidence_report_agree_without_stored_verdicts(self):
        results = self.v2_without_verdicts()
        self.assertTrue(core.row_is_eligible(results["summary"][0]))  # the recorded meets_threshold alone
        ranked = core.with_eligibility(results, None)["summary"][0]
        report = core.evidence_report(results)["candidates"][0]["eligibility"]
        self.assertEqual(ranked["eligibility"]["status"], "unknown")
        self.assertEqual(report["status"], "unknown")
        self.assertFalse(core.row_is_eligible(ranked))


    def test_v1_tag_rules_are_unknown(self):
        # Version 1 files record no tags: an empty list there is "not recorded", never "untagged".
        rec = {"candidate": "m", "example": "e1", "passed": False, "error": None, "cost_usd": 0.1, "latency_ms": 5.0,
               "uncached_input_tokens": 1, "output_tokens": 1}
        v1 = {"schema": "model-finder-eval/1", "pass_threshold": 0.0, "pass_threshold_set": True, "records": [rec],
              "summary": [{"id": "m", "pass_rate": 0.0, "passed": 0, "calls": 1, "cost_known": True}]}
        self.assertFalse(core.results_examples(v1)[0]["tags_known"])
        verdict = core.apply_eligibility(v1, {"min_tag_pass_rate": {"untagged": 0.5}})["m"]
        tag_reason = {r["rule"]: r for r in verdict["reasons"]}["min_tag_pass_rate.untagged"]
        self.assertEqual(tag_reason["outcome"], "unknown")
        self.assertIn("version 1", tag_reason["detail"])
        # The evidence report agrees: no "untagged" group or count for a file that records no tags.
        report = core.evidence_report(v1)
        self.assertIsNone(report["untagged_examples"])
        self.assertNotIn("untagged", report["candidates"][0].get("by_tag") or {})

    def test_unverified_lifecycle_from_results_is_unknown(self):
        # Rows read from any results.json are not validated: a lifecycle without source and checked never passes.
        for lc in ({"retires_on": None}, {"retires_on": None, "source": "https://x/d"},
                   {"retires_on": "2099-01-01"}, {"retires_on": None, "source": " ", "checked": "2026-12-15"}):
            row = self.row(); row["lifecycle"] = lc
            v = self.verdict({"min_days_before_retirement": 30, "as_of": "2026-12-15"}, row=row)
            self.assertEqual(v["status"], "unknown", lc)
        row = self.row(); row["lifecycle"] = {"retires_on": None, "source": "https://x/d", "checked": "2026-12-15"}
        ok = self.verdict({"min_days_before_retirement": 30, "as_of": "2026-12-15"}, row=row)
        self.assertEqual(ok["status"], "eligible")
        self.assertIn("checked 2026-12-15", ok["reasons"][0]["detail"])

    def test_lifecycle_source_must_be_a_nonempty_string(self):
        base = {"id": "m", "provider": "openai_compatible", "model": "x", "base_url": "http://localhost:1/v1"}
        for bad in (None, "", "   ", 5, ["u"]):
            lc = {"retires_on": "2027-02-19", "source": bad, "checked": "2026-12-15"}
            with self.assertRaises(core.ConfigError, msg=repr(bad)):
                core.validate_candidate({**base, "lifecycle": lc}, 0)
        lc = {"retires_on": "2027-02-19", "source": "  https://example.com/d ", "checked": "2026-12-15"}
        self.assertEqual(core.validate_candidate({**base, "lifecycle": lc}, 0).lifecycle["source"], "https://example.com/d")

    def test_retirement_validation(self):
        self.assertEqual(core.validate_eligibility({"min_days_before_retirement": 90, "as_of": "2026-12-15"}),
                         {"min_days_before_retirement": 90, "as_of": "2026-12-15"})
        for bad in ({"min_days_before_retirement": -1}, {"min_days_before_retirement": 1.5},
                    {"min_days_before_retirement": True}, {"min_days_before_retirement": 30, "as_of": "15/12/2026"},
                    {"min_days_before_retirement": 30, "as_of": "2026-02-30"}, {"as_of": "2026-12-15"}):
            with self.assertRaises(core.ConfigError, msg=repr(bad)):
                core.validate_eligibility(bad)
        good = {"id": "m", "provider": "openai_compatible", "model": "x", "base_url": "http://localhost:1/v1",
                "lifecycle": {"retires_on": "2027-02-19", "source": "https://example.com/d", "checked": "2026-12-15"}}
        self.assertEqual(core.validate_candidate(good, 0).lifecycle["retires_on"], "2027-02-19")
        for bad_lc in ({"retires_on": "2027-02-19", "checked": "2026-12-15"}, {"retires_on": "soon", "source": "u", "checked": "2026-12-15"},
                       {"retires_on": "2027-02-19", "source": "u", "checked": "2026-12-15", "extra": 1}, "2027-02-19"):
            with self.assertRaises(core.ConfigError, msg=repr(bad_lc)):
                core.validate_candidate({**good, "lifecycle": bad_lc}, 0)
        self.assertIsNone(core.validate_candidate({k: v for k, v in good.items() if k != "lifecycle"}, 0).lifecycle)

    def test_incomplete_attempts_bound_the_rates(self):
        # 'c' has 1 of 2 repeats done and passed: it may still fail, so 2/3 sure, up to 3/3.
        ev = self.evidence({"a": "pass", "b": "pass", "c": "pass"}, {"a": 2, "b": 2, "c": 1}, incomplete=1)
        self.assertEqual(self.verdict({"min_example_pass_rate": 0.6}, evidence=ev)["status"], "eligible")
        self.assertEqual(self.verdict({"min_example_pass_rate": 0.9}, evidence=ev)["status"], "unknown")
        ev_fail = self.evidence({"a": "fail", "b": "fail", "c": "no_data"}, {"a": 2, "b": 2, "c": 0}, incomplete=2)
        self.assertEqual(self.verdict({"min_example_pass_rate": 0.5}, evidence=ev_fail)["status"], "ineligible")
        # Attempt rate: 5 passed of 6 scheduled, 1 not completed -> between 5/6 and 6/6.
        row = self.row(passed=5, calls=5, pass_rate=1.0)
        self.assertEqual(self.verdict({"min_pass_rate": 0.9}, row=row, evidence=ev)["status"], "unknown")
        self.assertEqual(self.verdict({"min_pass_rate": 0.8}, row=row, evidence=ev)["status"], "eligible")
        self.assertEqual(self.verdict({"require": ["complete"]}, evidence=ev)["status"], "unknown")
        # Latency limits wait for every scheduled attempt: a 10 ms p95 from 1 of 2 repeats proves nothing yet.
        self.assertEqual(self.verdict({"max_p95_ms": 500}, row=self.row(p95_latency_ms=10.0), evidence=ev)["status"],
                         "unknown")

    def test_all_errored_attempts_do_not_satisfy_usage(self):
        ev = dict(self.evidence({"a": "fail", "b": "fail", "c": "fail"}, {"a": 2, "b": 2, "c": 2}),
                  completed_attempts=6, errored_attempts=6)
        self.assertEqual(self.verdict({"require": ["usage"]}, evidence=ev)["status"], "unknown")
        ok = dict(self.evidence({"a": "pass", "b": "pass", "c": "pass"}, {"a": 2, "b": 2, "c": 2}),
                  completed_attempts=6, errored_attempts=0)
        self.assertEqual(self.verdict({"require": ["usage"]}, evidence=ok)["status"], "eligible")

    def test_tag_rules_use_example_pass_rate(self):
        ev = self.evidence({"a": "pass", "b": "mixed", "c": "pass"}, {"a": 2, "b": 2, "c": 2})
        self.assertEqual(self.verdict({"min_tag_pass_rate": {"x": 0.5}}, evidence=ev)["status"], "eligible")
        self.assertEqual(self.verdict({"min_tag_pass_rate": {"x": 0.6}}, evidence=ev)["status"], "ineligible")
        self.assertEqual(self.verdict({"min_tag_pass_rate": {"untagged": 1.0}}, evidence=ev)["status"], "eligible")

    def test_v1_results_without_records(self):
        results = {"schema": "model-finder-eval/1", "pass_threshold": 0.8, "pass_threshold_set": True,
                   "summary": [{"id": "m", "pass_rate": 0.9, "passed": 9, "meets_threshold": True, "cost_known": True}]}
        self.assertEqual(core.apply_eligibility(results)["m"]["status"], "eligible")
        tagged = core.apply_eligibility(results, core.validate_eligibility({"min_example_pass_rate": 0.5}))
        self.assertEqual(tagged["m"]["status"], "unknown")
        # v1 records without configured repeats: completeness cannot be established, so "complete" is unknown.
        with_records = dict(results, records=[{"candidate": "m", "example": "e1", "passed": True, "error": None,
                                               "cost_usd": 0.1, "latency_ms": 5.0, "uncached_input_tokens": 1,
                                               "output_tokens": 1}])
        complete = core.apply_eligibility(with_records, core.validate_eligibility({"require": ["complete"]}))["m"]
        self.assertEqual(complete["status"], "unknown")
        reasons = {r["rule"]: r for r in complete["reasons"]}
        self.assertIn("configured repeats unknown", reasons["require.complete"]["detail"])
        self.assertEqual(reasons["min_pass_rate"]["outcome"], "pass")  # the run's pass_threshold stays a floor

    def test_rules_without_a_pass_rate_keep_the_threshold_floor(self):
        rules = core.validate_eligibility({"max_p95_ms": 2000}, pass_threshold=0.9)
        self.assertEqual(rules, {"min_pass_rate": 0.9, "max_p95_ms": 2000.0})
        self.assertEqual(core.validate_eligibility({"require": []}, pass_threshold=0.9), {"min_pass_rate": 0.9, "require": []})
        own = {"min_example_pass_rate": 0.8, "max_p95_ms": 2000}
        self.assertNotIn("min_pass_rate", core.validate_eligibility(own, pass_threshold=0.9))
        failing = self.row(passed=0, pass_rate=0.0)
        v = core.evaluate_eligibility(failing, rules, self.evidence({"a": "fail", "b": "fail", "c": "fail"},
                                                                    {"a": 2, "b": 2, "c": 2}), self.EXAMPLES)
        self.assertEqual(v["status"], "ineligible")
        # Re-ranking a results file with rules that omit a pass rate keeps the run's pass_threshold if it set one,
        # and refuses otherwise (no hidden 1.0 floor, no floorless rules).
        results = {"schema": "model-finder-eval/1", "pass_threshold": 0.8, "pass_threshold_set": True,
                   "summary": [{"id": "m", "pass_rate": 0.0, "passed": 0, "calls": 4, "p95_latency_ms": 10.0,
                                "median_latency_ms": 5.0}]}
        self.assertEqual(core.apply_eligibility(results, {"max_p95_ms": 2000})["m"]["status"], "ineligible")
        legacy = {k: v for k, v in results.items() if k != "pass_threshold_set"}  # older file, 0.8 set by hand
        self.assertEqual(core.apply_eligibility(legacy, {"max_p95_ms": 2000})["m"]["status"], "ineligible")
        with self.assertRaises(core.ConfigError):  # older file at the 1.0 default: no floor to keep
            core.apply_eligibility(dict(legacy, pass_threshold=1.0), {"max_p95_ms": 2000})
        unset = dict(results, pass_threshold=1.0, pass_threshold_set=False)
        with self.assertRaisesRegex(core.ConfigError, "record no pass_threshold set by their config"):
            core.apply_eligibility(unset, {"max_p95_ms": 2000})
        self.assertEqual(core.apply_eligibility(unset, {"min_pass_rate": 0.0, "max_p95_ms": 2000})["m"]["status"], "eligible")

    def test_errored_attempts_bound_latency(self):
        ev = self.evidence({"a": "pass", "b": "pass", "c": "mixed"}, {"a": 2, "b": 2, "c": 2})
        ev["errored_attempts"] = 1  # e.g. a 60 s timeout, which has no latency
        # Without a stored range the limit cannot be judged.
        v = self.verdict({"max_p95_ms": 500}, row=self.row(errors=1), evidence=ev)
        self.assertEqual(v["status"], "unknown")
        self.assertIn("errored attempts", v["reasons"][0]["detail"])
        # 99 fast successes and one error: p95 stays within the limit whatever the error took.
        fast = core.latency_bounds([100.0] * 99, 1)
        self.assertEqual(fast["p95"], [100.0, 100.0])
        ok = self.verdict({"max_p95_ms": 500}, row=self.row(errors=1, latency_bounds_ms=fast), evidence=ev)
        self.assertEqual(ok["status"], "eligible")
        # Already too slow even if the error took 0 ms: a real failure, not unknown.
        slow = core.latency_bounds([3000.0] * 9, 1)
        bad = self.verdict({"max_p95_ms": 500}, row=self.row(errors=1, p95_latency_ms=3000.0, latency_bounds_ms=slow),
                           evidence=ev)
        self.assertEqual(bad["status"], "ineligible")
        # 8% errors (timeouts) can push p95 past the limit: unknown, never a pass.
        mixed = core.latency_bounds([100.0] * 92, 8)
        self.assertIsNone(mixed["p95"][1])
        maybe = self.verdict({"max_p95_ms": 500}, row=self.row(errors=8, latency_bounds_ms=mixed), evidence=ev)
        self.assertEqual(maybe["status"], "unknown")
        self.assertIn("unbounded", maybe["reasons"][0]["detail"])
        self.assertIsNone(core.latency_bounds([100.0], 0))
        # Median uses its own key: 5 successes at 50 ms plus 5 errors give [25, unbounded] (statistics.median).
        med = core.latency_bounds([50.0] * 5, 5)
        self.assertEqual(med["median"], [25.0, None])
        five = self.evidence({"a": "pass", "b": "mixed", "c": "mixed"}, {"a": 2, "b": 2, "c": 2})
        five["errored_attempts"] = 5
        fast_row = self.row(errors=5, median_latency_ms=50.0, latency_bounds_ms=med)
        self.assertEqual(self.verdict({"max_median_ms": 20}, row=fast_row, evidence=five)["status"], "ineligible")
        self.assertEqual(self.verdict({"max_median_ms": 200}, row=fast_row, evidence=five)["status"], "unknown")
        # A malformed range from a hand-edited results.json is "no range", never a crash.
        for bad in ({"p95": [None, 1.0]}, {"p95": [1.0]}, {"p95": "x"}, [1, 2], {"p95": [5.0, 1.0]}, {"p95": [True, 2.0]}):
            v = self.verdict({"max_p95_ms": 500}, row=self.row(errors=1, latency_bounds_ms=bad), evidence=ev)
            self.assertEqual(v["status"], "unknown", bad)


class RankingTest(unittest.TestCase):
    def test_ranks_by_cost_per_pass_not_total(self):
        # 'flaky' spends less in total but passes far less often, so each accepted result costs more.
        rows = [
            {"id": "flaky", "meets_threshold": True, "cost_known": True, "pass_rate": 0.5,
             "total_cost_usd": 0.010, "cost_per_pass_usd": 0.010 / 5},
            {"id": "solid", "meets_threshold": True, "cost_known": True, "pass_rate": 1.0,
             "total_cost_usd": 0.015, "cost_per_pass_usd": 0.015 / 10},
        ]
        self.assertEqual(evalmod.recommend(rows)["cheapest_passing"], "solid")
        chain, dropped = routemod.build_chain({"summary": rows}, None, False)
        # solid is cheaper per pass AND more reliable, so flaky is dominated and dropped.
        self.assertEqual((chain, dropped), (["solid"], ["flaky"]))

    def test_cascade_keeps_cheap_then_more_reliable(self):
        rows = [
            {"id": "big", "meets_threshold": True, "cost_known": True, "pass_rate": 1.0,
             "total_cost_usd": 0.10, "cost_per_pass_usd": 0.01},
            {"id": "small", "meets_threshold": True, "cost_known": True, "pass_rate": 0.8,
             "total_cost_usd": 0.008, "cost_per_pass_usd": 0.001},
        ]
        self.assertEqual(routemod.build_chain({"summary": rows}, None, False), (["small", "big"], []))

    def test_eligible_without_a_passing_attempt_has_no_cost_rank(self):
        # Rules with min_pass_rate 0 can make a model eligible with no pass: it has no cost per pass to rank by.
        ok = {"status": "eligible", "reasons": []}
        rows = [
            {"id": "never", "eligibility": ok, "cost_known": True, "pass_rate": 0.0, "total_cost_usd": 0.001,
             "cost_per_pass_usd": None},
            {"id": "works", "eligibility": ok, "cost_known": True, "pass_rate": 0.9, "total_cost_usd": 0.09,
             "cost_per_pass_usd": 0.01},
        ]
        rec = evalmod.recommend(rows)
        self.assertEqual(rec["cheapest_passing"], "works")
        self.assertEqual(rec["passing_unknown_cost"], ["never"])
        self.assertEqual(routemod.build_chain({"summary": rows}, None, False), (["works"], []))
        self.assertEqual(routemod.build_chain({"summary": rows}, None, True), (["works", "never"], []))

    def test_null_eligibility_file_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "results.json").write_text(json.dumps({"schema": "model-finder-eval/2", "summary": []}))
            (tmp / "rules.json").write_text("null")
            err = io.StringIO()
            with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
                code = routemod.main(["--results", str(tmp / "results.json"), "--out", str(tmp / "out"),
                                      "--eligibility", str(tmp / "rules.json")])
            self.assertEqual(code, 2)
            self.assertIn("not null", err.getvalue())  # rejected before the results are read
            self.assertFalse((tmp / "out" / "routing.json").exists())


def _valid_aadhaar() -> str:
    base = "23456789012"
    return next(base + d for d in "0123456789" if core.verhoeff_valid(base + d))


AADHAAR = _valid_aadhaar()
PERSONAL_TEXT = (f"Customer Raj, Aadhaar {AADHAAR[:4]} {AADHAAR[4:8]} {AADHAAR[8:]}, PAN ABCPE1234F, "
                 "card 4111 1111 1111 1111, raj.k@example.co.in, UPI raj.k@okaxis, mobile +91 98765 43210")
PERSONAL_VALUES = [AADHAAR[:4] + " " + AADHAAR[4:8], "ABCPE1234F", "4111 1111", "raj.k@example.co.in",
                   "raj.k@okaxis", "98765 43210"]


class SensitiveDataTest(unittest.TestCase):
    def test_detects_each_category_once(self):
        found = core.detect_sensitive(PERSONAL_TEXT)
        self.assertEqual(found, {"aadhaar": 1, "pan": 1, "payment_card": 1, "email": 1,
                                 "upi_id": 1, "indian_mobile": 1})
        self.assertEqual(core.detect_sensitive("key sk-ant-" + "x" * 30 + " and AKIAABCDEFGHIJKLMNOP"),
                         {"secret": 2})

    def test_checksums_reduce_false_positives(self):
        bad_aadhaar = AADHAAR[:11] + str((int(AADHAAR[11]) + 1) % 10)
        for text in (f"ref {bad_aadhaar}", "ref 4111 1111 1111 1112", "Invoice INV-1042 total 1,250.00",
                     "order 1234567890", "version 2.5.1", "date 2026-03-03"):
            self.assertEqual(core.detect_sensitive(text), {}, text)

    def test_punctuation_next_to_a_value_does_not_hide_it(self):
        # A full stop after a card, Aadhaar or UPI ID used to hide it (reported by ANG skills on 1.4.0).
        aadhaar = f"{AADHAAR[:4]} {AADHAAR[4:8]} {AADHAAR[8:]}"
        values = {"payment_card": "4111 1111 1111 1111", "aadhaar": aadhaar, "pan": "ABCPE1234F",
                  "email": "raj.k@example.co.in", "upi_id": "raj.k@okaxis", "indian_mobile": "98765 43210",
                  "secret": "AKIAABCDEFGHIJKLMNOP"}
        for category, value in values.items():
            for text in (f"It is {value}.", f"It is {value}.\nNext line", f"It is {value}. Next", f"It is {value}...",
                         f"It is {value},", f"({value})", f'"{value}"', f"{value}!", f"no.{value} on file"):
                self.assertEqual(core.detect_sensitive(text), {category: 1}, (category, text.replace(value, "<value>")))

    def test_gstin_is_found_by_its_check_character(self):
        # A GSTIN contains the holder's PAN, which the PAN pattern cannot see inside the longer code.
        body = "27ABCPE1234F1Z"
        valid = [body + c for c in string.digits + string.ascii_uppercase if core.gstin_valid(body + c)]
        self.assertEqual(len(valid), 1, "exactly one check character is right")
        gstin = valid[0]
        for text in (gstin, f"GSTIN {gstin}.", f"GSTIN:{gstin}, PAN on file"):
            self.assertEqual(core.detect_sensitive(text), {"gstin": 1}, text)
        self.assertEqual(core.detect_sensitive(f"{gstin} and ABCPE1234F"), {"gstin": 1, "pan": 1})
        swapped = gstin.replace("1234", "1243")
        for text in (body + ("A" if gstin[-1] != "A" else "B"), swapped, "X" + gstin, gstin + "9"):
            self.assertEqual(core.detect_sensitive(text), {}, text)
        self.assertEqual(core.split_findings({"gstin": 1}), ({"gstin": 1}, 0), "counts as personal data")

    def test_indian_mobile_groupings(self):
        for number in ("9876543210", "98765 43210", "98765-43210", "098765 43210", "+919876543210", "+91 98765 43210",
                       "+91-98765-43210", "91 98765 43210", "+91 9876 543 210", "+91 987 654 3210", "0091 98765 43210",
                       "9876-543-210"):
            for text in (number, f"Call {number}.", f"({number})"):
                self.assertEqual(core.detect_sensitive(text), {"indian_mobile": 1}, text)
        for text in ("650-253-0000", "+1 650-253-0000", "7200 100 200", "scores 6 7 8 9 10 11 12", "9-12-2026 to 9-15-2026",
                     "order 1234567890", "+91 12345 67890"):
            self.assertEqual(core.detect_sensitive(text), {}, text)

    def test_card_next_to_other_numbers(self):
        card, aadhaar = "4111 1111 1111 1111", "2341 2341 2346"
        self.assertTrue(core.verhoeff_valid(aadhaar.replace(" ", "")))
        for number in (card, card.replace(" ", "-"), card.replace(" ", ""), "3782 822463 10005", "378282246310005"):
            for text in (f"{number} 08/29", f"{number} 08 29 123", f"{number} 123", f"1 {number}", f"2 {number} 08/29 123"):
                self.assertEqual(core.detect_sensitive(text), {"payment_card": 1}, text)
        for text in (f"{aadhaar} {card}", f"{card} {aadhaar}", f"{aadhaar} {card} 08/29"):
            self.assertEqual(core.detect_sensitive(text), {"payment_card": 1, "aadhaar": 1}, text)
        self.assertEqual(core.detect_sensitive(f"{card} 5555 5555 5555 4444 08/29"), {"payment_card": 2})
        for text in ("4111 1111 1111 1112 08/29", "2019 2020 2021 2022 2023 2024 2025"):
            self.assertEqual(core.detect_sensitive(text), {}, text)

    def test_numbers_known_by_their_label(self):
        cases = {"passport": ("Passport number A1234567", "passport no. A1234567.", "passport: a1234567",
                              '{"passport_no": "A1234567"}', "passportNumber=A1234567", "Passport No is A1234567"),
                 "bank_account": ("a/c 50100234567890", "A/c no. 50100234567890.", "Account number: 5010 0234 567890",
                                  "acct 501002345", '{"account_number": "50100234567890"}', "bank account 50100234567890"),
                 "medical_record_id": ("MRN: orth-112233", "UHID=MH-2024-88901", "patient id 00451234", '{"patient_id": "P-88412"}')}
        for category, texts in cases.items():
            for text in texts:
                self.assertEqual(core.detect_sensitive(text), {category: 1}, text)
            self.assertEqual(core.split_findings({category: 1}), ({category: 1}, 0), "counts as personal data")
        for text in ("A1234567", "50100234567890", "passport renewal takes 21 days", "passport photo A4", "account since 2024-01-15",
                     "account 12345", "3 accounts, 120000 users", "patient id column", "MRN: pending", "patient identity 20245",
                     "accountant 50100234567890"):
            self.assertEqual(core.detect_sensitive(text), {}, text)

    def test_stripe_and_gitlab_keys(self):
        tail = "51FakeTestKeyDoNotUse999"  # the prefixes are joined here so that no scanner takes this file for a leak
        for key in ("sk_" + "live_" + tail, "sk_" + "test_" + tail, "rk_" + "live_" + tail, "gl" + "pat-" + "x" * 20):
            self.assertEqual(core.detect_sensitive(f"API key {key}."), {"secret": 1}, key[:8])
        for text in ("task_live_" + tail, "sk_live_", "glpat-short"):
            self.assertEqual(core.detect_sensitive(text), {}, text)

    def test_long_odd_text_is_scanned_quickly(self):
        started = time.perf_counter()
        for text in ("passport", "account number", "patient id", "MRN", "4111 ", "a%", "a.", "1-", "' \" "):
            core.detect_sensitive(text + " " * 100_000)
            core.detect_sensitive(text * 20_000)
        self.assertLess(time.perf_counter() - started, 20)

    def test_decimal_numbers_are_not_identifiers(self):
        compact_card = "4111111111111111"
        for digits in (compact_card, AADHAAR):
            for text in (f"3.{digits}", f"{digits}.5", f"0.{digits}.", f".{digits}"):
                self.assertEqual(core.detect_sensitive(text), {}, text)

    def _cfg(self, url: str, text: str) -> Path:
        cfg = {"settings": {"max_output_tokens": 50, "timeout_s": 5},
               "candidates": [{"id": "cheap", "provider": "openai_compatible", "model": "cheap",
                               "base_url": url, "api_key_env": "MF_TEST_KEY"}],
               "examples": [{"id": "e1", "input": text, "checks": [{"type": "contains", "value": "INV"}]}]}
        path = Path(tempfile.mkdtemp()) / "c.json"
        path.write_text(json.dumps(cfg))
        return path

    def test_eval_blocks_personal_data_and_secrets(self):
        os.environ["MF_TEST_KEY"] = SECRET
        with MockServer() as srv:
            before = len(MockProvider.seen_auth)
            personal = self._cfg(srv.url, PERSONAL_TEXT)
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                self.assertEqual(evalmod.main([str(personal), "--out", str(Path(tempfile.mkdtemp()))]), 2)
                self.assertEqual(evalmod.main([str(personal), "--dry-run"]), 0)
            secret = self._cfg(srv.url, "use key sk-proj-" + "y" * 30)
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                self.assertEqual(evalmod.main([str(secret), "--allow-personal-data",
                                               "--out", str(Path(tempfile.mkdtemp()))]), 2)
            self.assertEqual(len(MockProvider.seen_auth), before, "blocked run reached the provider")
            printed = out.getvalue()
            for value in PERSONAL_VALUES + ["y" * 30]:
                self.assertNotIn(value, printed, "guard echoed a sensitive value")
            self.assertIn("aadhaar", printed)

            res = Path(tempfile.mkdtemp())
            self.assertEqual(run_quiet(evalmod.main, [str(personal), "--allow-personal-data",
                                                      "--out", str(res)]), 0)
            data = json.loads((res / "results.json").read_text(encoding="utf-8"))
            self.assertTrue(data["data_protection"]["personal_data_allowed"])
            self.assertFalse(data["data_protection"]["outputs_saved"])
            self.assertNotIn("output", data["records"][0])
            files = (res / "results.json").read_text(encoding="utf-8") + (res / "summary.md").read_text(encoding="utf-8")
            for value in PERSONAL_VALUES:
                self.assertNotIn(value, files)
            self.assertIn("## Data protection", (res / "summary.md").read_text(encoding="utf-8"))

    def test_router_policy(self):
        os.environ["MF_TEST_KEY"] = SECRET
        with MockServer() as srv:
            sys.path.insert(0, str(SKILLS / "route-models/assets"))
            router = _load("router_policy", SKILLS / "route-models/assets/router.py")
            chain = [core.validate_candidate({"id": "cheap", "provider": "openai_compatible", "model": "cheap",
                                              "base_url": srv.url, "api_key_env": "MF_TEST_KEY"}, 0)]
            settings = core.Settings(max_output_tokens=50, timeout_s=5)
            before = len(MockProvider.seen_auth)
            blocked = router.route(PERSONAL_TEXT, {"chain": chain, "settings": settings, "guards": [],
                                                   "pii_policy": "block"})
            self.assertFalse(blocked["ok"])
            self.assertIn("nothing was sent", blocked["blocked"])
            self.assertEqual(len(MockProvider.seen_auth), before)
            warned = router.route(PERSONAL_TEXT, {"chain": chain, "settings": settings, "guards": [],
                                                  "pii_policy": "warn"})
            self.assertTrue(warned["ok"])
            self.assertEqual(warned["sensitive_data"]["aadhaar"], 1)
            self.assertNotIn("ABCPE1234F", json.dumps(warned["sensitive_data"]))
            with self.assertRaises(core.ConfigError):
                path = Path(tempfile.mkdtemp()) / "r.json"
                path.write_text(json.dumps({"schema": "model-finder-routing/1", "pii_policy": "maybe",
                                            "chain": [chain[0].public_dict()],
                                            "settings": {"max_output_tokens": 50}}))
                router.load_routing(str(path))


class MemoryTest(unittest.TestCase):
    def test_weights_formula_binary_gib(self):
        est = memmod.estimate(7, 16)
        self.assertAlmostEqual(est.weights_gib, 13.0385160446167, places=9)
        self.assertIsNone(est.kv_cache_gib)

    def test_kv_cache_gqa(self):
        # 32 layers, 8 KV heads, head_dim 128, fp16: 128 KiB/token; 8192 tokens = 1 GiB.
        est = memmod.estimate(8.03, 16, layers=32, kv_heads=8, head_dim=128, context=8192)
        self.assertAlmostEqual(est.kv_per_token_kib, 128.0)
        self.assertAlmostEqual(est.kv_cache_gib, 1.0)
        est4 = memmod.estimate(8.03, 16, layers=32, kv_heads=8, head_dim=128, context=8192,
                               concurrency=4, overhead_pct=10, available_gib=24)
        self.assertAlmostEqual(est4.kv_cache_gib, 4.0)
        self.assertAlmostEqual(est4.total_gib, (est4.weights_gib + 4.0) * 1.1)
        self.assertLess(est4.headroom_gib, 24)

    def test_rejects_partial_or_bad_input(self):
        for kwargs in ({"layers": 32}, {"context": 0, "layers": 1, "kv_heads": 1, "head_dim": 1}):
            with self.assertRaises(ValueError):
                memmod.estimate(7, 16, **kwargs)
        with self.assertRaises(ValueError):
            memmod.estimate(float("nan"), 16)


class PackagingTest(unittest.TestCase):
    def test_core_copies_identical(self):
        a = (SKILLS / "eval-models/scripts/mf_core.py").read_bytes()
        b = (SKILLS / "route-models/scripts/mf_core.py").read_bytes()
        self.assertEqual(a, b, "mf_core.py copies drifted; copy eval-models version to route-models")

    def test_skill_frontmatter(self):
        for skill in sorted(p for p in SKILLS.iterdir() if p.is_dir()):
            text = (skill / "SKILL.md").read_text(encoding="utf-8")
            front = re.match(r"^---\n(.*?)\n---\n", text, re.DOTALL)
            self.assertIsNotNone(front, skill)
            self.assertRegex(front.group(1), rf"(?m)^name: {skill.name}$")
            desc = re.search(r"(?m)^description: (.+)$", front.group(1))
            self.assertTrue(desc and 50 < len(desc.group(1)) <= 1024, f"{skill.name} description length")
            self.assertLess(len(text.splitlines()), 500)

    def test_every_skill_is_listed(self):
        # A skill missing from these files is invisible to Codex, Gemini CLI or README readers.
        names = sorted(p.name for p in SKILLS.iterdir() if p.is_dir())
        for doc in ("AGENTS.md", "GEMINI.md", "README.md", "PRIVACY.md", "DATA-PROTECTION.md"):
            text = (ROOT / doc).read_text(encoding="utf-8")
            for name in names:
                self.assertIn(name, text, f"{name} missing from {doc}")
        for doc in ("AGENTS.md", "GEMINI.md"):
            for name in names:
                self.assertIn(f"skills/{name}/SKILL.md", (ROOT / doc).read_text(encoding="utf-8"), f"{name} link missing from {doc}")

    def test_manifests_consistent(self):
        versions = set()
        for rel in (".claude-plugin/plugin.json", ".codex-plugin/plugin.json", ".cursor-plugin/plugin.json",
                    "gemini-extension.json", "plugin.json"):
            data = json.loads((ROOT / rel).read_text(encoding="utf-8"))
            self.assertEqual(data["name"], "model-finder", rel)
            versions.add(data["version"])
        self.assertEqual(len(versions), 1, f"version mismatch: {versions}")
        for rel in (".claude-plugin/marketplace.json", ".cursor-plugin/marketplace.json",
                    ".agents/plugins/marketplace.json"):
            self.assertEqual(json.loads((ROOT / rel).read_text(encoding="utf-8"))["plugins"][0]["name"], "model-finder")


class ReviewFixesTest(unittest.TestCase):
    """Regressions for defects found in the repository review."""

    def setUp(self):
        MockProvider.flaky_hits = 0
        os.environ["MF_TEST_KEY"] = SECRET

    def _cand(self, url: str, model: str):
        return core.validate_candidate({"id": model, "provider": "openai_compatible", "model": model,
                                        "base_url": url, "api_key_env": "MF_TEST_KEY"}, 0)

    def test_base_url_version_suffix_is_dropped(self):
        for given in ("https://api.example.com/v1", "https://api.example.com/v1/",
                      "https://api.example.com/v1beta"):
            self.assertEqual(core.validate_base_url(given), "https://api.example.com", given)
        self.assertEqual(core.validate_base_url("https://api.example.com/openai/v1"),
                         "https://api.example.com/openai")
        self.assertEqual(core.validate_base_url("https://api.example.com/v10"), "https://api.example.com/v10")
        # Validating a stored value again must not move the endpoint (routing re-reads results.json).
        for given in ("https://gw.example.com/proxy/v1/v1", "https://gw.example.com/proxy/v1/v1beta/"):
            once = core.validate_base_url(given)
            self.assertEqual(once, "https://gw.example.com/proxy", given)
            self.assertEqual(core.validate_base_url(once), once)

    def test_scrub_redacts_before_truncating(self):
        text = "x" * 490 + SECRET + " tail"
        out = core._scrub(text, SECRET)
        self.assertLessEqual(len(out), 500)
        self.assertNotIn(SECRET[:8], out)
        # An error body that was itself cut off can end in the first part of the key.
        cut = core._scrub("upstream echoed " + SECRET[:15], SECRET)
        self.assertNotIn(SECRET[:6], cut)
        self.assertTrue(cut.endswith("[redacted]"))
        self.assertEqual(core._scrub("ends in sk", SECRET), "ends in sk")  # too short to be the key

    def test_timeout_and_bad_json_are_model_call_errors(self):
        with MockServer() as srv:
            with self.assertRaises(core.ModelCallError) as ctx:
                core.call_model(self._cand(srv.url, "slow"), "hi", core.Settings(max_output_tokens=50, timeout_s=0.3))
            self.assertIn("Network error", str(ctx.exception))
            with self.assertRaises(core.ModelCallError) as ctx:
                core.call_model(self._cand(srv.url, "listjson"), "hi", core.Settings(max_output_tokens=50, timeout_s=5))
            self.assertIn("not an object", str(ctx.exception))

    def test_wrong_shape_broken_error_body_and_bad_key_are_model_call_errors(self):
        settings = core.Settings(max_output_tokens=50, timeout_s=2)
        with MockServer() as srv:
            with self.assertRaises(core.ModelCallError) as ctx:
                core.call_model(self._cand(srv.url, "badshape"), "hi", settings)
            self.assertIn("unexpected shape", str(ctx.exception))
            if sys.version_info >= (3, 11):  # the integer digit limit exists from 3.11
                with self.assertRaises(core.ModelCallError) as ctx:
                    core.call_model(self._cand(srv.url, "bignumber"), "hi", settings)
                self.assertIn("could not be read", str(ctx.exception))
            old_retries, core.MAX_RETRIES = core.MAX_RETRIES, 0
            try:
                with self.assertRaises(core.ModelCallError) as ctx:
                    core.call_model(self._cand(srv.url, "halferror"), "hi", settings)
            finally:
                core.MAX_RETRIES = old_retries
            self.assertIn("HTTP 500", str(ctx.exception))
            os.environ["MF_TEST_KEY"] = "sk-\u201cZZTOPSECRET\u201d-key"
            with self.assertRaises(core.ModelCallError) as ctx:
                core.call_model(self._cand(srv.url, "strong"), "hi", settings)
            self.assertIn("Could not build the request", str(ctx.exception))
            self.assertNotIn("ZZTOPSECRET", str(ctx.exception))

    def test_litellm_api_base_keeps_v1_for_openai_proxy(self):
        mk = lambda provider, url: core.validate_candidate(
            {"id": provider, "provider": provider, "model": "m", "base_url": url, "api_key_env": "MF_TEST_KEY"}, 0)
        text = routemod.litellm_yaml([mk("openai", "https://proxy.example.com/v1"),
                                      mk("openai_compatible", "https://other.example.com/v1")], 30)
        self.assertIn('"https://proxy.example.com/v1"', text)
        self.assertIn('"https://other.example.com/v1"', text)
        default = core.validate_candidate({"id": "d", "provider": "openai", "model": "m",
                                           "api_key_env": "MF_TEST_KEY"}, 0)
        self.assertNotIn("api_base", routemod.litellm_yaml([default], 30))

    def test_latency_excludes_retry_wait(self):
        with MockServer() as srv:
            result = core.call_model(self._cand(srv.url, "wait1"), "hi",
                                     core.Settings(max_output_tokens=50, timeout_s=5))
        self.assertEqual(result.retries, 1)
        self.assertLess(result.latency_ms, 900)

    def test_email_scan_is_not_quadratic(self):
        started = time.perf_counter()
        self.assertEqual(core.detect_sensitive("a." * 40000), {})
        self.assertLess(time.perf_counter() - started, 2.0)
        self.assertEqual(core.detect_sensitive("write to " + "n" * 60 + "@example.com"), {"email": 1})


if __name__ == "__main__":
    unittest.main()
