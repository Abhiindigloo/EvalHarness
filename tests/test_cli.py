"""Smoke tests of every command a user runs directly, started the way the README shows."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_mcp import ROOT, SKILLS, make_repo  # noqa: E402
from tool_calls import CANDIDATE, EXAMPLE, calls, results  # noqa: E402


def run(script, *args, **kw):
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    return subprocess.run([sys.executable, str(script), *map(str, args)], capture_output=True, encoding="utf-8", timeout=60, env=env, **kw)


class CommandLineTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def write(self, name, value):
        path = self.tmp / name
        path.write_text(json.dumps(value), encoding="utf-8")
        return path

    def test_server_help_lists_every_tool(self):
        shown = run(ROOT / "mcp/server.py", "--help")
        self.assertEqual(shown.returncode, 0, shown.stderr)
        for name in calls():
            self.assertIn(name, shown.stdout)

    def test_estimate_memory(self):
        script = SKILLS / "size-local-model/scripts/estimate_memory.py"
        kv = ["--layers", 32, "--kv-heads", 8, "--head-dim", 128, "--context", 8192]
        plain = run(script, "--params-b", 7, "--bits", 4, *kv, "--available-gib", 2)
        self.assertEqual(plain.returncode, 0, plain.stderr)
        self.assertIn("KV cache:  1.00 GiB", plain.stdout)
        self.assertIn("over budget", plain.stdout)
        self.assertEqual(json.loads(run(script, "--params-b", 7, "--bits", 4, *kv, "--json").stdout)["kv_cache_gib"], 1.0)
        bad = run(script, "--params-b", 7, "--bits", 99)
        self.assertEqual((bad.returncode, bad.stdout), (2, ""))
        self.assertIn("Input error", bad.stderr)

    def test_repo_scan(self):
        repo = make_repo(self.tmp / "repo")
        script = SKILLS / "eval-models/scripts/repo_scan.py"
        for command, expect in (("audit", "gpt-4o-mini"), ("examples", "refund my order")):
            with self.subTest(command=command):
                shown = run(script, command, repo)
                self.assertEqual(shown.returncode, 0, shown.stderr)
                self.assertIn(expect, shown.stdout)

    def test_eval_dry_run_and_config_errors(self):
        script = SKILLS / "eval-models/scripts/eval_models.py"
        config = {"settings": {"max_output_tokens": 64}, "candidates": [CANDIDATE], "examples": [EXAMPLE]}
        shown = run(script, self.write("config.json", config), "--dry-run", cwd=self.tmp)
        self.assertEqual(shown.returncode, 0, shown.stderr)
        self.assertIn("No calls made", shown.stdout)
        self.assertEqual([p.name for p in self.tmp.iterdir()], ["config.json"])
        for bad in ({}, [], dict(config, candidates=[])):
            self.assertEqual(run(script, self.write("config.json", bad), "--dry-run").returncode, 2)
        self.assertEqual(run(script, self.tmp / "missing.json").returncode, 2)

    def test_routing_and_router(self):
        out = self.tmp / "routing"
        made = run(SKILLS / "route-models/scripts/make_routing.py", "--results", self.write("results.json", results()), "--out", out)
        self.assertEqual(made.returncode, 0, made.stderr)
        self.assertEqual({p.name for p in out.iterdir()},
                         {"routing.json", "router.py", "mf_core.py", "litellm.config.yaml", "ROUTING.md"})
        env = {k: v for k, v in os.environ.items() if k != "MODEL_KEY"}
        asked = subprocess.run([sys.executable, str(out / "router.py"), str(out / "routing.json"), "hello"],
                               capture_output=True, text=True, timeout=60, env=env)
        self.assertEqual(asked.returncode, 1)  # no key is set, so no model answers and nothing is sent
        self.assertIn("MODEL_KEY is not set", asked.stdout)
        self.assertEqual(run(out / "router.py").returncode, 2)
        self.assertEqual(run(out / "router.py", self.write("bad.json", {"schema": "x"}), "hello").returncode, 2)

    def test_the_real_provider_example_is_ready_to_run(self):
        shown = run(SKILLS / "eval-models/scripts/eval_models.py", ROOT / "docs/examples/ticket-triage/triage-real-eval.json", "--dry-run")
        self.assertEqual(shown.returncode, 0, shown.stderr)
        self.assertIn("42 API calls", shown.stdout)
        self.assertNotIn("Sensitive data", shown.stdout)


if __name__ == "__main__":
    unittest.main()
