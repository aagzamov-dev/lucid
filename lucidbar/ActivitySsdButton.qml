import QtQuick
import QtQuick.Controls
import qs

Button {
    id: action
    property bool selected: false
    padding: Theme.dp(8)
    implicitHeight: Theme.dp(30)
    background: Rectangle {
        radius: Theme.rad(12)
        color: action.selected ? Theme.accentContainer : action.hovered ? Theme.bgHigh : "transparent"
        border.color: action.visualFocus ? Theme.accent : "transparent"
    }
    contentItem: Text {
        font.family: Theme.fontFamily
        font.pixelSize: Theme.dp(12)
        elide: Text.ElideRight
        text: action.text
        horizontalAlignment: Text.AlignHCenter
        verticalAlignment: Text.AlignVCenter
        color: action.selected ? Theme.fgAccentContainer : Theme.text
    }
}
