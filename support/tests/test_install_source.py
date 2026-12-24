import os
from pathlib import Path
import sqlite3
import subprocess
import tempfile
import unittest


class SourceGuard(unittest.TestCase):
    def test_compatible_and_incompatible_history(self):
        installer = Path(__file__).resolve().parents[2] / "install.sh"
        with tempfile.TemporaryDirectory() as tmp:
            env = {"HOME": tmp, "XDG_STATE_HOME": tmp, "PATH": os.defpath}
            def check():
                return subprocess.run(["bash", installer, "--help"], env=env, capture_output=True).returncode
            history = Path(tmp, "lucid/wallpaper-library/preview-history/history.sqlite3")
            history.parent.mkdir(parents=True)
            self.assertEqual(check(), 0)
            with sqlite3.connect(history) as db:
                db.execute("CREATE TABLE history (key TEXT)")
                db.execute("CREATE TABLE extra (id TEXT)")
                self.assertEqual(check(), 0)
                db.execute("INSERT INTO extra VALUES ('item')")
            before = history.read_bytes()
            self.assertNotEqual(check(), 0)
            self.assertEqual(history.read_bytes(), before)
            history.write_bytes(b"invalid database")
            self.assertNotEqual(check(), 0)

    def test_other_source_is_protected(self):
        installer = Path(__file__).resolve().parents[2] / "install.sh"
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp, ".config/lucid/update-source")
            target.parent.mkdir(parents=True)
            target.write_text("another/source")
            result = subprocess.run(["bash", installer, "--help"], env={"HOME": tmp, "PATH": os.defpath},
                                    capture_output=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(target.read_text(), "another/source")
