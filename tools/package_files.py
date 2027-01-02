"""The files Model Finder ships, and the checks they must pass before anything is packaged.

Shared by tools/build_claude_directory.py (the Claude directory copy) and tests/check_package.py (the PyPI
packages). Shipping a new file means adding it here, on purpose: nothing is packaged because it happens to be in
a folder. Standard library only.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Iterable, List, Optional, Set

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/eval-models/scripts"))
import mf_core  # noqa: E402

SKILL_FILES = (
    "skills/compare-runs/SKILL.md",
    "skills/eval-models/SKILL.md",
    "skills/eval-models/assets/example-config.json",
    "skills/eval-models/references/config-schema.md",
    "skills/eval-models/scripts/eval_models.py",
    "skills/eval-models/scripts/mf_core.py",
    "skills/eval-models/scripts/repo_scan.py",
    "skills/eval-models/scripts/run_analysis.py",
    "skills/find-model/SKILL.md",
    "skills/find-model/references/analytics.md",
    "skills/find-model/references/coding-tasks.md",
    "skills/find-model/references/selection-rubric.md",
    "skills/fix-failures/SKILL.md",
    "skills/guard-quality/SKILL.md",
    "skills/migrate-model/SKILL.md",
    "skills/route-models/SKILL.md",
    "skills/route-models/assets/router.py",
    "skills/route-models/scripts/make_routing.py",
    "skills/route-models/scripts/mf_core.py",
    "skills/size-local-model/SKILL.md",
    "skills/size-local-model/scripts/estimate_memory.py",
)
SKILLS = {rel.split("/")[1] for rel in SKILL_FILES}


def tracked_files(root: Path) -> Optional[Set[str]]:
    """Every file git tracks under `root`, or None when `root` is not a git checkout (a source archive)."""
    if not (root / ".git").exists():
        return None
    run = subprocess.run(["git", "-C", str(root), "ls-files", "-z"], capture_output=True, timeout=60)
    if run.returncode:
        raise ValueError(f"git could not list the tracked files: {run.stderr.decode('utf-8', 'replace').strip()[:300]}")
    return {name for name in run.stdout.decode("utf-8", "surrogateescape").split("\0") if name}


def has_link(root: Path, rel: str) -> bool:
    """True when `rel`, or any folder above it, is a link that leads somewhere else. Copying follows links, so
    either could publish a file from outside the repository. Comparing real paths also covers Windows junctions."""
    return os.path.realpath(root / rel) != os.path.join(os.path.realpath(root), *rel.split("/"))


def holds_secret(data: bytes) -> bool:
    """True when the bytes contain what looks like an API key or a private key."""
    return bool(mf_core.detect_sensitive(data.decode("utf-8", "replace")).get(mf_core.SECRET_CATEGORY))


def source_problems(root: Path, files: Iterable[str]) -> List[str]:
    """Why each of these files must not be packaged. Git ignores credentials and private evaluation data, so a
    file that git does not track is refused even when its name is on the approved list."""
    tracked = tracked_files(root)
    problems: List[str] = []
    for rel in files:
        path = root / rel
        if has_link(root, rel):
            problems.append(f"{rel}: symbolic links are not accepted")
        elif not path.is_file():
            problems.append(f"{rel}: missing")
        elif tracked is not None and rel not in tracked:
            problems.append(f"{rel}: not tracked by git")
        elif holds_secret(path.read_bytes()):
            problems.append(f"{rel}: contains what looks like a key")
    return problems
