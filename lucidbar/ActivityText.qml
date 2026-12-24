import QtQuick
import qs

Text {
    property int px: 12
    property bool strong: false
    color: strong ? Theme.text : Theme.subtext
    font.family: Theme.fontFamily
    font.pixelSize: Theme.dp(px)
    font.weight: strong ? Font.DemiBold : Font.Normal
    font.features: ({ "tnum": 1 })
    textFormat: Text.PlainText
    elide: Text.ElideRight
    verticalAlignment: Text.AlignVCenter
}
