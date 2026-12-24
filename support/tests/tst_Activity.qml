import QtQuick
import QtTest
import TestBar
import qs

Rectangle {
    width: 620
    height: 490
    color: "#1d2023"
    ActivityPanel {
        id: panel
        anchors.fill: parent
        anchors.margins: 20
        sampling: false
        tab: "gpu"
    }
    Component { id: widgetFactory; SsdWidget { width: 308; height: 160 } }
    TestCase {
        name: "Activity"
        when: windowShown
        readonly property real gib: 1024 ** 3
        readonly property var amd: ({id: "02", label: "AMD", busy: 44, used: 4.25 * gib,
                                     total: 8 * gib, temperature: 51, system: false})
        readonly property var intel: ({id: "00", label: "Intel", busy: 12, sampled: true, system: true,
                                       used: 216 * 1024 ** 2, total: 0, temperature: null})

        function demo() {
            const drive = {id:"one", label:"GIGABYTE", model:"GIGABYTE GP-GSM2NE3512GNTD",
                capacity:512e9, total:472.9*gib, used:230.6*gib, free:237.8*gib, health:77,
                lifetime:35.77e12, temp:47, peakWrite:1550, write:775e6, read:5e6};
            return {cpu:{busy:14, cores:14, frequencyGHz:3.2, load:1.2, temperature:50},
                ram:{total:62.2*gib, used:24.7*gib, available:37.5*gib, swap:0, swapTotal:4*gib, tmp:512},
                network:{connection:"Wi-Fi", receive:4506, send:5222, interfaces:{wlan0:[4506,5222]}},
                gpu:{devices:[intel,amd]},
                disk:{drives:[drive,Object.assign({},drive,{id:"two",label:"Lexar",peakWrite:null,used:null,total:null})]}};
        }

        function test_dashboard() {
            panel.tab = "overview";
            panel.report = {tab:"overview", ready:true, summary:demo(), rows:[]};
            wait(80);
            const cpu = findChild(panel,"metric-cpu");
            verify(cpu !== null && cpu.visible);
            const drive = findChild(panel,"activityDrive");
            compare(panel.activeGpu.label,"AMD");
            mouseClick(findChild(panel,"cycleGpu"));
            compare(panel.activeGpu.label,"Intel");
            compare(findChild(panel,"metric-gpu").mainReading,"≈12%");
            mouseClick(findChild(panel,"cycleGpu"));
            compare(drive.writePercent,50);
            compare(drive.spacePercent,49);
            verify(drive.width > 1.9 * cpu.width);
            verify(drive.mapToItem(panel,0,drive.height).y <= panel.height + 1);
            mouseClick(findChild(panel,"cycleDrive"));
            compare(drive.drive.id,"two");
            compare(drive.writePercent,null);
            compare(drive.spacePercent,null);
            mouseClick(findChild(panel,"openSsdMonitor"));
            compare(findChild(panel,"ssdMonitor").driveId, "two");
            mouseClick(findChild(panel,"ssdBack"));
            panel.histories = {cpu:[{time:Date.now()-61000, a:99,b:0}]};
            panel.remember({tab:"cpu",summary:{busy:14}});
            compare(panel.histories.cpu.length,1);
            compare(panel.histories.cpu[0].a,14);
            mouseClick(findChild(panel,"cycleDrive"));
            for (const key of ["cpu","ram","network","gpu","disk"]) {
                panel.tab = "overview";
                panel.report = {tab:"overview", ready:true, summary:demo(), rows:[]};
                wait(35);
                mouseClick(findChild(panel,key === "disk" ? "activityDrive" : "metric-"+key));
                compare(panel.tab,key);
                panel.report = {tab:key, ready:true, summary:demo()[key], rows:[]};
                wait(35);
                verify(findChild(panel,"activityProcessList").height > 75,key);
            }
            panel.tab = "gpu";
        }

        function test_widget() {
            const widget = createTemporaryObject(widgetFactory, panel);
            verify(widget !== null);
            widget.report = {running: true, drives: [{model: "Gigabyte", health: 77, written: 2e9, temp: 46}]};
            wait(40);
            compare(findChild(widget, "ssdWidgetRows").count, 1);
            Prefs.showActivity = false;
            compare(findChild(widget, "ssdWidgetTitle").text, "Enable Activity in the bar to open");
            Prefs.showActivity = true;
            widget.preview = true;
            compare(findChild(widget, "ssdWidgetRows").count, 2);
        }

        function test_ssd_monitor() {
            for (const tab of ["overview", "disk"]) {
                panel.tab = tab;
                wait(40);
                const button = findChild(panel, "openSsdMonitor");
                verify(button !== null && button.visible);
                mouseClick(button);
                const monitor = findChild(panel, "ssdMonitor");
                verify(monitor !== null && monitor.visible);
                const drive = {id: "one", model: "Gigabyte", health: 77, temp: 46, lifetime: 35e12,
                    errors: 0, read: gib, written: 2 * gib, readRate: 0, writeRate: 512,
                    apps: [{name: "ChatGPT", written: gib}], series: [0, gib, gib],
                    history: [{time: 1700000000, health: 77, written: 35e12}]};
                monitor.report = {running: true, cacheEvents: [
                    {name: "Gradle transforms", time: 1700000000, kind: "deleted", bytes: 2e9},
                    {name: "Gradle transforms", time: 1700000010, kind: "regenerated", bytes: null}],
                    start: 1700000000, end: 1700003600, drives: [drive, Object.assign({}, drive, {id: "two", model: "Lexar", health: null})]};
                wait(40);
                compare(monitor.drive.model, "Gigabyte");
                compare(findChild(monitor, "cacheEvents").count, 2);
                verify(monitor.cacheMessage(monitor.report.cacheEvents[0]).includes("2.0 GB"));
                verify(!monitor.cacheMessage(monitor.report.cacheEvents[1]).includes("null"));
                const chart = findChild(monitor, "ssdChart");
                mouseMove(chart, chart.width * 0.5, chart.height * 0.5);
                tryCompare(chart, "hoveredIndex", 1);
                verify(chart.intervalText().includes("1.1 GB"));
                mouseClick(findChild(monitor, "drive-two"));
                compare(monitor.drive.model, "Lexar");
                mouseClick(findChild(monitor, "range-2880"));
                compare(monitor.hours, 2880);
                if (tab === "disk") {
                    panel.parent.width = 440;
                    wait(50);
                    verify(monitor.width <= 400);
                }
                mouseClick(findChild(monitor, "ssdBack"));
                panel.parent.width = 620;
                tryCompare(panel, "monitorOpen", false);
                compare(panel.tab, tab);
            }
            panel.tab = "gpu";
            verify(!findChild(panel, "openSsdMonitor").visible);
        }

        function test_deep_investigation() {
            panel.tab = "overview";
            panel.monitorOpen = true;
            const monitor = findChild(panel, "ssdMonitor");
            monitor.report = {running: true, drives: [{id: "nvme1", model: "Gigabyte", apps: [], history: [], series: []}]};
            wait(50);
            const entry = findChild(panel, "openInvestigation");
            verify(entry !== null && entry.visible);
            mouseClick(entry);
            const view = findChild(panel, "ssdInvestigation");
            verify(view !== null);
            compare(view.disk.id, "nvme1");
            view.sample = {elapsed: 12, written: 10000, unattributed: 6500,
                breakdown: [{name: "Kernel", written: 6500}], apps: [{name: "Docker", written: 3500}],
                containers: [{name: "kafka", written: 3500}],
                processes: [{name: "codex", pid: 17, parent: "ChatGPT", written: 4200}],
                files: [{name: "codex", path: "/home/user/test.sqlite", changes: 2}],
                spikes: [{name: "Docker", time: 1700000000, written: 5000, commits: 1}]};
            wait(50);
            for (const key of ["apps", "containers", "processes", "spikes", "files"]) {
                mouseClick(findChild(view, "deep-" + key));
                compare(view.section, key);
                compare(view.rows.length, 1);
            }
            verify(!view.tracing);
            mouseClick(findChild(view, "traceFiles"));
            verify(view.confirming);
            verify(!view.tracing);
            mouseClick(findChild(view, "confirmTrace"));
            verify(view.tracing);
            verify(panel.investigating);
            view.traceReport = {elapsed: 2, files: [{name: "codex", pid: 17, path: "/home/user/test.sqlite", written: 2718}], lost: 0};
            compare(view.rows[0].written, 2718);
            panel.parent.width = 440;
            wait(60);
            mouseClick(findChild(view, "deepBack"));
            tryCompare(monitor, "investigating", false);
            verify(!panel.investigating);
            panel.parent.width = 620;
            panel.monitorOpen = false;
            panel.tab = "gpu";
        }

        function test_normal_file_history() {
            panel.tab = "disk";
            panel.monitorOpen = true;
            const monitor = findChild(panel, "ssdMonitor");
            monitor.report = {running:true, drives:[{id:"disk1", model:"Gigabyte", series:[], apps:[], history:[]}]};
            wait(60);
            mouseClick(findChild(panel,"range-168"));
            const entry = findChild(panel,"fileHistoryButton");
            verify(entry !== null && entry.visible);
            mouseClick(entry);
            const history = findChild(panel,"fileHistory");
            verify(history !== null);
            compare(history.hours,168);
            compare(history.driveId, "disk1");
            verify(!panel.investigating);
            history.dataSet = {configured:true, latest:1700000000, samples:2, lost:0, more:true,
                rows:[{name:"java",path:"/home/user/.gradle/caches/8.14.5/transforms/a.jar",written:8192,
                       first:1700000000,last:1700000010}]};
            wait(60);
            compare(findChild(history,"fileRows").count,1);
            mouseClick(findChild(history, "askClearFiles"));
            verify(history.confirming);
            mouseClick(findChild(history, "cancelClearFiles"));
            verify(!history.confirming);
            mouseClick(findChild(panel,"fileHistoryButton"));
            verify(!monitor.showFiles);
            panel.monitorOpen = false;
            panel.tab = "gpu";
        }

        function test_headroom() {
            const missing = {label: "Intel", busy: null, used: null, total: 0};
            const overview = panel.overviewMetric("gpu", {gpu: {devices: [missing, amd]}});
            verify(overview[1].startsWith("Intel counters unavailable\nAMD VRAM"), overview[1]);
            compare(overview[0], "AMD 44% load");
            for (const text of [overview[1], panel.vramDetails(amd)]) {
                verify(text.includes("53.1% used"), text);
                verify(text.includes("4.3 GiB / 8.0 GiB"), text);
                verify(text.includes("3.8 GiB free"), text);
            }
            compare(panel.vramDetails(Object.assign({}, amd, {used: null})), "");
            verify(panel.vramDetails(Object.assign({}, amd, {used: 0})).includes("0% used"));
            verify(panel.vramDetails(Object.assign({}, amd, {used: 9 * gib})).includes("0 B free"));
            const loadOnly = Object.assign({}, missing, {busy: 20});
            compare(panel.overviewMetric("gpu", {gpu: {devices: [loadOnly]}}), ["Intel 20% load", "", -1]);
            compare(panel.overviewMetric("gpu", {gpu: {devices: []}}), ["—", "No readable GPU counters", -1]);
        }
        function test_other_tabs() {
            panel.tab = "network";
            panel.report = {tab: "network", ready: true, summary: {interfaces: {eth0: [1024, 0]}},
                rows: [{name: "eth0", value: 1024, other: 0}]};
            compare(panel.visibleRows("")[0].value, 1024);
            panel.tab = "cpu";
            panel.report = {tab: "cpu", ready: true, summary: {busy: 30, cores: 8, load: 0.4},
                rows: [1, 2].map(pid => ({name: "code", group: "code", pid, start: "1", value: 5, other: 1024}))};
            const group = panel.visibleRows("")[0];
            compare(group.value, 10);
            panel.toggleGroup(group.rowKey, true);
            compare(panel.visibleRows("").length, 3);
            panel.tab = "gpu";
        }

        function test_processes() {
            function row(name, pid, device, value, memory) {
                return {pid, start: "1", name, group: name, gpuId: device.id, gpu: device.label,
                        system: device.system, value, other: memory * 1024 ** 2};
            }
            panel.report = {tab: "gpu", ready: true, summary: {devices: [intel, amd]},
                rows: [row("Firefox", 42041, intel, 12, 216), row("Firefox", 42041, amd, 0, 3),
                       row("Hyprland", 1346, amd, 25.6, 721), row("Telegram", 1954, amd, 2, 512),
                       row("Steam", 1236, amd, 0, 180), row("Code", 3643, amd, 2.8, 201)]};
            wait(100);
            const list = findChild(panel, "activityProcessList");
            const filter = findChild(panel, "activityProcessFilter");
            verify(list !== null && filter !== null);
            compare(list.count, 6);
            const summary = findChild(panel, "activityGpuSummary");
            verify(summary.height > 0 && summary.height <= panel.height * 0.4);
            verify(list.height >= 120, "Process table height " + list.height);
            const rows = panel.visibleRows("firefox");
            compare(rows.length, 2);
            verify(rows[0].rowKey !== rows[1].rowKey);
            compare(panel.visibleRows("intel").length, 1);
            filter.text = "42041";
            tryCompare(list, "count", 2);
            filter.text = "";
            tryCompare(list, "count", 6);
            panel.parent.width = 440;
            wait(80);
            verify(summary.contentHeight > summary.height, [summary.contentHeight,summary.height,panel.width,list.height].join(","));
            verify(list.height >= 80, [summary.contentHeight,summary.height,panel.width,list.height].join(","));
            panel.parent.width = 620;
            panel.report = {tab: "gpu", ready: true, summary: {devices: [
                Object.assign({}, intel, {used: null, busy: null}), amd]}, rows: []};
            tryCompare(list, "count", 0);
        }
    }
}
