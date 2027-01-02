"""tests/check_package.py must reject every kind of wrong package. The packages here are synthetic; CI checks real builds."""
import contextlib
import importlib.util
import io
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("check_package", ROOT / "tests/check_package.py")
checker = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(checker)

VERSION = "9.9.9"
METADATA = f"Metadata-Version: 2.4\nName: model-finder-mcp\nVersion: {VERSION}\n\nText\n".encode()


class PackageCheckTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dist = Path(tmp.name)
        info, top = f"model_finder_mcp-{VERSION}.dist-info", f"model_finder_mcp-{VERSION}"
        self.wheel = {name: (ROOT / rel).read_bytes() for name, rel in checker.wheel_sources(VERSION).items()}
        self.wheel.update({f"{info}/{name}": METADATA if name == "METADATA" else b"" for name in checker.DIST_INFO})
        self.sdist = {f"{top}/{rel}": (ROOT / rel).read_bytes() for rel in checker.SDIST_FILES}
        self.sdist[f"{top}/PKG-INFO"] = METADATA
        self.info, self.top = info, top

    def problems(self, link=None):
        wheel, sdist = self.dist / f"{self.top}-py3-none-any.whl", self.dist / f"{self.top}.tar.gz"
        with zipfile.ZipFile(wheel, "w") as zf:
            for name, data in self.wheel.items():
                zf.writestr(name, data)
        with tarfile.open(sdist, "w:gz") as tf:
            for name, data in self.sdist.items():
                member = tarfile.TarInfo(name)
                member.size = len(data)
                tf.addfile(member, io.BytesIO(data))
            if link:
                member = tarfile.TarInfo(f"{self.top}/{link}")
                member.type, member.linkname = tarfile.SYMTYPE, "/etc/passwd"
                tf.addfile(member)
        return checker.check_files(*checker.find_packages(self.dist))

    def test_correct_packages_pass(self):
        self.assertEqual(self.problems(), [])

    def test_approved_list_matches_the_tracked_skill_files(self):
        tracked = checker.tracked_files(ROOT)
        if tracked is None:
            self.skipTest("not a git checkout")
        self.assertEqual({rel for rel in tracked if rel.startswith("skills/")}, set(checker.SKILL_FILES))

    def test_keys_in_a_package_are_refused_without_being_shown(self):
        key = b"sk-ant-" + b"Q" * 40
        self.wheel[f"{self.info}/RECORD"] = key
        self.assertEqual(self.problems(), [f"wheel: {self.info}/RECORD contains what looks like a key"])

    def test_extra_files_are_refused(self):
        self.wheel["model_finder_mcp/skills/eval-models/.env"] = b"KEY=value"
        self.sdist[f"{self.top}/docs/README.md"] = b"stray"
        self.assertEqual(self.problems(), ["wheel: unexpected file model_finder_mcp/skills/eval-models/.env",
                                           f"sdist: unexpected file {self.top}/docs/README.md"])

    def test_missing_and_changed_files_are_refused(self):
        del self.wheel["model_finder_mcp/skills/migrate-model/SKILL.md"]
        self.wheel["model_finder_mcp/server.py"] += b"\n# changed\n"
        self.assertEqual(self.problems(), ["wheel: missing file model_finder_mcp/skills/migrate-model/SKILL.md",
                                           "wheel: model_finder_mcp/server.py differs from mcp/server.py"])

    def test_dependencies_and_a_wrong_version_are_refused(self):
        self.wheel[f"{self.info}/METADATA"] = METADATA.replace(b"\n\nText", b"\nRequires-Dist: requests\n\nText")
        self.sdist[f"{self.top}/PKG-INFO"] = METADATA.replace(VERSION.encode(), b"1.0.0")
        first, second = self.problems()
        self.assertIn("declares dependencies ['requests']", first)
        self.assertIn("metadata says model-finder-mcp 1.0.0", second)

    def test_links_are_refused(self):
        self.assertEqual(self.problems(link="skills/link"), [f"sdist: {self.top}/skills/link: not a regular file"])

    def test_the_folder_must_hold_one_wheel_and_one_sdist_of_one_version(self):
        self.problems()
        (self.dist / "notes.txt").write_text("stray")
        with self.assertRaisesRegex(ValueError, "exactly one wheel and one sdist"):
            checker.find_packages(self.dist)
        (self.dist / "notes.txt").unlink()
        (self.dist / f"{self.top}.tar.gz").rename(self.dist / "model_finder_mcp-1.0.0.tar.gz")
        with self.assertRaisesRegex(ValueError, "different versions"):
            checker.find_packages(self.dist)
        with contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(checker.main(["check_package.py", str(self.dist)]), 1)
        self.assertIn("different versions", err.getvalue())


if __name__ == "__main__":
    unittest.main()
