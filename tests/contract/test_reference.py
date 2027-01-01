from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]


class ReferenceTest(unittest.TestCase):
    def test_published_files_match_sources(self):
        generator = runpy.run_path(str(ROOT / "tools/build_reference.py"))
        for path, content in generator["render"]().items():
            self.assertEqual(path.read_bytes(), content.encode(), f"Regenerate {path.name} with tools/build_reference.py")

    def test_bin_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            bindir = directory / "bin"
            shutil.copytree(ROOT / "bin", bindir, ignore=shutil.ignore_patterns("__pycache__"))
            for command in ("dirname", "python3"):
                (bindir / command).symlink_to(shutil.which(command))

            def run(*args):
                return subprocess.run(["hr", "--llms", *args], cwd=directory, capture_output=True,
                                      env={"PATH": str(bindir), "HOME": str(directory)}, timeout=10)

            self.assertEqual(run().stdout, (ROOT / "llms.txt").read_bytes())
            self.assertEqual(run("all").stdout, (bindir / "llms-all.txt").read_bytes())
            self.assertIn(b"hr message result", run("messaging").stdout)
            self.assertIn(b"hr forge", run("interactive").stdout)
            self.assertIn(b"message.result", run("api").stdout)
            self.assertNotIn(b"mission.accept", run("api").stdout)
            self.assertEqual(run("../hr").returncode, 2)
            self.assertEqual(list(directory.iterdir()), [bindir])
