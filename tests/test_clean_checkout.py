import hashlib
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
REAL_DEFAULT_DB = Path.home() / ".local/share/nexus/nexus.db"
IGNORE = shutil.ignore_patterns(
    ".git",
    "__pycache__",
    "*.pyc",
    "*.pyo",
    "*.db",
    "*.db-wal",
    "*.db-shm",
    ".venv",
)


def sha256(path: Path):
    if not path.is_file():
        return None
    return hashlib.sha256(path.read_bytes()).hexdigest()


class CleanCheckoutTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.staging = self.root / "checkout"
        shutil.copytree(REPO_ROOT, self.staging, ignore=IGNORE)

        self.home = self.root / "home"
        self.home.mkdir()
        self.xdg = self.root / "xdg"
        self.xdg.mkdir()

        self.env = os.environ.copy()
        self.env.update(
            {
                "HOME": str(self.home),
                "XDG_DATA_HOME": str(self.xdg),
                "PYTHONPATH": str(self.staging),
                "PYTHONDONTWRITEBYTECODE": "1",
                "NO_COLOR": "1",
                "TERM": "dumb",
            }
        )
        self.env.pop("NEXUS_DB", None)
        self.real_db_hash = sha256(REAL_DEFAULT_DB)

    def tearDown(self):
        self.assertEqual(sha256(REAL_DEFAULT_DB), self.real_db_hash)

    def run_nexus(self, *args, input_text=None):
        return subprocess.run(
            [sys.executable, "-S", "-m", "nexus", *args],
            cwd=self.staging,
            env=self.env,
            input=input_text if input_text is not None else "",
            text=True,
            capture_output=True,
            timeout=30,
        )

    def assert_ok(self, result):
        self.assertEqual(
            result.returncode,
            0,
            msg=f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}",
        )

    def test_clean_copy_runs_cli_lifecycle(self):
        version = self.run_nexus("--version")
        self.assert_ok(version)
        self.assertIn("NEXUS 0.1.0", version.stdout)

        init = self.run_nexus("init")
        self.assert_ok(init)
        self.assertIn("Initialized database.", init.stdout)

        add = self.run_nexus(
            "add", "--name", "Clean Checkout", "--repo", "owner/repo"
        )
        self.assert_ok(add)
        match = re.search(r"\(([0-9a-f]{8})\)", add.stdout)
        self.assertIsNotNone(match, add.stdout)
        prefix = match.group(1)

        listing = self.run_nexus("list")
        self.assert_ok(listing)
        self.assertIn("Clean Checkout", listing.stdout)

        show = self.run_nexus("show", prefix)
        self.assert_ok(show)
        self.assertIn("Clean Checkout", show.stdout)
        self.assertIn("added", show.stdout)

        retire = self.run_nexus(
            "retire", prefix, "--reason", "clean-checkout", "--yes"
        )
        self.assert_ok(retire)
        self.assertIn("Record and history preserved.", retire.stdout)

        status = self.run_nexus("status")
        self.assert_ok(status)
        self.assertIn("Integrity       : ok", status.stdout)
        self.assertIn("Servers         : 1 total", status.stdout)

        db_path = self.xdg / "nexus" / "nexus.db"
        self.assertTrue(db_path.is_file())
        self.assertEqual(stat.S_IMODE(db_path.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(db_path.parent.stat().st_mode), 0o700)

    def test_clean_copy_runs_menu_and_launcher(self):
        self.assert_ok(self.run_nexus("init"))

        menu = self.run_nexus(input_text="0\n")
        self.assert_ok(menu)
        self.assertIn("1. View Registry", menu.stdout)
        self.assertIn("0. Exit", menu.stdout)

        launcher = self.staging / "bin" / "nexus"
        self.assertTrue(os.access(launcher, os.X_OK))
        result = subprocess.run(
            [sys.executable, str(launcher), "--version"],
            cwd=self.staging,
            env=self.env,
            text=True,
            capture_output=True,
            timeout=30,
        )
        self.assertEqual(result.returncode, 0, msg=result.stderr)
        self.assertIn("NEXUS 0.1.0", result.stdout)

    def test_clean_copy_uses_standard_library_only(self):
        result = subprocess.run(
            [
                sys.executable,
                "-S",
                "-c",
                "import nexus, nexus.cli, nexus.db; print('ok')",
            ],
            cwd=self.staging,
            env=self.env,
            text=True,
            capture_output=True,
            timeout=30,
        )
        self.assertEqual(result.returncode, 0, msg=result.stderr)
        self.assertEqual(result.stdout.strip(), "ok")

    def test_clean_copy_leaves_no_local_artifacts(self):
        self.assert_ok(self.run_nexus("init"))
        artifacts = [
            path
            for path in self.staging.rglob("*")
            if path.name == "__pycache__"
            or path.suffix in {".pyc", ".pyo", ".db", ".db-wal", ".db-shm"}
        ]
        self.assertEqual(artifacts, [])


if __name__ == "__main__":
    unittest.main()
