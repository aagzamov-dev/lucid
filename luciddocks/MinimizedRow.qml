pragma ComponentBehavior: Bound
import QtQuick
import Quickshell.Widgets
import qs

Item {
    id: root

    required property var model
    required property var iconForClass
    required property real maximumWidth
    required property int slot
    required property int lead
    property bool split: false
    property bool ready: false
    property bool pointerInside: false
    property var hoveredTile: null
    property string hiddenSnapshot: ""
    signal restore(string address)
    signal restorePressed(string address)
    signal restoreCanceled(string address)

    readonly property real fill: Math.min(1, root.width / Math.max(1, root.lead))
    visible: root.width > 0.5
    width: root.model?.count ? Math.min(root.maximumWidth, root.lead + thumbnails.implicitWidth) : 0
    height: root.slot

    function tileRect(address, target, reveal) {
        for (let i = 0; i < windowTiles.count; i++) {
            if (root.model.get(i).windowAddress !== address)
                continue;
            const tile = windowTiles.itemAt(i);
            if (!tile)
                return null;
            if (reveal && viewport.width > 0) {
                if (tile.x < viewport.contentX)
                    viewport.contentX = tile.x;
                else if (tile.x + tile.width > viewport.contentX + viewport.width)
                    viewport.contentX = Math.min(Math.max(0, viewport.contentWidth - viewport.width),
                        tile.x + tile.width - viewport.width);
            }
            return tile.mapToItem(target, Qt.rect(0, 0, tile.width, tile.height));
        }
        return null;
    }

    Behavior on width {
        enabled: root.ready
        NumberAnimation {
            duration: Theme.durShort
            easing.type: Easing.OutCubic
        }
    }

    Rectangle {
        visible: !root.split
        color: Theme.outline
        opacity: root.fill
        width: 1
        height: Math.round(root.slot * 0.5)
        x: Math.round(root.lead / 2)
        anchors.verticalCenter: parent.verticalCenter
    }

    Flickable {
        id: viewport

        x: root.lead
        width: Math.max(0, root.width - x)
        height: root.height
        contentWidth: thumbnails.implicitWidth
        contentHeight: height
        flickableDirection: Flickable.HorizontalFlick
        boundsBehavior: Flickable.StopAtBounds
        interactive: contentWidth > width
        clip: true

        WheelHandler {
            enabled: viewport.interactive
            acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad
            onWheel: event => {
                const delta = event.angleDelta.x || event.angleDelta.y;
                viewport.contentX = Math.max(0, Math.min(viewport.contentWidth - viewport.width,
                    viewport.contentX - delta / 120 * root.slot));
            }
        }

        Row {
            id: thumbnails
            spacing: Theme.dp(Prefs.dockSpacing)

            Repeater {
                id: windowTiles
                model: root.model

                delegate: Item {
                    id: tile

                    required property string windowAddress
                    required property string caption
                    required property string appClass
                    required property string snapshotUrl
                    required property real aspect

                    readonly property string appIcon: root.iconForClass(tile.appClass)
                    readonly property string label: tile.caption || tile.appClass || I18n.tr("Window")
                    readonly property bool hovered: hover.hovered && root.pointerInside && !viewport.moving
                    width: Math.round(root.slot * Math.max(0.75, Math.min(1.78, tile.aspect)))
                    height: root.slot

                    onHoveredChanged: {
                        if (tile.hovered) {
                            root.hoveredTile = tile;
                            previewDelay.restart();
                        } else if (root.hoveredTile === tile) {
                            root.hoveredTile = null;
                            previewDelay.stop();
                        }
                    }
                    Component.onDestruction: {
                        if (root.hoveredTile === tile)
                            root.hoveredTile = null;
                    }

                    ClippingRectangle {
                        id: face
                        anchors.fill: parent
                        opacity: tile.windowAddress === root.hiddenSnapshot ? 0 : 1
                        contentInsideBorder: false
                        radius: Theme.rad(6)
                        color: Theme.bgTile
                        border.width: 1
                        border.color: Theme.alpha(Theme.text, tile.hovered ? 0.35 : 0.16)

                        Image {
                            id: snapshot
                            anchors.fill: parent
                            source: tile.snapshotUrl
                            fillMode: Image.PreserveAspectFit
                            smooth: true
                            cache: false
                        }

                        IconImage {
                            width: snapshot.status === Image.Ready ? Theme.dp(14) : Math.round(root.slot * 0.58)
                            height: width
                            x: snapshot.status === Image.Ready ? parent.width - width - Theme.dp(2) : (parent.width - width) / 2
                            y: snapshot.status === Image.Ready ? parent.height - height - Theme.dp(2) : (parent.height - height) / 2
                            source: tile.appIcon
                        }

                        Text {
                            anchors.centerIn: parent
                            visible: tile.appIcon === "" && snapshot.status !== Image.Ready
                            text: tile.label.charAt(0).toUpperCase()
                            color: Theme.text
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontBody
                        }
                    }

                    HoverHandler {
                        id: hover
                        cursorShape: Qt.PointingHandCursor
                    }

                    TapHandler {
                        onPressedChanged: {
                            if (pressed)
                                root.restorePressed(tile.windowAddress);
                        }
                        onCanceled: root.restoreCanceled(tile.windowAddress)
                        onTapped: root.restore(tile.windowAddress)
                    }
                }
            }
        }
    }

    Timer {
        id: previewDelay
        interval: 450
        onTriggered: preview.active = !!root.hoveredTile && Prefs.dockShowTooltips
    }

    Loader {
        id: preview
        active: false
        z: 10
        y: -height - Theme.dp(8)
        x: root.hoveredTile ? Math.max(0, Math.min(root.width - width,
            root.hoveredTile.mapToItem(root, root.hoveredTile.width / 2, 0).x - width / 2)) : 0
        sourceComponent: Rectangle {
            implicitWidth: Theme.dp(188)
            implicitHeight: previewContent.implicitHeight + Theme.dp(12)
            radius: Theme.radiusXs
            color: Theme.bgHigh

            Column {
                id: previewContent
                width: parent.width - Theme.dp(12)
                anchors.centerIn: parent
                spacing: Theme.dp(4)

                Image {
                    width: parent.width
                    height: visible ? Theme.dp(100) : 0
                    source: root.hoveredTile?.snapshotUrl || ""
                    visible: status === Image.Ready
                    fillMode: Image.PreserveAspectFit
                    cache: false
                }

                Text {
                    width: parent.width
                    text: root.hoveredTile?.label || ""
                    elide: Text.ElideRight
                    horizontalAlignment: Text.AlignHCenter
                    color: Theme.text
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontBody
                }
            }
        }
    }

    onHoveredTileChanged: preview.active = false
}
