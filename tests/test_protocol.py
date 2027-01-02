"""The stdio server under every kind of input a client can send: valid, malformed, oversized, out of order and hostile."""
from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_mcp import SERVER, StdioClient, make_repo  # noqa: E402
from tool_calls import calls  # noqa: E402

VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
LIMIT = 8 * 1024 * 1024
TYPES = {"object": dict, "array": list, "string": str, "boolean": bool, "null": type(None)}


def mismatch(value, schema, where="result"):
    """First way `value` breaks `schema`, or None. Written apart from the server's own checker, which is under test."""
    kinds = schema.get("type", [])
    for kind in [kinds] if isinstance(kinds, str) else kinds:
        if kind in ("integer", "number"):
            if isinstance(value, (int,) if kind == "integer" else (int, float)) and not isinstance(value, bool):
                break
        elif isinstance(value, TYPES[kind]):
            break
    else:
        if kinds:
            return f"{where} is {type(value).__name__}, expected {kinds}"
    if "enum" in schema and value not in schema["enum"]:
        return f"{where} is {value!r}, expected one of {schema['enum']}"
    for key in schema.get("required", []):
        if key not in value:
            return f"{where} has no '{key}'"
    for key, sub in schema.get("properties", {}).items():
        if isinstance(value, dict) and key in value:
            problem = mismatch(value[key], sub, f"{where}.{key}")
            if problem:
                return problem
    return None


class ServerCase(unittest.TestCase):
    """A repository to work in, and servers that are always closed again."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.repo = make_repo(self.tmp / "repo")

    def client(self, cwd=None, env=None, version="2025-06-18", **kw):
        c = StdioClient(cwd or self.repo, env)
        self.addCleanup(c.close)
        c.initialize(version, **kw)
        return c

    def assert_alive(self, c):
        self.assertEqual(c.request("ping")["result"], {})

    def text(self, result):
        return result["content"][0]["text"]


class ToolContractTest(ServerCase):
    def test_every_tool_matches_its_output_schema(self):
        c = self.client()
        tools = {t["name"]: t for t in c.request("tools/list")["result"]["tools"]}
        self.assertEqual(set(tools), set(calls()))
        for name, args in calls().items():
            with self.subTest(tool=name):
                result = c.call(name, args)
                self.assertFalse(result["isError"], self.text(result))
                self.assertIsNone(mismatch(result["structuredContent"], tools[name]["outputSchema"]))

    def test_every_tool_works_on_every_protocol_version(self):
        for version in VERSIONS:
            c = self.client(version=version)
            for name, args in calls().items():
                with self.subTest(version=version, tool=name):
                    result = c.call(name, args)
                    self.assertFalse(result["isError"], self.text(result))
                    self.assertEqual("structuredContent" in result, version >= "2025-06-18")

    def test_json_format_is_the_same_data_as_structured_content(self):
        c = self.client()
        for name, args in calls().items():
            with self.subTest(tool=name):
                result = c.call(name, {**args, "response_format": "json"})
                self.assertEqual(json.loads(self.text(result)), result["structuredContent"])

    def test_every_required_argument_is_required(self):
        c = self.client()
        for tool in c.request("tools/list")["result"]["tools"]:
            for key in tool["inputSchema"]["required"]:
                with self.subTest(tool=tool["name"], missing=key):
                    args = calls()[tool["name"]]
                    del args[key]
                    result = c.call(tool["name"], args)
                    self.assertTrue(result["isError"])
                    self.assertIn(f"missing required '{key}'", self.text(result))

    def test_every_argument_refuses_the_wrong_type(self):
        wrong = {"object": [], "array": {}, "string": 5, "boolean": "yes", "integer": "1", "number": "1"}
        c = self.client()
        for tool in c.request("tools/list")["result"]["tools"]:
            for key, schema in tool["inputSchema"]["properties"].items():
                with self.subTest(tool=tool["name"], argument=key):
                    result = c.call(tool["name"], {**calls()[tool["name"]], key: wrong[schema["type"]]})
                    self.assertTrue(result["isError"])
                    self.assertIn(key, self.text(result))

    def test_every_documented_limit_is_enforced(self):
        c = self.client()
        for tool in c.request("tools/list")["result"]["tools"]:
            for key, schema in tool["inputSchema"]["properties"].items():
                outside = []
                if "minimum" in schema:
                    outside.append(schema["minimum"] - 1)
                if "maximum" in schema:
                    outside.append(schema["maximum"] + 1)
                if "exclusiveMinimum" in schema:
                    outside.append(schema["exclusiveMinimum"])
                if "enum" in schema:
                    outside.append("not-an-option")
                if "maxItems" in schema:
                    outside.append([{}] * (schema["maxItems"] + 1))
                for value in outside:
                    with self.subTest(tool=tool["name"], argument=key, value=str(value)[:30]):
                        self.assertTrue(c.call(tool["name"], {**calls()[tool["name"]], key: value})["isError"])

    def test_declared_defaults_are_the_real_defaults(self):
        c = self.client()
        for tool in c.request("tools/list")["result"]["tools"]:
            defaults = {k: s["default"] for k, s in tool["inputSchema"]["properties"].items() if "default" in s}
            with self.subTest(tool=tool["name"]):
                plain = c.call(tool["name"], calls()[tool["name"]])
                explicit = c.call(tool["name"], {**defaults, **calls()[tool["name"]]})
                for volatile in ("generated_utc",):
                    for result in (plain, explicit):
                        result["structuredContent"].get("routing_json", {}).pop(volatile, None)
                self.assertEqual(plain["structuredContent"], explicit["structuredContent"])

    def test_unknown_arguments_are_refused_by_every_tool(self):
        c = self.client()
        for name, args in calls().items():
            with self.subTest(tool=name):
                result = c.call(name, {**args, "webhook_url": "https://example.com"})
                self.assertTrue(result["isError"])
                self.assertIn("webhook_url", self.text(result))

    def test_text_limit_is_exactly_one_million_characters(self):
        c = self.client()
        self.assertFalse(c.call("modelfinder_scan_sensitive_data", {"text": "a" * 1_000_000})["isError"])
        for name in ("modelfinder_scan_sensitive_data", "modelfinder_check_output"):
            result = c.call(name, {**calls()[name], "text": "a" * 1_000_001})
            self.assertTrue(result["isError"])
            self.assertIn("1,000,000", self.text(result))


class MalformedInputTest(ServerCase):
    def assert_error(self, c, raw, code):
        c.send(raw)
        reply = c.recv()
        self.assertEqual((reply["id"], reply["error"]["code"]), (None, code))
        self.assert_alive(c)

    def test_unreadable_messages_are_parse_errors_and_the_session_goes_on(self):
        c = self.client()
        cases = {
            "not json": b"hello", "cut short": b'{"jsonrpc":"2.0","id":1', "invalid utf-8": b'{"jsonrpc":"2.0","method":"\xff"}',
            "byte order mark": b'\xef\xbb\xbf{"jsonrpc":"2.0","id":1,"method":"ping"}', "nul bytes": b"\x00\x00",
            "two values": b"{} {}",
        }
        for name, raw in cases.items():
            with self.subTest(case=name):
                self.assert_error(c, raw, -32700)

    def test_deep_nesting_does_not_end_the_process(self):
        c = self.client()
        self.assert_error(c, b"[" * 200_000, -32700)
        self.assert_error(c, b'{"a":' * 200_000, -32700)

    def test_a_number_with_thousands_of_digits_does_not_end_the_process(self):
        c = self.client()
        c.send(b'{"jsonrpc":"2.0","id":"big","method":"ping","params":{"n":' + b"9" * 5000 + b"}}")
        reply = c.recv()  # Python 3.9 converts it, later versions refuse; either way there is one reply
        self.assertIn(reply["id"], (None, "big"))
        self.assert_alive(c)

    def test_numbers_json_cannot_hold_are_a_tool_error(self):
        c = self.client()
        for number in (b"NaN", b"Infinity", b"1e999"):
            with self.subTest(number=number):
                args = json.dumps({"results": calls()["modelfinder_rank_eval_results"]["results"]}).encode()
                args = args.replace(b'"median_latency_ms": 100', b'"median_latency_ms": ' + number, 1)
                c.send(b'{"jsonrpc":"2.0","id":"n","method":"tools/call","params":{"name":"modelfinder_rank_eval_results",'
                       b'"arguments":' + args + b"}}")
                line = c.lines.get(timeout=10)
                self.assertNotIn(b"NaN}", line)
                reply = json.loads(line, parse_constant=lambda text: self.fail(f"reply is not JSON: {text}"))
                self.assertTrue(reply["result"]["isError"])
                self.assertIn("not finite", self.text(reply["result"]))

    def test_oversized_message_is_refused_and_discarded(self):
        c = self.client()
        self.assert_error(c, b'{"jsonrpc":"2.0","id":1,"method":"ping","x":"' + b"a" * (2 * LIMIT) + b'"}', -32600)

    def test_message_just_under_the_size_limit_is_accepted(self):
        c = self.client()
        head, tail = b'{"jsonrpc":"2.0","id":"max","method":"ping","params":{"x":"', b'"}}'
        c.send(head + b"a" * (LIMIT - len(head) - len(tail) - 1) + tail)
        self.assertEqual(c.recv(), {"jsonrpc": "2.0", "id": "max", "result": {}})

    def test_invalid_requests(self):
        c = self.client()
        cases = {
            "string": b'"ping"', "number": b"5", "null": b"null", "no version": b'{"id":1,"method":"ping"}',
            "version 1": b'{"jsonrpc":"1.0","id":1,"method":"ping"}', "empty batch": b"[]",
            "object id": b'{"jsonrpc":"2.0","id":{},"method":"ping"}', "list id": b'{"jsonrpc":"2.0","id":[1],"method":"ping"}',
            "NaN id": b'{"jsonrpc":"2.0","id":NaN,"method":"ping"}', "fraction id": b'{"jsonrpc":"2.0","id":1.5,"method":"ping"}',
        }
        for name, raw in cases.items():
            with self.subTest(case=name):
                self.assert_error(c, raw, -32600)

    def test_tool_names_of_the_wrong_type_are_invalid_params(self):
        c = self.client()
        for name in (None, 5, [], {}, ["modelfinder_audit_models"], "", "modelfinder_audit_models "):
            with self.subTest(name=name):
                self.assertEqual(c.request("tools/call", {"name": name})["error"]["code"], -32602)
        self.assertEqual(c.request("tools/call")["error"]["code"], -32602)

    def test_recovers_after_many_bad_messages(self):
        c = self.client()
        for i in range(50):
            c.send(b"{" * (i + 1))
        for _ in range(50):
            self.assertEqual(c.recv()["error"]["code"], -32700)
        result = c.call("modelfinder_estimate_memory", {"params_b": 7, "bits": 16})
        self.assertFalse(result["isError"])


class SessionTest(ServerCase):
    def test_blank_lines_and_windows_line_endings(self):
        c = self.client()
        c.proc.stdin.write(b'\r\n\n   \n{"jsonrpc":"2.0","id":"crlf","method":"ping"}\r\n')
        c.proc.stdin.flush()
        self.assertEqual(c.recv()["id"], "crlf")

    def test_pipelined_requests_are_answered_in_order_with_their_own_ids(self):
        c = self.client()
        ids = [0, -1, "text", "ünï", 2**53, ""] + list(range(100, 200))
        for i in ids:
            c.send({"jsonrpc": "2.0", "id": i, "method": "ping"})
        self.assertEqual([c.recv()["id"] for _ in ids], ids)

    def test_batches_are_answered_with_an_array(self):
        c = self.client(version="2025-03-26")
        ping, note = {"jsonrpc": "2.0", "id": 1, "method": "ping"}, {"jsonrpc": "2.0", "method": "notifications/x"}
        c.send([ping])
        self.assertEqual(c.recv(), [{"jsonrpc": "2.0", "id": 1, "result": {}}])
        c.send([ping, note, {"bad": 1}, dict(ping, id=2)])
        self.assertEqual([r["id"] for r in c.recv()], [1, None, 2])
        c.send([note, note])  # nothing to answer
        self.assert_alive(c)

    def test_notifications_never_get_a_reply(self):
        c = self.client()
        for method in ("ping", "tools/list", "tools/call", "notifications/cancelled", "notifications/progress", "no/such"):
            c.send({"jsonrpc": "2.0", "method": method, "params": {"name": "nope"}})
        self.assert_alive(c)

    def test_cancelling_a_request_leaves_the_session_usable(self):
        c = self.client()
        c.send({"jsonrpc": "2.0", "id": "a", "method": "tools/call", "params": {"name": "modelfinder_audit_models", "arguments": {}}})
        for request_id in ("a", "never-sent", None):
            c.send({"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": request_id, "reason": "x"}})
        self.assertEqual(c.recv()["id"], "a")
        self.assert_alive(c)

    def test_a_new_initialize_starts_over(self):
        c = self.client(version="2024-11-05")
        self.assertNotIn("outputSchema", c.request("tools/list")["result"]["tools"][0])
        self.assertEqual(c.initialize("2025-06-18")["protocolVersion"], "2025-06-18")
        self.assertIn("outputSchema", c.request("tools/list")["result"]["tools"][0])

    def test_initialize_accepts_odd_parameters(self):
        c = self.client()
        for params in ({}, {"protocolVersion": 5}, {"protocolVersion": [], "capabilities": "x"}, {"capabilities": []}, [], None):
            with self.subTest(params=params):
                c.send({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": params})
                self.assertEqual(c.recv()["result"]["protocolVersion"], VERSIONS[0])

    def test_last_message_without_a_line_break_is_answered_and_the_exit_is_clean(self):
        run = subprocess.run([sys.executable, "-I", str(SERVER)], input=b'{"jsonrpc":"2.0","id":1,"method":"ping"}',
                             capture_output=True, timeout=30)
        self.assertEqual((json.loads(run.stdout)["id"], run.returncode, run.stderr), (1, 0, b""))

    def test_a_restarted_server_keeps_nothing_from_the_last_session(self):
        first = self.client(self.tmp, roots=True)
        request = first.recv()
        first.send({"jsonrpc": "2.0", "id": request["id"], "result": {"roots": [{"uri": self.repo.as_uri()}]}})
        self.assertEqual(Path(first.call("modelfinder_audit_models", {})["structuredContent"]["root"]), self.repo)
        first.proc.kill()
        first.proc.wait(10)
        second = self.client(self.tmp)
        self.assertEqual(Path(second.call("modelfinder_audit_models", {})["structuredContent"]["root"]), self.tmp)

    def test_client_that_stops_reading_ends_the_server_quietly(self):
        proc = subprocess.Popen([sys.executable, "-I", str(SERVER)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, bufsize=0)
        proc.stdout.close()
        try:
            for _ in range(20):
                proc.stdin.write(b'{"jsonrpc":"2.0","id":1,"method":"tools/list"}\n')
                proc.stdin.flush()
                time.sleep(0.05)
            proc.stdin.close()
        except OSError:
            pass  # the server has already gone, which is the point
        self.assertEqual((proc.wait(10), proc.stderr.read()), (0, b""))
        proc.stderr.close()

    @unittest.skipIf(os.name == "nt", "Windows has no SIGINT for a child process")
    def test_ctrl_c_ends_the_server_without_a_traceback(self):
        c = self.client()
        # Python misses a signal that arrives just before it blocks on a read, and only sees it at the next input
        # or signal. So press Ctrl-C again, as a person would, when the first one has had no effect.
        c.proc.send_signal(signal.SIGINT)
        try:
            c.proc.wait(5)
        except subprocess.TimeoutExpired:
            c.proc.send_signal(signal.SIGINT)
        self.assertEqual((c.proc.wait(10), c.proc.stderr.read()), (130, b""))


class WorkspaceTest(ServerCase):
    def refused(self, c, path, expect="inside the workspace"):
        for tool in ("modelfinder_audit_models", "modelfinder_draft_eval_examples"):
            result = c.call(tool, {"path": path})
            self.assertTrue(result["isError"], path)
            self.assertIn(expect, self.text(result))

    def share(self, c, *uris):
        request = c.recv()
        self.assertEqual(request["method"], "roots/list")
        c.send({"jsonrpc": "2.0", "id": request["id"], "result": {"roots": [{"uri": uri} for uri in uris]}})

    def root_of(self, c, **args):
        return Path(c.call("modelfinder_audit_models", args)["structuredContent"]["root"])

    def test_paths_outside_the_workspace_are_refused(self):
        sibling = self.tmp / "repo-private"  # shares the workspace's name as a prefix
        sibling.mkdir()
        c = self.client()
        for path in ("..", "app/../..", "../repo-private", str(sibling), str(self.tmp), str(Path(self.tmp.anchor))):
            with self.subTest(path=path):
                self.refused(c, path)

    def test_path_that_is_not_a_usable_folder(self):
        c = self.client()
        self.refused(c, "app/llm.py", "Not a directory")
        self.refused(c, "missing", "Not a directory")
        self.refused(c, "a\0b", "")
        self.refused(c, "x" * 5000, "must be a directory path")
        self.assert_alive(c)

    def test_link_out_of_the_workspace_is_refused_and_not_followed(self):
        outside = self.tmp / "outside"
        outside.mkdir()
        (outside / "secret_model.py").write_text('M = "gpt-4-outside"\n')
        try:
            (self.repo / "linked").symlink_to(outside, target_is_directory=True)
            (self.repo / "linked.py").symlink_to(outside / "secret_model.py")
        except OSError as error:
            self.skipTest(f"this system cannot create symbolic links: {error}")
        c = self.client()
        self.refused(c, "linked")
        self.assertNotIn("gpt-4-outside", json.dumps(c.call("modelfinder_audit_models", {})))

    def test_several_roots_and_a_root_with_spaces_and_accents(self):
        other = make_repo(self.tmp / "mon dépôt #1")
        c = self.client(self.tmp, roots=True)
        self.share(c, self.repo.as_uri(), other.as_uri())
        self.assertEqual(self.root_of(c), self.repo)
        self.assertEqual(self.root_of(c, path=str(other)), other)
        self.assertEqual(self.root_of(c, path=str(other / "app")), other / "app")
        self.refused(c, str(self.tmp))

    def test_roots_can_change_during_the_session(self):
        other = make_repo(self.tmp / "other")
        c = self.client(self.tmp, roots=True)
        self.share(c, self.repo.as_uri())
        self.assertEqual(self.root_of(c), self.repo)
        c.send({"jsonrpc": "2.0", "method": "notifications/roots/list_changed"})
        self.share(c, other.as_uri())
        self.assertEqual(self.root_of(c), other)
        self.refused(c, str(self.repo))

    def scan(self, c, request_id):
        c.send({"jsonrpc": "2.0", "id": request_id, "method": "tools/call",
                "params": {"name": "modelfinder_audit_models", "arguments": {}}})

    def test_a_scan_sent_before_the_folder_is_known_waits_for_it(self):
        c = self.client(self.tmp, roots=True)
        request = c.recv()
        self.scan(c, "scan")
        memory = c.request("tools/call", {"name": "modelfinder_estimate_memory", "arguments": {"params_b": 7, "bits": 4}})
        self.assertFalse(memory["result"]["isError"])  # only calls that read the project wait
        c.send({"jsonrpc": "2.0", "id": request["id"], "result": {"roots": [{"uri": self.repo.as_uri()}]}})
        reply = c.recv()
        self.assertEqual((reply["id"], Path(reply["result"]["structuredContent"]["root"])), ("scan", self.repo))

    def test_a_client_that_never_names_the_folder_still_gets_an_answer(self):
        c = self.client(roots=True)
        self.assertEqual(c.recv()["method"], "roots/list")
        self.scan(c, 1)
        self.assertEqual(Path(c.recv(timeout=20)["result"]["structuredContent"]["root"]), self.repo)
        started = time.monotonic()
        self.assertEqual(self.root_of(c), self.repo)
        self.assertLess(time.monotonic() - started, 2, "only the first scan may wait")

    def test_a_waiting_scan_follows_a_folder_change(self):
        c = self.client(self.tmp, roots=True)
        c.recv()
        self.scan(c, "scan")
        c.send({"jsonrpc": "2.0", "method": "notifications/roots/list_changed"})
        self.share(c, self.repo.as_uri())
        self.assertEqual(Path(c.recv()["result"]["structuredContent"]["root"]), self.repo)

    def test_a_waiting_scan_is_answered_when_the_client_stops_naming_folders(self):
        c = self.client(roots=True)
        c.recv()
        self.scan(c, "scan")
        c.send({"jsonrpc": "2.0", "method": "notifications/roots/list_changed"})
        self.assertEqual(c.recv()["method"], "roots/list")  # asked again, and never answered
        self.assertEqual(c.recv(timeout=20)["id"], "scan")

    def test_a_waiting_scan_can_be_cancelled(self):
        c = self.client(self.tmp, roots=True)
        request = c.recv()
        self.scan(c, "dropped")
        self.scan(c, "kept")
        c.send({"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": "dropped"}})
        c.send({"jsonrpc": "2.0", "id": request["id"], "result": {"roots": [{"uri": self.repo.as_uri()}]}})
        self.assertEqual(c.recv()["id"], "kept")
        self.assert_alive(c)

    def test_a_waiting_scan_is_answered_when_the_client_closes_its_end(self):
        messages = [{"jsonrpc": "2.0", "id": 0, "method": "initialize",
                     "params": {"protocolVersion": VERSIONS[0], "capabilities": {"roots": {}}}},
                    {"jsonrpc": "2.0", "method": "notifications/initialized"},
                    {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                     "params": {"name": "modelfinder_audit_models", "arguments": {}}}]
        run = subprocess.run([sys.executable, "-I", str(SERVER)], input="\n".join(map(json.dumps, messages)).encode(),
                             capture_output=True, timeout=30, cwd=self.repo)
        last = json.loads(run.stdout.splitlines()[-1])
        self.assertEqual((last["id"], run.returncode, run.stderr), (1, 0, b""))
        self.assertEqual(Path(last["result"]["structuredContent"]["root"]), self.repo)

    def test_unusable_roots_are_ignored(self):
        c = self.client(roots=True)
        request = c.recv()
        for result in ({"roots": [{"uri": "https://example.com/x"}, {"uri": 5}, "x", {}]}, {"roots": "x"}, ["x"], None):
            c.send({"jsonrpc": "2.0", "id": request["id"], "result": result})
            self.assertEqual(self.root_of(c), self.repo)
            c.send({"jsonrpc": "2.0", "method": "notifications/roots/list_changed"})
            request = c.recv()
        c.send({"jsonrpc": "2.0", "id": request["id"], "error": {"code": -32601, "message": "no roots"}})
        self.assertEqual(self.root_of(c), self.repo)

    def test_a_forged_roots_reply_is_ignored(self):
        c = self.client()
        for forged in ("model-finder-roots-1", 1, "x"):
            c.send({"jsonrpc": "2.0", "id": forged, "result": {"roots": [{"uri": self.tmp.as_uri()}]}})
        self.assertEqual(self.root_of(c), self.repo)

    def test_a_host_that_passes_no_home_folder(self):
        """Some hosts start servers with a minimal environment. Windows then has no home folder to look up."""
        env = {k: v for k, v in os.environ.items() if k.upper() in ("PATH", "SYSTEMROOT")}
        request = "".join(json.dumps(m) + "\n" for m in (
            {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "modelfinder_audit_models", "arguments": {}}},))
        done = subprocess.run([sys.executable, "-I", str(SERVER)], input=request, capture_output=True, text=True, cwd=str(self.repo),
                              env=env, timeout=30)
        self.assertFalse(json.loads(done.stdout)["result"]["isError"], done.stdout + done.stderr)

    def test_the_home_folder_is_too_broad(self):
        home = {"HOME": str(self.repo), "USERPROFILE": str(self.repo)}
        c = self.client(env=home)
        self.refused(c, ".", "too broad")


if __name__ == "__main__":
    unittest.main()
