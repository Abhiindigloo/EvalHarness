"""The copy of the plugin that the Claude directory reads: complete, working and within the directory's rules."""
import contextlib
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
        self.assertEqual(len(replies[2]["tools"]), 13)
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
        path.write_text(json.dumps(dict(json.loads(path.read_text(encoding="utf-8")), network={"hosts": []})))
        self.assertIn("plugin.json: field 'network' not accepted", builder.check(self.out))

    def test_build_never_overwrites_a_folder(self):
        with self.assertRaises(ValueError):
            builder.build(self.out)


@contextlib.contextmanager
def source_copy():
    """A git checkout of just the files the directory copy is built from, which a test can then damage."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve() / "repo"
        for rel in (*builder.FILES, builder.README):
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / rel, root / rel)
        for command in (["init", "-q"], ["add", "-A"]):
            subprocess.run(["git", "-C", str(root), *command], check=True, capture_output=True)
        with mock.patch.object(builder, "ROOT", root):
            yield root, root.parent / "out"


def link(path: Path, target: Path) -> None:
    try:
        path.symlink_to(target, target_is_directory=target.is_dir())
    except OSError as error:  # Windows without developer mode
        raise unittest.SkipTest(f"this system cannot create symbolic links: {error}")


class PackagingSourceTest(unittest.TestCase):
    """Nothing outside the approved, tracked files can reach the published copy."""

    def assert_refused(self, out, pattern):
        with self.assertRaisesRegex(ValueError, pattern):
            builder.build(out)
        self.assertFalse(out.exists(), "a refused build must leave nothing behind")

    def test_linked_file_is_refused(self):
        with source_copy() as (root, out):
            outside = root.parent / "private.md"
            outside.write_text("private")
            (root / "skills/find-model/SKILL.md").unlink()
            link(root / "skills/find-model/SKILL.md", outside)
            self.assert_refused(out, "skills/find-model/SKILL.md: symbolic links")

    def test_linked_parent_folder_is_refused(self):
        for folder in ("mcp", ".claude-plugin", "skills", "skills/eval-models/scripts", "tools"):
            with self.subTest(folder=folder), source_copy() as (root, out):
                outside = root.parent / "outside"
                shutil.move(str(root / folder), str(outside))
                link(root / folder, outside)
                self.assert_refused(out, "symbolic links are not accepted")

    def test_untracked_and_ignored_files_are_refused(self):
        with source_copy() as (root, out):
            (root / ".gitignore").write_text("*.local.json\n")
            subprocess.run(["git", "-C", str(root), "rm", "-q", "--cached", "mcp/server.py"], check=True)
            self.assert_refused(out, "mcp/server.py: not tracked by git")

    def test_files_that_are_not_approved_are_left_out(self):
        with source_copy() as (root, out):
            extras = ("skills/eval-models/.env", "skills/eval-models/credentials.json", "skills/eval-models/evals/private.jsonl",
                      "skills/eval-models/.venv/bin/python", "skills/find-model/__pycache__/x.pyc", "mcp/notes.md")
            for rel in extras:
                (root / rel).parent.mkdir(parents=True, exist_ok=True)
                (root / rel).write_text("OPENAI_API_KEY=private")
            subprocess.run(["git", "-C", str(root), "add", "-A", "-f"], check=True)  # committed by mistake
            builder.build(out)
            built = {p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file()}
            self.assertEqual(built, {*builder.FILES, "README.md"})

    def test_a_key_in_an_approved_file_is_refused_without_being_shown(self):
        key = "sk-ant-" + "Q" * 40
        with source_copy() as (root, out):
            with open(root / "skills/find-model/SKILL.md", "a", encoding="utf-8") as handle:
                handle.write(f"\n{key}\n")
            with self.assertRaises(ValueError) as caught:
                builder.build(out)
            self.assertIn("skills/find-model/SKILL.md: contains what looks like a key", str(caught.exception))
            self.assertNotIn(key, str(caught.exception))

    def test_a_source_archive_without_git_still_builds(self):
        with source_copy() as (root, out):
            (root / ".git").rename(root.parent / "git-away")
            builder.build(out)
            self.assertEqual(builder.check(out), [])

    def test_a_broken_git_checkout_is_an_error_not_a_pass(self):
        with source_copy() as (root, out):
            (root / ".git" / "HEAD").unlink()
            self.assert_refused(out, "git could not list the tracked files")


if __name__ == "__main__":
    unittest.main()
