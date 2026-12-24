from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
import json
import os
import shutil
import subprocess
import tempfile
import unittest

from lucidbar import ssd_trace as trace


class TraceTest(unittest.TestCase):
    def test_file_bytes_are_grouped_by_process_and_path(self):
        def line(pid, path, count):
            return f"{pid} {count} 636f646578 {path.encode().hex()}\n"
        data = ["ready\n", line(12, "/home/a b", 50), line(12, "/home/a b", 70),
                line(13, "/home/a b", 90), "end 2 3\n"]
        report = list(trace.reports(data))[-1]
        self.assertEqual(report["lost"], 3)
        self.assertEqual(report["files"], [
            {"pid": 12, "name": "codex", "path": "/home/a b", "written": 120},
            {"pid": 13, "name": "codex", "path": "/home/a b", "written": 90}])

    def test_one_shot_accumulates_drains_and_accepts_legacy_snapshots(self):
        def capture_reports(lines):
            process = SimpleNamespace(stdout=StringIO("".join(lines)), wait=lambda: 0, poll=lambda: 0)
            output = StringIO()
            with patch.object(trace, "trusted", return_value=True), \
                 patch.object(subprocess, "Popen", return_value=process), redirect_stdout(output):
                self.assertEqual(trace.capture(Path("/test-helper")), 0)
            return [json.loads(line) for line in output.getvalue().splitlines()]

        for marker, second in [("stats incremental=1\n", 20), ("stats counted=2\n", 50)]:
            with self.subTest(marker=marker):
                reports = capture_reports([
                    "ready\n", "5 10 616263 2f61\n", "5 20 616263 2f61\n",
                    marker, "end 2 0\n", f"5 {second} 616263 2f61\n", marker, "end 4 1\n",
                ])
                self.assertEqual([r["files"][0]["written"] for r in reports[1:]], [30, 50])
                self.assertEqual(reports[-1]["lost"], 1)

    def test_history_accumulator_counts_overflow_and_recovers_at_next_report(self):
        data = [
            "5 10 616263 2f61\n", "5 70 616263 2f62\n", "5 20 616263 2f61\n",
            "stats map_failed=1\n", "end 30 1\n",
            "5 40 616263 2f62\n", "stats map_failed=3\n", "end 60 3\n",
        ]
        with patch.object(trace, "REPORT_MAX_FILES", 1):
            first, second = trace.reports(data, limit=None)
        self.assertEqual(first["files"], [{"pid": 5, "name": "abc", "path": "/a", "written": 30}])
        self.assertEqual(first["stats"]["report_dropped"], 1)
        self.assertEqual(first["lost"], 2)
        self.assertEqual(second["files"], [{"pid": 5, "name": "abc", "path": "/b", "written": 40}])
        self.assertEqual(second["lost"], 4)

    def test_rejects_replaceable_helpers_and_parents(self):
        from stat import S_IFREG, S_IFDIR
        for bad in ("writable", "owner", "parent", "symlink", None):
            def metadata(path):
                is_tool = path.name == "helper"
                mode = (S_IFREG if is_tool else S_IFDIR) | 0o755
                uid = 0
                if bad == "owner" and is_tool: uid = 1000
                if bad == "writable" and is_tool: mode |= 0o020
                if bad == "parent" and not is_tool: mode |= 0o002
                if bad == "symlink" and is_tool: mode = 0o120777
                return SimpleNamespace(st_mode=mode, st_uid=uid)
            with patch.object(Path, "lstat", metadata):
                self.assertEqual(trace.trusted(Path("/usr/local/libexec/helper")), bad is None)

    def test_no_authorization_without_protected_helper(self):
        with patch.object(trace, "trusted", return_value=False), patch.object(subprocess, "Popen") as launch:
            self.assertEqual(trace.capture(Path("/usr/local/libexec/missing")), 3)
            launch.assert_not_called()

    def test_drive_filter(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            namespace = root / "nvme0n1"
            part = namespace / "nvme0n1p1"
            part.mkdir(parents=True)
            (part / "dev").write_text("259:2")
            device = root / "btrfs/11111111-2222-3333-4444-555555555555/devices/nvme0n1p1"
            device.mkdir(parents=True)
            (device / "dev").write_text("259:2")
            filt = trace.device_filter({"devices": {"259:0": namespace}}, root / "btrfs")
            self.assertIn(str((259 << 20) | 2), filt)
            self.assertIn("0x11111111", filt)
            self.assertNotIn(str((259 << 20) | 3), filt)

    @unittest.skipUnless(shutil.which("clang") and Path("/usr/include/bpf/libbpf.h").exists(), "libbpf build tools missing")
    def test_build_embedded_probe(self):
        with tempfile.TemporaryDirectory() as tmp:
            tool = trace.build(Path(tmp), "dev == 1")
            self.assertEqual(subprocess.run([tool, "--check"]).returncode, 0)
            reader, writer = os.pipe()
            os.close(reader)
            with os.fdopen(writer, "wb") as abandoned:
                self.assertEqual(subprocess.run([tool, "--check"], stdout=abandoned).returncode, 125)
