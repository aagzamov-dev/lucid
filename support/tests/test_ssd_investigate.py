from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from lucidbar import ssd_investigate as investigation


class SsdInvestigationTests(unittest.TestCase):
    def test_hierarchy_matches_monitor_and_does_not_double_count_docker(self):
        breakdown, apps, containers = investigation.split_writes(
            1000, {"ChatGPT": 250, "Docker": 150},
            {"Docker": 100, "backup.service": 100}, {"Container A": 100, "Container B": 80},
            root=900, users=500, own_user=450, system=250,
        )
        self.assertEqual(apps, {"ChatGPT": 250, "Docker": 150})
        self.assertEqual(sum(breakdown.values()), 600)
        self.assertEqual(breakdown["User session and other"], 50)
        self.assertEqual(breakdown["Other users"], 50)
        self.assertEqual(breakdown["System · backup.service"], 100)
        self.assertEqual(breakdown["Kernel / unassigned"], 250)
        self.assertEqual(containers, {"Container A": 100, "Container B": 80})

    def test_counter_skew_and_resets_preserve_the_physical_total(self):
        breakdown, apps, containers = investigation.split_writes(
            500, {"ChatGPT": 400}, {"backup.service": 400}, {"Container A": 100},
            root=300, users=800, own_user=450, system=200,
        )
        self.assertEqual(sum(breakdown.values()) + sum(apps.values()), 500)
        self.assertEqual(apps, {"ChatGPT": 400})
        self.assertEqual(breakdown, {"Kernel / unassigned": 100})
        self.assertEqual(containers, {})
        self.assertEqual(investigation.counter_changes({"stable": 50, "reset": 2, "new": 4},
                                                       {"stable": 40, "reset": 20}),
                         {"stable": 10, "new": 4})

    def test_docker_container_can_be_found_inside_delegated_user_service(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            parent = root / "user@1000.service" / "app.slice" / "docker.service"
            container = parent / ("docker-" + "a" * 64 + ".scope")
            child = container / "child.scope"
            child.mkdir(parents=True)
            for directory, value in ((parent, 800), (container, 600), (child, 200)):
                (directory / "io.stat").write_text(f"259:0 wbytes={value}\n")
            _, observed = investigation.group_rows(root, {"259:0"})
            self.assertEqual(list(observed.values()), [("a" * 64, 600)])

    def test_pid_reuse_does_not_merge_process_writes(self):
        previous = {10: {"pid": 10, "started": 100, "written": 900}}
        current = {10: {"pid": 10, "started": 200, "written": 30, "name": "child", "parent": 2},
                   2: {"pid": 2, "started": 10, "written": None, "name": "parent", "parent": 1}}
        writers = investigation.process_changes(current, previous, 190)
        self.assertEqual(writers, {(10, 200): {"pid": 10, "name": "child", "parent": "parent (2)",
                                               "written": 30}})
        self.assertEqual(investigation.process_changes(current, previous, 210), {})

    def test_mount_ids_select_all_btrfs_subvolumes_but_no_unrelated_filesystem(self):
        mounts = (
            "31 1 0:35 /@ / rw - btrfs /dev/nvme1n1p2 rw\n"
            "32 31 0:35 /@home /home rw - btrfs /dev/nvme1n1p2 rw\n"
            "33 31 259:7 / /games rw - ext4 /dev/nvme0n1p4 rw\n"
            "34 31 0:48 / /run rw - tmpfs tmpfs rw\n"
        )
        expected = investigation.mount_ids(mounts, {"nvme1n1"}, {})
        self.assertEqual(expected, {"31", "32"})
        both = {"nvme0n1p4": {"nvme0n1", "nvme1n1"}}
        self.assertEqual(investigation.mount_ids(mounts.replace("ext4", "btrfs"),
                                                 {"nvme0n1"}, both), set())

    def test_open_file_sampler_requires_writable_descriptor_on_selected_mount(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            proc = root / "123"
            (proc / "fd").mkdir(parents=True)
            (proc / "fdinfo").mkdir()
            fields = [(1, "0100001", 41), (2, "0100000", 41), (3, "0100002", 42)]
            for fd, flags, mount in fields:
                backing = root / f"file{fd}"
                backing.touch()
                (proc / "fd" / str(fd)).symlink_to(backing)
                (proc / "fdinfo" / str(fd)).write_text(
                    f"flags:\t{flags}\nmnt_id:\t{mount}\nino:\t{backing.stat().st_ino}\n")
            self.assertEqual(investigation.open_files(proc, {"41"}, limit=10)[0][2],
                             str(root / "file1"))
            self.assertEqual(len(investigation.open_files(proc, {"41"}, limit=10)), 1)

    def test_file_evidence_counts_mtime_changes_without_byte_totals(self):
        observed = investigation.FileChanges()
        observed.add({(8, 9): (11, "Editor", "/tmp/one")})
        self.assertEqual(observed.rows(), [])
        observed.add({(8, 9): (12, "Editor", "/tmp/one")})
        observed.add({(8, 9): (12, "Editor", "/tmp/one")})
        self.assertEqual(observed.rows(), [{"name": "Editor", "path": "/tmp/one", "changes": 1}])

    def test_unknown_drive_is_rejected(self):
        result = subprocess.run([sys.executable, str(ROOT / "lucidbar/ssd_investigate.py"),
                                 "nonexistent"], capture_output=True, text=True, timeout=5)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")
        self.assertIn("Unknown NVMe drive", result.stderr)


if __name__ == "__main__":
    unittest.main()
