import QtQuick
import QtQuick.Layouts
import Quickshell.Hyprland
import qs
import qs.lucidui
import "../GameModeTargets.js" as Targets

Column {
    id: panel

    property bool adding: false
    property string inputKind: "class"
    readonly property var targets: Targets.normalizeList(Prefs.gameModeTargets)
    readonly property var defaultTargets: Targets.defaults()

    signal addRequested()
    signal gameAdded()
    signal setupRequested()

    function targetName(target) {
        if (target === "@steam")
            return I18n.tr("Steam games");
        if (target === "@stellar")
            return I18n.tr("Stellar Blade");
        return target.startsWith("@lexar:") ? target.slice(7) : target;
    }

    function targetIcon(target) {
        return target.startsWith("@lexar:") ? "folder" : (target.startsWith("@") ? "sports_esports" : "desktop_windows");
    }

    function addGame(target) {
        if (!target || panel.targets.includes(target))
            return;
        Prefs.gameModeTargets = panel.targets.concat(target);
        panel.gameAdded();
    }

    onAddingChanged: {
        if (adding) {
            panel.inputKind = "class";
            targetField.text = "";
        }
    }

    Column {
        visible: !panel.adding
        width: panel.width
        spacing: Theme.dp(12)

        Column {
            width: parent.width
            spacing: Theme.dp(2)

            ListItem {
                id: modeRow
                objectName: "gameModeSwitchRow"
                width: parent.width
                last: !focusRow.visible
                icon: "sports_esports"
                iconFill: GameMode.enabled ? 1 : 0
                iconColor: GameMode.enabled ? Theme.primary : Theme.subtext
                headline: GameMode.enabled ? I18n.tr("Game mode on") : I18n.tr("Game mode off")
                supporting: GameMode.busy ? I18n.tr("Updating…") : ""
                disabled: GameMode.busy || (!Prefs.gameModeConfigured && !GameMode.enabled)
                activeFocusOnTab: !disabled
                selected: activeFocus
                Keys.onSpacePressed: GameMode.setEnabled(!GameMode.enabled)
                Keys.onReturnPressed: GameMode.setEnabled(!GameMode.enabled)
                onClicked: GameMode.setEnabled(!GameMode.enabled)

                trailing: Switch {
                    objectName: "gameModeSwitch"
                    checked: GameMode.enabled
                    disabled: modeRow.disabled
                    Accessible.role: Accessible.CheckBox
                    Accessible.name: I18n.tr("Game mode")
                    Accessible.checked: checked
                    Accessible.onPressAction: {
                        if (!disabled)
                            GameMode.setEnabled(!checked);
                    }
                    onToggled: wanted => GameMode.setEnabled(wanted)
                }
            }

            ListItem {
                id: focusRow
                objectName: "gameModeFocus"
                visible: GameMode.usesDefault && (GameMode.enabled || GameMode.focusedTarget !== "")
                width: parent.width
                first: false
                clickable: false
                textFormat: Text.PlainText
                icon: "target"
                iconColor: GameMode.prioritized ? Theme.primary : Theme.subtext
                headline: GameMode.focusedTarget === "" ? I18n.tr("No eligible game focused")
                    : (GameMode.focusedTitle || panel.targetName(GameMode.focusedTarget))
                supporting: GameMode.prioritized ? I18n.tr("Graphics priority applied")
                    : (GameMode.focusedTarget !== "" ? I18n.tr("Eligible game") : "")
            }
        }

        LText {
            width: parent.width
            visible: GameMode.failed
            role: "bodySmall"
            color: Theme.error
            wrapMode: Text.WordWrap
            text: I18n.tr("Game mode could not apply or restore graphics settings.")
        }

        LText {
            width: parent.width
            role: "bodySmall"
            color: Theme.subtext
            wrapMode: Text.WordWrap
            text: GameMode.usesDefault
                ? I18n.tr("Lucid reduces background rendering while an eligible game is focused. Supported fullscreen games can go straight to the display.")
                : I18n.tr("Game Mode runs your configured commands. The game list applies to Lucid’s built-in mode.")
        }

        Button {
            visible: !Prefs.gameModeConfigured
            variant: "tonal"
            text: I18n.tr("Set it up")
            onClicked: panel.setupRequested()
        }

        RowLayout {
            width: parent.width
            spacing: Theme.dp(8)

            LText {
                Layout.fillWidth: true
                role: "titleSmall"
                elide: Text.ElideRight
                text: I18n.tr("Eligible games")
            }

            Button {
                objectName: "gameModeAdd"
                size: "xs"
                variant: "tonal"
                icon: "add"
                text: I18n.tr("Add game")
                onClicked: panel.addRequested()
            }
        }

        Column {
            width: parent.width
            visible: panel.targets.length > 0
            spacing: Theme.dp(2)

            Repeater {
                model: panel.targets

                ListItem {
                    id: targetRow
                    required property string modelData
                    required property int index
                    objectName: "gameModeRule-" + modelData
                    width: parent.width
                    first: index === 0
                    last: index === panel.targets.length - 1
                    clickable: false
                    textFormat: Text.PlainText
                    icon: panel.targetIcon(modelData)
                    headline: panel.targetName(modelData)
                    trailing: IconButton {
                        objectName: "gameModeRemove-" + targetRow.modelData
                        size: "xs"
                        icon: "close"
                        tooltip: I18n.tr("Remove %1", targetRow.headline)
                        Accessible.role: Accessible.Button
                        Accessible.name: tooltip
                        Accessible.onPressAction: clicked()
                        onClicked: Prefs.gameModeTargets = panel.targets.filter(target => target !== targetRow.modelData)
                    }
                }
            }
        }

        LText {
            width: parent.width
            visible: panel.targets.length === 0
            role: "bodySmall"
            color: Theme.subtext
            wrapMode: Text.WordWrap
            text: I18n.tr("Add a game to make it eligible for graphics priority.")
        }

        Button {
            visible: !Targets.areDefaults(panel.targets)
            objectName: "gameModeReset"
            size: "xs"
            variant: "text"
            text: I18n.tr("Restore defaults")
            onClicked: Prefs.gameModeTargets = Targets.defaults()
        }
    }

    Column {
        id: addPage
        visible: panel.adding
        width: panel.width
        spacing: Theme.dp(12)
        readonly property string candidate: panel.inputKind === "folder"
            ? Targets.gameFolder(targetField.text) : Targets.windowClass(targetField.text)
        readonly property bool duplicate: candidate !== "" && panel.targets.includes(candidate)
        readonly property var running: visible ? Targets.runningChoices(Hyprland.toplevels.values, panel.targets) : []
        readonly property var choices: visible ? panel.defaultTargets.filter(target => !panel.targets.includes(target))
            .map(target => ({ target, title: panel.targetName(target) }))
            .concat(running) : []

        ButtonGroup {
            objectName: "gameModeInputKind"
            width: parent.width
            current: panel.inputKind
            options: [
                { key: "class", label: I18n.tr("Window class") },
                { key: "folder", label: I18n.tr("Game folder") }
            ]
            onPicked: key => {
                if (panel.inputKind !== key) {
                    panel.inputKind = key;
                    targetField.text = "";
                }
            }
        }

        RowLayout {
            width: parent.width
            spacing: Theme.dp(8)

            TextField {
                id: targetField
                objectName: "gameModeTarget"
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                variant: "outlined"
                label: panel.inputKind === "folder" ? I18n.tr("Game folder name") : I18n.tr("Window class")
                error: text.trim() !== "" && (addPage.candidate === "" || addPage.duplicate)
                onAccepted: panel.addGame(addPage.candidate)
            }

            Button {
                objectName: "gameModeSave"
                variant: "tonal"
                text: I18n.tr("Add")
                disabled: addPage.candidate === "" || addPage.duplicate
                onClicked: panel.addGame(addPage.candidate)
            }
        }

        LText {
            width: parent.width
            visible: addPage.duplicate || panel.inputKind === "folder" || addPage.running.length > 0
            role: "bodySmall"
            color: targetField.error ? Theme.error : Theme.subtext
            wrapMode: Text.WordWrap
            text: addPage.duplicate ? I18n.tr("This game is already in the list.") : (panel.inputKind === "folder"
                ? I18n.tr("Enter the exact folder name from /mnt/games/Games.")
                : I18n.tr("Enter a window class or pick an open window below."))
        }

        LText {
            role: "titleSmall"
            visible: addPage.choices.length > 0
            text: I18n.tr("Choose a game")
        }

        Column {
            width: parent.width
            visible: addPage.choices.length > 0
            spacing: Theme.dp(2)

            Repeater {
                model: addPage.choices

                ListItem {
                    id: choice
                    required property var modelData
                    required property int index
                    objectName: "gameModePick-" + modelData.target
                    width: parent.width
                    first: index === 0
                    last: index === addPage.choices.length - 1
                    textFormat: Text.PlainText
                    icon: panel.targetIcon(modelData.target)
                    headline: modelData.title
                    supporting: !modelData.target.startsWith("@") && modelData.title !== modelData.target ? modelData.target : ""
                    onClicked: panel.addGame(modelData.target)
                    trailing: Icon {
                        name: "add"
                        size: Theme.dp(20)
                        color: Theme.subtext
                    }
                }
            }
        }
    }
}
