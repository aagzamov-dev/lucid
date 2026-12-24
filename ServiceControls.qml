pragma Singleton

import QtQuick
import QtQml.Models
import Quickshell
import Quickshell.Io
import qs

Singleton {
    id: controls

    readonly property string desktopUser: Quickshell.env("USER")
    readonly property bool validUser: /^[a-zA-Z0-9_-]+$/.test(desktopUser)
    property string kerioLaunchError: ""
    property string kerioSwitchError: ""
    readonly property bool kerioSwitching: kerioSwitch.phase !== ""
    readonly property string kerioSwitchStatus: {
        if (!kerioSwitching)
            return "";
        if (kerioSwitch.phase === "cleanup" || kerioSwitch.phase === "restore")
            return I18n.tr("Restoring %1…", kerioSwitch.source.spec.name);
        return kerioSwitch.phase === "stop"
            ? I18n.tr("Disconnecting %1…", kerioSwitch.source.spec.name)
            : I18n.tr("Connecting %1…", kerioSwitch.target.spec.name);
    }
    property var kerioLaunches: ({})
    readonly property var kerioRunningApps: {
        const running = {};
        for (const id of Object.keys(kerioLaunches))
            running[id] = kerioLaunches[id].scope;
        return running;
    }
    readonly property var kerioAppEntries: DesktopEntries.applications.values
        .filter(entry => !entry.noDisplay && entry.command.length > 0)
        .map(entry => ({ id: entry.id, name: entry.name || entry.id,
            icon: entry.icon ? Quickshell.iconPath(entry.icon, true) : "",
            command: Array.from(entry.command), terminal: entry.runInTerminal }))
        .sort((left, right) => left.name.localeCompare(right.name))

    function launchKerioApp(app, scope, destinations) {
        const selected = service("kerio-selected");
        if (kerioSwitching || !selected?.connected || kerioLaunches[app] || !["saved", "all"].includes(scope))
            return;
        const entry = kerioAppEntries.find(item => item.id === app);
        if (!entry && !["kitty", "rookery"].includes(app)) {
            kerioLaunchError = I18n.tr("This app is no longer installed");
            return;
        }
        // Use the helper's built-in AppImage command so the desktop launcher cannot recurse.
        const command = entry && app !== "rookery" ? (entry.terminal
            ? ["/usr/bin/kitty", "--"].concat(entry.command) : entry.command) : [];

        const environment = {};
        for (const key of ["DISPLAY", "WAYLAND_DISPLAY", "XAUTHORITY", "SSH_AUTH_SOCK", "LANG", "LC_ALL",
            "XDG_CURRENT_DESKTOP", "XDG_SESSION_TYPE", "XDG_CONFIG_HOME", "XDG_DATA_HOME",
            "XDG_CACHE_HOME", "KITTY_CONFIG_DIRECTORY"]) {
            const value = Quickshell.env(key);
            if (value)
                environment[key] = value;
        }
        kerioLaunchError = "";
        const launch = kerioLauncher.createObject(controls, { appId: app, scope: scope, command:
            ["/usr/bin/pkexec", "/usr/local/libexec/lucid-kerio-selected", "launch", app,
             JSON.stringify(destinations), JSON.stringify(environment), scope, JSON.stringify(command)] });
        if (!launch) {
            kerioLaunchError = I18n.tr("Could not launch the app through Kerio");
            return;
        }
        kerioLaunches = Object.assign({}, kerioLaunches, { [app]: launch });
        launch.running = true;
    }

    Component {
        id: kerioLauncher
        Process {
            id: launch
            required property string appId
            required property string scope
            stderr: StdioCollector { id: errors }

            onExited: code => {
                if (code !== 0)
                    controls.kerioLaunchError = errors.text.trim().split("\n").pop() || I18n.tr("Could not launch the app through Kerio");
                const launches = Object.assign({}, controls.kerioLaunches);
                delete launches[launch.appId];
                controls.kerioLaunches = launches;
                launch.destroy();
            }
        }
    }

    function service(key) {
        const count = services.count;
        for (let i = 0; i < count; i++) {
            const entry = services.objectAt(i);
            if (entry?.spec.key === key)
                return entry;
        }
        return null;
    }

    function refresh() {
        for (let i = 0; i < services.count; i++)
            services.objectAt(i)?.refresh();
    }

    function setRunning(key, wanted) {
        const entry = controls.service(key);
        if (!entry?.canToggle || typeof wanted !== "boolean" || entry.isOn === wanted)
            return;

        entry.actionFailed = false;
        entry.operation = wanted ? "start" : "stop";
        entry.change.running = true;
    }

    function switchKerio(mode) {
        const target = service(mode === "selected" ? "kerio-selected" : "kerio");
        const source = service(mode === "selected" ? "kerio" : "kerio-selected");
        if (kerioSwitch.begin(source, target))
            kerioSwitchError = "";
    }

    KerioModeSwitch {
        id: kerioSwitch

        onRefreshRequested: controls.refresh()
        onServiceRequested: (key, wanted) => controls.setRunning(key, wanted)
        onFinished: (key, error) => {
            if (key)
                Prefs.kerioMode = key === "kerio-selected" ? "selected" : "full";
            controls.kerioSwitchError = error;
        }
    }

    Instantiator {
        id: services

        model: controls.validUser ? Prefs.systemServiceCatalog.concat([{
            key: "kerio-selected", name: I18n.tr("Selected Kerio VPN"),
            unit: "lucid-kerio-selected@" + controls.desktopUser + ".service", tunnel: "kvnet",
            readyFile: "/run/lucid-kerio-selected-" + controls.desktopUser + "/ready"
        }]) : Prefs.systemServiceCatalog

        delegate: QtObject {
            id: entry

            required property var modelData
            readonly property var spec: modelData
            readonly property var systemctl: spec.user ? ["/usr/bin/systemctl", "--user"] : ["/usr/bin/systemctl"]
            property string loadState: ""
            property string state: ""
            property string address: ""
            property string operation: ""
            property bool actionFailed: false

            readonly property bool isOn: state === "active" || state === "reloading" || state === "activating"
            readonly property bool connected: isOn && !!address
            readonly property bool busy: operation !== "" || ["activating", "deactivating", "reloading"].includes(state)
            readonly property bool canToggle: loadState === "loaded" && !busy && ["active", "inactive", "failed"].includes(state)
            readonly property string status: {
                if (operation === "stop" || state === "deactivating")
                    return spec.tunnel ? I18n.tr("Disconnecting…") : I18n.tr("Stopping…");
                if (operation === "start" || state === "activating")
                    return spec.tunnel ? I18n.tr("Connecting…") : I18n.tr("Starting…");
                if (actionFailed)
                    return I18n.tr("Service action failed");
                if (loadState === "")
                    return I18n.tr("Checking…");
                if (state === "failed")
                    return I18n.tr("Service failed");
                if (loadState !== "loaded" || !state)
                    return I18n.tr("Status unavailable");
                if (spec.tunnel)
                    return connected ? I18n.tr("Connected") : isOn ? I18n.tr("Waiting for tunnel") : I18n.tr("Disconnected");
                return isOn ? I18n.tr("Running") : I18n.tr("Off");
            }

            function refresh() {
                readService.running = true;
                if (spec.tunnel)
                    readTunnel.running = true;
            }

            property Process stateProbe: Process {
                id: readService

                command: entry.systemctl.concat(["show", "--property=LoadState", "--property=ActiveState", entry.spec.unit])
                stdout: StdioCollector {
                    onStreamFinished: {
                        entry.loadState = /^LoadState=(.*)$/m.exec(text)?.[1] || "unknown";
                        entry.state = /^ActiveState=(.*)$/m.exec(text)?.[1] || "";
                        if (!entry.isOn)
                            entry.address = "";
                    }
                }
            }

            property Process tunnelProbe: Process {
                id: readTunnel

                command: entry.spec.readyFile ? ["/usr/bin/cat", entry.spec.readyFile] : entry.spec.tunnel
                    ? ["/usr/bin/ip", "-4", "-o", "address", "show", "dev", entry.spec.tunnel, "scope", "global"]
                    : []
                stdout: StdioCollector {
                    onStreamFinished: entry.address = entry.spec.readyFile ? text.trim() : /\binet\s+([^/\s]+)/.exec(text)?.[1] || ""
                }
            }

            property Process change: Process {
                command: entry.operation !== "" ? entry.systemctl.concat([entry.operation, entry.spec.unit]) : []
                onExited: code => {
                    entry.actionFailed = code !== 0;
                    // Keep the action pending until its state can be read again.
                    if (code === 0)
                        entry.state = entry.operation === "start" ? "activating" : "deactivating";
                    if (entry.operation === "stop" && code === 0)
                        entry.address = "";
                    entry.operation = "";
                    entry.refresh();
                }
            }
        }
    }
}
