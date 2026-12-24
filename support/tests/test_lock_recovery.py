"""Lock recovery tests never contact the host compositor or send real signals."""
import importlib.util
import json
from pathlib import Path
import subprocess
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[2]
HYPR = ROOT / "support/hypr"


class RecoveryTests(unittest.TestCase):
    def test_locked_binding(self):
        binds = json.loads((HYPR / "keybinds.json").read_text())["binds"]
        matches = [b for b in binds if b.get("keys") == "SUPER + CTRL + SHIFT + R"]
        self.assertEqual(len(matches), 1)
        self.assertTrue(matches[0]["opts"]["locked"])
        self.assertIn("recover-lock.py", matches[0]["cmd"])

    def test_error_button(self):
        card = (ROOT / "lucidlock/LockAuthCard.qml").read_text()
        self.assertIn("onClicked: Lockscreen.restartLock()", card)
        source = (ROOT / "Lockscreen.qml").read_text()
        condition = source.split("property bool canRestartLock: ")[1].splitlines()[0]
        for phase, locked, expected in [("error", True, True), ("failed", True, False),
                                        ("error", False, False), ("checking", True, False)]:
            root = dict(phase=phase, locked=locked, leaving=False, lockedOut=False, secure=True)
            script = f"const root = {json.dumps(root)}; console.log({condition})"
            self.assertEqual(subprocess.check_output(["node", "-e", script], text=True).strip(), str(expected).lower())

    def setUp(self):
        spec = importlib.util.spec_from_file_location("recover", HYPR / "scripts/recover-lock.py")
        self.r = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.r)
        for name, value in [("os", Mock(pidfd_open=Mock(return_value=99))),
                            ("ipc", Mock(return_value="ready")), ("instances", Mock(return_value=[42, 43])),
                            ("run", Mock(side_effect=AssertionError("unexpected host command")))]:
            mock = patch.object(self.r, name, value)
            mock.start()
            self.addCleanup(mock.stop)

    def test_handoff(self):
        for initial, ready, final, killed in [
                ("inactive", True, "secure", False), ("busy", True, "secure", False),
                ("secure", False, "secure", False), ("secure", True, "unlocked", False),
                ("secure", True, "secure", True), ("frozen", True, "frozen", True)]:
            with self.subTest(initial=initial, ready=ready, final=final):
                with patch.multiple(self.r, state=Mock(side_effect=[initial, final]),
                                    prepare=Mock(return_value=ready), discard=Mock(),
                                    restore_enabled=Mock(return_value=False),
                                    set_restore=Mock(), transfer=Mock()):
                    self.r.recover(42)
                    self.assertEqual(self.r.transfer.called, killed)
                    self.assertEqual(self.r.set_restore.called, killed)
                    if killed:
                        self.assertEqual([c.args for c in self.r.set_restore.call_args_list], [(True,), (False,)])
                    if initial in ("inactive", "busy"):
                        self.r.prepare.assert_not_called()

    def test_restore_setting_on_failure(self):
        with patch.multiple(self.r, state=Mock(return_value="secure"), prepare=Mock(return_value=True),
                            restore_enabled=Mock(return_value=False), set_restore=Mock(),
                            transfer=Mock(side_effect=RuntimeError)):
            with self.assertRaises(RuntimeError):
                self.r.recover(42)
            self.r.set_restore.assert_called_with(False)

    def test_restricted_replacement_rejected(self):
        self.r.run.side_effect = None
        self.r.instances.return_value = [42, 43]
        with patch.object(Path, "read_text", side_effect=["0::/app.slice/" + self.r.UNIT, "NoNewPrivs:\t1\n"]), patch.object(self.r.time, "sleep"):
            self.assertIsNone(self.r.prepare(42))
            self.r.ipc.assert_not_called()

    def test_transfer_only_requests_lock_and_waits_for_secure(self):
        self.r.ipc.side_effect = ["", "busy", "secure"]
        with patch.object(self.r.signal, "pidfd_send_signal") as send, patch.object(self.r.select, "select"), patch.object(self.r.time, "sleep"):
            self.r.transfer(99, 43)
            send.assert_called_once_with(99, self.r.signal.SIGKILL)
        self.assertEqual([c.args for c in self.r.ipc.call_args_list],
                         [(43, "lock"), (43, "recoveryState"), (43, "recoveryState")])

    def test_shortcut_upgrade_preserves_existing_assignment(self):
        spec = importlib.util.spec_from_file_location("binds", HYPR / "scripts/stage-keybinds.py")
        binds = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(binds)
        defaults = json.loads((HYPR / "keybinds.json").read_text())
        data = {"binds": [{"id": "custom", "keys": "CTRL+SUPER+R+SHIFT"}]}
        self.assertEqual(binds.merge(data, defaults, {"recover-lock"}), [])
        data["binds"].clear()
        self.assertEqual(binds.merge(data, defaults, {"recover-lock"}), ["recover-lock"])
        self.assertEqual(binds.merge(data, defaults, {"recover-lock"}), [])

    def test_retry_if_first_lock_request_fails_after_stop(self):
        self.r.ipc.side_effect = [subprocess.CalledProcessError(1, "qs"), "", "secure"]
        with patch.object(self.r.signal, "pidfd_send_signal") as send, patch.object(self.r.select, "select"), patch.object(self.r.time, "sleep"):
            self.r.transfer(99, 43)
            send.assert_called_once()
        self.assertEqual([c.args[1] for c in self.r.ipc.call_args_list], ["lock", "lock", "recoveryState"])

    def test_shortcut_resumes_interrupted_handoff_without_killing_again(self):
        with patch.multiple(self.r, state=Mock(return_value="ready"), prepare=Mock(),
                            restore_enabled=Mock(return_value=False), set_restore=Mock(),
                            transfer=Mock(), acquire=Mock(), replacement_unit=Mock(return_value=True)):
            self.r.recover(43)
            self.r.prepare.assert_not_called()
            self.r.transfer.assert_not_called()
            self.r.acquire.assert_called_once_with(43)
            self.assertEqual([c.args for c in self.r.set_restore.call_args_list], [(True,), (False,)])
