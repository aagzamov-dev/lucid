from pathlib import Path
import os
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]


class SsdInstallation(unittest.TestCase):
    def test_installer_leaves_monitoring_to_user(self):
        installer = (ROOT / "install.sh").read_text()
        self.assertNotIn("lucid-ssd-monitor", installer)
        self.assertNotIn("ssd_trace.py", installer)
        self.assertNotIn("ssd_monitor.py", installer)

    def test_removal_disables_only_our_linked_unit(self):
        # Exercise just the shutdown guard with a fake systemctl and isolated home.
        script = (ROOT / "uninstall.sh").read_text()
        guard = script[script.index("        # Stop SSD monitoring"):script.index('        mv "$SHELL_DIR"')]
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            shell = home / ".config/quickshell"
            source = shell / "lucidbar/lucid-ssd-monitor.service"
            source.parent.mkdir(parents=True)
            source.touch()
            link = home / ".config/systemd/user" / source.name
            link.parent.mkdir(parents=True)

            def commands():
                return subprocess.run(["bash", "-eu", "-c", 'systemctl() { echo "$@"; }\n' + guard],
                                      env={"HOME": folder, "SHELL_DIR": str(shell), "PATH": os.defpath},
                                      check=True, capture_output=True, text=True).stdout.strip()

            self.assertEqual(commands(), "")
            link.touch()
            self.assertEqual(commands(), "")
            link.unlink()
            link.symlink_to(source)
            self.assertEqual(commands(), "--user disable --now lucid-ssd-monitor.service")
