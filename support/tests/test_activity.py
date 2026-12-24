import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from lucidbar import activity

RUNNER = shutil.which("qmltestrunner") or "/usr/lib/qt6/bin/qmltestrunner"


class ActivityTests(unittest.TestCase):
    @unittest.skipUnless(Path(RUNNER).is_file(), "Qt 6 Quick Test is unavailable")
    def test_gpu_panel_layout_and_readings(self):
        bar = ROOT / "lucidbar"
        with tempfile.TemporaryDirectory() as tmp:
            imports = Path(tmp)

            def module(name, files):
                directory = imports.joinpath(*name.split("."))
                directory.mkdir(parents=True, exist_ok=True)
                entries = ["module " + name]
                for key, source in files.items():
                    filename = key.split()[-1] + ".qml"
                    entries.append(f"{key} 1.0 {filename}")
                    (directory / filename).write_text(source)
                (directory / "qmldir").write_text("\n".join(entries) + "\n")

            components = {p.stem: p.read_text() for p in bar.glob("Activity*.qml") if p.stem != "Activity"}
            components["WidgetBody"] = """import QtQuick
Item {
    property bool live: false
    property bool preview: false
    property color toneInk: "white"
    property color toneInkAccent: "blue"
}"""
            widget = bar.parent / "lucidwidgets/SsdWidget.qml"
            components["SsdWidget"] = widget.read_text()
            module("TestBar", components)
            module("Quickshell", {"singleton Quickshell": 'pragma Singleton\nimport QtQuick\nQtObject { property string shellDir: "/mock" }'})
            module("Quickshell.Io", {
                "Process": """import QtQuick
QtObject {
    property var command
    property bool running
    property bool stdinEnabled
    function write(text) {}
    property QtObject stdout
    signal exited(int code, int status)
}""",
                "SplitParser": "import QtQuick\nQtObject { signal read(string data) }",
            })
            module("qs.lucidui", {"Icon": """import QtQuick
Item { property string name; property real size; property color color; implicitWidth: size; implicitHeight: size }
"""})
            theme = Path(__file__).with_name("qml").joinpath("TestTheme.qml").read_text()
            module("qs", {"singleton Prefs": 'pragma Singleton\nimport QtQuick\nQtObject { property bool showActivity: true }',
                          "singleton I18n": 'pragma Singleton\nimport QtQuick\nQtObject { property var locale: Qt.locale("en_US") }',
                          "singleton Theme": theme.rstrip()[:-1] + """
    property color accent: "#87ceff"
    property color accentContainer: "#0a4a73"
    property color fgAccentContainer: "white"
    property color bgHigh: "#323539"
    property color bgSunken: "#151619"
    property color divider: "#41454a"
}"""})
            result = subprocess.run(
                [RUNNER, "-import", tmp, "-input", Path(__file__).with_name("tst_Activity.qml")],
                env={**os.environ, "QT_QPA_PLATFORM": "offscreen", "QT_QUICK_BACKEND": "software"},
                capture_output=True, text=True, timeout=20)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertNotIn("QWARN", result.stdout, result.stdout)

    def test_gpu_separates_integrated_memory_and_engine_samples(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(activity, "PROC", Path(tmp)), \
                patch.object(activity, "DRM", Path(tmp, "drm"), create=True):
            root = Path(tmp)
            for card, address, vendor in (("card1", "0000:00:02.0", "0x8086"),
                                          ("card2", "0000:02:00.0", "0x1002")):
                dev = root / address
                dev.mkdir()
                (dev / "vendor").write_text(vendor)
                folder = root / "drm" / card
                folder.mkdir(parents=True)
                (folder / "device").symlink_to(dev)
            (dev / "gpu_busy_percent").write_text("41")
            (dev / "mem_info_vram_total").write_text("8192")
            (dev / "mem_info_vram_used").write_text("3072")
            proc = root / "123"
            (proc / "fdinfo").mkdir(parents=True)
            (proc / "fd").mkdir()
            (proc / "stat").write_text("123 (Browser) S" + " 0" * 22)
            for fd in ("3", "4", "5"):
                (proc / "fd" / fd).symlink_to("/dev/dri/renderD128" if fd != "5" else "/dev/dri/renderD129")
            info = proc / "fdinfo"
            intel = ("drm-driver: i915\ndrm-client-id: 4\ndrm-pdev: 0000:00:02.0\n"
                     "drm-resident-system0: 64 KiB\ndrm-engine-capacity-video: 2\n")
            (info / "3").write_text(intel + "drm-engine-render: 0 ns\ndrm-engine-video: 0 ns\n")
            (info / "4").symlink_to(info / "3")
            (info / "5").write_text("drm-driver: amdgpu\ndrm-client-id: 4\ndrm-pdev: 0000:02:00.0\n"
                                     "drm-resident-vram: 3 KiB\ndrm-engine-gfx: 0 ns\n")
            prev, _, first = activity.sample("gpu", None, None, 1)
            self.assertIsNone(first["summary"]["devices"][0]["busy"])
            (info / "3").write_text(intel + "drm-engine-render: 300000000 ns\ndrm-engine-video: 800000000 ns\n")
            prev, _, report = activity.sample("gpu", prev, None, 2)
            igpu, amd = report["summary"]["devices"]
            self.assertEqual((igpu["busy"], igpu["used"], igpu["system"]), (20, 65536, True))
            self.assertTrue(igpu["sampled"])
            self.assertEqual((amd["busy"], amd["used"], amd["total"]), (41, 3072, 8192))
            self.assertEqual([(r["gpu"], r["other"]) for r in report["rows"]], [("Intel", 65536), ("AMD", 3072)])
            _, _, idle = activity.sample("gpu", prev, None, 1)
            self.assertEqual(idle["summary"]["devices"][0]["busy"], 0)
            (info / "3").write_text(intel.replace("id: 4", "id: 9") + "drm-engine-render: 900000000 ns\n")
            _, _, changed = activity.sample("gpu", prev, None, 1)
            self.assertIsNone(changed["summary"]["devices"][0]["busy"])
            (info / "3").unlink()
            _, _, missing = activity.sample("gpu", prev, None, 1)
            self.assertIsNone(missing["summary"]["devices"][0]["used"])
            self.assertIsNone(missing["summary"]["devices"][0]["busy"])

    def test_storage_reports_used_space_separately_from_reserved_space(self):
        disk = SimpleNamespace(f_blocks=100, f_bfree=40, f_bavail=35, f_frsize=4096)
        with patch.object(activity, "disk_counters", return_value={}), \
             patch.object(os, "statvfs", return_value=disk):
            _, summary = activity.totals("disk", None, 1)
        self.assertEqual(summary["total"], 100 * 4096)
        self.assertEqual(summary["used"], 60 * 4096)
        self.assertEqual(summary["free"], 35 * 4096)

    def test_tmp_uses_visible_mount_even_when_mounts_overlap(self):
        mounts = (
            "12 1 0:12 / /tmp rw - ext4 /dev/sda rw\n"
            "24 12 0:24 / /tmp rw - tmpfs tmpfs rw\n"
            "28 24 0:24 /subdir /tmp rw - tmpfs tmpfs rw\n"
        )
        disk = SimpleNamespace(f_blocks=100, f_bfree=25, f_frsize=4096)
        for mount_id, expected in [(24, 75 * 4096), (12, None), (28, None)]:
            with self.subTest(mount=mount_id):
                with patch.object(activity, "read", side_effect=lambda path:
                                  mounts if path.name == "mountinfo" else f"mnt_id:\t{mount_id}"), \
                     patch.object(os, "fstatvfs", return_value=disk):
                    _, summary = activity.totals("ram", None, 1)
                self.assertEqual(summary["tmp"], expected)

    def test_processes_identify_docker_and_preserve_other_names(self):
        container_id = "a" * 64
        cases = [
            ("dockerd", "", "Docker"),
            ("docker-proxy", "", "Docker"),
            ("java", f"0::/system.slice/docker-{container_id}.scope", "Docker"),
            ("dotnet", f"4:memory:/docker/{container_id}/worker", "Docker"),
            ("java", "0::/system.slice/java.service", "java"),
            ("java", "0::/system.slice/docker-helper.service", "java"),
        ]
        for name, cgroup, expected in cases:
            with self.subTest(name=name, cgroup=cgroup):
                self.assertEqual(activity.process_group(name, cgroup), expected)

    def test_overview_has_live_totals_without_a_process_scan(self):
        with patch.object(activity, "processes", side_effect=AssertionError("process scan")), \
             patch.object(activity, "network_counters",
                          side_effect=[{"eth0": (1024, 2048)}, {"eth0": (3072, 6144), "new": (10, 20)}]):
            previous, totals, _ = activity.sample("overview", None, None, 1)
            _, _, report = activity.sample("overview", previous, totals, 2)
        self.assertEqual(set(report["summary"]), {"cpu", "ram", "gpu", "network", "disk"})
        self.assertEqual(report["summary"]["network"]["receive"], 1024)
        self.assertEqual(report["summary"]["network"]["send"], 2048)
        self.assertEqual(report["rows"], [])
