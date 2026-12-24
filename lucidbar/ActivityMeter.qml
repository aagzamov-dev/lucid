import QtQuick
import qs

Item {
    id: meter
    property color ink: Theme.accent
    property real fraction: 0
    property bool segmented: false
    implicitHeight: Theme.dp(segmented ? 10 : 5)
    Rectangle {
        visible: !meter.segmented
        anchors.fill: parent
        radius: height / 2
        color: Theme.alpha(Theme.subtext, 0.23)
        Rectangle {
            height: parent.height
            width: parent.width * Math.min(1, Math.max(0, meter.fraction))
            radius: height / 2
            color: meter.ink
            Behavior on width { NumberAnimation { duration: Theme.ms(180); easing.type: Easing.OutCubic } }
        }
    }
    Row {
        visible: meter.segmented
        anchors.fill: parent
        spacing: Theme.dp(2)
        Repeater {
            model: meter.segmented ? 30 : 0
            Rectangle {
                required property int index
                width: Math.max(1, (meter.width - parent.spacing * 29) / 30)
                height: meter.height
                radius: Math.min(width / 2, Theme.dp(2))
                color: index < Math.round(meter.fraction * 30) ? meter.ink : Theme.alpha(Theme.subtext, 0.2)
            }
        }
    }
}
