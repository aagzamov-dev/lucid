import QtQuick
import QtTest
import TestBar

Item {
    width: 288
    height: 760

    KerioPanel {
        id: panel
        width: parent.width

        onModeRequested: mode => panel.mode = mode
        onDestinationsRequested: destinations => panel.destinations = destinations
        onAppsRequested: apps => panel.apps = apps
    }

    SignalSpy { id: connectionSpy; target: panel; signalName: "serviceRequested" }
    SignalSpy { id: appSpy; target: panel; signalName: "appRequested" }

    TestCase {
        name: "KerioPanel"
        when: windowShown

        function init() {
            panel.service = { status: "Disconnected", canToggle: true };
            panel.mode = "full";
            panel.switchStatus = "";
            panel.apps = [{id: "kitty", enabled: true, scope: "saved"}, {id: "rookery", enabled: true, scope: "saved"}];
            panel.destinations = [];
            panel.selectedRoutingAvailable = false;
            findChild(panel, "kerioDestination").text = "";
            connectionSpy.clear();
            appSpy.clear();
            wait(1);
        }

        function pickSelected() {
            const modes = findChild(panel, "kerioMode");
            mouseClick(modes, modes.width * 0.75, modes.height / 2);
            compare(panel.mode, "selected");
            wait(20);
        }

        function test_full_keeps_existing_connection_action() {
            mouseClick(findChild(panel, "kerioConnect"));
            compare(connectionSpy.count, 1);
            compare(connectionSpy.signalArguments[0][0], true);
        }

        function test_add_toggle_and_remove_other_app() {
            pickSelected();
            panel.addApp("firefox");
            const added = panel.apps.find(app => app.id === "firefox");
            verify(added.enabled);
            compare(added.scope, "all");
            wait(20);
            mouseClick(findChild(panel, "kerioSwitch-firefox"));
            verify(!panel.apps.find(app => app.id === "firefox").enabled);
            wait(20);
            mouseClick(findChild(panel, "kerioApp-firefox"), 20, 20, Qt.RightButton);
            compare(panel.menuApp, "firefox");
            wait(20);
            mouseClick(findChild(panel, "kerioRemoveApp-firefox"));
            verify(!panel.apps.some(app => app.id === "firefox"));
        }

        function test_selected_without_backend_cannot_start_full_or_launch_apps() {
            pickSelected();
            mouseClick(findChild(panel, "kerioConnect"));
            mouseClick(findChild(panel, "kerioApp-kitty"));
            mouseClick(findChild(panel, "kerioApp-rookery"));
            compare(connectionSpy.count, 0);
            compare(appSpy.count, 0);
        }

        function test_selected_with_mock_backend_launches_requested_app() {
            pickSelected();
            panel.selectedRoutingAvailable = true;
            panel.destinations = ["192.0.2.10"];
            panel.service = { status: "Connected", canToggle: true, isOn: true, connected: true };
            wait(20);
            mouseClick(findChild(panel, "kerioApp-kitty"));
            mouseClick(findChild(panel, "kerioApp-rookery"));
            compare(appSpy.count, 2);
            compare(appSpy.signalArguments[0][0], "kitty");
            compare(appSpy.signalArguments[1][0], "rookery");
        }

        function test_destination_editor_normalizes_deduplicates_and_removes() {
            pickSelected();
            const field = findChild(panel, "kerioDestination");
            const add = findChild(panel, "kerioAddDestination");
            field.text = " SSH.Example.COM. ";
            mouseClick(add);
            compare(panel.destinations, ["ssh.example.com"]);
            field.text = "ssh.example.com";
            mouseClick(add);
            compare(panel.destinations, ["ssh.example.com"]);
            verify(field.error);
            field.text = "999.1.1.1";
            mouseClick(add);
            compare(panel.destinations, ["ssh.example.com"]);
            verify(field.error);
            field.text = "192.0.2.10";
            mouseClick(add);
            field.text = "2001:db8::1";
            mouseClick(add);
            field.text = "2001:0DB8:0:0:0:0:0:1";
            mouseClick(add);
            compare(panel.destinations, ["ssh.example.com", "192.0.2.10", "2001:db8::1"]);
            wait(20);
            mouseClick(findChild(panel, "kerioRemove-ssh.example.com"));
            compare(panel.destinations, ["192.0.2.10", "2001:db8::1"]);
        }

        function test_destination_can_be_added_with_enter() {
            pickSelected();
            const field = findChild(panel, "kerioDestination");
            mouseClick(field);
            field.text = "work.example";
            keyClick(Qt.Key_Return);
            compare(panel.destinations, ["work.example"]);
        }

        function test_saved_destinations_ignore_invalid_values() {
            compare(KerioDestinations.fromJson("broken"), []);
            compare(KerioDestinations.fromJson(JSON.stringify([
                "WORK.example.", null, "work.example", "https://example.com", "192.0.2.10"
            ])), ["work.example", "192.0.2.10"]);
        }

        function test_selected_settings_can_open_while_full_is_connected() {
            panel.service = { status: "Connected", canToggle: true, isOn: true, connected: true };
            panel.serviceMode = "full";
            pickSelected();
            verify(panel.canEditDestinations);
            verify(!panel.canLaunch);
            compare(connectionSpy.count, 0);
            mouseClick(findChild(panel, "kerioConnect"));
            compare(connectionSpy.count, 0);
            panel.serviceMode = Qt.binding(() => panel.mode);
        }

        function test_connected_mode_status_and_switch_progress() {
            panel.service = { status: "Connected", canToggle: true, isOn: true, connected: true };
            panel.serviceMode = "full";
            pickSelected();
            panel.selectedRoutingAvailable = true;
            panel.destinations = ["192.168.40.211"];
            compare(panel.statusLabel, "Full VPN · Connected");
            mouseClick(findChild(panel, "kerioConnect"));
            compare(connectionSpy.count, 1);
            compare(connectionSpy.signalArguments[0][0], true);
            compare(connectionSpy.signalArguments[0][1], "selected");
            panel.switchStatus = "Switching to Selected VPN…";
            verify(!panel.canLaunch);
            verify(findChild(panel, "kerioConnect").disabled);
            panel.serviceMode = Qt.binding(() => panel.mode);
        }
    }
}
