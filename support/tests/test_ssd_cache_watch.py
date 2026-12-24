import json
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from lucidbar import ssd_cache_watch as cache


class CacheWatchTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.path = self.root / "parent/cache"
        self.path.mkdir(parents=True)
        self.watch = cache.CacheWatch({"Test cache": self.path})
        self.addCleanup(self.watch.close)
        self.state = {}

    def poll(self, now=100):
        with patch.object(self.watch, "_start"):
            return self.watch.poll(now, self.state)

    def test_changed_path_with_same_label_starts_a_new_baseline(self):
        self.assertEqual(self.poll(), [])
        state = json.loads(json.dumps(self.state))
        other = self.root / "different"
        other.mkdir()
        watcher = cache.CacheWatch({"Test cache": other})
        self.addCleanup(watcher.close)
        with patch.object(watcher, "_start"):
            self.assertEqual(watcher.poll(110, state), [])
        self.assertNotIn("loss", state["Test cache"])
        self.assertNotIn(str(other), json.dumps(state))

    def test_initial_observation_and_nested_disappearance(self):
        self.assertEqual(self.poll(), [])
        self.path.rmdir()
        self.path.parent.rmdir()
        self.assertEqual(self.poll(110), [
            {"time": 110, "name": "Test cache", "kind": "deleted", "bytes": None},
        ])
        self.assertEqual(self.poll(120), [])

    def test_replacement_survives_serializing_state_and_regrowth_is_deduplicated(self):
        self.assertEqual(self.poll(), [])
        self.state = json.loads(json.dumps(self.state))
        (self.root / "replacement").mkdir()
        self.path.rename(self.root / "original")
        (self.root / "replacement").rename(self.path)
        self.assertEqual(self.poll(110), [
            {"time": 110, "name": "Test cache", "kind": "replaced", "bytes": None},
        ])
        self.assertEqual(self.poll(120), [])
        record = self.state["Test cache"]
        size = self.path.stat().st_size
        self.assertIsNone(cache.record_size(record, "Test cache", 120, size, size))
        self.assertEqual(cache.record_size(record, "Test cache", 130, size + 250, size),
                         {"time": 130, "name": "Test cache", "kind": "regenerated", "bytes": size + 250})
        self.assertIsNone(cache.record_size(record, "Test cache", 140, size + 500, size))

    def test_shrink_then_regrowth_use_two_measured_thresholds(self):
        record = {}
        self.assertIsNone(cache.record_size(record, "A", 0, 2_000_000_000, 0))
        self.assertEqual(cache.record_size(record, "A", 900, 1_000_000_000, 0),
                         {"time": 900, "name": "A", "kind": "shrunk", "bytes": 1_000_000_000})
        self.assertIsNone(cache.record_size(record, "A", 930, 1_255_999_999, 0))
        self.assertEqual(cache.record_size(record, "A", 960, 1_256_000_000, 0),
                         {"time": 960, "name": "A", "kind": "regenerated", "bytes": 256_000_000})
        self.assertIsNone(cache.record_size(record, "A", 990, 1_257_000_000, 0))

    def test_symlinks_and_missing_mounts_do_not_emit_deletions(self):
        self.assertEqual(self.poll(), [])
        self.path.rename(self.root / "original")
        self.path.symlink_to(self.root / "missing")
        self.assertEqual(self.poll(110), [])
        self.path.unlink()
        previous = self.state["Test cache"]["mount"]
        with patch.object(cache, "mounts", return_value=[(Path("/"), [0, "different", "42"])]):
            self.assertEqual(self.poll(120), [])
        self.assertEqual(self.state["Test cache"]["mount"], previous)

    def test_first_absent_observation_is_not_reported_as_loss(self):
        self.path.rmdir()
        self.assertEqual(self.poll(), [])
        self.path.mkdir()
        self.assertEqual(self.poll(110), [])
        record = self.state["Test cache"]
        self.assertIsNone(cache.record_size(record, "Test cache", 120, 4096, 0))

    def test_background_du_ignores_symlinked_content(self):
        payload = b"fixture" * 100
        (self.path / "data").write_bytes(payload)
        other = self.root / "other"
        other.mkdir()
        (other / "data").write_bytes(b"x" * 100_000)
        (self.path / "link").symlink_to(other)
        self.assertEqual(self.watch.poll(100, self.state), [])
        deadline = time.monotonic() + 3
        while "size" not in self.state["Test cache"] and time.monotonic() < deadline:
            self.watch.poll(101, self.state)
            time.sleep(0.02)
        size = self.state["Test cache"]["size"]
        self.assertGreaterEqual(size, len(payload))
        self.assertLess(size, 100_000)
        self.assertNotIn(str(self.path), json.dumps(self.state))

    def test_close_kills_in_flight_scan(self):
        self.watch.command = [sys.executable, "-c", "import time; time.sleep(60)"]
        self.assertEqual(self.watch.poll(100, self.state), [])
        process = self.watch.scan.process
        self.watch.close()
        self.assertIsNotNone(process.poll())
        self.assertTrue(process.stdout.closed)

    def test_expired_scan_does_not_replace_last_successful_measurement(self):
        self.watch.command = [sys.executable, "-c", "import time; time.sleep(60)"]
        self.assertEqual(self.poll(), [])
        record = self.state["Test cache"]
        cache.record_size(record, "Test cache", 100, 8192, 0)
        with patch.object(cache, "DU_TIMEOUT", 0):
            self.watch.poll(100 + cache.SWEEP, self.state)
        worker = self.watch.scan.process
        self.assertEqual(self.watch.poll(100 + cache.SWEEP + 10, self.state), [])
        worker.wait(timeout=2)
        self.assertEqual(self.watch.poll(100 + cache.SWEEP + 20, self.state), [])
        self.assertEqual(record["size"], 8192)
        self.assertEqual(record["sampled"], 100)


if __name__ == "__main__":
    unittest.main()
