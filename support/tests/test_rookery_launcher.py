import importlib.util
import configparser
from pathlib import Path
import unittest
from unittest.mock import Mock


source = Path(__file__).resolve().parents[1] / "kerio-selected" / "rookery-launch.py"
spec = importlib.util.spec_from_file_location("rookery_launcher", source)
launcher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(launcher)


class RookeryLauncherTest(unittest.TestCase):
    def test_installer_registers_normal_launcher(self):
        desktop = configparser.ConfigParser(interpolation=None)
        desktop.read(source.with_name("rookery.desktop"))
        command = desktop["Desktop Entry"]["Exec"]
        self.assertEqual(command, "/usr/local/bin/lucid-rookery")
        installer = source.with_name("install.sh").read_text()
        self.assertIn(f'"$source_dir/rookery-launch.py" {command}', installer)
        self.assertIn('"$source_dir/rookery.desktop" /usr/local/share/applications/rookery.desktop', installer)

    def test_selected_uses_existing_helper_and_saved_prod(self):
        prefs = {"kerioDestinations": '["192.168.40.211"]'}
        command = launcher.launch_command(prefs, Mock(return_value="active"), True, {"HOME": "/home/user"})
        self.assertEqual(command[:5], ["/usr/bin/pkexec", "--disable-internal-agent",
                                        launcher.HELPER, "launch", "rookery"])
        self.assertEqual(command[5], '["192.168.40.211"]')
        self.assertEqual(command[7:], ["saved", "[]"])

    def test_disabled_uses_normal_app_without_probing_service(self):
        service = Mock()
        prefs = {"kerioApps": '[{"id":"rookery","enabled":false}]'}
        self.assertEqual(launcher.launch_command(prefs, service, True, {"HOME": "/home/user"})[-1],
                         "/home/user/.local/opt/rookery/Rookery.AppImage")
        service.assert_not_called()

    def test_inactive_uses_normal_app(self):
        self.assertEqual(launcher.launch_command({}, Mock(return_value="inactive"), False,
                                                {"HOME": "/home/user"})[0], "/usr/bin/env")

    def test_starting_or_unready_tunnel_never_falls_back(self):
        for state in ("activating", "active", "failed"):
            with self.subTest(state=state), self.assertRaises(ValueError):
                launcher.launch_command({}, Mock(return_value=state), False, {"HOME": "/home/user"})
