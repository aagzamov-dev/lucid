from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import os
import socket
import unittest
from unittest.mock import patch

from lucidbar import ssd_files as files, ssd_trace as trace


class FileHistory(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "history.sqlite3"
        self.now = 1_800_000_000
        self.drive = "1234567890abcdef"

    def test_parser_keeps_large_sets_and_diagnostics_when_streaming(self):
        lines = ["ready\n"] + [f"5 123 616263 {str(i).encode().hex()}\n" for i in range(110)]
        lines += ["stats regular=191 matched=110\n", "end 30 2\n", "end 60 3\n"]
        _, first, second = trace.reports(lines, limit=None)
        self.assertEqual(len(first["files"]), 110)
        self.assertEqual(first["stats"]["matched"], 110)
        self.assertEqual(second["files"], [])
        self.assertEqual(second["lost"], 3)

    def test_range_filter_paging_clear_and_expiry(self):
        def row(n, amount):
            return {"name": "gradle", "pid": n+1, "path": f"/cache/path{n}", "written": amount}
        with closing(files.open_history(self.path)) as db:
            files.save(db, self.drive, self.now - 8*86400, [row(1, 1000)], 0)
            files.save(db, self.drive, self.now - 55, [row(1, 32), row(1, 23), row(2, 41)], 2)
            files.save(db, self.drive, self.now, [row(2, 10)], 0)
            files.save(db, "other", self.now, [row(1, 99)], 0)
            with patch.object(files, "PAGE", 1):
                result = files.query(self.path, self.drive, 168, self.now)
                self.assertEqual(result["rows"][0]["written"], 55)
                self.assertTrue(result["more"])
                self.assertEqual(result["lost"], 2)
                second = files.query(self.path, self.drive, 168, self.now, 1)
                self.assertEqual(second["rows"][0]["written"], 51)
                self.assertFalse(second["more"])
            self.assertEqual(files.query(self.path, self.drive, 2880, self.now, 0, "path1")["rows"][0]["written"], 1055)
            files.clear(self.path, self.drive, self.now)
            self.assertFalse(files.query(self.path, self.drive, 2880, self.now)["rows"])
            self.assertEqual(len(files.query(self.path, "other", 168, self.now)["rows"]), 1)
            files.save(db, self.drive, self.now + files.RETENTION + 1, [], 0)
            self.assertEqual(db.execute("SELECT count(*) FROM writes").fetchone()[0], 0)
        self.assertEqual(self.path.stat().st_mode & 0o077, 0)

    def test_socket_restricted_to_account_and_fixed_helper(self):
        tool = Path("/usr/local/libexec/lucid-ssd-trace-123456abcdef")
        sock, service = trace.units(tool, 1000)
        self.assertIn("SocketMode=0600", sock)
        self.assertIn("SocketUser=1000", sock)
        self.assertIn(f"ExecStart={tool} --stream", service)
        self.assertIn("StandardOutput=socket", service)
        self.assertNotIn("/home/", service)

    def test_live_intervals_are_incremental(self):
        from io import StringIO
        from unittest.mock import Mock
        stream = Mock()
        stream.makefile.return_value = StringIO(
            "ready\n1 200 617070 2f78\nstats counted=1\nend 30 1\n"
            "1 100 617070 2f78\nstats counted=2\nend 60 3\n")
        with closing(files.open_history(self.path)) as db, patch.object(files.time, "time", side_effect=[self.now-30, self.now]):
            files.collect(stream, db, self.drive)
        result = files.query(self.path, self.drive, 168, self.now)
        self.assertEqual(result["rows"][0]["written"], 300)
        self.assertEqual(result["lost"], 3)
        self.assertEqual(result["samples"], 2)
        self.assertEqual(result["stats"]["counted"], 2)

    def test_purpose_is_only_a_path_hint(self):
        self.assertEqual(files.purpose("/home/me/.gradle/caches/foo"), "Gradle cache")
        self.assertEqual(files.purpose("/data/state.db-wal"), "SQLite write-ahead log")
        self.assertEqual(files.purpose("/unknown"), "")

    def test_delayed_report_does_not_restore_cleared_paths(self):
        with closing(files.open_history(self.path)) as db:
            before = files.generation(db, self.drive)
            files.clear(self.path, self.drive, self.now)
            files.save(db, self.drive, self.now+3600, [{"name":"test","path":"/old","written":8}], 0, generation=before)
            self.assertEqual(files.query(self.path, self.drive, 168, self.now+3600)["rows"], [])

    def test_stream_checks_namespace_identity_and_device_numbers(self):
        with TemporaryDirectory() as folder:
            ns = Path(folder) / "nvme1n1"
            ns.mkdir()
            (ns / "wwid").write_text("eui.1248\n")
            (ns / "dev").write_text("259:0\n")
            (ns / "nvme1n1p2").mkdir()
            (ns / "nvme1n1p2/dev").write_text("259:2\n")
            guards = trace.mapping_checks({"devices":{"259:0":ns}})
            self.assertIn("eui.1248", guards)
            self.assertIn("259:2", guards)
            self.assertEqual(guards.count("ExecCondition="), 3)

    def test_disappearing_partition_does_not_block_other_recorders(self):
        from unittest.mock import Mock
        drives = [{"id": "gone"}, {"id": "ok"}]
        with patch.object(files.monitor, "discover", return_value=drives), \
             patch.object(files, "socket_path", side_effect=[FileNotFoundError(), Mock(is_socket=lambda: True)]), \
             patch.object(files, "Recorder") as recorder:
            active = files.start_recorders(self.path.parent, None)
        self.assertEqual(active, [recorder.return_value])
        recorder.return_value.start.assert_called_once()

    def test_fixed_probe_refuses_changed_filesystem_membership(self):
        import shutil
        import subprocess
        if not shutil.which("clang") or not Path("/usr/include/bpf/libbpf.h").exists():
            self.skipTest("libbpf build tools unavailable")
        root = self.path.parent
        ns = root / "nvme1n1"
        ns.mkdir()
        (ns / "dev").write_text("259:0\n")
        (ns / "wwid").write_text("eui.1234\n")
        devices = root / "btrfs/11111111-2222-3333-4444-555555555555/devices"
        member = devices / "nvme1n1"
        member.mkdir(parents=True)
        (member / "dev").write_text("259:0\n")
        checks = {}
        expression = trace.device_filter({"devices": {"259:0": ns}}, root / "btrfs", checks)
        tool = trace.build(root, expression, checks)
        def valid():
            return subprocess.run([tool, "--check"]).returncode == 0
        self.assertTrue(valid())
        (member / "dev").write_text("259:5\n")
        self.assertFalse(valid())
        (member / "dev").write_text("259:0\n")
        (ns / "wwid").write_text("eui.4567\n")
        self.assertFalse(valid())
        (ns / "wwid").write_text("eui.1234\n")
        (devices / "other").mkdir()
        self.assertFalse(valid())
