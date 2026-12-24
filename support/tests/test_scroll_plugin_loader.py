"""Exercise scroll plugin upgrades without building or loading a real plugin."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
MOCK = '''
import json
import os
from pathlib import Path
import sys

tool = Path(sys.argv[0]).name
args = sys.argv[1:]
fixture = Path(os.environ["SCROLL_LOADER_FIXTURE"])
log = fixture / "log"
state = fixture / "state"

def record(*values):
    with log.open("a") as output:
        print(json.dumps(values), file=output)

if tool == "pkg-config":
    if args == ["--variable=prefix", "hyprland"]:
        print(fixture / "include")
elif tool == "g++":
    prefix = "-DLUCID_MINIMIZE_VERSION=" if any(arg.endswith("minimize-plugin.cpp") for arg in args) else "-DLUCID_SCROLL_VERSION="
    version = next((arg.removeprefix(prefix).strip('"') for arg in args if arg.startswith(prefix)), "1.0")
    Path(args[args.index("-o") + 1]).write_text(version)
    record("build", version)
elif tool == "hyprctl":
    active = json.loads(state.read_text())
    if args == ["-j", "plugin", "list"]:
        print(json.dumps([{"name": os.environ.get("TEST_PLUGIN", "lucid-scroll"), "version": active["version"], "handle": "cafebabe"}] if active else []))
    elif args == ["plugin", "list"]:
        if active:
            print("Plugin lucid-scroll by Lucid:\\n  Handle: cafebabe\\n  Version:", active["version"])
    elif args[:2] == ["plugin", "unload"]:
        record("unload", args[2])
        if not active or active["path"] != args[2]:
            print("plugin not loaded with that path")
            sys.exit(1)
        state.write_text("null")
    elif args[:2] == ["plugin", "load"]:
        record("load", args[2])
        if active:
            sys.exit("duplicate plugin")
        state.write_text(json.dumps({"path": args[2], "version": Path(args[2]).read_text()}))
    else:
        sys.exit(f"unsupported invocation: {args}")
'''


class ScrollPluginLoaderTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.fixture = Path(temp.name)
        self.script = self.fixture / "scroll-plugin.sh"
        shutil.copyfile(ROOT / "support/hypr/scripts/scroll-plugin.sh", self.script)
        self.source = self.fixture / "scroll-plugin.cpp"
        self.source.write_text("plugin source\n")
        header = self.fixture / "include/hyprland/src/version.h"
        header.parent.mkdir(parents=True)
        header.write_text("compositor ABI\n")
        tools = self.fixture / "bin"
        tools.mkdir()
        mock = tools / "mock"
        mock.write_text(f"#!{sys.executable}\n" + MOCK)
        mock.chmod(0o755)
        for name in ("hyprctl", "pkg-config", "g++"):
            (tools / name).symlink_to(mock)
        data = self.fixture / "data"
        self.plugins = data / "lucid/plugins"
        self.plugins.mkdir(parents=True)
        self.canonical = self.plugins / "lucid-scroll.so"
        self.state = self.fixture / "state"
        self.state.write_text("null")
        self.log = self.fixture / "log"
        self.env = {**os.environ, "PATH": f"{tools}:{os.environ['PATH']}", "XDG_DATA_HOME": str(data),
                    "SCROLL_LOADER_FIXTURE": str(self.fixture), "HYPRLAND_INSTANCE_SIGNATURE": "test-instance"}

    def run_loader(self, mode):
        subprocess.run(["bash", self.script, mode], env=self.env, check=True, capture_output=True, text=True)

    def commands(self):
        return [json.loads(line) for line in self.log.read_text().splitlines()] if self.log.exists() else []

    def set_active(self, path, version="1.0"):
        self.state.write_text(json.dumps({"path": str(path), "version": version}))

    def assert_loaded_versioned(self):
        active = json.loads(self.state.read_text())
        self.assertRegex(active["version"], r"^[a-f0-9]{64}$")
        self.assertEqual(active["path"], str(self.plugins / f'lucid-scroll-{active["version"]}.so'))
        return active

    def test_replaces_alternate_hardlink_and_skips_current_build(self):
        self.canonical.write_text("legacy")
        alternate = self.plugins / "lucid-scroll-alt-legacy.so"
        alternate.hardlink_to(self.canonical)
        self.set_active(alternate)

        self.run_loader("install")
        active = self.assert_loaded_versioned()
        self.assertEqual(self.commands(), [["build", active["version"]], ["unload", str(self.canonical)],
                                           ["unload", str(alternate)], ["load", active["path"]]])
        self.run_loader("ensure")
        self.assertEqual(len(self.commands()), 4)

    def test_replaces_deleted_canonical_mapping_then_upgrades_versioned_path(self):
        self.canonical.write_text("legacy")
        self.set_active(self.canonical)
        self.canonical.unlink()
        self.run_loader("install")
        original = self.assert_loaded_versioned()
        self.assertIn(["unload", str(self.canonical)], self.commands())

        self.source.write_text("updated source\n")
        self.run_loader("ensure")
        updated = self.assert_loaded_versioned()
        self.assertNotEqual(updated, original)
        self.assertEqual(self.commands()[-3:], [["build", updated["version"]], ["unload", original["path"]],
                                                ["load", updated["path"]]])

    def test_minimize_uses_its_own_build_and_login_marker(self):
        self.canonical.write_text("scroll")
        self.env["TEST_PLUGIN"] = "lucid-minimize"
        loader = self.fixture / "minimize-plugin.sh"
        shutil.copyfile(self.script, loader)
        self.script = loader
        (self.fixture / "minimize-plugin.cpp").write_text("minimize source")
        self.run_loader("ensure")
        self.assertEqual(self.commands(), [])
        self.run_loader("install")
        self.run_loader("ensure")
        active = json.loads(self.state.read_text())
        self.assertEqual(active["path"], str(self.plugins / f'lucid-minimize-{active["version"]}.so'))
        self.assertEqual(self.commands(), [["build", active["version"]], ["load", active["path"]]])
        self.assertEqual(self.canonical.read_text(), "scroll")

    def test_login_does_not_opt_in_uninstalled_plugin(self):
        self.run_loader("ensure")
        self.assertEqual(self.commands(), [])
