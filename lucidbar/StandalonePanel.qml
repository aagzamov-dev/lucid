import QtQuick
import Quickshell
import Quickshell.Wayland
import qs

// A focused display may have no bar or may hide the relevant module.
PanelWindow {
    id: window

    required property BarPill panel
    property var targetScreen: null
    readonly property alias panelHost: panelHost

    screen: window.targetScreen
    visible: window.panel.expanded && Monitors.surfacesUp && Quickshell.screens.includes(window.targetScreen)
    color: "transparent"
    implicitWidth: window.panel.panelWidth
    implicitHeight: window.panel.panelHeight
    exclusionMode: ExclusionMode.Ignore
    WlrLayershell.layer: WlrLayer.Overlay
    BackgroundEffect.blurRegion: Theme.blurAmount > 0 ? shadeRegion : null
    anchors {
        right: true
        top: !Prefs.barBottom
        bottom: Prefs.barBottom
    }
    margins {
        right: Theme.dp(16)
        top: Theme.dp(16)
        bottom: Theme.dp(16)
    }
    onVisibleChanged: {
        if (!window.visible)
            window.panel.expanded = false;
    }

    Region {
        id: shadeRegion

        width: window.width
        height: window.height
        radius: Theme.shapeXl
    }

    Item {
        id: panelHost

        anchors.fill: parent
        // BarPill counter-flips its contents for a bottom bar.
        transform: Scale {
            origin.y: panelHost.height / 2
            yScale: Prefs.barBottom ? -1 : 1
        }
    }
}
