from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from lucidbar import activity


class ActivityMetricsTests(unittest.TestCase):
    def test_cpu_frequency_and_package_temperature(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            proc, hwmon = root / "proc", root / "hwmon"
            proc.mkdir()
            (proc / "cpuinfo").write_text("cpu MHz\t: 3990.000\ncpu MHz\t: 4010.000\n")
            sensor = hwmon / "hwmon0"
            sensor.mkdir(parents=True)
            (sensor / "name").write_text("k10temp\n")
            (sensor / "temp1_label").write_text("Tctl\n")
            (sensor / "temp1_input").write_text("75000\n")
            (sensor / "temp2_label").write_text("Tdie\n")
            (sensor / "temp2_input").write_text("64000\n")
            with patch.multiple(activity, PROC=proc, HWMON=hwmon), patch.object(activity, "cpu", return_value=(200, 80)):
                _, summary = activity.totals("cpu", (100, 40), 1)
                self.assertEqual((summary["frequencyGHz"], summary["temperature"]), (4.0, 64.0))
                self.assertEqual(summary["busy"], 60)
                self.assertIn("cores", summary)

    def test_default_network_prefers_lowest_metric_then_ipv6(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            proc, net = root / "proc", root / "interfaces"
            (proc / "net").mkdir(parents=True)
            (net / "eth0" / "device").mkdir(parents=True)
            (net / "eth0" / "type").write_text("1")
            (net / "wlan0" / "wireless").mkdir(parents=True)
            current = {"eth0": (400, 200), "wlan0": (1000, 2000), "tun0": (0, 0)}
            route = proc / "net/route"
            route.write_text(
                "Iface Destination Gateway Flags RefCnt Use Metric Mask\n"
                "eth0 00000000 00000000 0003 0 0 500 00000000\n"
                "wlan0 00000000 00000000 0003 0 0 100 00000000\n"
            )
            with patch.multiple(activity, PROC=proc, SYS_NET=net), \
                    patch.object(activity, "network_counters", return_value=current):
                _, summary = activity.totals("network", {"wlan0": (900, 1800)}, 2)
                self.assertEqual(summary["connection"], "Wi-Fi")
                self.assertEqual(summary["interfaces"]["wlan0"], [50, 100])
                route.write_text("")
                (proc / "net/ipv6_route").write_text(
                    "00000000000000000000000000000000 00 00000000000000000000000000000000 "
                    "00 00000000000000000000000000000000 00000100 00000000 00000000 00000001 tun0\n"
                )
                _, summary = activity.totals("network", None, 1)
                self.assertEqual(summary["connection"], "tun0")

    def test_disk_summary_keeps_totals_and_matches_each_filesystem(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            proc = root / "proc"
            (proc / "self").mkdir(parents=True)
            (proc / "self/mountinfo").write_text(
                "11 7 0:37 /@ / rw - btrfs /dev/nvme1n1p2 rw\n"
                "12 11 0:38 /@home /home rw - btrfs /dev/nvme1n1p2 rw\n"
                "13 11 259:5 / /mnt/Games\\040Library rw - ext4 /dev/nvme0n1p1 rw\n"
            )
            gig = root / "nvme1n1"
            lexar = root / "nvme0n1"
            for dev, sectors in ((gig, 1_000_000), (lexar, 2_000_000)):
                dev.mkdir()
                (dev / "size").write_text(str(sectors))
            drives = [
                {"id": "root", "model": "GIGABYTE GP-GSM2NE3512GNTD", "temp": 42, "devices": {"259:0": gig}},
                {"id": "games", "model": "Lexar", "temp": 38, "devices": {"259:4": lexar}},
            ]
            info = {
                "/": SimpleNamespace(f_frsize=4096, f_blocks=1000, f_bfree=650, f_bavail=600),
                "/mnt/Games Library": SimpleNamespace(f_frsize=4096, f_blocks=500, f_bfree=200, f_bavail=150),
            }
            with patch.multiple(activity, PROC=proc, BTRFS=root / "btrfs"), \
                    patch.object(activity.ssd_monitor, "discover", return_value=drives), \
                    patch.object(activity, "cached_drive_health", return_value={"root": {"health": 77, "lifetime": 123}}), \
                    patch.object(activity, "disk_counters", return_value={"nvme1n1": (800, 1200), "nvme0n1": (400, 600)}), \
                    patch.object(activity.os, "statvfs", side_effect=lambda path: info[str(path)]) as statvfs:
                _, summary = activity.totals("disk", {"nvme1n1": (600, 600), "nvme0n1": (200, 400)}, 2)

            self.assertEqual((summary["read"], summary["write"]), (200, 400))
            self.assertEqual(summary["used"], 350 * 4096)
            self.assertEqual([drive["id"] for drive in summary["drives"]], ["root", "games"])
            root_drive, games = summary["drives"]
            self.assertEqual(root_drive, {
                "id": "root", "model": "GIGABYTE GP-GSM2NE3512GNTD", "label": "System",
                "capacity": 1_000_000 * 512, "read": 100, "write": 300, "peakWrite": 1550,
                "health": 77, "temp": 42, "lifetime": 123,
                "used": 350 * 4096, "total": 1000 * 4096, "free": 600 * 4096,
            })
            self.assertEqual((games["label"], games["peakWrite"], games["health"], games["total"]),
                             ("Games Library", None, None, 500 * 4096))
            self.assertEqual([str(call.args[0]) for call in statvfs.call_args_list], ["/", "/mnt/Games Library"])

    def test_latest_health_uses_runtime_and_persisted_data_read_only(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            state = root / "ssd-monitor.sqlite3"
            runtime = root / "ssd-monitor.json"
            now = 1_800_000_000
            with closing(sqlite3.connect(state)) as db:
                db.executescript("""
                    CREATE TABLE history(time INTEGER, drive TEXT, health INTEGER, lifetime INTEGER, errors INTEGER);
                    INSERT INTO history VALUES (1799999970, 'one', 97, 3000, 0);
                    INSERT INTO history VALUES (1799999980, 'two', 89, 5000, 0);
                """)
            runtime.write_text(json.dumps({
                "batch": 2, "updated": now - 10,
                "history": [[now - 20, "one", 96, 3100, 0]],
                "live": {"one": {"health": 96, "lifetime": 3200, "temp": 52}},
            }))
            data = activity.latest_drive_health(("one", "two"), state, runtime, now)
            self.assertEqual(data["one"], {"health": 96, "lifetime": 3200, "temp": 52})
            self.assertEqual(data["two"], {"health": 89, "lifetime": 5000})
            missing = root / "missing.sqlite"
            self.assertEqual(activity.latest_drive_health(("two",), missing, root / "missing.json", now),
                             {"two": {}})
            self.assertFalse(missing.exists())


if __name__ == "__main__":
    unittest.main()
