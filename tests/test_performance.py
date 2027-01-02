"""Size and speed on large synthetic inputs. The limits are several times the usual time, so a slow machine passes
and only a change in how the work grows (for example quadratic instead of linear) fails."""
from __future__ import annotations

import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_mcp import core  # noqa: E402
from test_protocol import ServerCase  # noqa: E402
from tool_calls import CANDIDATE, EXAMPLE, calls  # noqa: E402


class PerformanceTest(ServerCase):
    def timed(self, limit_s, work, *args):
        started = time.perf_counter()
        result = work(*args)
        took = time.perf_counter() - started
        self.assertLess(took, limit_s, f"took {took:.1f} s")
        return result

    def test_start_up(self):
        self.timed(8, self.client)

    def test_repository_with_thousands_of_files(self):
        for i in range(3000):
            folder = self.repo / f"pkg{i % 50}"
            folder.mkdir(exist_ok=True)
            (folder / f"m{i}.py").write_text(f'MODEL = "gpt-4o-{i % 7}"\n' + "x = 1\n" * 50)
        c = self.client()
        c.send({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "modelfinder_audit_models", "arguments": {}}})
        found = self.timed(30, c.recv, 60)["result"]["structuredContent"]
        self.assertGreaterEqual(found["files_scanned"], 3000)
        self.assertFalse(found["truncated"])

    def test_largest_allowed_eval_config(self):
        args = {"candidates": [dict(CANDIDATE, id=f"c{i}") for i in range(10)], "repeats": 10,
                "examples": [dict(EXAMPLE, id=f"e{i}", input=f"ticket {i} " + "word " * 100) for i in range(500)]}
        plan = self.timed(20, self.client().call, "modelfinder_create_eval_config", args)["structuredContent"]["plan"]
        self.assertEqual(plan["api_calls"], 50_000)

    def test_sensitive_data_scan_grows_linearly(self):
        for name, unit in {"digits": "1234 5678 ", "at signs": "a@b.", "dots": "a.b-c_", "spaces": " ", "key prefix": "sk-"}.items():
            with self.subTest(text=name):
                self.timed(10, core.detect_sensitive, (unit * 1_000_000)[:1_000_000])

    def test_slow_regex_is_refused_or_stopped_in_time(self):
        c = self.client()
        for pattern in (r"(a+)+$", r"(a|a)*$", r"(.*a){12}", r"^(\w+\s?)*$"):
            with self.subTest(pattern=pattern):
                c.send({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
                    "name": "modelfinder_check_output",
                    "arguments": {"text": "a" * 5000 + "!", "checks": [{"type": "regex", "pattern": pattern}]}}})
                self.timed(15, c.recv, 30)
        self.assert_alive(c)

    def test_a_long_session_does_not_slow_down(self):
        c = self.client()
        args = calls()["modelfinder_estimate_cost"]

        def hundred():
            started = time.perf_counter()
            for _ in range(100):
                c.call("modelfinder_estimate_cost", args)
            return time.perf_counter() - started
        first = min(hundred() for _ in range(3))
        for _ in range(10):
            hundred()
        last = min(hundred() for _ in range(3))
        self.assertLess(last, first * 5 + 0.5)


if __name__ == "__main__":
    unittest.main()
