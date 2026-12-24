import importlib.util
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch


ROOT = Path(__file__).resolve().parents[2]
LUMEN = ROOT / "lucidlumen" / "lumen"


def load_daemon():
    spec = importlib.util.spec_from_file_location("lumend", LUMEN.with_name("lumend.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FileManager(unittest.TestCase):
    def test_default_registers_the_session_service(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, XDG_CONFIG_HOME=tmp, XDG_DATA_HOME=tmp, XDG_RUNTIME_DIR=tmp,
                       DBUS_SESSION_BUS_ADDRESS="unix:path=/nonexistent")
            subprocess.run([LUMEN, "--default"], env=env, check=True)
            service = Path(tmp) / "dbus-1/services/org.freedesktop.FileManager1.service"
            self.assertIn("Name=org.freedesktop.FileManager1", service.read_text())
            self.assertIn(f'Exec="{LUMEN}" --background', service.read_text())
            subprocess.run([LUMEN, "--file-manager-off"], env=env, check=True)
            self.assertFalse(service.exists())

    def test_repeated_enable_preserves_previous_registration_and_refreshes_lumen(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            service = root / "dbus-1/services/org.freedesktop.FileManager1.service"
            service.parent.mkdir(parents=True)
            original = "[D-BUS Service]\nName=org.freedesktop.FileManager1\nExec=/usr/bin/other-manager\n"
            service.write_text(original)
            ipc_log = root / "qs.log"
            qs = root / "qs"
            qs.write_text('#!/bin/sh\nprintf "%s\\n" "$*" >> "$LUMEN_TEST_IPC_LOG"\n')
            qs.chmod(0o755)
            env = dict(os.environ, XDG_CONFIG_HOME=tmp, XDG_DATA_HOME=tmp, XDG_RUNTIME_DIR=tmp,
                       PATH=f"{tmp}:{os.environ['PATH']}", LUMEN_TEST_IPC_LOG=str(ipc_log),
                       DBUS_SESSION_BUS_ADDRESS="unix:path=/nonexistent")

            for action in ("--default", "--default", "--file-manager-off"):
                subprocess.run([LUMEN, action], env=env, check=True)

            self.assertTrue(service.exists(), "The previous service must be restored")
            self.assertEqual(service.read_text(), original)
            self.assertEqual(sum(line.endswith("lumen refreshFileManager")
                                 for line in ipc_log.read_text().splitlines()), 3)

    def test_running_file_manager_acquires_and_releases_registration(self):
        daemon = load_daemon()
        with patch.object(daemon.FileManager, "enabled", return_value=False) as enabled, \
                patch.object(daemon.Gio, "bus_own_name", return_value=42) as own, \
                patch.object(daemon.Gio, "bus_unown_name") as unown:
            manager = daemon.FileManager()
            lumen = Mock(file_manager=manager)
            daemon.Lumen.op_fileManagerRegistration(lumen, {})
            own.assert_not_called()
            enabled.return_value = True
            daemon.Lumen.op_fileManagerRegistration(lumen, {})
            daemon.Lumen.op_fileManagerRegistration(lumen, {})
            own.assert_called_once()
            connection = Mock()
            connection.register_object.return_value = 7
            manager.register(connection, daemon.FILE_MANAGER_NAME)
            enabled.return_value = False
            daemon.Lumen.op_fileManagerRegistration(lumen, {})
            daemon.Lumen.op_fileManagerRegistration(lumen, {})
            unown.assert_called_once_with(42)
            connection.unregister_object.assert_called_once_with(7)
            enabled.return_value = True
            daemon.Lumen.op_fileManagerRegistration(lumen, {})
            self.assertEqual(own.call_count, 2)

    def request(self, method, uris):
        daemon = load_daemon()
        inv = Mock()
        params = daemon.GLib.Variant("(ass)", (uris, ""))
        with patch.object(daemon.Gio, "bus_own_name"), patch.object(daemon, "send") as send:
            daemon.FileManager().call(None, None, None, None, method, params, inv)
        return inv, [call.args[0] for call in send.call_args_list]

    def test_show_items_groups_files_and_directories_by_parent(self):
        inv, events = self.request("ShowItems", [
            "file:///tmp/My%20Project/a%20b.txt",
            "file:///tmp/My%20Project/.git",
            "file:///tmp/My%20Project/.git",
            "file:///tmp/other/notes%23one.md",
        ])
        inv.return_value.assert_called_once_with(None)
        self.assertEqual(events, [
            {"ev": "fileManager", "path": "/tmp/My Project", "names": ["a b.txt", ".git"]},
            {"ev": "fileManager", "path": "/tmp/other", "names": ["notes#one.md"]},
        ])

    def test_show_folders_opens_the_folder_itself(self):
        inv, events = self.request("ShowFolders", ["file:///tmp/My%20Project"])
        inv.return_value.assert_called_once_with(None)
        self.assertEqual(events, [{"ev": "fileManager", "path": "/tmp/My Project", "names": []}])

    def test_show_properties_rejects_a_bad_uri_before_opening_windows(self):
        inv, events = self.request("ShowItemProperties", ["file:///tmp/project", "/not/a/uri"])
        inv.return_dbus_error.assert_called_once()
        self.assertEqual(events, [])

    def test_launches_code_with_the_folder_as_one_argument(self):
        daemon = load_daemon()
        with tempfile.TemporaryDirectory(prefix="Lumen test ") as folder:
            with patch.object(daemon, "code_editor", return_value="/usr/bin/code"):
                with patch.object(daemon.subprocess, "Popen") as launch:
                    daemon.Lumen.op_code(None, {"path": folder})
                    self.assertEqual(launch.call_args.args[0], ["/usr/bin/code", folder])
