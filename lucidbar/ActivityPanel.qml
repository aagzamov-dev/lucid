import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQml.Models
import Quickshell
import Quickshell.Io
import qs

Item {
    id: panel
    signal dismissed()

    required property bool sampling
    property string tab: "overview"
    property var report: null
    property string selectedKey: ""
    property var expandedGroups: ({})
    readonly property var tabs: ["overview", "cpu", "ram", "gpu", "network", "disk"]
    readonly property var labels: ({overview: "Overview", cpu: "CPU", ram: "RAM", gpu: "GPU",
                                    network: "Network", disk: "Storage"})
    property bool failed: false
    readonly property var summary: report?.tab === tab ? report.summary : null
    readonly property var selected: report && selectedKey ? report.rows.find(row => processKey(row) === selectedKey) : null
    readonly property var columns: ({
        cpu: ["CPU %", "Memory"], ram: ["Resident", ""],
        disk: ["Read / s", "Write / s"], gpu: ["Engine %", "GPU memory"], network: ["Receive", "Send"]
    })
    readonly property bool compactGpuTable: tab === "gpu" && width < Theme.dp(400)
    readonly property real pidColumnWidth: Theme.dp(compactGpuTable ? 48 : 64)
    readonly property real gpuColumnWidth: Theme.dp(compactGpuTable ? 48 : 64)
    readonly property real primaryColumnWidth: Theme.dp(compactGpuTable ? 58 : 86)
    readonly property real secondaryColumnWidth: Theme.dp(compactGpuTable ? 80 : 92)

    property bool monitorOpen: false
    readonly property bool investigating: monitorLoader.item?.investigating ?? false
    Keys.onEscapePressed: {
        if (monitorLoader.item?.investigating) monitorLoader.item.investigating = false;
        else if (monitorOpen) monitorOpen = false;
        else dismissed();
    }

    Loader {
        id: monitorLoader
        anchors.fill: parent
        active: panel.monitorOpen
        sourceComponent: ActivitySsdMonitor {
            driveId: panel.driveId
            onBack: panel.monitorOpen = false
            onDismissed: panel.dismissed()
        }
    }

    function bytes(amount) {
        if (amount >= 1073741824) return (amount / 1073741824).toFixed(1) + " GiB";
        if (amount >= 1048576) return (amount / 1048576).toFixed(1) + " MiB";
        if (amount >= 1024) return (amount / 1024).toFixed(1) + " KiB";
        return Math.round(amount) + " B";
    }

    function percent(value) {
        return value == null || value < 0 ? "—" : Number(value.toFixed(1)) + "%";
    }

    function gpuLoad(device) {
        return percent(device.busy) + " load";
    }

    function vramUsed(device) {
        if (!(device.total > 0) || device.used == null) return null;
        return Math.min(device.total, Math.max(0, device.used));
    }

    function vramDetails(device) {
        const used = vramUsed(device);
        if (used == null) return "";
        return percent(used / device.total * 100) + " used\n"
            + bytes(used) + " / " + bytes(device.total) + " · " + bytes(device.total - used) + " free";
    }

    function primary(row) {
        if (tab === "cpu" || tab === "gpu") return percent(row.value);
        return bytes(row.value) + (tab === "disk" || tab === "network" ? "/s" : "");
    }

    function secondary(row) {
        if (tab === "ram") return "";
        if (tab === "gpu") {
            if (row.other == null || row.other < 0) return "—";
            return bytes(row.other) + (row.system ? " RAM" : "");
        }
        return bytes(row.other) + (tab === "disk" || tab === "network" ? "/s" : "");
    }

    function overviewMetric(key, summary) {
        if (!summary) return ["—", "", -1];
        const metric = summary[key];
        if (!metric) return ["—", "", -1];
        switch (key) {
        case "cpu":
            return [percent(metric.busy), metric.cores + " logical cores", -1];
        case "ram": {
            const share = metric.total > 0 ? metric.used / metric.total : 0;
            return [percent(Math.round(share * 100)),
                    bytes(metric.used) + " / " + bytes(metric.total) + " in use", share];
        }
        case "gpu": {
            const readings = metric.devices.filter(device => device.busy != null);
            const details = [];
            for (const device of metric.devices) {
                const memory = vramDetails(device);
                if (memory)
                    details.push(device.label + " VRAM · " + memory);
                else if (device.busy == null)
                    details.push(device.label + (device.system ? " · See GPU tab" : " counters unavailable"));
            }
            return [readings.map(device => device.label + " " + gpuLoad(device)).join("\n") || "—",
                    details.join("\n") || (readings.length ? "" : "No readable GPU counters"), -1];
        }
        case "network":
            return Object.keys(metric.interfaces).length
                ? [bytes(metric.receive) + "/s ↓  ·  " + bytes(metric.send) + "/s ↑", "", -1]
                : ["—", "No readable interfaces", -1];

        }
    }

    function processKey(row) {
        const key = "pid:" + row.pid + ":" + row.start;
        return tab === "gpu" ? key + ":" + (row.gpuId ?? row.gpu ?? "") : key;
    }

    function displayRow(key, kind, label, identity, readings) {
        // Keep numeric ListModel roles stable even when a GPU reading is unavailable.
        return {rowKey: key, kind: kind, label: label, identity: identity,
                value: readings.value ?? -1, other: readings.other ?? -1,
                gpu: readings.gpu ?? "", system: readings.system === true};
    }

    function toggleGroup(key, open) {
        expandedGroups = Object.assign({}, expandedGroups, {[key]: open});
        refreshRows();
    }

    function visibleRows(query) {
        if (!report || !report.ready || tab === "overview") return [];
        if (tab === "network")
            return report.rows.map(row => displayRow("net:" + row.name, "interface",
                                                      row.name, "", row));

        const gpu = tab === "gpu";
        const groups = new Map();
        for (const row of report.rows) {
            const key = gpu ? JSON.stringify([row.group, row.gpuId ?? row.gpu]) : row.group;
            if (!groups.has(key))
                groups.set(key, {key: "group:" + key, name: row.group, gpu: row.gpu, system: row.system,
                                 value: null, other: null, members: []});
            const group = groups.get(key);
            if (row.value != null) group.value = (group.value ?? 0) + row.value;
            if (row.other != null) group.other = (group.other ?? 0) + row.other;
            group.members.push(row);
        }
        const disk = tab === "disk";
        const ordered = Array.from(groups.values()).sort((a, b) =>
            (b.value - a.value) + (disk ? b.other - a.other : 0)
            || b.other - a.other || a.name.localeCompare(b.name));
        const results = [];
        for (const group of ordered) {
            const groupMatches = group.name.toLowerCase().includes(query)
                || (gpu && (group.gpu ?? "").toLowerCase().includes(query));
            const members = groupMatches ? group.members : group.members.filter(row =>
                row.name.toLowerCase().includes(query) || String(row.pid).includes(query));
            if (!members.length) continue;

            const grouped = group.members.length > 1 || group.name !== group.members[0].name;
            const open = grouped && (expandedGroups[group.key]
                || (query && !groupMatches && expandedGroups[group.key] !== false));
            if (grouped) {
                results.push(displayRow(group.key, open ? "expanded" : "group", group.name,
                                        String(group.members.length) + " PIDs", group));
            }
            if (!grouped || open) {
                for (const row of members)
                    results.push(displayRow(processKey(row), grouped ? "child" : "process", row.name,
                                            String(row.pid), row));
            }
        }
        return results;
    }

    function refreshRows() {
        const results = visibleRows(filter.text.trim().toLowerCase());
        const keys = new Set(results.map(row => row.rowKey));
        for (let i = processRows.count - 1; i >= 0; i--) {
            if (!keys.has(processRows.get(i).rowKey)) processRows.remove(i);
        }
        const currentKeys = [];
        for (let i = 0; i < processRows.count; i++) currentKeys.push(processRows.get(i).rowKey);
        for (let i = 0; i < results.length; i++) {
            const key = results[i].rowKey;
            const found = currentKeys.indexOf(key, i);
            if (found === -1) {
                processRows.insert(i, results[i]);
                currentKeys.splice(i, 0, key);
            } else {
                if (found !== i) {
                    processRows.move(found, i, 1);
                    currentKeys.splice(found, 1);
                    currentKeys.splice(i, 0, key);
                }
                processRows.set(i, results[i]);
            }
        }
    }

    property string driveId: ""
    property string gpuId: ""
    // Keep samples in memory only while this panel exists. Drop gaps after tab changes.
    property var histories: ({})
    readonly property bool overview: tab === "overview"
    readonly property var disk: overview ? summary?.disk : tab === "disk" ? summary : null
    readonly property var drives: disk?.drives ?? []
    readonly property var activeDrive: drives.find(d => d.id === driveId) ?? drives[0] ?? disk ?? null
    readonly property var gpus: (overview ? summary?.gpu : tab === "gpu" ? summary : null)?.devices ?? []
    readonly property var activeGpu: gpus.find(d => d.id === gpuId) ?? gpus.find(d => d.total > 0 && d.busy != null) ?? gpus.find(d => d.busy != null) ?? gpus[0] ?? null

    function remember(sample) {
        if (!sample?.summary) return;
        const data = sample.tab === "overview" ? sample.summary : {[sample.tab]: sample.summary};
        const now = Date.now();
        const next = {};
        for (const key in histories) {
            const recent = histories[key].filter(point => now - point.time < 60000);
            if (recent.length) next[key] = recent;
        }
        function add(key, a, b = 0) {
            if (a == null || !isFinite(a)) return;
            const points = next[key] ?? [];
            if (points.length && now - points[points.length - 1].time > 4500) points.length = 0;
            points.push({time:now, a:a, b:b ?? 0});
            next[key] = points.slice(-64);
        }
        add("cpu", data.cpu?.busy);
        if (data.ram?.total) add("ram", 100 * data.ram.used / data.ram.total);
        for (const device of data.gpu?.devices ?? []) add("gpu:" + device.id, device.busy);
        add("network", data.network?.receive, data.network?.send);

        histories = next;
    }

    onReportChanged: {
        remember(report);
        refreshRows();
    }

    onTabChanged: {
        report = null;
        filter.clear();
        selectedKey = "";
        failed = false;
        list.positionViewAtBeginning();
    }

    ListModel { id: processRows }

    Process {
        id: cleanup
        property string result: ""
        command: ["python3", Quickshell.shellDir + "/lucidbar/tmp_cleanup.py"]
        stdout: SplitParser {
            onRead: data => {
                const size = Number(data);
                cleanup.result = size > 0 ? "Cleared " + panel.bytes(size) : "No old caches found";
                resetResult.restart();
            }
        }
        onExited: code => {
            if (code !== 0) {
                result = "Cleanup incomplete";
                resetResult.restart();
            }
        }
    }

    Timer {
        id: resetResult
        interval: 6000
        onTriggered: cleanup.result = ""
    }

    Instantiator {
        model: [panel.tab]

        delegate: Process {
            required property string modelData
            command: ["python3", Quickshell.shellDir + "/lucidbar/activity.py", modelData]
            running: panel.sampling && !panel.monitorOpen
            onExited: code => {
                if (code !== 0 && panel.sampling && !panel.monitorOpen && modelData === panel.tab) {
                    panel.report = null;
                    panel.failed = true;
                }
            }

            stdout: SplitParser {
                onRead: data => {
                    if (modelData !== panel.tab) return;
                    try {
                        const sample = JSON.parse(data);
                        sample.tab = modelData;
                        panel.failed = false;
                        panel.report = sample;
                    }
                    catch (error) { panel.failed = true; }
                }
            }
        }
    }

    component Caption: Text {
        color: Theme.subtext
        font.family: Theme.fontFamily
        font.pixelSize: Theme.dp(12)
        elide: Text.ElideRight
    }

    component PillButton: Button {
        id: button
        property bool current: false
        padding: Theme.dp(10)
        implicitHeight: Theme.dp(31)
        background: Rectangle {
            radius: Theme.rad(12)
            color: button.current ? Theme.accentContainer : (button.hovered ? Theme.bgHigh : "transparent")
            border.color: button.visualFocus ? Theme.accent : "transparent"
        }
        contentItem: Caption {
            text: button.text
            color: button.current ? Theme.fgAccentContainer : Theme.text
            horizontalAlignment: Text.AlignHCenter
            verticalAlignment: Text.AlignVCenter
        }
    }

    ColumnLayout {
        visible: !panel.monitorOpen
        anchors.fill: parent
        spacing: Theme.dp(panel.overview ? 9 : 6)

        RowLayout {
            Layout.fillWidth: true
            Text {
                Layout.fillWidth: true
                text: "Activity"
                color: Theme.text
                font.family: Theme.fontFamily
                font.pixelSize: Theme.dp(22)
                font.weight: Font.DemiBold
            }
            PillButton {
                text: "Close"
                onClicked: panel.dismissed()
            }
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.dp(4)
            Repeater {
                model: panel.tabs
                PillButton {
                    required property string modelData
                    Layout.fillWidth: true
                    Layout.preferredWidth: modelData === "overview" || modelData === "network" ? Theme.dp(88) : Theme.dp(64)
                    Layout.minimumWidth: 0
                    text: panel.labels[modelData]
                    leftPadding: Theme.dp(4)
                    rightPadding: Theme.dp(4)
                    current: panel.tab === modelData
                    onClicked: panel.tab = modelData
                }
            }
        }

        Caption {
            visible: panel.overview && panel.failed
            text: "Could not read activity counters"
            color: Theme.error
        }

        ScrollView {
            id: dashboard
            visible: panel.tab !== "gpu"
            Layout.fillWidth: true
            Layout.fillHeight: panel.overview
            Layout.preferredHeight: panel.tab === "disk" ? Theme.dp(144) : panel.tab === "network" ? Theme.dp(218) : Theme.dp(112)
            Layout.maximumHeight: panel.overview ? panel.height : Math.max(Theme.dp(78), panel.height * (panel.tab === "network" ? 0.5 : 0.34))
            contentWidth: availableWidth
            contentHeight: grid.implicitHeight
            clip: true
            ScrollBar.horizontal.policy: ScrollBar.AlwaysOff

            GridLayout {
                id: grid
                width: dashboard.availableWidth
                columns: panel.tab === "network" || width < Theme.dp(390) ? 1 : 2
                columnSpacing: Theme.dp(8)
                rowSpacing: Theme.dp(8)
                readonly property real cardHeight: panel.overview && columns === 2
                    ? Math.max(Theme.dp(99), Math.floor((dashboard.availableHeight - Theme.dp(144) - 2 * rowSpacing) / 2))
                    : panel.tab === "network" ? Theme.dp(86) : Theme.dp(112)

                Repeater {
                    model: panel.overview ? ["cpu","ram","gpu","network"]
                           : panel.tab === "disk" || panel.tab === "gpu" ? [] : [panel.tab]
                    ActivityMetricCard {
                        required property string modelData
                        kind: modelData
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        Layout.preferredWidth: 1
                        Layout.preferredHeight: grid.cardHeight
                        interactive: panel.overview
                        ToolTip.visible: interactive && pointed && !!panel.summary
                        ToolTip.delay: 650
                        ToolTip.text: interactive ? panel.overviewMetric(kind, panel.summary).slice(0,2).filter(Boolean).join("\n") : ""
                        reading: kind === "gpu" ? panel.activeGpu : panel.overview ? panel.summary?.[kind] ?? null : panel.summary
                        samples: panel.histories[kind === "gpu" ? "gpu:" + reading?.id : kind] ?? []
                        formatBytes: panel.bytes
                        canCycle: kind === "gpu" && panel.gpus.length > 1
                        onCycle: panel.gpuId = panel.gpus[(panel.gpus.indexOf(panel.activeGpu) + 1) % panel.gpus.length].id
                        onActivated: panel.tab = kind
                    }
                }
                ActivityCard {
                    id: detail
                    visible: !panel.overview && panel.tab !== "disk" && panel.tab !== "gpu"
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    Layout.preferredWidth: 1
                    Layout.preferredHeight: panel.tab === "network" ? Theme.dp(124) : grid.cardHeight
                    readonly property var points: panel.histories[panel.tab] ?? []
                    ColumnLayout {
                        anchors.fill: parent
                        anchors.margins: Theme.dp(10)
                        spacing: Theme.dp(4)
                        RowLayout {
                            Layout.fillWidth: true
                            ActivityText {
                                strong: true
                                px: 13
                                Layout.fillWidth: true
                                text: panel.tab === "cpu" ? "CPU usage" : panel.tab === "ram" ? "Memory usage" : "Traffic"
                            }
                            ActivityText { text: "Last 60 s" }
                        }
                        ActivityTrend {
                            Layout.fillWidth: true
                            Layout.fillHeight: true
                            samples: detail.points
                            ink: panel.tab === "ram" ? Theme.success : Theme.accent
                            dual: panel.tab === "network"
                            floorPeak: panel.tab === "network" ? 1 : 100
                        }
                        ActivityText {
                            Layout.fillWidth: true
                            text: {
                                const s = panel.summary;
                                if (!detail.visible || !s) return "—";
                                if (panel.tab === "cpu") return "1 min load   " + (s.load?.toFixed(2) ?? "—");
                                if (panel.tab === "ram") return "Swap   " + panel.bytes(s.swap ?? 0) + " / " + panel.bytes(s.swapTotal ?? 0);
                                return "Peak ↓ " + panel.bytes(Math.max(0,...detail.points.map(p => p.a))) + "/s    ↑ "
                                    + panel.bytes(Math.max(0,...detail.points.map(p => p.b))) + "/s";
                            }
                        }
                    }
                }
                ActivityDriveCard {
                    visible: panel.overview || panel.tab === "disk"
                    Layout.columnSpan: grid.columns
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    Layout.preferredHeight: Theme.dp(144)
                    interactive: panel.overview
                    detail: !panel.overview
                    drive: panel.activeDrive
                    formatBytes: panel.bytes
                    canCycle: panel.drives.length > 1
                    onCycle: panel.driveId = panel.drives[(panel.drives.indexOf(panel.activeDrive) + 1) % panel.drives.length].id
                    onActivated: panel.tab = "disk"
                    onOpenMonitor: {
                        panel.driveId = drive?.id ?? "";
                        panel.monitorOpen = true;
                    }
                }
            }
        }

        ScrollView {
            id: gpuSummary
            objectName: "activityGpuSummary"
            visible: panel.tab === "gpu" && panel.gpus.length > 0
            Layout.fillWidth: true
            Layout.preferredHeight: Math.min(contentHeight, Math.floor(panel.height * 0.36))
            contentWidth: availableWidth
            contentHeight: gpuDeviceGrid.implicitHeight
            clip: true
            ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
            GridLayout {
                id: gpuDeviceGrid
                width: gpuSummary.availableWidth
                columns: width < Theme.dp(440) || panel.gpus.length === 1 ? 1 : 2
                columnSpacing: Theme.dp(8)
                rowSpacing: Theme.dp(8)
                Repeater {
                    model: panel.tab === "gpu" ? panel.gpus.length : 0
                    ActivityMetricCard {
                        required property int index
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        Layout.preferredWidth: 1
                        kind: "gpu"
                        reading: panel.gpus[index] ?? null
                        samples: panel.histories["gpu:" + reading?.id] ?? []
                        formatBytes: panel.bytes
                    }
                }
            }
        }

        TextField {
            id: filter
            objectName: "activityProcessFilter"
            visible: panel.tab !== "overview" && panel.tab !== "network"
            Layout.fillWidth: true
            Layout.preferredHeight: Theme.dp(33)
            placeholderText: panel.tab === "gpu" ? "Filter by process, PID or GPU" : "Filter by group, process or PID"
            font.family: Theme.fontFamily
            font.pixelSize: Theme.dp(13)
            color: Theme.text
            placeholderTextColor: Theme.subtext
            background: Rectangle {
                radius: Theme.rad(10)
                color: Theme.alpha(Theme.bgHigh, 0.32)
                border.color: filter.activeFocus ? Theme.accent : Theme.divider
            }
            onTextChanged: panel.refreshRows()
        }

        Rectangle {
            visible: panel.tab === "ram" && panel.summary?.tmp != null
            Layout.fillWidth: true
            implicitHeight: Theme.dp(36)
            radius: Theme.rad(8)
            color: Theme.bgHigh
            RowLayout {
                anchors.fill: parent
                anchors.leftMargin: Theme.dp(8)
                anchors.rightMargin: Theme.dp(8)
                Caption {
                    Layout.fillWidth: true
                    color: Theme.text
                    text: cleanup.running ? "Checking caches…" : cleanup.result || "/tmp · RAM-backed files"
                }
                Caption {
                    Layout.preferredWidth: Theme.dp(86)
                    text: panel.summary?.tmp != null ? panel.bytes(panel.summary.tmp) : ""
                    color: Theme.text
                    font.weight: Font.DemiBold
                }
                PillButton {
                    text: "Cleanup"
                    current: true
                    enabled: !cleanup.running
                    Accessible.description: "Remove Jest, V8 and Python caches in /tmp older than one hour"
                    ToolTip.visible: hovered || visualFocus
                    ToolTip.text: Accessible.description
                    onClicked: cleanup.running = true
                }
            }
        }

        RowLayout {
            Layout.fillWidth: true
            visible: panel.tab !== "overview"
            Layout.leftMargin: Theme.dp(8)
            Layout.rightMargin: Theme.dp(panel.tab === "gpu" ? 16 : 8)
            spacing: Theme.dp(4)
            Caption { Layout.fillWidth: true; text: panel.tab === "network" ? "Interface" : "Process" }
            Caption { visible: panel.tab !== "network"; Layout.preferredWidth: panel.pidColumnWidth; text: "PID" }
            Caption { visible: panel.tab === "gpu"; Layout.preferredWidth: panel.gpuColumnWidth; text: "GPU" }
            Caption {
                Layout.preferredWidth: panel.primaryColumnWidth
                horizontalAlignment: Text.AlignRight
                text: panel.columns[panel.tab]?.[0] ?? ""
            }
            Caption {
                visible: panel.tab !== "ram"
                Layout.preferredWidth: panel.secondaryColumnWidth
                horizontalAlignment: Text.AlignRight
                text: panel.columns[panel.tab]?.[1] ?? ""
            }
        }

        Item {
            visible: panel.tab !== "overview"
            Layout.fillWidth: true
            Layout.fillHeight: true
            ListView {
                id: list
                objectName: "activityProcessList"
                anchors.fill: parent
                clip: true
                model: processRows
                ScrollBar.vertical: ScrollBar {}
                delegate: ItemDelegate {
                    id: row
                    required property string rowKey
                    required property string kind
                    required property string label
                    required property string identity
                    required property real value
                    required property real other
                    required property string gpu
                    required property bool system
                    required property int index
                    readonly property bool groupRow: kind === "group" || kind === "expanded"
                    width: ListView.view.width
                    height: Theme.dp(32)
                    leftPadding: Theme.dp(kind === "child" ? 32 : 8)
                    rightPadding: Theme.dp(panel.tab === "gpu" ? 16 : 8)
                    text: label
                    Accessible.description: (groupRow ? (kind === "expanded" ? "Expanded, " : "Collapsed, ") : "")
                                            + identity + (gpu ? ", " + gpu : "") + ", " + panel.primary(row)
                    onClicked: {
                        if (groupRow) panel.toggleGroup(rowKey, kind !== "expanded");
                        else if (kind !== "interface") panel.selectedKey = rowKey;
                    }
                    background: Rectangle {
                        radius: Theme.rad(8)
                        color: row.rowKey === panel.selectedKey ? Theme.accentContainer
                               : row.hovered ? Theme.bgHigh : row.index % 2 ? Theme.alpha(Theme.bgHigh, 0.27) : "transparent"
                        border.color: row.visualFocus ? Theme.accent : "transparent"
                    }
                    contentItem: RowLayout {
                        spacing: Theme.dp(4)
                        Caption {
                            visible: row.groupRow
                            Layout.preferredWidth: Theme.dp(16)
                            text: row.kind === "expanded" ? "▾" : "▸"
                        }
                        Caption {
                            Layout.fillWidth: true
                            color: row.rowKey === panel.selectedKey ? Theme.fgAccentContainer : Theme.text
                            font.weight: row.groupRow ? Font.DemiBold : Font.Normal
                            text: row.label
                        }
                        Caption {
                            visible: panel.tab !== "network"
                            Layout.preferredWidth: panel.pidColumnWidth
                            text: row.identity
                        }
                        Caption {
                            visible: panel.tab === "gpu"
                            Layout.preferredWidth: panel.gpuColumnWidth
                            text: row.gpu
                        }
                        Caption {
                            Layout.preferredWidth: panel.primaryColumnWidth
                            horizontalAlignment: Text.AlignRight
                            color: row.rowKey === panel.selectedKey ? Theme.fgAccentContainer : Theme.accent
                            text: panel.primary(row)
                            font.features: ({ "tnum": 1 })
                        }
                        Caption {
                            visible: panel.tab !== "ram"
                            Layout.preferredWidth: panel.secondaryColumnWidth
                            horizontalAlignment: Text.AlignRight
                            text: panel.secondary(row)
                            font.features: ({ "tnum": 1 })
                        }
                    }
                }
            }

            Caption {
                anchors.centerIn: parent
                visible: !processRows.count
                text: panel.failed ? "Could not read activity counters"
                      : !panel.report ? "Reading activity…"
                      : !panel.report.ready ? "Sampling activity…"
                      : panel.tab === "gpu" && !panel.report.rows.length ? "No readable GPU process counters"
                      : panel.tab === "network" ? "No readable interfaces"
                      : "No matching processes"
            }
        }

        Caption {
            visible: panel.tab !== "overview"
            Layout.fillWidth: true
            Layout.minimumWidth: 0
            wrapMode: panel.tab === "gpu" && !panel.selected ? Text.WordWrap : Text.NoWrap
            elide: panel.tab === "gpu" && !panel.selected ? Text.ElideNone : Text.ElideRight
            text: panel.selected ? panel.selected.name + "   ·   PID " + panel.selected.pid + "   ·   " + panel.primary(panel.selected)
                    + (panel.tab === "gpu" && panel.selected.gpu ? "   ·   " + panel.selected.gpu : "")
                    + (panel.secondary(panel.selected) ? "   /   " + panel.secondary(panel.selected) : "")
                  : panel.tab === "gpu" ? (panel.gpus.some(d => d.sampled) ? "≈ estimated from the busiest readable engine. " : "") + "— means unmeasured."
                    + (panel.summary?.devices.some(device => device.system === true)
                       ? " Shared system RAM can appear under multiple processes." : "")
                  : panel.tab === "disk" ? "Process I/O covers all drives. Only accessible counters are shown."
                  : panel.tab === "cpu" ? "100% process CPU is one fully used logical core."
                  : panel.tab === "network" ? "Interface totals exclude loopback."
                  : "Group memory sums resident pages, including pages shared by processes."
        }
    }
}
