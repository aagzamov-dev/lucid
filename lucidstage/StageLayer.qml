import QtQuick
import Quickshell
import Quickshell.Hyprland
import Quickshell.Wayland
import qs
import "."
import "StageState.js" as StageState

Variants {
    model: Quickshell.screens
    PanelWindow {
        id: stageWindow
        required property var modelData
        screen: modelData
        property bool ready: false
        Component.onCompleted: {
            ready = true;
            StageManager.surfaces += 1;
            stageWindow.syncPreviews();
            stageWindow.presentDesktop();
        }
        Component.onDestruction: StageManager.surfaces = Math.max(0, StageManager.surfaces - 1)
        readonly property var desktop: StageManager.desktopFor(stageWindow.modelData)
        readonly property var rows: desktop ? desktop.windows : []
        readonly property var activeRow: rows.find(w => w.address === desktop.active) || null
        readonly property var previews: rows.filter(w => !w.parent && (!w.active || desktop.showDesktop))
        readonly property bool autoHidden: (desktop && desktop.fullscreen) || (activeRow && activeRow.maximized) || Prefs.stageRecent === "hidden" || (Prefs.stageRecent === "auto" && desktop && activeRow && activeRow.size[0] > stageWindow.width - rail.width * 2)
        property string revealSide: "left"
        property bool revealed: false
        property string selectedAddress: ""
        property int presentedId: 0
        property bool presentationReady: false
        property real revealProgress: 0
        Behavior on revealProgress {
            enabled: stageWindow.presentationReady
            NumberAnimation {
                duration: Math.round((stageWindow.shown ? 180 : 220) * Prefs.motionScale)
                easing.type: Easing.OutCubic
            }
        }
        function presentDesktop() {
            const id = desktop ? desktop.id : 0;
            if (id === presentedId)
                return;
            presentedId = id;
            presentationReady = false;
            revealProgress = 0;
            entrance.stop();
            if (id > 0)
                entrance.restart();
        }
        Timer {
            id: entrance
            interval: 16
            onTriggered: {
                stageWindow.presentationReady = true;
                stageWindow.revealProgress = stageWindow.shown ? 1 : 0;
            }
        }
        onShownChanged: if (stageWindow.presentationReady)
            stageWindow.revealProgress = stageWindow.shown ? 1 : 0
        readonly property bool shown: !!desktop && (!autoHidden || revealed)
        readonly property bool leftEnabled: Prefs.stageReveal !== "right"
        readonly property bool rightEnabled: Prefs.stageReveal !== "left"
        readonly property real previewMaxWidth: Math.min(Theme.dp(140), stageWindow.width * 0.12)
        readonly property real previewMaxHeight: Theme.dp(132)
        readonly property real previewMargin: Theme.dp(14)
        readonly property int switchMs: Math.round(300 * Prefs.motionScale)

        function syncPreviews() {
            StageManager.syncPreviews(previewModel, stageWindow.previews);
            if (!desktop || !stageWindow.previews.some(w => w.address === selectedAddress))
                selectedAddress = "";
        }
        onPreviewsChanged: if (stageWindow.ready)
            stageWindow.syncPreviews()
        onDesktopChanged: {
            if (stageWindow.ready)
                stageWindow.presentDesktop();
            if (!desktop) {
                stageWindow.revealed = false;
                stageWindow.selectedAddress = "";
            }
        }

        visible: StageManager.enabled && !!desktop
        color: "transparent"
        exclusionMode: ExclusionMode.Ignore
        WlrLayershell.namespace: "lucid-stage"
        WlrLayershell.layer: WlrLayer.Overlay
        WlrLayershell.keyboardFocus: WlrKeyboardFocus.None
        anchors {
            top: true
            bottom: true
            left: true
            right: true
        }
        mask: Region {
            Region {
                x: rail.x
                y: rail.y
                width: stageWindow.shown && previewModel.count > 0 ? rail.width : 0
                height: stageWindow.shown && previewModel.count > 0 ? rail.height : 0
            }
            Region {
                x: leftEdge.x
                y: leftEdge.y
                width: leftEdge.enabled ? leftEdge.width : 0
                height: leftEdge.enabled ? leftEdge.height : 0
            }
            Region {
                x: rightEdge.x
                y: rightEdge.y
                width: rightEdge.enabled ? rightEdge.width : 0
                height: rightEdge.enabled ? rightEdge.height : 0
            }
        }
        Connections {
            target: StageManager
            function onSwitching(monitor, address) {
                if (monitor === stageWindow.modelData.name) {
                    stageWindow.selectedAddress = address;
                    selectionTimeout.restart();
                }
            }
            function onDesktopRequested(monitor) {
                if (monitor === stageWindow.modelData.name) {
                    stageWindow.selectedAddress = "";
                    selectionTimeout.stop();
                }
            }
        }
        ListModel {
            id: previewModel
        }
        Timer {
            id: selectionTimeout
            interval: 1000
            onTriggered: stageWindow.selectedAddress = ""
        }
        Timer {
            id: revealDelay
            interval: 180
            onTriggered: {
                stageWindow.revealed = true;
                dismiss.stop();
            }
        }
        Timer {
            id: dismiss
            interval: 300
            onTriggered: if (!railHover.hovered && !leftEdge.containsMouse && !rightEdge.containsMouse)
                stageWindow.revealed = false
        }
        MouseArea {
            id: leftEdge
            anchors.left: parent.left
            anchors.verticalCenter: parent.verticalCenter
            width: Theme.dp(3)
            height: parent.height * 0.76
            enabled: stageWindow.leftEnabled && stageWindow.autoHidden && previewModel.count > 0
            hoverEnabled: enabled
            acceptedButtons: Qt.NoButton
            onEntered: {
                stageWindow.revealSide = "left";
                dismiss.stop();
                revealDelay.restart();
            }
            onExited: {
                revealDelay.stop();
                dismiss.restart();
            }
        }
        MouseArea {
            id: rightEdge
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            width: Theme.dp(3)
            height: parent.height * 0.76
            enabled: stageWindow.rightEnabled && stageWindow.autoHidden && previewModel.count > 0
            hoverEnabled: enabled
            acceptedButtons: Qt.NoButton
            onEntered: {
                stageWindow.revealSide = "right";
                dismiss.stop();
                revealDelay.restart();
            }
            onExited: {
                revealDelay.stop();
                dismiss.restart();
            }
        }
        Item {
            id: rail
            readonly property bool onRight: stageWindow.autoHidden && stageWindow.revealSide === "right"
            x: onRight ? parent.width - width : 0
            y: (parent.height - height) / 2
            width: stageWindow.previewMaxWidth + stageWindow.previewMargin * 2
            height: Math.max(0, Math.min(parent.height - Theme.dp(96), previewColumn.height))
            opacity: stageWindow.revealProgress
            Behavior on y {
                enabled: stageWindow.presentationReady
                NumberAnimation {
                    duration: stageWindow.switchMs
                    easing.type: Easing.OutCubic
                }
            }
            Behavior on height {
                enabled: stageWindow.presentationReady
                NumberAnimation {
                    duration: stageWindow.switchMs
                    easing.type: Easing.OutCubic
                }
            }
            transform: Translate {
                x: (rail.onRight ? rail.width : -rail.width) * (1 - stageWindow.revealProgress)
            }
            HoverHandler {
                id: railHover
                onHoveredChanged: {
                    if (hovered)
                        dismiss.stop();
                    else if (stageWindow.autoHidden)
                        dismiss.restart();
                }
            }
            Flickable {
                id: railView
                anchors.fill: parent
                clip: true
                contentWidth: width
                contentHeight: Math.max(height, previewColumn.height)
                boundsBehavior: Flickable.StopAtBounds
                Column {
                    id: previewColumn
                    width: railView.width
                    spacing: Theme.dp(18)

                    move: Transition {
                        enabled: stageWindow.presentationReady
                        NumberAnimation {
                            properties: "x,y"
                            duration: stageWindow.switchMs
                            easing.type: Easing.OutCubic
                        }
                    }
                    Repeater {
                        id: previewRepeater
                        model: previewModel
                        delegate: Item {
                            id: tile
                            objectName: "stagePreviewTile-" + appAddress
                            required property string appAddress
                            required property string appClass
                            required property string appTitle
                            required property real sourceWidth
                            required property real sourceHeight
                            readonly property var previewSize: StageState.previewSize(sourceWidth, sourceHeight, stageWindow.previewMaxWidth, stageWindow.previewMaxHeight)
                            width: railView.width
                            height: Math.max(Theme.dp(44), tile.previewSize.height + Theme.dp(7))
                            Accessible.role: Accessible.Button
                            Accessible.name: tile.appTitle || tile.appClass || I18n.tr("Window")
                            Accessible.onPressAction: StageManager.activate(stageWindow.modelData.name, tile.appAddress)
                            StagePreview {
                                id: preview
                                objectName: "stagePreview-" + address
                                x: rail.onRight ? tile.width - stageWindow.previewMargin - width : stageWindow.previewMargin
                                y: (tile.height - height - Theme.dp(7)) / 2
                                width: tile.previewSize.width
                                height: tile.previewSize.height
                                sourceWidth: tile.sourceWidth
                                sourceHeight: tile.sourceHeight
                                onRight: rail.onRight
                                address: tile.appAddress
                                appClass: tile.appClass
                                live: stageWindow.shown && stageWindow.selectedAddress !== tile.appAddress
                                opacity: stageWindow.selectedAddress === tile.appAddress ? 0.72 : 1
                                Behavior on opacity {
                                    NumberAnimation {
                                        duration: Math.round(120 * Prefs.motionScale)
                                        easing.type: Easing.OutCubic
                                    }
                                }
                            }
                            MouseArea {
                                id: tap
                                x: rail.onRight ? Math.min(preview.x - Theme.dp(5), tile.width - Theme.dp(44) - Theme.dp(7)) : Math.max(0, preview.x - Theme.dp(7))
                                y: 0
                                width: Math.min(tile.width - x, Math.max(Theme.dp(44), preview.width + Theme.dp(12)))
                                height: tile.height
                                hoverEnabled: true
                                acceptedButtons: Qt.LeftButton
                                onClicked: StageManager.activatePreviewClick(stageWindow.modelData.name, tile.appAddress)
                            }
                        }
                    }
                }
            }
        }
    }
}
