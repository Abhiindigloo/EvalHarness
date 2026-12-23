#!/usr/bin/env python3
"""Build the copy of the plugin that the Claude plugin directory reads, and check it against the directory's rules.

    python3 tools/build_claude_directory.py OUTPUT_FOLDER

The directory scans every file next to the plugin, so tests, fixtures, videos and build files cause refusals.
This copies only what an installed plugin needs. It writes nothing outside OUTPUT_FOLDER, which must be new or empty.
Rules: https://claude.com/docs/plugins/pre-submission-checklist
"""
from __future__ import annotations

import json
import re
import shutil
import sys
from pathlib import Path
from typing import List

ROOT = Path(__file__).resolve().parents[1]
FILES = (".claude-plugin/plugin.json", ".claude-plugin/icon.png", ".mcp.json", "mcp/server.py", "LICENSE",
         "PRIVACY.md", "TERMS.md", "SECURITY.md", "SUPPORT.md", "DATA-PROTECTION.md")
README = "tools/claude-directory/README.md"

IMAGES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico"}
# Python files and a local MCP server need a Verified organization. Every other type here is open to all.
TEXT = {".md", ".txt", ".json", ".yaml", ".yml", ".py"}
REFUSED_NAMES = {"claude.md", "claude.local.md", "agents.md", "package.json", "package-lock.json", "pyproject.toml",
                 "requirements.txt", ".npmrc", "uv.toml", "bunfig.toml"}
MANIFEST_FIELDS = {"$schema", "name", "displayName", "description", "version", "skills", "author", "homepage",
                   "repository", "keywords", "license", "icon", "mcpServers"}
MAX_FILES, MAX_FILE, MAX_IMAGE, MAX_TEXT = 512, 256 * 1024, 5 * 1024 * 1024, 500 * 1024
INSTALLER = re.compile(r"\b(?:npx|bunx|uvx|pipx run|uv run|pip3? install|npm (?:install|run)|brew install)\b|\bcurl\b[^\n]*\|")
KEY_VARIABLE = re.compile(r"\$\{?[A-Z][A-Z0-9_]*(?:KEY|TOKEN|SECRET)\b|\bexport [A-Z0-9_]*(?:KEY|TOKEN|SECRET)\b")
LINK = re.compile(r"\]\((?!https?:|mailto:|#)([^)#\s]+)")


def build(out: Path) -> None:
    """Copy the plugin's own files into `out`."""
    if out.exists() and (not out.is_dir() or any(out.iterdir())):
        raise ValueError(f"{out} already exists and is not an empty folder")
    # Copying follows links, so a link could publish a file from outside the plugin.
    sources = [ROOT / rel for rel in (*FILES, README)] + [ROOT / "skills", *(ROOT / "skills").rglob("*")]
    links = [p.relative_to(ROOT).as_posix() for p in sources if p.is_symlink()]
    if links:
        raise ValueError(f"symbolic links are not accepted: {', '.join(links)}")
    out.mkdir(parents=True, exist_ok=True)
    for rel in FILES:
        (out / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / rel, out / rel)
    shutil.copyfile(ROOT / README, out / "README.md")
    shutil.copytree(ROOT / "skills", out / "skills", ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".*"))


def check(out: Path) -> List[str]:
    """Return every known problem that would make the directory refuse or hold the copy."""
    problems: List[str] = []
    files = sorted(p for p in out.rglob("*") if p.is_file())
    text_bytes = 0
    for path in files:
        rel, kind, size = path.relative_to(out).as_posix(), path.suffix.lower(), path.stat().st_size
        if path.name.lower() in REFUSED_NAMES or "node_modules" in path.parts:
            problems.append(f"{rel}: refused file name")
        if kind in IMAGES:
            if size > MAX_IMAGE:
                problems.append(f"{rel}: over 5 MiB")
            continue
        if kind not in TEXT and path.name != "LICENSE":
            problems.append(f"{rel}: file type not accepted")
        if size > MAX_FILE:
            problems.append(f"{rel}: over 256 KiB")
        text_bytes += size
        text = path.read_text(encoding="utf-8", errors="replace")
        if kind == ".md":
            if INSTALLER.search(text):
                problems.append(f"{rel}: shows an install or download command")
            if KEY_VARIABLE.search(text):
                problems.append(f"{rel}: shows a key variable")
            problems += [f"{rel}: broken link to {target}" for target in LINK.findall(text)
                         if not (path.parent / target).exists()]
    if len(files) > MAX_FILES:
        problems.append(f"{len(files)} files, over {MAX_FILES}")
    if text_bytes > MAX_TEXT:
        problems.append(f"{text_bytes // 1024} KiB of text, over {MAX_TEXT // 1024}")
    manifest = json.loads((out / ".claude-plugin/plugin.json").read_text(encoding="utf-8"))
    problems += [f"plugin.json: field '{key}' not accepted" for key in sorted(set(manifest) - MANIFEST_FIELDS)]
    if manifest.get("icon") != "./.claude-plugin/icon.png":
        problems.append("plugin.json: icon must be ./.claude-plugin/icon.png")
    extra = set(json.loads((out / ".mcp.json").read_text(encoding="utf-8"))) - {"mcpServers"}
    problems += [f".mcp.json: field '{key}' not accepted" for key in sorted(extra)]
    return problems


def main(argv: List[str]) -> int:
    if len(argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    out = Path(argv[1])
    try:
        build(out)
        problems = check(out)
    except (OSError, ValueError) as error:
        print(f"Could not build: {error}", file=sys.stderr)
        return 1
    if problems:
        print("The Claude directory would refuse or hold this copy:\n- " + "\n- ".join(problems), file=sys.stderr)
        return 1
    print(f"Built {sum(1 for p in out.rglob('*') if p.is_file())} files in {out}. "
          "It contains Python and a local MCP server, so the publisher must be a Verified organization.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
