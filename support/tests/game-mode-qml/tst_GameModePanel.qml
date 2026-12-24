import QtQuick
import QtTest
import Quickshell.Hyprland
import qs
import TestBar

Item {
    width: 260
    height: 660

    GameModePanel {
        id: panel
        width: parent.width
        onAddRequested: panel.adding = true
        onGameAdded: panel.adding = false
    }

    TestCase {
        name: "GameModePanel"
        when: windowShown

        function init() {
            panel.adding = false;
            GameMode.enabled = false;
            GameMode.prioritized = false;
            GameMode.focusedTarget = "";
            GameMode.focusedTitle = "";
            Prefs.gameModeTargets = ["@steam", "@stellar"];
            Hyprland.toplevels = {values: [
                {lastIpcObject: {class: "steam"}, title: "Steam"},
                {lastIpcObject: {class: "steam_app_100"}, title: "Steam game"},
                {lastIpcObject: {class: "Game.exe"}, title: "<custom game>"}
            ]};
            wait(30);
        }

        function test_manual_switch_and_focused_game() {
            const modeSwitch = findChild(panel, "gameModeSwitch");
            verify(modeSwitch.visible);
            verify(!GameMode.enabled);
            mouseClick(modeSwitch);
            compare(GameMode.enabled, true);
            GameMode.focusedTarget = "@stellar";
            GameMode.focusedTitle = "<a>Stellar Blade</a>";
            GameMode.prioritized = true;
            const status = findChild(panel, "gameModeFocus");
            verify(status.visible);
            compare(status.textFormat, Text.PlainText);
            compare(status.headline, GameMode.focusedTitle);
            compare(status.supporting, "Graphics priority applied");
            mouseClick(modeSwitch);
            compare(GameMode.enabled, false);
        }

        function test_running_choice_removal_and_defaults() {
            mouseClick(findChild(panel, "gameModeAdd"));
            verify(panel.adding);
            wait(30);
            verify(!findChild(panel, "gameModePick-steam"));
            verify(!findChild(panel, "gameModePick-steam_app_100"));
            mouseClick(findChild(panel, "gameModePick-game.exe"));
            compare(Prefs.gameModeTargets, ["@steam", "@stellar", "game.exe"]);
            verify(!panel.adding);
            wait(30);
            mouseClick(findChild(panel, "gameModeRemove-game.exe"));
            wait(30);
            mouseClick(findChild(panel, "gameModeRemove-@stellar"));
            wait(30);
            mouseClick(findChild(panel, "gameModeRemove-@steam"));
            compare(Prefs.gameModeTargets, []);
            wait(30);
            mouseClick(findChild(panel, "gameModeReset"));
            compare(Prefs.gameModeTargets, ["@steam", "@stellar"]);
            compare(GameMode.enabled, false);
        }

        function test_manual_targets_fit_and_deduplicate() {
            mouseClick(findChild(panel, "gameModeAdd"));
            wait(30);
            const inputKind = findChild(panel, "gameModeInputKind");
            mouseClick(inputKind, inputKind.width * 0.75, inputKind.height / 2);
            compare(panel.inputKind, "folder");
            const input = findChild(panel, "gameModeTarget");
            const save = findChild(panel, "gameModeSave");
            verify(input.width + save.width < panel.width);
            input.text = "Stellar Blade";
            verify(save.disabled);
            input.text = "My Game";
            mouseClick(input);
            keyClick(Qt.Key_Return);
            compare(Prefs.gameModeTargets, ["@steam", "@stellar", "@lexar:my game"]);
            verify(!panel.adding);
        }
    }
}
