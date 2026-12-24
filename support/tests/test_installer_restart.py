"""Exercise the installer restart prompt with no live shell or signals."""
import json
import os
from pathlib import Path
import subprocess
import unittest


class InstallerRestart(unittest.TestCase):
    def test_only_restart_when_unlocked(self):
        source = (Path(__file__).resolve().parents[2] / "install.sh").read_text()
        start = source.index('if [[ -z "${LUCID_UPDATER:-}" ]] && qs list')
        snippet = source[start:source.index("\ncat <<EOF", start)]
        fixture = """
SHELL_DIR=/fixture
LUCID_DIR=/fixture
qs() {
    case "$1" in
        list) echo "Config path: /fixture/shell.qml";;
        ipc) echo "$state";;
        kill) echo killed;;
    esac
}
ask() { return 0; }
say() { :; }
warn() { :; }
sleep() { :; }
setsid() { :; }
timeout() { shift; "$@"; }
"""
        updates = (Path(__file__).resolve().parents[2] / "Updates.qml").read_text()
        command = updates.split('function restartNow(shellDir)', 1)[1].split('"sh", "-c", ', 1)[1]
        script, _ = json.JSONDecoder().raw_decode(command)
        for state in ("secure", "busy", "acquiring", "", "unlocked"):
            with self.subTest(state=state):
                result = subprocess.check_output(["bash", "-eu", "-c", fixture + snippet],
                                                 env={"state": state, "PATH": os.defpath}, text=True)
                self.assertEqual("killed" in result, state == "unlocked")
                gui = subprocess.check_output(
                    ["sh", "-c", fixture + script.replace('qs kill -p "$2" >/dev/null 2>&1', 'qs kill -p "$2"'), "sh", "99999999", "/fixture", "/fixture/launcher"],
                    env={"state": state, "PATH": os.defpath}, text=True)
                self.assertEqual("killed" in gui, state == "unlocked")
