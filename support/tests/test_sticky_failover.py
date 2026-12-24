import importlib.util
from pathlib import Path
import unittest
import sys
from unittest.mock import patch


SOURCE = Path(__file__).resolve().parents[2] / "lucidprefs/stickyfailover.py"
sys.path.insert(0, str(SOURCE.parent))
SPEC = importlib.util.spec_from_file_location("stickyfailover", SOURCE)
failover = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(failover)


class FailoverPolicyTest(unittest.TestCase):
    def test_requires_previously_working_ethernet_and_healthy_wifi(self):
        self.assertEqual(failover.transition(False, False, False, True), (False, False))
        self.assertEqual(failover.transition(False, False, True, True), (True, False))
        self.assertEqual(failover.transition(True, False, False, False), (True, False))
        self.assertEqual(failover.transition(True, False, False, True), (True, True))

    def test_recovering_ethernet_does_not_clear_hold(self):
        self.assertEqual(failover.transition(True, True, True, True), (True, True))
        self.assertEqual(failover.transition(True, True, True, False), (True, True))

    def test_unknown_health_does_not_trigger_failover(self):
        self.assertEqual(failover.transition(True, False, None, True), (True, False))
        self.assertEqual(failover.transition(True, False, False, None), (True, False))


class RuntimePriorityTest(unittest.TestCase):
    wired = ("wired-uuid", "enp1s0", "/wired")
    wifi = ("wifi-uuid", "wlan0", "/wifi")

    def test_no_default_route_is_a_confirmed_failure(self):
        with (patch.object(failover, "nmcli", return_value="/org/freedesktop/NetworkManager/Devices/2"),
              patch.object(failover.subprocess, "check_output", return_value="u 1\nu 1\n")):
            self.assertIs(failover.health(self.wired), False)

    def test_holds_across_recovery_and_releases_only_when_ethernet_works(self):
        with (patch.object(failover, "active_links") as links,
              patch.object(failover, "health") as health,
              patch.object(failover, "apply_metrics", return_value=True) as apply,
              patch.object(failover, "route_metrics", return_value=("-1", "-1")),
              patch.object(failover, "ethernet_first_metrics", return_value=("101", "101"))):
            links.return_value = {"ethernet": [], "wifi": [self.wifi]}
            health.return_value = True
            self.assertEqual(failover.update(True, False, "", "tick"),
                             {"armed": True, "held": True, "applied": "/wifi"})
            apply.assert_called_once_with("wlan0", ("0", "1"))
            self.assertEqual(failover.update(True, True, "/wifi", "release")["error"], "ethernet")
            links.return_value["ethernet"] = [self.wired]
            self.assertTrue(failover.update(True, True, "/wifi", "tick")["held"])
            self.assertEqual(apply.call_count, 1)
            self.assertFalse(failover.update(True, True, "/wifi", "release")["held"])
            apply.assert_called_with("wlan0", ("101", "101"))

    def test_failed_runtime_edit_does_not_claim_failover_is_held(self):
        with (patch.object(failover, "active_links", return_value={"ethernet": [], "wifi": [self.wifi]}),
              patch.object(failover, "health", return_value=True),
              patch.object(failover, "apply_metrics", return_value=False)):
            self.assertEqual(failover.update(True, False, "", "tick"),
                             {"armed": True, "held": False, "applied": "", "error": "apply"})


if __name__ == "__main__":
    unittest.main()
