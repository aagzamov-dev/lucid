import QtQuick
import Quickshell
import Quickshell.Io
import qs
import qs.lucidui
import qs.lucidprefs as SettingsUi
import "Namaz.js" as Namaz

Item {
    id: page

    required property bool shown
    property double now: Date.now()
    readonly property int today: Namaz.localDay(now)
    readonly property int seconds: (Math.floor(now / 1000) + 18000) % 86400
    property int selectedDay: 0
    readonly property int day: selectedDay || today
    readonly property int offset: day - today
    readonly property string date: Namaz.dateKey(day)
    readonly property string city: Prefs.clockNamazCity
    readonly property var names: ["Bomdod", "Quyosh", "Peshin", "Asr", "Shom", "Xufton"]
    readonly property var icons: ["nightlight", "wb_twilight", "wb_sunny", "clear_day", "wb_twilight", "bedtime"]
    readonly property var times: days[date] || null
    readonly property var current: days[Namaz.dateKey(today)]
    readonly property var next: Namaz.next(current, seconds, days[Namaz.dateKey(today + 1)]?.[0], days[Namaz.dateKey(today - 1)]?.[5])
    readonly property string month: date.slice(0, 7)
    readonly property string needed: {
        if (!shown)
            return "";
        if (!times)
            return month;
        if (!current)
            return Namaz.dateKey(today).slice(0, 7);
        if (!next)
            return Namaz.dateKey(today + 1).slice(0, 7);
        if (seconds < current[0] && !days[Namaz.dateKey(today - 1)])
            return Namaz.dateKey(today - 1).slice(0, 7);
        return "";
    }

    property var days: ({})
    property string failed: ""
    property string fetching: ""
    property string fetchingCity: ""

    function timeText(value) {
        const hour = Math.floor(value / 3600);
        const minute = String(Math.floor(value / 60) % 60).padStart(2, "0");
        if (Prefs.clock24h)
            return String(hour).padStart(2, "0") + ":" + minute;
        return (hour % 12 || 12) + ":" + minute + " " + (hour < 12 ? I18n.tr("AM") : I18n.tr("PM"));
    }

    function load() {
        if (!needed || fetching || failed === needed)
            return;
        fetching = needed;
        fetchingCity = city;
        request.command = ["curl", "-fsSL", "--max-time", "12",
            "https://namoz-vaqti.uz/index.php?format=json&region=" + encodeURIComponent(city) + "&period=" + fetching];
        request.running = true;
    }

    Component.onCompleted: {
        try {
            const saved = JSON.parse(cache.text());
            if (saved.city === city && saved.days)
                days = saved.days;
        } catch (e) {
            // First visit or incomplete cache.
        }
        Qt.callLater(load);
    }

    onNeededChanged: Qt.callLater(load)
    onCityChanged: {
        days = {};
        failed = "";
        Qt.callLater(load);
    }
    onShownChanged: {
        if (shown) {
            now = Date.now();
            selectedDay = 0;
            failed = "";
            Qt.callLater(load);
        } else {
            picker.closeMenu();
        }
    }

    Timer {
        running: page.shown
        repeat: true
        interval: 1000
        onTriggered: page.now = Date.now()
    }

    FileView {
        id: cache
        path: Quickshell.env("HOME") + "/.cache/quickshell/lucid-namaz.json"
        blockLoading: true
        printErrors: false
    }

    Process {
        id: request
        stdout: StdioCollector {
            onStreamFinished: {
                if (page.fetchingCity === page.city) {
                    let result = null;
                    try {
                        result = Namaz.parse(JSON.parse(text), page.city, page.fetching);
                    } catch (e) {
                        // Empty responses and malformed timetables share the retry state.
                    }
                    if (result) {
                        const merged = Object.assign({}, page.days, result);
                        page.days = merged;
                        cache.setText(JSON.stringify({city: page.city, days: merged}));
                    }
                    if (!result || page.needed === page.fetching)
                        page.failed = page.fetching;
                }
                page.fetching = "";
                Qt.callLater(page.load);
            }
        }
    }

    Rectangle {
        id: hero
        width: Theme.dp(250)
        height: Theme.dp(330)
        radius: Theme.shapeXl
        color: Theme.withBlur(Theme.primaryContainer)

        Column {
            anchors.left: parent.left
            anchors.top: parent.top
            anchors.margins: Theme.dp(22)

            LText {
                role: "titleMedium"
                color: Theme.fgPrimaryContainer
                text: I18n.tr("Next prayer")
            }
            LText {
                color: Theme.alpha(Theme.fgPrimaryContainer, 0.75)
                text: page.next?.tomorrow ? I18n.tr("Tomorrow") : I18n.tr("Today")
            }
        }

        MaterialShape {
            anchors.centerIn: dial
            width: Theme.dp(204)
            height: width
            shape: "cookie12"
            color: Theme.alpha(Theme.fgPrimaryContainer, 0.08)
            rotation: page.seconds % 60 * 6
            Behavior on rotation {
                RotationAnimation {
                    duration: Theme.durDefaultSpatial
                    direction: RotationAnimation.Clockwise
                    easing.type: Easing.Bezier
                    easing.bezierCurve: Theme.curveDefaultSpatial
                }
            }
        }

        CircularProgress {
            id: dial
            anchors.centerIn: parent
            anchors.verticalCenterOffset: Theme.dp(8)
            width: Theme.dp(180)
            height: width
            wavy: false
            color: Theme.primary
            trackColor: Theme.alpha(Theme.fgPrimaryContainer, 0.14)
            value: page.next ? page.next.left / page.next.span : 0

            Column {
                anchors.centerIn: parent
                spacing: Theme.dp(4)
                visible: !!page.next

                LText {
                    anchors.horizontalCenter: parent.horizontalCenter
                    role: "titleLarge"
                    color: Theme.fgPrimaryContainer
                    text: page.next ? page.names[page.next.index] : ""
                }
                LText {
                    anchors.horizontalCenter: parent.horizontalCenter
                    size: Theme.fs(32)
                    weight: 620
                    rounded: 100
                    tabular: true
                    color: Theme.primary
                    text: page.next ? Chrono.countdown(page.next.left * 1000) : ""
                }
                LText {
                    anchors.horizontalCenter: parent.horizontalCenter
                    role: "labelMedium"
                    color: Theme.fgPrimaryContainer
                    text: I18n.tr("remaining")
                }
            }
            Icon {
                anchors.centerIn: parent
                visible: !page.next
                name: "bedtime"
                size: Theme.dp(48)
                color: Theme.fgPrimaryContainer
            }
        }

        LText {
            anchors.horizontalCenter: parent.horizontalCenter
            anchors.bottom: parent.bottom
            anchors.bottomMargin: Theme.dp(20)
            role: "titleMedium"
            color: Theme.fgPrimaryContainer
            text: page.next ? page.timeText(page.next.time) : ""
        }
    }

    Rectangle {
        anchors.left: hero.right
        anchors.leftMargin: Theme.dp(12)
        anchors.right: parent.right
        height: hero.height
        radius: Theme.shapeXl
        color: Theme.withBlur(Theme.surfaceHigh)

        Row {
            id: nav
            anchors.top: parent.top
            anchors.topMargin: Theme.dp(12)
            anchors.horizontalCenter: parent.horizontalCenter
            spacing: Theme.dp(8)

            IconButton {
                icon: "chevron_left"
                tooltip: I18n.tr("Previous day")
                onClicked: page.selectedDay = page.day - 1
            }
            LText {
                anchors.verticalCenter: parent.verticalCenter
                width: Theme.dp(208)
                horizontalAlignment: Text.AlignHCenter
                role: "titleMedium"
                elide: Text.ElideRight
                text: {
                    const sameYear = page.date.slice(0, 4) === Namaz.dateKey(page.today).slice(0, 4);
                    return new Date(page.date + "T12:00:00").toLocaleDateString(I18n.locale,
                        sameYear ? I18n.tr("dddd, d MMMM") : I18n.tr("d MMMM yyyy"));
                }
            }
            IconButton {
                icon: "chevron_right"
                tooltip: I18n.tr("Next day")
                onClicked: page.selectedDay = page.day + 1
            }
            Button {
                anchors.verticalCenter: parent.verticalCenter
                variant: "tonal"
                size: "xs"
                text: I18n.tr("Today")
                onClicked: page.selectedDay = 0
            }
        }

        Column {
            anchors.top: nav.bottom
            anchors.topMargin: Theme.dp(6)
            anchors.horizontalCenter: parent.horizontalCenter
            width: parent.width - Theme.dp(24)
            visible: !!page.times

            Repeater {
                model: page.names
                delegate: Rectangle {
                    id: row
                    required property int index
                    required property string modelData
                    readonly property bool upcoming: !!page.next && page.offset === (page.next.tomorrow ? 1 : 0) && page.next.index === index
                    width: parent.width
                    height: Theme.dp(44)
                    radius: Theme.shapeLg
                    color: upcoming ? Theme.primaryContainer : "transparent"
                    Behavior on color { ColorAnimation { duration: Theme.durSlowEffects } }

                    Icon {
                        anchors.left: parent.left
                        anchors.leftMargin: Theme.dp(16)
                        anchors.verticalCenter: parent.verticalCenter
                        name: page.icons[row.index]
                        color: row.upcoming ? Theme.fgPrimaryContainer : Theme.subtext
                        fill: row.upcoming ? 1 : 0
                    }
                    LText {
                        anchors.left: parent.left
                        anchors.leftMargin: Theme.dp(48)
                        anchors.verticalCenter: parent.verticalCenter
                        role: "titleSmall"
                        text: row.modelData
                        color: row.upcoming ? Theme.fgPrimaryContainer : row.index === 1 ? Theme.subtext : Theme.text
                    }
                    LText {
                        anchors.right: parent.right
                        anchors.rightMargin: Theme.dp(16)
                        anchors.verticalCenter: parent.verticalCenter
                        role: "titleMedium"
                        tabular: true
                        text: page.times ? page.timeText(page.times[row.index]) : ""
                        color: row.upcoming ? Theme.fgPrimaryContainer : row.index === 1 ? Theme.subtext : Theme.text
                    }
                }
            }
        }

        LText {
            anchors.centerIn: parent
            visible: !page.times && retry.visible
            text: I18n.tr("Prayer times unavailable")
            color: Theme.subtext
        }
        LoadingIndicator {
            anchors.centerIn: parent
            visible: !page.times && !retry.visible
        }
    }

    Rectangle {
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        height: Theme.dp(62)
        radius: Theme.shapeXl
        color: Theme.withBlur(Theme.surfaceHigh)

        Icon {
            anchors.left: parent.left
            anchors.leftMargin: Theme.dp(20)
            anchors.verticalCenter: parent.verticalCenter
            name: "location_on"
            color: Theme.primary
        }
        SettingsUi.M3Dropdown {
            id: picker
            host: page
            anchors.left: parent.left
            anchors.leftMargin: Theme.dp(52)
            anchors.verticalCenter: parent.verticalCenter
            height: Theme.dp(40)
            options: Namaz.cities
            current: page.city
            onChosen: key => Prefs.clockNamazCity = key
        }
        LText {
            anchors.right: parent.right
            anchors.rightMargin: Theme.dp(22)
            anchors.verticalCenter: parent.verticalCenter
            color: Theme.subtext
            visible: !retry.visible
            text: "UTC+5  ·  namoz-vaqti.uz"
        }
        Button {
            id: retry
            anchors.right: parent.right
            anchors.rightMargin: Theme.dp(16)
            anchors.verticalCenter: parent.verticalCenter
            visible: page.failed !== "" && page.failed === page.needed
            variant: "tonal"
            size: "s"
            icon: "refresh"
            text: I18n.tr("Retry loading times")
            onClicked: {
                page.failed = "";
                page.load();
            }
        }
    }
}
