"""What an agent or its operator relies on: error codes, loading only some tools, the call log and compact definitions."""
from __future__ import annotations

import json
import re
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_mcp import ROOT, SERVER, _load, core  # noqa: E402
from test_protocol import ServerCase  # noqa: E402
from tool_calls import calls  # noqa: E402

server = _load("mf_server", SERVER)
CONFIG = calls()["modelfinder_create_eval_config"]
MAX_DEFINITION_TOKENS = 6400  # every connected chat pays for these; the 11 tools of 1.4.0 took about 6,500


class ErrorCodeTest(ServerCase):
    def test_every_error_names_its_code(self):
        c = self.client()
        cases = [("modelfinder_audit_models", {"pathh": "app"}, "invalid_arguments"),
                 ("modelfinder_audit_models", {"limit": 0}, "invalid_arguments"),
                 ("modelfinder_estimate_cost", {}, "invalid_arguments"),
                 ("modelfinder_audit_models", {"path": "missing"}, "invalid_path"),
                 ("modelfinder_audit_models", {"path": ".."}, "invalid_path"),
                 ("modelfinder_check_output", {"text": "a", "checks": [{"type": "regex", "pattern": "("}]}, "invalid_config"),
                 ("modelfinder_rank_eval_results", {"results": {}}, "invalid_results"),
                 ("modelfinder_compare_runs", {"before": {}}, "invalid_results")]
        for name, args, code in cases:
            with self.subTest(name=name, args=args):
                result = c.call(name, args)
                self.assertTrue(result["isError"])
                self.assertRegex(self.text(result), rf"^Error \[{code}\]: \S")

    def test_an_unknown_project_has_its_own_code(self):
        result = self.client(cwd=ROOT).call("modelfinder_audit_models", {})
        self.assertRegex(self.text(result), r"^Error \[project_unknown\]: ")

    def test_the_reference_lists_exactly_the_codes_in_use(self):
        page = (ROOT / "docs/ERRORS.md").read_text(encoding="utf-8")
        self.assertEqual(set(re.findall(r"^\| `([a-z_]+)` \|", page, re.M)), set(server.ERROR_CODES))


class ToolSelectionTest(ServerCase):
    def start(self, *args, env=None):
        return subprocess.run([sys.executable, str(SERVER), *args], input="", capture_output=True, text=True, timeout=30,
                              env=env, cwd=str(self.repo))

    def test_only_the_chosen_tools_are_offered(self):
        c = self.client(env={"MODEL_FINDER_TOOLS": "rank_eval_results, modelfinder_compare_runs"})
        names = [t["name"] for t in c.request("tools/list")["result"]["tools"]]
        self.assertEqual(sorted(names), ["modelfinder_compare_runs", "modelfinder_rank_eval_results"])
        self.assertFalse(c.call("modelfinder_rank_eval_results", calls()["modelfinder_rank_eval_results"])["isError"])
        refused = c.request("tools/call", {"name": "modelfinder_audit_models", "arguments": {}})["error"]
        self.assertIn("modelfinder_compare_runs", refused["message"])

    def test_the_instructions_do_not_send_an_agent_to_a_tool_that_is_off(self):
        picked = server.select_tools("estimate_cost")
        text = server.instructions(picked)
        self.assertLessEqual(set(re.findall(r"modelfinder_\w+", text)), {"modelfinder_estimate_cost"})
        self.assertIn("modelfinder_rank_eval_results", server.instructions(server.TOOLS))

    def test_a_misspelled_tool_stops_the_start_with_a_clear_message(self):
        for args in (["--tools", "rank"], ["--tools"], ["--tools", " , "]):
            with self.subTest(args=args):
                done = self.start(*args)
                self.assertEqual((done.returncode, done.stdout), (2, ""))
                self.assertIn("estimate_cost", done.stderr)

    def test_the_option_works_like_the_variable(self):
        for args in (["--tools", "estimate_cost"], ["--tools=estimate_cost"]):
            with self.subTest(args=args):
                done = subprocess.run([sys.executable, str(SERVER), *args], capture_output=True, text=True, timeout=30,
                                      input='{"jsonrpc":"2.0","id":1,"method":"tools/list"}\n', cwd=str(self.repo))
                self.assertEqual([t["name"] for t in json.loads(done.stdout)["result"]["tools"]], ["modelfinder_estimate_cost"])

    def test_a_scan_that_is_not_loaded_is_refused_while_the_folder_is_awaited(self):
        c = self.client(env={"MODEL_FINDER_TOOLS": "estimate_cost"}, roots=True)
        self.assertEqual(c.recv()["method"], "roots/list")
        refused = c.request("tools/call", {"name": "modelfinder_audit_models", "arguments": {}})
        self.assertEqual(refused["error"]["code"], -32602)
        self.assert_alive(c)


class CallLogTest(ServerCase):
    def run_calls(self, env):
        messages = [{"jsonrpc": "2.0", "id": i, "method": "tools/call", "params": {"name": name, "arguments": args}}
                    for i, (name, args) in enumerate([("modelfinder_scan_sensitive_data", {"text": "private-marker"}),
                                                      ("modelfinder_scan_sensitive_data", {"private-marker": 1}),
                                                      ("private-marker", {})])]
        done = subprocess.run([sys.executable, str(SERVER)], input="".join(json.dumps(m) + "\n" for m in messages), timeout=30,
                              capture_output=True, text=True, cwd=str(self.repo), env={**server.os.environ, **env})
        return done.stderr

    def test_each_call_is_logged_without_its_arguments(self):
        text = self.run_calls({"MODEL_FINDER_LOG": "1"})
        lines = [json.loads(line) for line in text.splitlines()]
        self.assertEqual([(line["tool"], line["result"]) for line in lines],
                         [("modelfinder_scan_sensitive_data", "ok"), ("modelfinder_scan_sensitive_data", "invalid_arguments"),
                          ("unknown", "unknown_tool")])
        for line in lines:
            self.assertRegex(line["time"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
            self.assertGreaterEqual(line["ms"], 0)
        self.assertNotIn("private-marker", text)

    def test_nothing_is_logged_by_default(self):
        for env in ({}, {"MODEL_FINDER_LOG": "0"}):
            self.assertEqual(self.run_calls(env), "")


class DefinitionTest(ServerCase):
    def test_settings_and_rules_are_checked_before_the_tool_runs(self):
        c = self.client()
        for extra, words in (({"settings": {"max_tokens": 5}}, "max_output_tokens"), ({"settings": {"temperature": "hot"}}, "temperature"),
                             ({"settings": {"timeout_s": 0}}, "timeout_s"), ({"eligibility": {"min_rate": 1}}, "min_pass_rate"),
                             ({"eligibility": {"require": ["speed"]}}, "latency")):
            with self.subTest(extra=extra):
                text = self.text(c.call("modelfinder_create_eval_config", {**CONFIG, **extra}))
                self.assertIn("Error [invalid_arguments]", text)
                self.assertIn(words, text)
        good = {"settings": {"max_output_tokens": 64, "timeout_s": 5, "temperature": None, "system": "Be brief"},
                "eligibility": {"min_pass_rate": 0.9, "min_tag_pass_rate": {"a": 0.5}, "max_p95_ms": 900, "require": ["cost"],
                                "min_days_before_retirement": 30, "as_of": "2027-01-02"}}
        config = {**CONFIG, **good, "examples": [dict(CONFIG["examples"][0], tags=["a"])]}
        self.assertFalse(c.call("modelfinder_create_eval_config", config)["isError"])

    def test_declared_limits_are_the_limits_in_the_code(self):
        props = server.BY_NAME["modelfinder_create_eval_config"]["inputSchema"]["properties"]
        settings = props["settings"]["properties"]
        self.assertEqual(settings["max_output_tokens"]["maximum"], core.MAX_OUTPUT_TOKENS)
        self.assertEqual(set(settings), set(core.Settings.__dataclass_fields__))
        with self.assertRaisesRegex(core.ConfigError, "Allowed: ") as caught:
            core.validate_eligibility({"nope": 1})
        allowed = set(str(caught.exception).split("Allowed: ")[1].rstrip(".").split(", "))
        self.assertEqual(set(props["eligibility"]["properties"]), allowed)

    def test_definitions_stay_compact(self):
        size = len(json.dumps(self.client().request("tools/list")["result"]["tools"], separators=(",", ":")))
        self.assertLess(size / 4, MAX_DEFINITION_TOKENS)


class AgentDocsTest(unittest.TestCase):
    def test_llms_txt_names_every_tool_and_links_to_real_files(self):
        text = (ROOT / "llms.txt").read_text(encoding="utf-8")
        self.assertTrue(text.startswith("# Model Finder\n"))
        self.assertEqual(set(re.findall(r"modelfinder_\w+", text)), set(server.BY_NAME))
        links = re.findall(r"\]\(https://github\.com/Abhiindigloo/EvalHarness/blob/main/([^)#]+)", text)
        self.assertGreater(len(links), 5)
        self.assertEqual([link for link in links if not (ROOT / link).is_file()], [])


if __name__ == "__main__":
    unittest.main()
