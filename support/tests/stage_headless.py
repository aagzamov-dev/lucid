#!/usr/bin/env python3
"""Run Stage against a private KWin virtual output and nested real Hyprland.

Explicit invocation only. Never loads user configuration or connects to the host
Wayland/D-Bus/Hyprland session. Needs Hyprland, kwin_wayland, kitty, qs, dbus-run-session.
"""
import argparse
import json
import os
from pathlib import Path
import secrets
import signal
import shutil
import subprocess
import sys
import tempfile
import threading
import time

ROOT = Path(__file__).resolve().parents[2]


def wait_for(check, description, seconds=8):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        value = check()
        if value:
            return value
        time.sleep(0.08)
    raise AssertionError("Timed out waiting for " + description)


class Fixture:
    def __init__(self, base, runtime):
        self.base, self.runtime = base, runtime
        self.children = []
        self.heartbeat_stop = threading.Event()
        self.heartbeat_thread = None
        self.env = dict(os.environ)
        self.env.pop("DISPLAY", None)
        self.env.pop("WAYLAND_DISPLAY", None)
        self.env.pop("HYPRLAND_INSTANCE_SIGNATURE", None)
        self.env.update(QT_QPA_PLATFORM="offscreen", LIBGL_ALWAYS_SOFTWARE="1", HYPRLAND_NO_RT="1", KWIN_COMPOSE="O2")
        self.prefs = base / "home/.config/quickshell/lucidprefs/prefs.json"
        self.prefs.parent.mkdir(parents=True)
        (base / "home/.config/lucid").mkdir(parents=True)
        self.prefs.write_text('{"stageEnabled":false}')
        shipped = json.loads((ROOT / "support/hypr/keybinds.json").read_text())
        bindings = [row for row in shipped["binds"] if row["id"] in ("float", "show-desktop")]
        (base / "home/.config/lucid/keybinds.json").write_text(json.dumps({"binds": bindings}))

    def launch(self, command, name, env=None):
        log = (self.base / (name + ".log")).open("w")
        process = subprocess.Popen(command, env=env or self.env, stdout=log, stderr=subprocess.STDOUT)
        log.close()
        self.children.append(process)
        return process

    def ctl(self, *args):
        result = subprocess.run(["hyprctl", *args], env=self.env, text=True, capture_output=True, timeout=8)
        if result.returncode:
            raise AssertionError("hyprctl " + " ".join(args) + " failed " + result.stderr + result.stdout)
        return result.stdout

    def lua(self, source):
        result = self.ctl("eval", source)
        if result.strip() != "ok":
            raise AssertionError("Lua operation failed " + result)

    def clients(self):
        return [row for row in json.loads(self.ctl("clients", "-j")) if row["class"].startswith("lucid-headless-")]

    def window(self, address):
        return next((row for row in self.clients() if row["address"] == address), None)

    def state(self):
        path = self.runtime / ("lucid-stage-" + self.env["HYPRLAND_INSTANCE_SIGNATURE"] + "-state.json")
        return json.loads(path.read_text())

    def beat(self):
        self.lua('require("modules.stage_manager").heartbeat()')

    def start_heartbeat(self):
        self.heartbeat_stop.clear()
        def maintain():
            while not self.heartbeat_stop.wait(0.5):
                self.beat()
        self.heartbeat_thread = threading.Thread(target=maintain, daemon=True)
        self.heartbeat_thread.start()

    def stop_heartbeat(self):
        self.heartbeat_stop.set()
        if self.heartbeat_thread:
            self.heartbeat_thread.join(timeout=9)
            self.heartbeat_thread = None

    def shortcut(self):
        # Nested virtual modifiers are unreliable. Invoke the same action passed
        # by production binds.lua to the real registered Super+W binding.
        self.lua('assert(LucidTestFloatBind and LucidTestFloatBind:is_enabled()) if type(LucidTestFloatAction)=="function" then LucidTestFloatAction() else hl.dispatch(LucidTestFloatAction) end')

    def assert_geometry(self, address, expected, description):
        def matches():
            row = self.window(address)
            return row and row["floating"] and all(abs(actual - target) <= 1 for actual, target in zip(row["size"] + row["at"], expected))
        wait_for(matches, description)

    def new_stage_behaviors(self, active, other):
        # Use a cursor location on the preview rail, outside the centered app.
        self.lua('hl.config({cursor={no_warps=false},input={follow_mouse=1}}) hl.dispatch(hl.dsp.cursor.move({x=30,y=500}))')
        cursor = json.loads(self.ctl("cursorpos", "-j"))
        self.lua('require("modules.stage_manager").activate("' + active + '")')
        wait_for(lambda: self.state()["desktops"][0]["active"] == active, "preview changes active app")
        wait_for(lambda: json.loads(self.ctl("activewindow", "-j"))["address"] == active, "preview changes actual keyboard focus")
        self.lua('assert(hl.get_config("cursor.no_warps") == false)')
        assert json.loads(self.ctl("cursorpos", "-j")) == cursor, "Preview activation warped pointer"
        self.lua('require("modules.stage_manager").activate("' + other + '")')
        assert json.loads(self.ctl("cursorpos", "-j")) == cursor, "Reverse preview activation warped pointer"
        wait_for(lambda: json.loads(self.ctl("activewindow", "-j"))["address"] == other, "reverse preview actual focus")
        self.lua('assert(hl.get_config("cursor.no_warps") == false)')
        self.lua('local w=hl.get_window("address:' + other + '") hl.dispatch(hl.dsp.window.resize({window=w,x=800,y=600,relative=false})) hl.dispatch(hl.dsp.window.move({window=w,x=310,y=190,relative=false}))')
        self.assert_geometry(other, [800, 600, 310, 190], "custom Stage window geometry")
        saved = self.window(other)["size"] + self.window(other)["at"]
        self.shortcut()
        self.assert_geometry(other, [1540, 940, 20, 40], "Super+W maximizes usable area while floating")
        self.lua('require("modules.stage_manager").activate("' + active + '") require("modules.stage_manager").activate("' + other + '")')
        self.assert_geometry(other, [1540, 940, 20, 40], "maximized geometry survives app switch")
        self.shortcut()
        self.assert_geometry(other, saved, "Super+W restores exact previous size and position")
        for _ in range(2):
            self.shortcut()
            self.assert_geometry(other, [1540, 940, 20, 40], "repeated Stage maximize")
            self.shortcut()
            self.assert_geometry(other, saved, "repeated exact Stage restore")
        self.lua('local w=hl.get_window("address:' + other + '") hl.dispatch(hl.dsp.window.float({window=w,action="disable"}))')
        wait_for(lambda: self.window(other)["floating"], "forced tile automatically refloated in Stage")
        assert self.state()["desktops"][0]["active"] == other
        print("PASS preview cursor stability, actual Super+W bind maximize/restore and forced-tile repair", flush=True)

    def reload_with_six_windows(self):
        self.prefs.write_text('{"stageEnabled":true}')
        self.beat()
        for name in ("d", "e", "f"):
            self.open_window(name)
        wait_for(lambda: len(self.clients()) == 6, "six disposable windows")
        self.lua('for _,w in ipairs(hl.get_windows()) do if (w.class or ""):match("^lucid%-headless%-") then hl.dispatch(hl.dsp.window.move({window=w,workspace=4,follow=false})) end end hl.get_active_monitor():set_workspace(4)')
        wait_for(lambda: all(row["workspace"].get("id") == 4 for row in self.clients()), "six windows moved to desktop 4")
        self.lua('assert(require("modules.desktop_modes").select("stage"))')
        wait_for(lambda: len(self.state()["desktops"][0]["windows"]) == 6, "six-window Stage on desktop 4")
        stage = self.state()["desktops"][0]
        active = stage["active"]
        self.lua('local w=hl.get_window("address:' + active + '") hl.dispatch(hl.dsp.window.resize({window=w,x=800,y=600,relative=false})) hl.dispatch(hl.dsp.window.move({window=w,x=310,y=190,relative=false}))')
        self.assert_geometry(active, [800, 600, 310, 190], "Stage desktop 4 custom active geometry")
        row = self.window(active)
        identity = str(row.get("stableId") or active) + ":" + str(row["pid"])
        layout = {active: {"identity": identity, "at": row["at"], "size": row["size"], "maximized": False}}
        identities = {(row["address"], row["pid"]) for row in self.clients()}
        self.lua('hl.get_active_monitor():set_workspace(2)')
        self.launch(["kitty", "--override", "linux_display_server=wayland", "--class", "lucid-stage-control", "--title", "Unrelated desktop 2 app", "sleep", "300"], "control")
        def control_window():
            return next((row for row in json.loads(self.ctl("clients", "-j")) if row["class"] == "lucid-stage-control"), None)
        control = wait_for(control_window, "ordinary focused desktop 2 app")
        self.lua('local w=hl.get_window("address:' + control["address"] + '") hl.dispatch(hl.dsp.focus({window=w})) hl.dispatch(hl.dsp.cursor.move({x=90,y=90}))')
        wait_for(lambda: json.loads(self.ctl("activewindow", "-j")).get("address") == control["address"], "desktop 2 focused before reload")
        cursor = json.loads(self.ctl("cursorpos", "-j"))
        self.stop_heartbeat()
        self.ctl("reload")
        wait_for(lambda: not self.state()["desktops"], "controlled config reload restores inactive Stage")
        wait_for(lambda: all(row["workspace"].get("id") == 4 for row in self.clients()), "reload leaves all six windows on desktop 4")
        assert {(row["address"], row["pid"]) for row in self.clients()} == identities
        assert json.loads(self.ctl("activeworkspace", "-j"))["id"] == 2
        assert json.loads(self.ctl("activewindow", "-j"))["address"] == control["address"]
        assert json.loads(self.ctl("cursorpos", "-j")) == cursor
        self.beat()
        self.start_heartbeat()
        options = {"active": active, "focus": False, "layout": layout}
        encoded = json.dumps(options)
        # Decode through the project's actual JSON reader, avoiding Lua quoting ambiguity.
        self.lua('local options=require("modules.json").decode(' + json.dumps(encoded) + ') assert(require("modules.stage_manager").enter(hl.get_workspace(4),"floating",options))')
        wait_for(lambda: len(self.state()["desktops"][0]["windows"]) == 6, "inactive Stage reentry after reload")
        assert self.state()["desktops"][0]["id"] == 4 and self.state()["desktops"][0]["active"] == active
        assert {(row["address"], row["pid"]) for row in self.clients()} == identities
        self.assert_geometry(active, [800, 600, 310, 190], "inactive Stage resumes saved active geometry")
        assert json.loads(self.ctl("activeworkspace", "-j"))["id"] == 2
        assert json.loads(self.ctl("activewindow", "-j"))["address"] == control["address"]
        assert json.loads(self.ctl("cursorpos", "-j")) == cursor
        self.lua('assert(require("modules.stage_manager").leave(4,"floating"))')
        wait_for(lambda: all(row["workspace"].get("id") == 4 and row["floating"] for row in self.clients()), "final six-window recovery")
        print("PASS inactive Stage desktop 4 reload/reentry preserves six windows, saved active geometry, desktop 2 keyboard focus and cursor", flush=True)

    def run(self):
        self.launch(["kwin_wayland", "--virtual", "--width", "1600", "--height", "1000", "--socket", "outer", "--no-lockscreen", "--no-global-shortcuts", "--no-kactivities"], "kwin")
        wait_for(lambda: (self.runtime / "outer").exists(), "private virtual compositor")
        self.env["WAYLAND_DISPLAY"] = "outer"
        config = self.base / "hyprland.lua"
        config.write_text('''hl.monitor({output="",mode="1600x1000@60",position="0x0",scale=1,reserved={top=40,left=20,bottom=20,right=40}})
hl.config({animations={enabled=false},ecosystem={no_donation_nag=true},misc={disable_hyprland_logo=true,disable_splash_rendering=true},general={gaps_in=0,gaps_out=0,border_size=0}})
package.path = ''' + json.dumps(str(ROOT / "support/hypr/?.lua") + ";") + ''' .. package.path
package.preload["modules.desktop_workspaces"]=function() return {display_number=function(m,id) return id end} end
package.preload["modules.specials"]=function() return {} end
require("modules.desktop_modes")
local real_bind = hl.bind
hl.bind = function(keys, action, options)
    local binding = real_bind(keys, action, options)
    if keys == "SUPER + W" then LucidTestFloatAction = action LucidTestFloatBind = binding end
    if keys == "SUPER + Space" then LucidTestDesktop = action end
    return binding
end
require("modules.binds")
hl.bind = real_bind
''')
        hypr = self.launch(["Hyprland", "--config", str(config)], "hyprland")
        def socket():
            if hypr.poll() is not None:
                raise AssertionError("Private Hyprland exited, inspect " + str(self.base / "hyprland.log"))
            return next(self.runtime.glob("hypr/*/.socket.sock"), None)
        control = wait_for(socket, "private Hyprland control socket")
        self.env["HYPRLAND_INSTANCE_SIGNATURE"] = control.parent.name
        display = wait_for(lambda: next(self.runtime.glob("wayland-*"), None), "nested Wayland display")
        self.env["WAYLAND_DISPLAY"] = display.name
        assert self.env["XDG_RUNTIME_DIR"] == str(self.runtime)
        binds = json.loads(self.ctl("binds", "-j"))
        assert any(row.get("key", "").lower() == "w" and row.get("modmask") == 64 for row in binds), "Production Super+W must be registered"
        self.beat()
        self.lua('require("modules.desktop_modes").select("stage")')
        assert not self.state()["desktops"], "Disabled Stage must not enter"
        self.prefs.write_text('{"stageEnabled":true}')
        self.beat()
        self.start_heartbeat()
        for name in ("a", "b"):
            self.open_window(name)
        clients = wait_for(lambda: self.clients() if len(self.clients()) == 2 else None, "two real Kitty windows")
        for row in clients:
            self.lua('local w=hl.get_window("address:' + row["address"] + '") hl.dispatch(hl.dsp.window.float({window=w,action="enable"})) hl.dispatch(hl.dsp.window.resize({window=w,x=1400,y=900,relative=false}))')
        wait_for(lambda: all(c["floating"] and c["size"] == [1400, 900] for c in self.clients()), "initial floating geometry")
        self.check_show_desktop()
        original = {row["address"]: row for row in self.clients()}
        self.beat()
        self.lua('require("modules.desktop_modes").select("stage")')
        desktop = wait_for(lambda: self.state()["desktops"][0] if self.state()["desktops"] else None, "Stage entry")
        active = desktop["active"]
        self.assert_active(active)
        self.lua('require("modules.desktop_modes").select("stage")')
        self.assert_active(active)
        self.lua('require("modules.stage_manager").activate("' + active + '")')
        self.lua('require("modules.stage_manager").activate("' + active + '")')
        self.assert_active(active)
        self.lua('local w=hl.get_window("address:' + active + '") hl.dispatch(hl.dsp.window.resize({window=w,x=800,y=600,relative=false}))')
        wait_for(lambda: self.window(active)["size"] == [800, 600], "user resize")
        self.lua('require("modules.stage_manager").activate("' + active + '")')
        wait_for(lambda: self.window(active)["size"] == [800, 600] and self.window(active)["floating"], "same-app resize preservation")
        other = next(c["address"] for c in clients if c["address"] != active)
        assert self.window(other)["workspace"]["name"] == "special:lucid-stage-1"
        self.lua('require("modules.stage_manager").activate("' + other + '")')
        self.assert_active(other)
        self.lua('for i=1,8 do require("modules.stage_manager").activate("' + active + '") require("modules.stage_manager").activate("' + other + '") end')
        self.assert_active(other)
        self.lua('local w=hl.get_window("address:' + other + '") hl.dispatch(hl.dsp.window.fullscreen_state({window=w,internal=2,client=2,action="set"}))')
        wait_for(lambda: self.window(other)["fullscreen"] == 0, "Stage fullscreen suppression")
        self.assert_active(other)
        self.new_stage_behaviors(active, other)
        self.beat()
        self.open_window("c")
        wait_for(lambda: len(self.clients()) == 3, "new Stage window")
        new = next(c["address"] for c in self.clients() if c["address"] not in original)
        wait_for(lambda: any(r["address"] == new for r in self.state()["desktops"][0]["windows"]), "new window admission")
        self.lua('require("modules.stage_manager").activate("' + new + '")')
        self.assert_active(new, exact=False)
        self.lua('require("modules.stage_manager").desktop(1)')
        wait_for(lambda: self.state()["desktops"][0]["showDesktop"], "wallpaper desktop visibility")
        assert all(c["workspace"]["name"] == "special:lucid-stage-1" for c in self.clients())
        self.lua('require("modules.stage_manager").desktop(1)')
        self.assert_active(new, exact=False)
        self.lua('assert(require("modules.desktop_modes").select("floating"))')
        wait_for(lambda: not self.state()["desktops"], "Stage leave")
        wait_for(lambda: all(c["floating"] and c["workspace"].get("id") == 1 for c in self.clients()), "all windows restored floating")
        for address, before in original.items():
            after = self.window(address)
            assert after["size"] == before["size"], ("restored size", before, after)
        for mode in ("tiling", "tiling", "floating", "floating"):
            self.lua('assert(require("modules.desktop_modes").select("' + mode + '"))')
            wait_for(lambda: all(c["floating"] == (mode == "floating") for c in self.clients()), "repeated direct " + mode)
        self.beat()
        self.lua('require("modules.desktop_modes").select("stage")')
        wait_for(lambda: bool(self.state()["desktops"]), "reentry before recovery")
        self.stop_heartbeat()
        wait_for(lambda: not self.state()["desktops"], "heartbeat loss recovery", seconds=9)
        self.start_heartbeat()
        wait_for(lambda: all(c["workspace"].get("id") == 1 for c in self.clients()), "all windows restored to workspace")
        self.beat()
        self.lua('require("modules.desktop_modes").select("stage")')
        self.lua('require("modules.desktop_modes").select("tiling")')
        wait_for(lambda: all(not c["floating"] and c["workspace"].get("id") == 1 for c in self.clients()), "Tiling exit")
        self.beat()
        self.lua('local w=hl.get_window("address:' + active + '") hl.dispatch(hl.dsp.focus({window=w})) hl.dispatch(hl.dsp.window.fullscreen_state({window=w,internal=2,client=2,action="set"}))')
        wait_for(lambda: self.window(active)["fullscreen"] != 0, "pre-Stage fullscreen")
        self.lua('require("modules.desktop_modes").select("stage")')
        wait_for(lambda: self.window(active)["fullscreen"] == 0 and self.window(active)["floating"], "pre-fullscreen converted to Stage")
        assert len(self.state()["desktops"][0]["windows"]) == 3, "Fullscreen-covered apps must enter Stage too"
        self.prefs.write_text('{"stageEnabled":false}')
        self.lua('require("modules.stage_manager").configure()')
        wait_for(lambda: not self.state()["desktops"], "disable restoration")
        wait_for(lambda: all(c["workspace"].get("id") == 1 for c in self.clients()), "all windows restored to workspace")
        self.lua('local w=hl.get_window("address:' + active + '") hl.dispatch(hl.dsp.focus({window=w})) hl.dispatch(hl.dsp.window.float({window=w,action="enable"}))')
        self.shortcut()
        wait_for(lambda: not self.window(active)["floating"], "ordinary Super+W keeps custom user action outside Stage")
        self.shortcut()
        wait_for(lambda: self.window(active)["floating"], "ordinary Super+W restores floating outside Stage")
        self.reload_with_six_windows()
        # Check new app behavior after the geometry tests, which rely on a fixed window set.
        self.lua("LucidTestDesktop()")
        self.open_window("while-hidden")
        wait_for(lambda: len(self.clients()) == 7, "new app while showing desktop")
        visible = json.loads(self.ctl("activeworkspace", "-j"))["id"]
        assert all("lucid-show-desktop" in w["tags"] for w in self.clients() if w["workspace"]["id"] == visible)
        self.lua("LucidTestDesktop()")
        assert all("lucid-show-desktop" not in w["tags"] for w in self.clients())
        print("PASS real headless Stage entry, 75%/80% size cap, switching, fullscreen suppression, new windows, wallpaper, Floating/Tiling exit, heartbeat recovery and disable restoration", flush=True)

    def check_show_desktop(self):
        def layout():
            return {w["address"]: (w["workspace"]["id"], w["at"], w["size"], w["floating"]) for w in self.clients()}

        # Start a fresh shell after the initial event, as on a QuickShell reload.
        shell = self.base / "desktop-sync"
        shell.mkdir()
        shutil.copy(ROOT / "Monitors.qml", shell)
        for name, fields in {
            "Prefs": 'property bool loaded: false; property bool workspacesByDisplay: false',
            "I18n": 'function tr(text) { return text }',
            "RemoteDesktop": 'property string state: "off"',
        }.items():
            (shell / (name + ".qml")).write_text("pragma Singleton\nimport QtQuick\nQtObject { " + fields + " }")
        (shell / "shell.qml").write_text("""
import QtQuick
import Quickshell
import Quickshell.Hyprland
ShellRoot {
    Connections {
        target: Hyprland
        function onRawEvent(event) {
            if (event.name === "configreloaded") console.log("RELOAD_OBSERVED")
            if (event.name === "custom" && event.data.startsWith("lucid-show-desktop:"))
                console.log("DESKTOP_SYNC", event.data)
        }
    }
    property string output: Monitors.showingDesktopOn
    onOutputChanged: console.log("SHOW_OUTPUT", output || "restored")
}
""")
        original = layout()
        for finish in ("LucidTestDesktop()", "hl.get_active_monitor():set_workspace(2)"):
            self.lua("LucidTestDesktop()")
            assert all("lucid-show-desktop" in w["tags"] for w in self.clients())
            assert layout() == original
            if finish == "LucidTestDesktop()":
                self.launch(["qs", "-p", str(shell)], "desktop-sync")
                log = self.base / "desktop-sync.log"
                output = json.loads(self.ctl("monitors", "-j"))[0]["name"]
                wait_for(lambda: "SHOW_OUTPUT " + output in log.read_text(), "Show Desktop on shell restart", 3)
                self.ctl("reload")
                wait_for(lambda: "DESKTOP_SYNC lucid-show-desktop:" + output in log.read_text().partition("RELOAD_OBSERVED")[2],
                         "desktop sync after config reload")
                assert all("lucid-show-desktop" in w["tags"] for w in self.clients()), "Reload revealed hidden apps"
                assert "SHOW_OUTPUT restored" not in log.read_text(), "Reload dropped input protection"
            self.lua(finish)
            if finish == "LucidTestDesktop()":
                wait_for(lambda: "SHOW_OUTPUT restored" in log.read_text(), "desktop guard released")
            assert all("lucid-show-desktop" not in w["tags"] for w in self.clients())
            assert layout() == original
        self.lua("hl.get_active_monitor():set_workspace(1)")
        self.lua("for i=1,5 do LucidTestDesktop() LucidTestDesktop() end")
        assert layout() == original and all("lucid-show-desktop" not in w["tags"] for w in self.clients())
        print("PASS Show Desktop restores on repeat and workspace switch without layout changes", flush=True)

    def open_window(self, name):
        self.launch(["kitty", "--override", "linux_display_server=wayland", "--class", "lucid-headless-" + name, "--title", "Lucid Headless " + name, "sleep", "300"], "kitty-" + name)

    def assert_active(self, address, exact=True):
        def correct():
            row = self.window(address)
            if not row or not row["floating"] or row["workspace"].get("id") != 1:
                return False
            if exact:
                return all(abs(value - expected) <= 1 for value, expected in zip(row["size"] + row["at"], [1155, 752, 212, 134]))
            return row["size"][0] <= 1156 and row["size"][1] <= 753
        wait_for(correct, "active real window floating with centered size cap")

    def close(self):
        self.stop_heartbeat()
        for process in reversed(self.children):
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", action="store_true", help="explicitly start isolated real compositors")
    parser.add_argument("--artifacts-dir", type=Path, help="directory for private logs and temporary HOME")
    parser.add_argument("--runtime-parent", type=Path, default=Path("/tmp"), help="short private runtime parent")
    parser.add_argument("--inner", nargs=2, metavar=("BASE", "RUNTIME"), help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.inner:
        fixture = Fixture(*map(Path, args.inner))
        try:
            fixture.run()
        except Exception:
            try:
                (fixture.base / "failure-clients.json").write_text(json.dumps(fixture.clients(), indent=2))
                (fixture.base / "failure-state.json").write_text(json.dumps(fixture.state(), indent=2))
            except Exception:
                pass
            raise
        finally:
            fixture.close()
        return
    if not args.run:
        parser.error("Pass --run to authorize this isolated integration session")
    for executable in ("Hyprland", "kwin_wayland", "hyprctl", "kitty", "qs", "dbus-run-session"):
        if not shutil.which(executable):
            parser.error("Missing required executable " + executable)
    base = Path(tempfile.mkdtemp(prefix="lucid-stage-headless-", dir=args.artifacts_dir))
    base.chmod(0o700)
    runtime = args.runtime_parent / ("s" + secrets.token_hex(2))
    runtime.mkdir(mode=0o700)
    home = base / "home"
    home.mkdir()
    (base / "tmp").mkdir()
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(home), "XDG_CONFIG_HOME": str(home / ".config"), "XDG_RUNTIME_DIR": str(runtime), "LIBGL_ALWAYS_SOFTWARE": "1", "QT_QPA_PLATFORM": "offscreen", "TMPDIR": str(base / "tmp")}
    try:
        with (base / "session.log").open("w") as log:
            session = subprocess.Popen(["dbus-run-session", "--", sys.executable, str(Path(__file__).resolve()), "--inner", str(base), str(runtime)], env=env, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
            try:
                returncode = session.wait(timeout=100)
            except subprocess.TimeoutExpired:
                os.killpg(session.pid, signal.SIGTERM)
                try:
                    session.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    os.killpg(session.pid, signal.SIGKILL)
                    session.wait(timeout=5)
                raise
        if returncode:
            print("Private fixture logs retained at " + str(base), file=sys.stderr)
            raise SystemExit(returncode)
        for line in (base / "session.log").read_text().splitlines():
            if line.startswith("PASS "):
                print(line)
        print("PASS complete private real-window Stage suite")
        shutil.rmtree(base)
    finally:
        shutil.rmtree(runtime, ignore_errors=True)


if __name__ == "__main__":
    main()
