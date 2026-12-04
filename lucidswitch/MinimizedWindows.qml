import QtQuick
import Quickshell
import Quickshell.Hyprland
import Quickshell.Io
import Quickshell.Wayland
import Quickshell.Widgets
import qs

Scope {
    id: root

    readonly property bool available: Monitors.surfacesUp && !Lockscreen.locked
    property var keyboardScreen: null
    property var hoverScreen: null
    readonly property var entries: Monitors.windows.filter(window => {
        return window.workspace && window.workspace.name === "special:lucid-minimized";
    }).map(window => {
        const info = window.lastIpcObject || {};
        const appId = (window.wayland && window.wayland.appId) || info.class || "";
        const app = appId ? DesktopEntries.heuristicLookup(appId) : null;
        const address = String(window.address).toLowerCase().replace(/^0x/, "");
        return {
            address: "0x" + address,
            title: window.title || (app && app.name) || appId || I18n.tr("Window"),
            icon: Quickshell.iconPath((app && app.icon) || appId || "application-x-executable", true)
        };
    })

    onAvailableChanged: if (!root.available) {
        restoreTimer.stop();
        root.close();
    }
    onEntriesChanged: if (root.entries.length === 0) root.hoverScreen = null

    function close() {
        root.keyboardScreen = null;
        root.hoverScreen = null;
    }

    function toggle() {
        if (root.keyboardScreen) {
            root.close();
        } else if (root.available) {
            root.hoverScreen = null;
            root.keyboardScreen = Monitors.focusedScreen || Monitors.mainScreen;
        }
    }

    function restore(address, output) {
        if (!root.available || !/^0x[0-9a-f]+$/.test(address) || !/^[\w.-]+$/.test(output))
            return;

        root.close();
        // Release exclusive keyboard focus before Hyprland focuses the restored window.
        restoreTimer.address = address;
        restoreTimer.output = output;
        restoreTimer.restart();
    }

    function exposedLeftEdge(screen) {
        const output = Monitors.outputs.find(item => item.name === screen.name);
        if (!output)
            return false;

        return !Quickshell.screens.some(other => {
            const left = Monitors.outputs.find(item => item.name === other.name);
            return left && left.x < output.x && left.x + other.width >= output.x - 1
                && left.y < output.y + screen.height && left.y + other.height > output.y;
        });
    }

    Timer {
        id: restoreTimer

        property string address
        property string output

        interval: 80
        onTriggered: {
            if (root.available)
                Quickshell.execDetached(["hyprctl", "eval", "require('modules.minimized').restore('" + address + "', '" + output + "')"]);
        }
    }

    IpcHandler {
        target: "minimized"

        function toggle(): void {
            root.toggle();
        }

        function close(): void {
            root.close();
        }
    }

    Variants {
        model: Quickshell.screens

        Scope {
            id: display

            required property var modelData
            readonly property bool keyboard: root.keyboardScreen === modelData
            readonly property bool open: root.available && (keyboard || root.hoverScreen === modelData)
            property real reveal: open ? 1 : 0

            Behavior on reveal {
                NumberAnimation {
                    duration: display.open ? Theme.durShort : Theme.durQuick
                    easing.type: Easing.OutCubic
                }
            }

            Timer {
                interval: 180
                running: edgeHover.hovered && root.available && !root.keyboardScreen && root.entries.length > 0
                onTriggered: root.hoverScreen = display.modelData
            }

            Timer {
                interval: 200
                running: root.hoverScreen === display.modelData && !edgeHover.hovered && !panelHover.hovered
                onTriggered: root.hoverScreen = null
            }

            PanelWindow {
                screen: display.modelData
                anchors.left: true
                implicitWidth: Theme.dp(4)
                implicitHeight: Math.round(display.modelData.height * 0.46)
                visible: root.available && root.entries.length > 0 && root.exposedLeftEdge(display.modelData)
                color: "transparent"
                exclusionMode: ExclusionMode.Ignore
                WlrLayershell.layer: WlrLayer.Top
                WlrLayershell.namespace: "lucid-minimized-edge"

                HoverHandler {
                    id: edgeHover
                }
            }

            PanelWindow {
                screen: display.modelData
                anchors.left: true
                implicitWidth: Theme.dp(288)
                implicitHeight: card.height
                visible: root.available && (display.open || display.reveal > 0)
                color: "transparent"
                exclusionMode: ExclusionMode.Ignore
                WlrLayershell.layer: WlrLayer.Overlay
                WlrLayershell.namespace: "lucid-minimized"
                WlrLayershell.keyboardFocus: display.keyboard && root.available ? WlrKeyboardFocus.Exclusive : WlrKeyboardFocus.None

                Rectangle {
                    id: card

                    readonly property int padding: Theme.dp(12)
                    width: parent.width
                    height: panelContent.implicitHeight + padding * 2
                    x: Math.round(-Theme.dp(16) * (1 - display.reveal))
                    opacity: display.reveal
                    radius: Theme.radiusLg
                    color: Theme.bgOpaque
                    border.color: Theme.outline

                    HoverHandler {
                        id: panelHover
                    }

                    Column {
                        id: panelContent

                        x: card.padding
                        y: card.padding
                        width: card.width - card.padding * 2
                        spacing: Theme.dp(8)

                        Text {
                            text: I18n.tr("Minimized windows")
                            color: Theme.text
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontHeadline
                        }

                        Text {
                            visible: root.entries.length === 0
                            text: I18n.tr("No minimized windows")
                            color: Theme.subtext
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontBody
                        }

                        ListView {
                            id: list

                            readonly property int rowHeight: Theme.dp(40)
                            width: parent.width
                            height: Math.min(contentHeight, Math.round(display.modelData.height * 0.55))
                            clip: true
                            boundsBehavior: Flickable.StopAtBounds
                            focus: true
                            model: root.entries
                            spacing: Theme.dp(4)
                            keyNavigationEnabled: display.keyboard

                            Keys.onEscapePressed: root.close()
                            Keys.onReturnPressed: list.restoreCurrent()
                            Keys.onEnterPressed: list.restoreCurrent()

                            function restoreCurrent() {
                                const entry = root.entries[list.currentIndex];
                                if (display.keyboard && entry)
                                    root.restore(entry.address, display.modelData.name);
                            }

                            delegate: Rectangle {
                                id: row

                                required property var modelData
                                readonly property bool selected: display.keyboard && row.ListView.isCurrentItem
                                width: list.width
                                height: list.rowHeight
                                radius: Theme.radiusSm
                                color: tap.pressed ? Theme.bgActive : (row.selected || hover.hovered ? Theme.bgHover : "transparent")
                                border.width: row.selected ? 1 : 0
                                border.color: Theme.accentBorder

                                Accessible.role: Accessible.Button
                                Accessible.name: row.modelData.title
                                Accessible.onPressAction: root.restore(row.modelData.address, display.modelData.name)

                                HoverHandler {
                                    id: hover
                                }

                                TapHandler {
                                    id: tap
                                    onTapped: root.restore(row.modelData.address, display.modelData.name)
                                }

                                Row {
                                    anchors.fill: parent
                                    anchors.leftMargin: Theme.dp(8)
                                    anchors.rightMargin: Theme.dp(8)
                                    spacing: Theme.dp(8)

                                    IconImage {
                                        anchors.verticalCenter: parent.verticalCenter
                                        implicitSize: Theme.dp(20)
                                        source: row.modelData.icon
                                    }

                                    Text {
                                        anchors.verticalCenter: parent.verticalCenter
                                        width: parent.width - Theme.dp(28)
                                        text: row.modelData.title
                                        elide: Text.ElideRight
                                        color: Theme.text
                                        font.family: Theme.fontFamily
                                        font.pixelSize: Theme.fontTitle
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}
