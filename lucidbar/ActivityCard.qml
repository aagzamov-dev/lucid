import QtQuick
import qs

Rectangle {
    id: card
    property bool interactive: false
    readonly property bool pointed: hover.hovered
    signal activated()
    radius: Theme.rad(12)
    color: Theme.alpha(Theme.bgHigh, interactive && hover.hovered ? 0.72 : 0.31)
    border.color: activeFocus ? Theme.accent : Theme.alpha(Theme.divider, 0.85)
    activeFocusOnTab: interactive
    Accessible.role: interactive ? Accessible.Button : Accessible.Grouping
    Accessible.onPressAction: if (interactive) activated()
    Keys.onSpacePressed: if (interactive) activated()
    Keys.onReturnPressed: if (interactive) activated()
    HoverHandler {
        id: hover
        enabled: card.interactive
        cursorShape: Qt.PointingHandCursor
    }
    MouseArea {
        anchors.fill: parent
        enabled: card.interactive
        onClicked: card.activated()
    }
}
