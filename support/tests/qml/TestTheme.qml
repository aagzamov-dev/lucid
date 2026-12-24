pragma Singleton
import QtQuick

QtObject {
    property int shapeLg: 16
    property string fontFamily: "Sans Serif"
    property bool paletteSwap: false
    property real motionScale: 0
    property real disabledContent: 0.38
    property real disabledContainer: 0.12
    property real stateHover: 0.08
    property real statePressed: 0.12
    property int durFastEffects: 0
    property int durDefaultEffects: 0
    property int durFastSpatial: 0
    property var curveDefaultSpatial: [0.2, 0, 0, 1, 1, 1]
    property var curveFastSpatial: curveDefaultSpatial
    property var curveEffects: curveDefaultSpatial
    property color text: "white"
    property color subtext: "silver"
    property color primary: "plum"
    property color primaryContainer: "plum"
    property color secondary: "thistle"
    property color secondaryContainer: "indigo"
    property color surfaceHigh: "#282630"
    property color surfaceHighest: "#34313d"
    property color surfaceLow: "#211f27"
    property color inverseSurface: "white"
    property color outline: "gray"
    property color outlineStrong: "silver"
    property color error: "salmon"
    property color errorContainer: "maroon"
    property color success: "lightgreen"
    property color fgPrimary: "black"
    property color fgSecondary: "black"
    property color fgPrimaryContainer: "black"
    property color fgSecondaryContainer: "white"
    property color fgInverseSurface: "black"
    property color fgError: "black"
    property color fgErrorContainer: "white"

    function dp(value) { return value; }
    function rad(value) { return value; }
    function pill(value) { return value / 2; }
    function ms(value) { return 0; }
    function withBlur(color) { return color; }
    function alpha(color, opacity) { return Qt.rgba(color.r, color.g, color.b, opacity); }
    function typeSize(role) { return role === "titleSmall" ? 16 : 13; }
    function typeWeight(role) { return 420; }
    function typeRound(role) { return 0; }
    function axes(size, weight, round) { return {}; }
}
