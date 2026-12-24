import json
from pathlib import Path
import re
import shutil
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[2]
STORAGE = ROOT / "lucidprefs/StoragePage.qml"
INDEX = ROOT / "lucidprefs/SettingsIndex.qml"
NODE = shutil.which("node")


def qml_function(source, name):
    start = source.index(f"    function {name}(")
    end = source.index("\n    }", start)
    return source[start:end + len("\n    }")]


class SsdSettingsTests(unittest.TestCase):
    @unittest.skipUnless(NODE, "Node.js is unavailable")
    def test_toggle_commands_follow_systemd_state(self):
        page = STORAGE.read_text()
        methods = "\n".join(qml_function(page, name) for name in
                            ("parseSsdStatus", "refreshSsdStatus", "setSsdMonitoring"))
        script = methods + r"""
const assert = require("node:assert/strict");
const ssdStatusQuery = {running: false};
const ssdChange = {running: false};
const page = {
    ssdStatus: null,
    ssdBusy: false,
    ssdService: "lucid-ssd-monitor.service",
    ssdDirectory: "/home/example/.config/quickshell/lucidbar/",
};

function status(load, enable, active) {
    return parseSsdStatus(`LoadState=${load}\nUnitFileState=${enable}\nActiveState=${active}\n`);
}
page.ssdStatus = status("not-found", "", "inactive");
assert.equal(page.ssdStatus.checked, false);
refreshSsdStatus();
assert.equal(ssdStatusQuery.running, true);
assert.equal(ssdStatusQuery.awaitingStart, true);
assert.equal(ssdChange.command, undefined);
ssdStatusQuery.running = false;

setSsdMonitoring(true);
assert.deepEqual(ssdChange.command, ["systemctl", "--user", "enable", "--now",
    "/home/example/.config/quickshell/lucidbar/lucid-ssd-monitor.service"]);
assert.equal(ssdChange.running, true);
assert.equal(ssdChange.awaitingStart, true);

page.ssdStatus = status("loaded", "enabled", "failed");
assert.equal(page.ssdStatus.checked, true);
assert.equal(page.ssdStatus.active, false);
ssdChange.running = false;
setSsdMonitoring(false);
assert.deepEqual(ssdChange.command, ["systemctl", "--user", "disable", "--now",
    "lucid-ssd-monitor.service"]);
assert.equal(ssdChange.running, true);

assert.equal(status("loaded", "disabled", "active").checked, true);
assert.equal(status("masked", "masked", "inactive").changeable, false);
assert.equal(parseSsdStatus(""), null);
ssdChange.running = false;
page.ssdStatus = status("masked", "masked", "inactive");
setSsdMonitoring(true);
assert.equal(ssdChange.running, false);
page.ssdStatus = status("loaded", "disabled", "inactive");
page.ssdBusy = true;
setSsdMonitoring(true);
assert.equal(ssdChange.running, false);
"""
        result = subprocess.run([NODE, "-e", script], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)

    @unittest.skipUnless(NODE, "Node.js is unavailable")
    def test_launch_failure_does_not_keep_stale_status(self):
        page = STORAGE.read_text()
        handlers = []
        for process in ("ssdStatusQuery", "ssdChange"):
            start = page.index("onRunningChanged: {", page.index(f"id: {process}\n"))
            end = page.index("\n        }", start)
            handlers.append(page[start:end + len("\n        }")].split(": ", 1)[1])
        script = """
const assert = require("node:assert/strict");
const page = {ssdStatus: {checked: true}, ssdChangeFailed: false};
const running = false;
let awaitingStart = false;
""" + handlers[0] + """
assert.equal(page.ssdStatus.checked, true);
awaitingStart = true;
""" + handlers[0] + """
assert.equal(page.ssdStatus, null);
assert.equal(awaitingStart, false);
awaitingStart = true;
""" + handlers[1] + """
assert.equal(page.ssdChangeFailed, true);
assert.equal(awaitingStart, false);
"""
        result = subprocess.run([NODE, "-e", script], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)

    @unittest.skipUnless(NODE, "Node.js is unavailable")
    def test_file_history_commands_quote_shell_path(self):
        method = qml_function(STORAGE.read_text(), "ssdHistoryCommands")
        script = method + r"""
const assert = require("node:assert/strict");
const page = {ssdDirectory: "/some dir/it's lucid/"};
assert.equal(ssdHistoryCommands(),
    "python3 -B '/some dir/it'\\''s lucid/ssd_monitor.py' report 1\n" +
    "python3 -B '/some dir/it'\\''s lucid/ssd_trace.py' --install-history DRIVE_ID");
"""
        result = subprocess.run([NODE, "-e", script], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)

    @unittest.skipUnless(NODE, "Node.js is unavailable")
    def test_settings_search_recognizes_the_switch_and_history_rows(self):
        index = INDEX.read_text()
        page = STORAGE.read_text()
        script = "\n".join(qml_function(index, name) for name in ("literal", "parse"))
        script += "\nconst index = {literal};\n"
        script += f'console.log(JSON.stringify(parse("storage", {json.dumps(page)})));'
        result = subprocess.run([NODE, "-e", script], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        entries = json.loads(result.stdout)
        self.assertIn("Collect SSD activity", [entry["title"] for entry in entries])
        self.assertIn("File history", [entry["title"] for entry in entries])
        storage_keywords = re.search(r'"storage": "([^"]+)"', index).group(1)
        self.assertIn("file history", storage_keywords)


if __name__ == "__main__":
    unittest.main()
