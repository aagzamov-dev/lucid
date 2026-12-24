import argparse
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

SOURCE = Path(__file__).resolve().parents[2] / "lucidcc" / "remote.py"


class RemoteTest(unittest.TestCase):
    def test_status_does_not_require_a_running_service(self):
        with tempfile.TemporaryDirectory() as runtime:
            result = subprocess.run([sys.executable, SOURCE, "status"], capture_output=True,
                                    text=True, env={"XDG_RUNTIME_DIR": runtime, "PATH": "/nonexistent"})
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout)["state"], "off")

    def setUp(self):
        spec = importlib.util.spec_from_file_location("remote", SOURCE)
        self.remote = importlib.util.module_from_spec(spec)
        with patch.dict(os.environ, XDG_RUNTIME_DIR="/tmp"), patch.object(sys, "path", [str(SOURCE.parent), *sys.path]):
            spec.loader.exec_module(self.remote)

    def test_balanced_is_virtual_authenticated_and_local(self):
        options = argparse.Namespace(profile="balanced", virtual=True)
        command = self.remote.server_command(options, 45789, "DP-4")
        self.assertIn("127.0.0.1:45789", command)
        self.assertIn("pam", command)
        self.assertIn("2560x1600", command)
        self.assertIn("18000000", command)
        self.assertNotIn("--output", command)
        self.assertIn("--on-session-start", command)
        self.assertIn("--on-session-end", command)

    def test_mirror_uses_active_display(self):
        options = argparse.Namespace(profile="performance", virtual=False)
        command = self.remote.server_command(options, 45789, "DP-4")
        self.assertEqual(command[command.index("--output") + 1], "DP-4")
        self.assertNotIn("--scale", command)

    def test_start_timeout_stops_new_service(self):
        r = self.remote
        with (patch.object(r, "status", return_value={"state": "off"}),
              patch.object(r, "kerio", return_value="192.0.2.2"),
              patch.object(r.shutil, "which", return_value=True),
              patch.object(r, "RUNTIME"), patch.object(r, "STATUS"),
              patch.object(r.time, "sleep"), patch.object(r.subprocess, "run") as run):
            with self.assertRaisesRegex(RuntimeError, "Could not start Remote Desktop"):
                r.start()
            run.assert_any_call(["systemctl", "--user", "stop", r.UNIT], check=True)

    def test_successful_start_keeps_service_running(self):
        r = self.remote
        with (patch.object(r, "status", side_effect=[{"state": "off"}, {"managed": True}]),
              patch.object(r, "kerio", return_value="192.0.2.2"),
              patch.object(r.shutil, "which", return_value=True),
              patch.object(r, "RUNTIME"), patch.object(r, "STATUS"),
              patch.object(r.subprocess, "run") as run):
            r.start()
            run.assert_called_once()

    def run_session(self, authenticate, fail=False):
        r = self.remote
        events = []
        options = argparse.Namespace(profile="balanced", virtual=True, reduce_motion=True,
                                     disable_monitors=True)
        layout = {"monitors": [{"focused": True, "name": "DP-4"}]}

        def activate(saved, motion, virtual, disable, persist):
            events.append("activate")
            saved["remote_output"] = "hypr-rdp"
            persist(saved)
            if fail:
                raise RuntimeError("partial switch")

        def connect(server, port):
            if authenticate:
                r.CONNECTED.touch()

        server, relay = Mock(), Mock()
        server.poll.return_value = None
        relay.poll.side_effect = [None, 0, 0]
        with tempfile.TemporaryDirectory() as directory:
            r.BACKUP = Path(directory) / "layout.json"
            r.CONNECTED = Path(directory) / "connected"
            r.ENDED = Path(directory) / "ended"
            with (patch.dict(r.os.environ, HYPRLAND_INSTANCE_SIGNATURE="test"),
                  patch.object(r.display, "snapshot", return_value=layout),
                  patch.object(r.display, "activate", side_effect=activate),
                  patch.object(r.display, "restore", side_effect=lambda saved: events.append("restore")),
                  patch.object(r, "wallpaper"), patch.object(r.time, "sleep"),
                  patch.object(r.socket, "socket") as reserve,
                  patch.object(r.subprocess, "Popen", side_effect=[server, relay, Mock()]),
                  patch.object(r, "wait_for_server", side_effect=connect)):
                reserve.return_value.__enter__.return_value.getsockname.return_value = ("127.0.0.1", 45992)
                try:
                    r.handle_connection(Mock(), options, lambda state, **kw: events.append(state))
                except RuntimeError as error:
                    self.assertTrue(fail)
                    self.assertEqual(str(error), "partial switch")
                self.assertFalse(r.BACKUP.exists())
                server.terminate.assert_called_once()
                return events

    def test_failed_login_leaves_layout_alone(self):
        self.assertEqual(self.run_session(False), [])

    def test_dropped_connection_restores(self):
        self.assertEqual(self.run_session(True), ["activate", "connected", "restoring", "restore"])

    def test_partial_activation_restores(self):
        self.assertEqual(self.run_session(True, fail=True), ["activate", "restoring", "restore"])

    def test_restore_keeps_virtual_display_alive_while_office_monitors_wake(self):
        r = self.remote
        server = Mock()
        server.poll.return_value = None
        with (patch.object(r, "BACKUP") as backup, patch.object(r.time, "sleep"),
              patch.object(r.display, "local_display_active", return_value=False),
              patch.object(r, "recover", side_effect=[RuntimeError("still waking"), None]) as recover):
            backup.exists.return_value = True
            r.restore_before_shutdown(server, Mock())
            self.assertEqual(recover.call_count, 2)
            server.terminate.assert_not_called()
