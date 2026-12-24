import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch


SOURCE = Path(__file__).resolve().parents[2] / "lucidprefs/netinfo.py"
SPEC = importlib.util.spec_from_file_location("netinfo", SOURCE)
netinfo = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(netinfo)


class ConnectionPriorityTest(unittest.TestCase):
    def setUp(self):
        self.wired = {"uuid": "wired-id", "name": "Home Ethernet", "type": "802-3-ethernet", "active": False}
        self.wifi = {"uuid": "wifi-id", "name": "Home Wi-Fi", "type": "802-11-wireless", "active": True}
        self.profiles = [self.wired, self.wifi]
        self.metrics = {"wired-id": ("-1", "-1"), "wifi-id": ("-1", "-1")}
        self.writes = []
        self.rejected = None
        self.timeout_after_save = None
        self.addCleanup(patch.stopall)
        patch.object(netinfo, "connections", side_effect=lambda: self.profiles).start()
        patch.object(netinfo, "nmcli", side_effect=self.read).start()
        patch.object(netinfo, "set_route_metrics", side_effect=self.write, create=True).start()

    def read(self, args):
        self.assertEqual(args[:2], ["-g", "ipv4.route-metric,ipv6.route-metric"])
        return "\n".join(self.metrics[args[-1]]) + "\n"

    def write(self, uuid, values):
        self.writes.append((uuid, values))
        if uuid == self.rejected:
            return False
        self.metrics[uuid] = values
        if uuid == self.timeout_after_save:
            self.timeout_after_save = None
            return False
        return True

    def test_read_only_and_prefers_active_wifi(self):
        self.profiles.append({**self.wifi, "uuid": "other-wifi", "active": False})
        result = netinfo.connection_priority()
        self.assertEqual(result["mode"], "auto")
        self.assertEqual(result["profiles"], ["wired-id", "wifi-id"])
        self.assertEqual(self.writes, [])

    def test_explicit_switch_and_restore(self):
        pair = ["wired-id", "wifi-id"]
        self.assertEqual(netinfo.connection_priority("wifi", pair)["mode"], "wifi")
        self.assertEqual(self.metrics, {"wired-id": ("600", "600"), "wifi-id": ("100", "100")})
        self.assertEqual(netinfo.connection_priority("auto", pair)["mode"], "auto")
        self.assertEqual(self.metrics, {"wired-id": ("-1", "-1"), "wifi-id": ("-1", "-1")})

    def test_ambiguous_or_changed_profiles_are_never_written(self):
        self.assertEqual(netinfo.connection_priority("wifi", ["wired-id", "old-wifi"])["error"], "changed")
        self.profiles.append({**self.wired, "uuid": "other-wired"})
        self.assertEqual(netinfo.connection_priority()["error"], "profiles")
        self.assertEqual(self.writes, [])

    def test_error_restores_first_profile(self):
        self.rejected = "wifi-id"
        self.assertEqual(netinfo.connection_priority("wifi", ["wired-id", "wifi-id"])["error"], "apply")
        self.assertEqual(self.metrics, {"wired-id": ("-1", "-1"), "wifi-id": ("-1", "-1")})

    def test_timeout_after_write_restores_both_profiles(self):
        self.timeout_after_save = "wifi-id"
        result = netinfo.connection_priority("wifi", ["wired-id", "wifi-id"])
        self.assertEqual(result["error"], "apply")
        self.assertEqual(self.metrics, {"wired-id": ("-1", "-1"), "wifi-id": ("-1", "-1")})


class ProfileCommandTest(unittest.TestCase):
    def test_save_only_updates_the_named_profile(self):
        with patch.object(netinfo.subprocess, "run") as run:
            run.return_value.returncode = 0
            self.assertTrue(netinfo.set_route_metrics("wifi-id", ("100", "100")))
        run.assert_called_once_with(
            ["nmcli", "--wait", "5", "connection", "modify", "uuid", "wifi-id",
             "ipv4.route-metric", "100", "ipv6.route-metric", "100"],
            capture_output=True, timeout=8,
        )


if __name__ == "__main__":
    unittest.main()
