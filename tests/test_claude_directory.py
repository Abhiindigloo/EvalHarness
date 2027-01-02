"""The copy of the plugin that the Claude directory reads: complete, working and within the directory's rules."""
import importlib.util
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "tools/build_claude_directory.py"
SPEC = importlib.util.spec_from_file_location("build_claude_directory", TOOL)
builder = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(builder)


class ClaudeDirectoryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.out = Path(self.tmp.name) / "plugin"
        builder.build(self.out)

    def test_copy_meets_the_directory_rules(self):
        self.assertEqual(builder.check(self.out), [])
        run = subprocess.run([sys.executable, str(TOOL), str(Path(self.tmp.name) / "cli")], capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stderr)

    def test_copy_has_every_skill_file_and_a_working_server(self):
        def tree(root):
            return {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file() and "__pycache__" not in p.parts}
        self.assertEqual(tree(self.out / "skills"), tree(ROOT / "skills"))
        messages = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize",
             "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {
                "name": "modelfinder_estimate_memory", "arguments": {"params_b": 7, "bits": 16}}},
        ]
        run = subprocess.run([sys.executable, str(self.out / "mcp/server.py")], capture_output=True, text=True, timeout=60,
                             input="".join(json.dumps(m) + "\n" for m in messages), cwd=self.tmp.name)
        replies = {r["id"]: r["result"] for r in map(json.loads, run.stdout.splitlines()) if "id" in r}
        self.assertEqual(len(replies[2]["tools"]), 11)
        self.assertFalse(replies[3]["isError"])

    def test_readme_names_every_skill(self):
        text = (self.out / "README.md").read_text(encoding="utf-8")
        for skill in (ROOT / "skills").iterdir():
            self.assertIn(f"`{skill.name}`", text)
        self.assertGreater(len(re.findall(r"\w+", text)), 40)

    def test_check_reports_what_the_directory_refuses(self):
        cases = {
            "demo.mp4": (b"\x00", "file type"), "data.jsonl": (b"{}", "file type"), "AGENTS.md": (b"x", "file name"),
            "package.json": (b"{}", "file name"), "big.txt": (b"x" * (256 * 1024 + 1), "256 KiB"),
            "big.png": (b"x" * (5 * 1024 * 1024 + 1), "5 MiB"),
            "install.md": (b"Run `uvx tool==1.0`", "install"), "key.md": (b"export OPENAI_API_KEY=x", "key variable"),
            "link.md": (b"[a](missing.md)", "broken link"),
        }
        for name, (data, expected) in cases.items():
            with self.subTest(name=name):
                (self.out / name).write_bytes(data)
                problems = builder.check(self.out)
                (self.out / name).unlink()
                self.assertTrue(any(p.startswith(name) and expected in p for p in problems), problems)
        path = self.out / ".claude-plugin/plugin.json"
        path.write_text(json.dumps(dict(json.loads(path.read_text()), network={"hosts": []})))
        self.assertIn("plugin.json: field 'network' not accepted", builder.check(self.out))

    def test_build_refuses_symbolic_links(self):
        root = Path(self.tmp.name) / "source"
        shutil.copytree(self.out, root)
        (root / builder.README).parent.mkdir(parents=True)
        shutil.copyfile(ROOT / builder.README, root / builder.README)
        with mock.patch.object(builder, "ROOT", root):
            builder.build(Path(self.tmp.name) / "clean")
            (root / "skills/find-model/outside.md").symlink_to(TOOL)
            with self.assertRaisesRegex(ValueError, "skills/find-model/outside.md"):
                builder.build(Path(self.tmp.name) / "linked")
        self.assertFalse((Path(self.tmp.name) / "linked").exists())

    def test_build_never_overwrites_a_folder(self):
        with self.assertRaises(ValueError):
            builder.build(self.out)


if __name__ == "__main__":
    unittest.main()
