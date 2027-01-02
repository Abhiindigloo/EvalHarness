#!/usr/bin/env python3
"""Check the built wheel and sdist before they are published, then run the server from the installed wheel.

    python -m build && python tests/check_package.py dist

Fails if a package holds a file that is not on the approved list below, misses one, differs from the source tree,
declares a dependency, or does not work once installed. Standard library only; the install uses no package index.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tarfile
import tempfile
import venv
import zipfile
from email.parser import Parser
from pathlib import Path
from typing import Dict, List, Tuple

ROOT = Path(__file__).resolve().parents[1]

# The approved package contents. Adding a file to the package means adding it here, on purpose.
SKILL_FILES = (
    "skills/eval-models/SKILL.md",
    "skills/eval-models/assets/example-config.json",
    "skills/eval-models/references/config-schema.md",
    "skills/eval-models/scripts/eval_models.py",
    "skills/eval-models/scripts/mf_core.py",
    "skills/eval-models/scripts/repo_scan.py",
    "skills/find-model/SKILL.md",
    "skills/find-model/references/analytics.md",
    "skills/find-model/references/coding-tasks.md",
    "skills/find-model/references/selection-rubric.md",
    "skills/migrate-model/SKILL.md",
    "skills/route-models/SKILL.md",
    "skills/route-models/assets/router.py",
    "skills/route-models/scripts/make_routing.py",
    "skills/route-models/scripts/mf_core.py",
    "skills/size-local-model/SKILL.md",
    "skills/size-local-model/scripts/estimate_memory.py",
)
SKILLS = {"eval-models", "find-model", "migrate-model", "route-models", "size-local-model"}
TOOL_COUNT = 11
SDIST_FILES = SKILL_FILES + ("mcp/server.py", "pypi/__init__.py", "README.md", "LICENSE", "pyproject.toml", ".gitignore")
DIST_INFO = ("METADATA", "WHEEL", "entry_points.txt", "RECORD")  # written by the build, so there is no source to compare


def wheel_sources(version: str) -> Dict[str, str]:
    """{path in the wheel: path in the repository} for every file copied from the source tree."""
    sources = {f"model_finder_mcp/{rel}": rel for rel in SKILL_FILES}
    sources["model_finder_mcp/__init__.py"] = "pypi/__init__.py"
    sources["model_finder_mcp/server.py"] = "mcp/server.py"
    sources[f"model_finder_mcp-{version}.dist-info/licenses/LICENSE"] = "LICENSE"
    return sources


def read_wheel(path: Path) -> Tuple[Dict[str, bytes], List[str]]:
    with zipfile.ZipFile(path) as zf:
        infos = [i for i in zf.infolist() if not i.is_dir()]
        links = [f"{i.filename}: symbolic link" for i in infos if (i.external_attr >> 16) & 0o170000 == 0o120000]
        return {i.filename: zf.read(i) for i in infos}, links


def read_sdist(path: Path) -> Tuple[Dict[str, bytes], List[str]]:
    files: Dict[str, bytes] = {}
    odd: List[str] = []
    with tarfile.open(path, "r:gz") as tf:
        for member in tf.getmembers():
            if member.isfile():
                files[member.name] = tf.extractfile(member).read()  # type: ignore[union-attr]
            elif not member.isdir():
                odd.append(f"{member.name}: not a regular file")
    return files, odd


def compare(label: str, files: Dict[str, bytes], sources: Dict[str, str], generated: List[str]) -> List[str]:
    """Problems between a package's files and the approved list, including any content that differs from the source."""
    expected = set(sources) | set(generated)
    problems = [f"{label}: unexpected file {name}" for name in sorted(set(files) - expected)]
    problems += [f"{label}: missing file {name}" for name in sorted(expected - set(files))]
    problems += [f"{label}: {name} differs from {rel}" for name, rel in sorted(sources.items())
                 if name in files and files[name] != (ROOT / rel).read_bytes()]
    return problems


def check_metadata(label: str, text: bytes, version: str) -> List[str]:
    meta = Parser().parsestr(text.decode("utf-8"))
    problems = []
    if meta["Name"] != "model-finder-mcp" or meta["Version"] != version:
        problems.append(f"{label}: metadata says {meta['Name']} {meta['Version']}, expected model-finder-mcp {version}")
    if meta.get_all("Requires-Dist"):
        problems.append(f"{label}: declares dependencies {meta.get_all('Requires-Dist')}")
    return problems


def check_files(wheel: Path, sdist: Path, version: str) -> List[str]:
    """Every problem with the contents of the two packages."""
    info, top = f"model_finder_mcp-{version}.dist-info", f"model_finder_mcp-{version}"
    files, problems = read_wheel(wheel)
    problems = [f"wheel: {p}" for p in problems]
    problems += compare("wheel", files, wheel_sources(version), [f"{info}/{name}" for name in DIST_INFO])
    problems += check_metadata("wheel", files.get(f"{info}/METADATA", b""), version)
    files, odd = read_sdist(sdist)
    problems += [f"sdist: {p}" for p in odd]
    problems += compare("sdist", files, {f"{top}/{rel}": rel for rel in SDIST_FILES}, [f"{top}/PKG-INFO"])
    problems += check_metadata("sdist", files.get(f"{top}/PKG-INFO", b""), version)
    return problems


def rpc(command: List[str], cwd: Path, env: Dict[str, str], messages: List[dict]) -> Tuple[Dict[int, dict], int, str]:
    """Send every message, close stdin and return ({id: response}, exit code, stderr)."""
    run = subprocess.run(command, input="".join(json.dumps(m) + "\n" for m in messages), cwd=cwd, env=env,
                         capture_output=True, text=True, timeout=60)
    replies = [json.loads(line) for line in run.stdout.splitlines() if line.strip()]
    return {r["id"]: r for r in replies if "id" in r}, run.returncode, run.stderr


def smoke_test(wheel: Path, version: str) -> List[str]:
    """Install the wheel into an empty environment and use it the way an MCP client does."""
    problems: List[str] = []
    with tempfile.TemporaryDirectory() as tmp:
        env_dir, work = Path(tmp) / "env", Path(tmp) / "work"
        work.mkdir()
        venv.create(env_dir, with_pip=True)
        bin_dir = env_dir / ("Scripts" if os.name == "nt" else "bin")
        subprocess.run([str(bin_dir / "python"), "-m", "pip", "install", "--quiet", "--disable-pip-version-check",
                        "--no-index", "--no-deps", str(wheel.resolve())], check=True)
        # Only what a process needs to start: no API keys, and nothing that points back at this repository.
        env = {k: os.environ[k] for k in ("PATH", "SYSTEMROOT", "TEMP", "TMP") if k in os.environ}
        calls = [
            {"id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                                                         "clientInfo": {"name": "check_package", "version": "1"}}},
            {"method": "notifications/initialized"},
            {"id": 2, "method": "tools/list"},
            {"id": 3, "method": "tools/call", "params": {"name": "modelfinder_estimate_memory",
                                                         "arguments": {"params_b": 7, "bits": 16}}},
            {"id": 4, "method": "tools/call", "params": {"name": "modelfinder_estimate_memory", "arguments": []}},
        ]
        replies, code, stderr = rpc([str(bin_dir / "model-finder-mcp")], work, env, [{"jsonrpc": "2.0", **c} for c in calls])
        results = {i: replies.get(i, {}).get("result", {}) for i in (1, 2, 3, 4)}
        if results[1].get("serverInfo", {}).get("version") != version:
            problems.append(f"installed server reports {results[1].get('serverInfo')}, expected version {version}")
        tools = results[2].get("tools", [])
        if len(tools) != TOOL_COUNT:
            problems.append(f"installed server lists {len(tools)} tools, expected {TOOL_COUNT}")
        problems += [f"{t['name']} is not declared read-only" for t in tools if not t.get("annotations", {}).get("readOnlyHint")]
        if not results[3].get("content") or results[3].get("isError"):
            problems.append(f"a valid tool call failed: {replies.get(3)}")
        if not results[4].get("isError"):
            problems.append("a tool call whose arguments are a list was accepted")
        if code != 0 or stderr.strip():
            problems.append(f"server exited with {code}, stderr: {stderr.strip()[:300]!r}")
        if any(work.iterdir()):
            problems.append(f"server wrote files: {sorted(p.name for p in work.iterdir())}")
        skills = {p.parent.name for p in env_dir.rglob("model_finder_mcp/skills/*/SKILL.md")}
        if skills != SKILLS:
            problems.append(f"installed skills are {sorted(skills)}, expected {sorted(SKILLS)}")
    return problems


def find_packages(dist: Path) -> Tuple[Path, Path, str]:
    """The one wheel and one sdist in `dist`, and the version in the wheel's name."""
    wheels, sdists = sorted(dist.glob("*.whl")), sorted(dist.glob("*.tar.gz"))
    others = sorted(p.name for p in dist.iterdir() if p not in wheels + sdists)
    if len(wheels) != 1 or len(sdists) != 1 or others:
        raise ValueError(f"{dist} must hold exactly one wheel and one sdist, found {sorted(p.name for p in dist.iterdir())}")
    version = wheels[0].name.split("-")[1]
    if sdists[0].name != f"model_finder_mcp-{version}.tar.gz":
        raise ValueError(f"{wheels[0].name} and {sdists[0].name} are different versions")
    return wheels[0], sdists[0], version


def main(argv: List[str]) -> int:
    if len(argv) != 2:
        print("Usage: python tests/check_package.py DIST_FOLDER", file=sys.stderr)
        return 2
    try:
        wheel, sdist, version = find_packages(Path(argv[1]))
        problems = check_files(wheel, sdist, version) or smoke_test(wheel, version)
    except (OSError, ValueError, zipfile.BadZipFile, tarfile.TarError, subprocess.SubprocessError) as exc:
        problems = [f"{type(exc).__name__}: {exc}"]
    if problems:
        print("Package check failed:\n  " + "\n  ".join(problems), file=sys.stderr)
        return 1
    print(f"Package check passed: {version}, {TOOL_COUNT} tools, {len(SKILLS)} skills, no dependencies")
    for path in (wheel, sdist):
        print(f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
