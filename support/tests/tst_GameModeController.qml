import QtQuick
import QtTest
import Quickshell.Hyprland
import qs

TestCase {
    name: "GameModeController"
    function test_manual_focus_and_restore() {
        const proc = GameMode.children.find(child => child.command !== undefined);
        verify(proc !== undefined);
        compare(proc.command[2], "focus");
        proc.complete(0, { enabled: false });
        const marker = GameMode.children.find(child => child.watchChanges !== undefined);
        verify(marker.watchChanges);
        marker.fileChanged();
        compare(proc.command[2], "focus");
        verify(proc.running);
        proc.complete(0, { enabled: true });
        verify(GameMode.enabled && GameMode.usesDefault);
        marker.fileChanged();
        proc.complete(0, { enabled: false });
        verify(!GameMode.enabled);
        Hyprland.rawEvent({ name: "fullscreen" });
        wait(150);
        verify(!proc.running);
        GameMode.setEnabled(true);
        compare(proc.command[2], "on");
        Hyprland.rawEvent({ name: "activewindowv2" });
        tryCompare(GameMode, "pending", "focus");
        proc.complete(0, { enabled: true });
        compare(proc.command[2], "focus");
        proc.complete(0, { enabled: true, focusedTarget: "@steam", prioritized: true });
        verify(GameMode.enabled && GameMode.prioritized);
        Prefs.gameModeTargets = [];
        tryCompare(proc, "running", true);
        compare(proc.command[3], "[]");
        proc.complete(0, { enabled: true });
        verify(GameMode.enabled && !GameMode.prioritized);
        Hyprland.rawEvent({ name: "activewindowv2" });
        tryCompare(proc, "running", true);
        GameMode.setEnabled(false);
        GameMode.refresh();
        proc.complete(0, { enabled: true });
        compare(proc.command[2], "off");
        proc.complete(1, {});
        verify(GameMode.enabled && GameMode.failed);
        GameMode.setEnabled(false);
        proc.complete(0, { enabled: false });
        verify(!GameMode.enabled && !GameMode.failed);

        Prefs.gameModeUsesDefault = false;
        const watcher = GameMode.children.find(child => child.watchChanges !== undefined);
        verify(watcher !== undefined && watcher.watchChanges);
        Prefs.gameModeStatusCmd = "test -f /tmp/mock-status";
        proc.complete(1, {});
        watcher.fileChanged();
        verify(proc.running);
        compare(proc.command[2], Prefs.gameModeStatusCmd);
        proc.complete(0, {});
        verify(GameMode.enabled);
        watcher.fileChanged();
        proc.complete(1, {});
        verify(!GameMode.enabled);
        Prefs.gameModeStatusCmd = "";
        GameMode.setEnabled(true);
        compare(proc.command[2], "custom-on");
        proc.complete(0, {});
        Prefs.gameModeOffCmd = "new-command";
        GameMode.setEnabled(false);
        compare(proc.command[2], "custom-off");
        proc.complete(0, {});
        verify(!GameMode.enabled);
    }
}
