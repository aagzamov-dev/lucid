import QtQuick
import QtQuick.Effects
import Quickshell
import Quickshell.Wayland
import Quickshell.Widgets
import qs
import "StageState.js" as StageState

Item {
    id: root

    property string address: ""
    property string appClass: ""
    property bool live: true
    property bool onRight: false
    property real sourceWidth: 800
    property real sourceHeight: 600
    readonly property var toplevel: StageManager.toplevel(root.address)
    readonly property string icon: root.appClass ? Quickshell.iconPath(root.appClass, true) : ""
    readonly property bool previewActive: root.visible && !GameMode.prioritized
    readonly property bool captured: root.previewActive && capture.hasContent
    readonly property var pictureSize: StageState.fitPicture(card.width, card.height, capture.sourceSize.width > 0 ? capture.sourceSize.width : root.sourceWidth, capture.sourceSize.height > 0 ? capture.sourceSize.height : root.sourceHeight)

    Item {
        id: picture
        anchors.fill: parent
        transform: Rotation {
            origin.x: root.onRight ? root.width : 0
            origin.y: root.height / 2
            axis.x: 0
            axis.y: 1
            axis.z: 0
            angle: root.onRight ? -22 : 22
        }
        RectangularShadow {
            anchors.fill: card
            radius: card.radius
            blur: Theme.dp(12)
            offset.y: Theme.dp(3)
            color: Theme.alpha(Theme.shadow, 0.24)
        }
        ClippingRectangle {
            id: card
            anchors.fill: parent
            contentInsideBorder: false
            radius: Math.min(Theme.rad(7), root.width / 5)
            color: Theme.withBlur(Theme.surfaceHigh)
            border.width: 1
            border.color: Theme.alpha(Theme.text, 0.18)
            ScreencopyView {
                id: capture
                anchors.centerIn: parent
                width: root.pictureSize.width
                height: root.pictureSize.height
                smooth: true
                captureSource: root.previewActive && root.toplevel ? root.toplevel.wayland : null
                live: root.live && root.previewActive
                visible: root.captured
            }
            IconImage {
                anchors.centerIn: parent
                implicitSize: Math.min(Theme.dp(32), parent.height * 0.4, parent.width * 0.7)
                source: root.icon
                visible: !root.captured && root.icon !== ""
            }
            Text {
                anchors.centerIn: parent
                text: root.appClass || I18n.tr("Window")
                color: Theme.text
                font.pixelSize: Theme.dp(11)
                width: Math.max(0, parent.width - Theme.dp(8))
                elide: Text.ElideRight
                horizontalAlignment: Text.AlignHCenter
                visible: !root.captured && root.icon === ""
            }
        }
    }
    IconImage {
        x: root.onRight ? root.width - width + Theme.dp(5) : -Theme.dp(5)
        y: root.height - height + Theme.dp(5)
        implicitSize: Theme.dp(22)
        source: root.icon
        visible: root.icon !== ""
    }
}
