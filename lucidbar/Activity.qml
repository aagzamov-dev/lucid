import QtQuick
import qs

BarPill {
    id: pill

    property var readings: null
    readonly property var panelItem: inspector.item

    function show(tab) {
        if (!shown) return;
        expanded = true;
        if (!inspector.item) return;
        inspector.item.monitorOpen = tab === "ssd";
        if (inspector.item.tabs.includes(tab))
            inspector.item.tab = tab;
    }

    // Keep the investigation open while using another app or approving a trace.
    focusGrabs: !panelItem?.investigating
    shown: Prefs.showActivity
    opensOnHover: false
    compactWidth: meters.implicitWidth + Theme.barDp(20)
    panelWidth: Math.min(Theme.dp(620), hostWindow ? hostWindow.width - Theme.dp(32) : Theme.dp(620))
    panelHeight: Math.min(Theme.dp(490), hostWindow ? hostWindow.height - Theme.dp(70) : Theme.dp(490))
    expandedRadius: Theme.shapeXl
    onShownChanged: if (!shown) expanded = false

    compactContent: [
        Row {
            id: meters

            anchors.centerIn: parent
            spacing: Theme.barDp(10)

            Repeater {
                model: ["CPU", "RAM"]

                delegate: Text {
                    id: reading

                    required property string modelData
                    readonly property var usage: pill.readings ? pill.readings[modelData.toLowerCase()] : null

                    width: Math.ceil(maxReading.advanceWidth)
                    text: modelData + " " + (usage === null || usage === undefined ? "—" : usage + "%")
                    color: Theme.text
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.barDp(12)
                    font.weight: Font.DemiBold
                    font.features: ({ "tnum": 1 })

                    TextMetrics {
                        id: maxReading

                        font: reading.font
                        text: reading.modelData + " 100%"
                    }
                }
            }
        }
    ]

    panelContent: [
        Loader {
            id: inspector

            anchors.fill: parent
            anchors.margins: Theme.dp(20)
            active: pill.expanded || pill.closing
            enabled: pill.expanded
            sourceComponent: ActivityPanel {
                sampling: pill.expanded
                onDismissed: pill.expanded = false
            }
        }
    ]
}
