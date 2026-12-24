import json
from contextlib import closing
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from lucidbar import ssd_monitor as ssd


class SsdMonitorTests(unittest.TestCase):
    def test_cache_selection_separates_gradle_components_and_extra_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            (home / ".gradle/caches/8.14.5").mkdir(parents=True)
            config = home / "targets.json"
            config.write_text(json.dumps({"Project Pub": "~/project/pub", "bad": "/", "not a path": 7}))
            targets = ssd.cache_targets(home, config)
            self.assertIn(home / ".gradle/caches/8.14.5/transforms", targets.values())
            self.assertIn(home / ".gradle/caches/modules-2", targets.values())
            self.assertEqual(targets["Project Pub"], home / "project/pub")
            self.assertNotIn("bad", targets)
            self.assertNotIn("not a path", targets)
            config.write_text("broken")
            self.assertTrue(ssd.cache_targets(home, config))

    def test_cache_notifications_and_report_survive_restart_without_duplicates(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "db"
            runtime = Path(folder) / "live"
            now = 1_800_000_000
            batch = ssd.empty_batch(1)
            events = [{"time": now, "name": "Gradle transforms", "kind": "deleted", "bytes": 2_000_000_000},
                      {"time": now, "name": "Pub", "kind": "shrunk", "bytes": 1_500_000_000}]
            with patch.object(ssd, "notify") as notify:
                ssd.cache_alerts(batch, events)
                notify.assert_called_once()
                self.assertIn("Gradle transforms", notify.call_args.args[1])
            ssd.publish(runtime, batch, now)
            with closing(ssd.open_database(path)) as db:
                for saved in (False, True):
                    if saved:
                        ssd.flush(db, batch, now)
                    report = ssd.report(path, runtime, [], 1, now)
                    self.assertCountEqual(report["cacheEvents"], events)
                second = ssd.empty_batch(2)
                event = {"time": now + 4000, "name": "Pub", "kind": "regenerated", "bytes": 340_000_000}
                with patch.object(ssd, "notify") as notify:
                    ssd.cache_alerts(second, [event])
                    self.assertIn("regenerated", notify.call_args.args[0].lower())
                ssd.flush(db, second, now + 4000)
                self.assertEqual(ssd.report(path, runtime, [], 1, now + 4000)["cacheEvents"], [event])
                ssd.flush(db, second, now + ssd.RETENTION + 1)
                self.assertEqual(db.execute("SELECT count(*) FROM cache_events").fetchone()[0], 1)

    def test_retention_includes_exact_120_day_boundary(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "ssd.sqlite3"
            with closing(ssd.open_database(path)) as db:
                now = 121 * 86400
                cutoff = now - ssd.RETENTION
                batch = ssd.empty_batch(1)
                for ts in (cutoff - 1, cutoff, cutoff + 61):
                    batch["traffic"].append([ts, "drive", 0, 512, {"Docker": 512}])
                    batch["history"].append([ts, "drive", 99, 1024, 0])
                ssd.flush(db, batch, now)
                for table in ("traffic", "history"):
                    self.assertEqual(db.execute(f"SELECT time FROM {table} ORDER BY time").fetchall(),
                                     [(cutoff,), (cutoff + 61,)])

    def test_report_merges_runtime_and_database_once(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            db_path = root / "ssd.sqlite3"
            runtime_path = root / "pending.json"
            now = 1_800_000_000
            drive = {"id": "drive", "model": "NVMe", "temp": 35.0}
            batch = ssd.empty_batch(1)
            batch["traffic"] = [[now - 2, "drive", 256, 1024, {"Docker": 1024}]]
            batch["history"] = [[now - 2, "drive", 95, 10_240, 2]]
            batch["live"] = {"drive": {"temp": 36, "health": 95, "lifetime": 10_240, "errors": 2,
                                       "readRate": 25.6, "writeRate": 102.4}}
            ssd.publish(runtime_path, batch, now)

            with closing(ssd.open_database(db_path)) as db:
                for committed in (False, True):
                    if committed:
                        ssd.flush(db, batch, now)
                    with patch.object(ssd, "running", return_value=True):
                        report = ssd.report(db_path, runtime_path, [drive], 1, now)
                    data = report["drives"][0]
                    self.assertTrue(report["running"])
                    self.assertEqual(report["start"], now - 3600)
                    self.assertEqual((data["read"], data["written"]), (256, 1024))
                    self.assertEqual(data["apps"], [{"name": "Docker", "written": 1024}])
                    self.assertEqual(sum(data["series"]), 1024)
                    self.assertEqual(data["series"][-1], 1024)
                    self.assertEqual(data["history"], [{"time": now - 2, "health": 95, "written": 10_240}])
                    self.assertEqual((data["health"], data["temp"], data["readRate"]), (95, 36, 25.6))

    def test_compacts_traffic_per_minute_and_only_reports_health_changes(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            path = root / "ssd.sqlite3"
            start = 1_800_000_000
            with closing(ssd.open_database(path)) as db:
                for number, offset, app in ((1, 10, "One"), (2, 20, "Two")):
                    batch = ssd.empty_batch(number)
                    batch["traffic"].append([start + offset, "drive", 512, 512, {app: 512}])
                    batch["history"].append([start + offset, "drive", 98, 1_000 + offset, 0])
                    ssd.flush(db, batch, start + 30)
                    ssd.flush(db, batch, start + 30)
                self.assertEqual(db.execute("SELECT read, written FROM traffic").fetchall(),
                                 [(1024, 1024)])
                batch = ssd.empty_batch(3)
                batch["history"].append([start + 30, "drive", 97, 1100, 0])
                ssd.publish(root / "pending.json", batch, start + 30)
                drive = {"id": "drive", "model": "NVMe", "temp": None}
                report = ssd.report(path, root / "pending.json", [drive], 1, start + 40)["drives"][0]
                self.assertEqual(report["history"], [
                    {"time": start + 10, "health": 98, "written": 1010},
                    {"time": start + 30, "health": 97, "written": 1100},
                ])
                self.assertEqual((report["health"], report["lifetime"]), (97, 1100))
                self.assertEqual(report["apps"], [{"name": "One", "written": 512},
                                                  {"name": "Two", "written": 512}])

    def test_device_and_cgroup_counter_resets_never_create_bytes(self):
        self.assertIsNone(ssd.delta(512, 1024))
        self.assertIsNone(ssd.delta(512, None))
        self.assertEqual(ssd.delta(2048, 1536), 512)
        self.assertEqual(ssd.attributed(512, {"ChatGPT": 800, "Docker": 400}),
                         {"ChatGPT": 341, "Docker": 171})
        self.assertEqual(ssd.attributed(512, {"ChatGPT": 128}), {"ChatGPT": 128, "Unattributed": 384})
        current = {("259:0", "nvme0n1"): (512, 1024), ("259:1", "nvme0n2"): (512, 512)}
        before = {("259:0", "nvme0n1"): (0, 512), ("259:1", "nvme0n2"): (1024, 1024)}
        self.assertEqual(ssd.drive_delta(current, before, {"259:0": {"ChatGPT": 128}}),
                         (512, 512, {"ChatGPT": 128, "Unattributed": 384}))

    def test_burst_window_per_drive_survives_restart_and_rearms(self):
        drives = [{"id": name, "model": name, "temp": None} for name in ("Gigabyte", "Other")]
        counts = dict.fromkeys(("Gigabyte", "Other"), 0)
        def counters(drive):
            return {(drive["id"], "ns"): (0, counts[drive["id"]])}

        with tempfile.TemporaryDirectory() as folder, patch.object(ssd, "notify") as notify, \
                patch.object(ssd, "discover", return_value=drives), \
                patch.object(ssd, "cgroup_counters", return_value={}), \
                patch.object(ssd, "block_counters", side_effect=counters), \
                closing(ssd.open_database(Path(folder) / "ssd.sqlite3")) as db:
            batch = ssd.empty_batch(1)
            previous = {}
            def step(seconds, gigabyte=0, other=0):
                nonlocal previous
                counts["Gigabyte"] += gigabyte
                counts["Other"] += other
                previous = ssd.sample(db, batch, previous, 86370 + seconds, seconds, False)

            step(0)
            step(10, 3_000_000_000, 4_000_000_000)
            step(20, 2_000_000_000)
            notify.assert_not_called()
            ssd.flush(db, batch, 86390)
            previous = {}
            batch = ssd.empty_batch(2)
            batch["alerts"] = ssd.state(db, "alerts", {})
            step(30)
            step(40, 500_000_000)
            notify.assert_called_once()
            self.assertIn("Gigabyte", notify.call_args.args[1])
            self.assertIn("5.50 GB", notify.call_args.args[1])
            step(50, 1_000_000_000)
            self.assertEqual(notify.call_count, 1)
            step(310, 0, 2_000_000_000)
            self.assertEqual(notify.call_count, 1)
            step(350, 5_100_000_000)
            self.assertEqual(notify.call_count, 2)

    def test_alerts_are_deduplicated_across_flushes(self):
        drive = {"id": "drive", "model": "NVMe"}
        with tempfile.TemporaryDirectory() as folder, patch.object(ssd, "notify") as notify:
            with closing(ssd.open_database(Path(folder) / "ssd.sqlite3")) as db:
                batch = ssd.empty_batch(1)
                ssd.check_alerts(batch, drive, {"used": 10, "errors": 0}, 86400, 100)
                notify.assert_not_called()
                ssd.check_alerts(batch, drive, {"used": 12, "errors": 1}, 86400, ssd.DAILY_LIMIT)
                ssd.flush(db, batch, 86410)
                next_batch = ssd.empty_batch(2)
                next_batch["alerts"] = ssd.state(db, "alerts", {})
                ssd.check_alerts(next_batch, drive, {"used": 12, "errors": 1}, 86400, ssd.DAILY_LIMIT)
                self.assertEqual([call.args[0] for call in notify.call_args_list],
                                 ["SSD wear increased", "SSD media errors", "High daily SSD writes"])

    def test_cgroup_scope_leader_and_docker_descendants(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            cgroups = root / "cgroups"
            proc = root / "proc"
            scope = cgroups / "user@1000.service/app.slice/app-org.chromium.Chromium-4221.scope"
            docker = cgroups / "user@1000.service/app.slice/docker.service"
            container = docker / ("docker-" + "a" * 64 + ".scope")
            for path, written in ((scope, 500), (docker, 800), (container, 800)):
                path.mkdir(parents=True)
                (path / "io.stat").write_text(f"259:0 rbytes=0 wbytes={written}\n")
            (scope / "cgroup.procs").write_text("5678\n4221\n")
            for pid, comm in ((4221, "ChatGPT"), (5678, "chromium")):
                (proc / str(pid)).mkdir(parents=True)
                (proc / str(pid) / "comm").write_text(comm + "\n")
            counters = ssd.cgroup_counters(cgroups, proc)
            self.assertCountEqual([(name, device, size) for (_, device), (name, size) in counters.items()],
                                  [("ChatGPT", "259:0", 500), ("Docker", "259:0", 800)])

    def test_cached_udisks_attributes_are_already_in_bytes(self):
        dump = """
/org/freedesktop/UDisks2/drives/model_serial:
  org.freedesktop.UDisks2.Drive:
    Model: model
    Serial: serial
  org.freedesktop.UDisks2.NVMe.Controller:
    SmartTemperature: 316
"""
        values = {"percent_used": {"type": "y", "data": 23},
                  "total_data_written": {"type": "t", "data": 17_088_915_968_000},
                  "media_errors": {"type": "t", "data": 0}}
        command = json.dumps({"type": "a{sv}", "data": [values]})
        drive = {"id": "drive", "model": "model", "serial": "serial", "nqn": ""}
        with patch.object(ssd, "command", side_effect=[dump, command]) as run:
            self.assertEqual(ssd.smart_readings([drive]),
                             {"drive": {"health": 77, "used": 23, "lifetime": 17_088_915_968_000,
                                        "errors": 0, "temp": 42.9}})
        self.assertIn("--allow-interactive-authorization=no", run.call_args.args[0])
        self.assertEqual(run.call_args.args[0][-3:], ["SmartGetAttributes", "a{sv}", "0"])

    def test_cli_reports_when_collector_has_never_run(self):
        with tempfile.TemporaryDirectory() as folder:
            result = subprocess.run(
                [sys.executable, str(ROOT / "lucidbar/ssd_monitor.py"), "report", "1"],
                env={"XDG_STATE_HOME": folder, "XDG_RUNTIME_DIR": folder},
                capture_output=True, text=True, check=True, timeout=10,
            )
            report = json.loads(result.stdout)
            self.assertFalse(report["running"])
            self.assertTrue(all(drive["readRate"] is None for drive in report["drives"]))
            self.assertEqual(list(Path(folder).iterdir()), [])


if __name__ == "__main__":
    unittest.main()
