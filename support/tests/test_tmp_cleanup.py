import importlib.util
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest


SPEC = importlib.util.spec_from_file_location(
    "tmp_cleanup", Path(__file__).resolve().parents[2] / "lucidbar/tmp_cleanup.py"
)


class CleanupTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.cleanup = importlib.util.module_from_spec(SPEC)
        SPEC.loader.exec_module(self.cleanup)

    def old(self, name):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"cache")
        stamp = time.time() - 7200
        os.utime(path, (stamp, stamp))
        return path

    def test_removes_only_old_known_cache_files_and_reports_allocated_bytes(self):
        files = [
            self.old("jest_rs/haste-map-" + "a"*32 + "-" + "b"*32 + "-" + "c"*32),
            self.old("jest_rs/jest-transform-cache-" + "a"*32 + "-" + "b"*32 + "/0f/Text_" + "0"*32 + ".map"),
            self.old(f"v8-compile-cache-{os.getuid()}/13.6.1-node.66/zShome.BLOB"),
            self.old("__pycache__/example.cpython-314.pyc"),
        ]
        keep = [self.old("project/__pycache__/test.cpython-314.pyc"),
                self.old("jest_rs/notes.txt"), self.old("app.apk"),
                self.old("__pycache__/recent.cpython-314.pyc")]
        keep[-1].touch()
        expected = sum(p.stat().st_blocks * 512 for p in files)
        self.assertEqual(self.cleanup.clean(self.root), expected)
        self.assertTrue(all(not p.exists() for p in files))
        self.assertTrue(all(p.exists() for p in keep))
        self.assertEqual(self.cleanup.clean(self.root), 0)

    def test_skips_links_and_open_files(self):
        target = self.old("project/test.cpython-314.pyc")
        (self.root / "__pycache__").symlink_to(target.parent)
        active = self.old("jest_rs/perf-cache-" + "a"*32 + "-" + "b"*32)
        linked = self.old("jest_rs/perf-cache-" + "c"*32 + "-" + "d"*32)
        os.link(linked, self.root / "other")
        with active.open():
            self.assertEqual(self.cleanup.clean(self.root), 0)
        self.assertTrue(all(p.exists() for p in (target, active, linked)))
