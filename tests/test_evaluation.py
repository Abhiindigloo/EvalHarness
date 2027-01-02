"""Edge cases of evaluation, model retirement, routing and the calculators."""
from __future__ import annotations

import contextlib
import datetime
import io
import json
import math
import os
import shutil
import socket
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_mcp import SKILLS, _load, core, evalmod, routemod  # noqa: E402
from tool_calls import results  # noqa: E402

sys.path.insert(0, str(SKILLS / "route-models/assets"))
import router  # noqa: E402

memory = _load("estimate_memory", SKILLS / "size-local-model/scripts/estimate_memory.py")
AS_OF = "2026-12-15"


def retirement(days=90, as_of=AS_OF, **lifecycle):
    """Outcome and reason of the retirement rule for one model."""
    given = {"retires_on": "2027-12-31", "source": "https://example.com/deprecations", "checked": "2026-12-01", **lifecycle}
    row = dict(results()["summary"][1], lifecycle=given)
    rules = core.validate_eligibility({"min_days_before_retirement": days, **({"as_of": as_of} if as_of else {})})
    verdict = core.evaluate_eligibility(row, rules, None, [])
    reason = next(r for r in verdict["reasons"] if r["rule"] == core.RETIREMENT_RULE)
    return reason["outcome"], reason["detail"]


def day(offset):
    return (datetime.datetime.now(datetime.timezone.utc).date() + datetime.timedelta(days=offset)).isoformat()


class RetirementEvidenceTest(unittest.TestCase):
    def test_boundary_days(self):
        for retires_on, expected in (("2027-03-15", "pass"), ("2027-03-14", "fail"), ("2026-12-15", "fail"), ("2026-12-14", "fail")):
            with self.subTest(retires_on=retires_on):
                self.assertEqual(retirement(retires_on=retires_on)[0], expected)
        self.assertEqual(retirement(days=0, retires_on=AS_OF)[0], "pass")  # retires today, and no notice is asked for
        self.assertIn("retired 1 day ago", retirement(retires_on="2026-12-14")[1])

    def test_leap_day_is_counted(self):
        self.assertEqual(retirement(days=2, as_of="2028-02-28", checked="2028-02-28" if day(0) > "2028-02-28" else "2026-12-01",
                                    retires_on="2028-03-01")[0], "pass")

    def test_a_page_checked_in_the_future_is_not_evidence(self):
        for retires_on in ("2099-01-01", None):
            with self.subTest(retires_on=retires_on):
                outcome, detail = retirement(as_of=None, retires_on=retires_on, checked=day(3))
                self.assertEqual(outcome, "unknown")
                self.assertIn("in the future", detail)
        self.assertEqual(retirement(as_of=None, retires_on="2099-01-01", checked=day(1))[0], "pass")  # already tomorrow in Asia

    def test_an_old_check_is_flagged_without_changing_the_outcome(self):
        for retires_on, outcome in (("2027-12-31", "pass"), (None, "pass"), ("2026-12-31", "fail")):
            with self.subTest(retires_on=retires_on):
                old, fresh = retirement(retires_on=retires_on, checked="2026-01-01"), retirement(retires_on=retires_on)
                self.assertEqual((old[0], fresh[0]), (outcome, outcome))
                self.assertIn("checked 348 days before 2026-12-15, check it again", old[1])
                self.assertNotIn("check it again", fresh[1])
        self.assertNotIn("check it again", retirement(checked="2026-09-16")[1])  # exactly 90 days
        self.assertIn("check it again", retirement(checked="2026-09-15")[1])

    def test_incomplete_evidence_is_unknown_never_a_pass(self):
        for broken in ({"source": ""}, {"source": None}, {"source": "the OpenAI docs"}, {"source": "https://"}, {"source": "https://[x"},
                       {"source": "file:///etc/hosts"}, {"source": "https://example.com/" + "x" * 500}, {"checked": None}, {"checked": "yesterday"}, {"retires_on": "2027-02-30"},
                       {"retires_on": "31/12/2027"}, {"extra": 1}):
            with self.subTest(broken=broken):
                self.assertEqual(retirement(**broken)[0], "unknown")

    def test_saved_results_are_judged_again_as_time_passes(self):
        run = results()
        run["eligibility_rules"] = {"min_pass_rate": 0.5, "min_days_before_retirement": 30, "judged_on": "2020-01-01"}
        for row, retires in zip(run["summary"], (day(10), day(400))):
            row["lifecycle"] = {"retires_on": retires, "source": "https://example.com/d", "checked": day(-1)}
        self.assertEqual({k: v["status"] for k, v in core.apply_eligibility(run).items()}, {"small": "ineligible", "big": "eligible"})
        self.assertEqual([c["id"] for c in routemod.build_routing(run)[0]["chain"]], ["big"])


class ExplicitChainTest(unittest.TestCase):
    def test_order_is_followed_and_ineligible_models_are_pointed_out(self):
        run = results()
        run["summary"][0].update(pass_rate=0.1, passed=1)
        routing, chain, yaml_text = routemod.build_routing(run, manual=["small", "big"])
        self.assertEqual([c.id for c in chain], ["small", "big"])
        self.assertIn('fallbacks: [{"small": ["big"]}]', yaml_text)
        warnings = [n for n in routing["notes"] if "because you listed it" in n]
        self.assertEqual(len(warnings), 1)
        self.assertIn("small is in the chain", warnings[0])
        self.assertIn("ineligible", warnings[0])
        self.assertIn("10%", warnings[0])

    def test_a_retired_model_in_the_chain_is_pointed_out(self):
        run = results()
        run["summary"][1]["lifecycle"] = {"retires_on": "2026-01-01", "source": "https://example.com/d", "checked": "2026-12-01"}
        rules = {"min_days_before_retirement": 30, "min_pass_rate": 0.5, "as_of": AS_OF}
        notes = routemod.build_routing(run, manual=["big"], eligibility=rules)[0]["notes"]
        self.assertTrue(any("big is in the chain" in n and "retired" in n for n in notes), notes)

    def test_no_warning_when_every_listed_model_is_eligible_or_the_chain_is_automatic(self):
        for manual in (["big", "small"], None):
            notes = routemod.build_routing(results(), manual=manual)[0]["notes"]
            self.assertFalse([n for n in notes if "because you listed it" in n])

    def test_unknown_and_repeated_ids_are_refused(self):
        for manual, expect in ((["small", "missing"], "not in results"), (["small", "big", "small"], "more than once")):
            with self.subTest(manual=manual), self.assertRaisesRegex(core.ConfigError, expect):
                routemod.build_routing(results(), manual=manual)


class FailingProvider(BaseHTTPRequestHandler):
    hits: list = []

    def log_message(self, *args):
        pass

    def do_POST(self):
        model = json.loads(self.rfile.read(int(self.headers["Content-Length"])))["model"]
        FailingProvider.hits.append(model)
        status, content = {"down": (503, ""), "limited": (429, ""), "denied": (401, ""), "empty": (200, "  "),
                           "wrong": (200, "no idea"), "good": (200, "refund")}[model]
        body = {"choices": [{"message": {"content": content}}], "usage": {"prompt_tokens": 1, "completion_tokens": 1}} \
            if status == 200 else {"error": model}
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Retry-After", "0")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class ProviderFailureTest(unittest.TestCase):
    def setUp(self):
        FailingProvider.hits = []
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), FailingProvider)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        os.environ["MF_FAIL_KEY"] = "synthetic"
        self.addCleanup(os.environ.pop, "MF_FAIL_KEY", None)

    def candidate(self, model, url=None):
        return {"id": model, "provider": "openai_compatible", "model": model, "base_url": url or self.url, "api_key_env": "MF_FAIL_KEY",
                "price_per_million": {"input": 1, "output": 1, "source": "https://example.com", "checked": "2026-12-01"}}

    def route(self, *candidates):
        plan = {"chain": [core.validate_candidate(c, i) for i, c in enumerate(candidates)], "pii_policy": "off",
                "settings": core.validate_settings({"max_output_tokens": 64, "timeout_s": 5}),
                "guards": core.validate_checks([{"type": "contains", "value": "refund"}], "guards")}
        return router.route("Classify this", plan)

    def closed_port(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            return f"http://127.0.0.1:{s.getsockname()[1]}"

    def test_every_model_failing_gives_one_clear_answer(self):
        names = ("down", "limited", "denied", "empty", "wrong")
        result = self.route(*map(self.candidate, names), self.candidate("good", self.closed_port()))
        self.assertEqual((result["ok"], result["model_id"], result["escalated"]), (False, None, True))
        self.assertEqual([a["id"] for a in result["attempts"]], [*names, "good"])
        for attempt, expect in zip(result["attempts"], ("HTTP 503", "HTTP 429", "HTTP 401", "empty output", "refund", "Network error")):
            self.assertFalse(attempt["ok"])
            self.assertIn(expect, attempt["reason"])

    def test_the_last_model_still_rescues_the_request(self):
        result = self.route(*map(self.candidate, ("down", "wrong", "good")))
        self.assertEqual((result["ok"], result["model_id"], result["text"]), (True, "good", "refund"))

    def test_only_temporary_errors_are_retried(self):
        self.route(*map(self.candidate, ("down", "limited", "denied", "wrong")))
        self.assertEqual({m: FailingProvider.hits.count(m) for m in ("down", "limited", "denied", "wrong")},
                         {"down": 3, "limited": 3, "denied": 1, "wrong": 1})

    def test_a_run_where_every_provider_fails_recommends_nothing(self):
        config = self.tmp / "config.json"
        config.write_text(json.dumps({
            "settings": {"max_output_tokens": 64, "timeout_s": 5}, "pass_threshold": 0.5,
            "candidates": [self.candidate(m) for m in ("down", "limited")],
            "examples": [{"id": "one", "input": "Classify", "checks": [{"type": "contains", "value": "refund"}]}]}))
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(evalmod.main([str(config), "--out", str(self.tmp / "out")]), 0)
            self.assertEqual(routemod.main(["--results", str(self.tmp / "out/results.json"), "--out", str(self.tmp / "r")]), 2)
        saved = json.loads((self.tmp / "out/results.json").read_text(encoding="utf-8"))
        self.assertIsNone(saved["recommendation"]["cheapest_passing"])
        statuses = {r["id"]: r["eligibility"]["status"] for r in saved["summary"]}
        self.assertEqual(statuses, {"down": "ineligible", "limited": "unknown"})  # a quota problem is not a quality problem
        self.assertFalse((self.tmp / "r").exists())


class CalculatorTest(unittest.TestCase):
    def cost(self, **changes):
        base = {"requests_per_month": 1000, "input_tokens": 1000, "output_tokens": 500, "input_price": 2, "output_price": 10}
        return core.estimate_monthly_cost(**{**base, **changes})

    def test_cost_edges(self):
        self.assertEqual(self.cost()["monthly_cost_usd"], 7.0)
        for zero in ({"requests_per_month": 0}, {"input_price": 0, "output_price": 0}, {"input_tokens": 0, "output_tokens": 0}):
            self.assertEqual(self.cost(**zero)["monthly_cost_usd"], 0)
        self.assertEqual(self.cost(cached_fraction=1, cached_input_price=0.2)["monthly_cost_usd"], 5.2)
        self.assertEqual(self.cost(cached_fraction=0.5, cached_input_price=2)["monthly_cost_usd"], 7.0)
        self.assertEqual(self.cost(pass_rate=0.5)["monthly_cost_with_retries_usd"], 14.0)
        self.assertEqual(self.cost(pass_rate=1)["cost_per_accepted_result_usd"], self.cost()["cost_per_request_usd"])

    def test_cost_refuses_what_it_cannot_price(self):
        for bad in ({"pass_rate": 0}, {"pass_rate": 1.1}, {"cached_fraction": 0.5}, {"input_price": -1}, {"input_tokens": math.nan},
                    {"requests_per_month": math.inf}, {"output_price": True}, {"input_price": "2"}):
            with self.subTest(bad=bad), self.assertRaises(core.ConfigError):
                self.cost(**bad)

    def test_percentiles_and_latency_ranges(self):
        self.assertIsNone(core.percentile([], 0.95))
        self.assertEqual(core.percentile([7], 0.95), 7)
        self.assertEqual(core.percentile(list(range(1, 101)), 0.95), 95)
        self.assertEqual(core.percentile([3, 1, 2], 1), 3)
        self.assertIsNone(core.latency_bounds([100], 0))
        self.assertEqual(core.latency_bounds([100, 200, 300], 1)["p95"], [300.0, None])  # one timeout: no upper limit is known
        self.assertEqual(core.latency_bounds([100] * 39, 1)["p95"], [100.0, 100.0])      # too few to move the p95

    def test_memory_edges(self):
        one_gib = 2 ** 30 * 8 / 16 / 1e9  # billions of 16-bit parameters in exactly 1 GiB
        exact = memory.estimate(one_gib, 16, available_gib=1)
        self.assertAlmostEqual(exact.total_gib, 1)
        self.assertAlmostEqual(exact.headroom_gib, 0)
        self.assertLess(memory.estimate(one_gib, 16, overhead_pct=10, available_gib=1).headroom_gib, 0)
        kv = dict(layers=32, kv_heads=8, head_dim=128, context=8192)
        single = memory.estimate(7, 4, **kv)
        self.assertAlmostEqual(single.kv_cache_gib, 1.0)
        self.assertAlmostEqual(memory.estimate(7, 4, concurrency=4, kv_bits=8, **kv).kv_cache_gib, 2.0)
        for bad in ({"params_b": 0, "bits": 4}, {"params_b": 7, "bits": 0.5}, {"params_b": 7, "bits": 64}, {"params_b": math.nan, "bits": 4},
                    {"params_b": 7, "bits": 4, "layers": 32}, {"params_b": 7, "bits": 4, "concurrency": 0}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                memory.estimate(**bad)

    def test_equal_costs_are_ranked_by_reliability(self):
        run = results()
        for row in run["summary"]:
            row["cost_per_pass_usd"] = 0.01
        self.assertEqual(evalmod.recommend(run["summary"])["cheapest_passing"], "big")
        self.assertEqual([c["id"] for c in routemod.build_routing(run)[0]["chain"]], ["big"])

    def test_a_free_model_ranks_first_and_an_unpriced_one_is_never_called_free(self):
        run = results()
        run["summary"][0].update(cost_known=False, cost_per_pass_usd=None, total_cost_usd=None)
        run["summary"][1].update(cost_per_pass_usd=0.0, total_cost_usd=0.0)
        recommendation = evalmod.recommend(run["summary"])
        self.assertEqual((recommendation["cheapest_passing"], recommendation["passing_unknown_cost"]), ("big", ["small"]))


if __name__ == "__main__":
    unittest.main()
