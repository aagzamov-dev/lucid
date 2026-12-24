import QtQuick
import QtTest
import TestBar

TestCase {
    name: "KerioModeSwitch"

    property var full
    property var selected

    KerioModeSwitch { id: modeSwitch; interval: 60000 }
    SignalSpy { id: requests; target: modeSwitch; signalName: "serviceRequested" }
    SignalSpy { id: result; target: modeSwitch; signalName: "finished" }

    function init() {
        modeSwitch.phase = "";
        requests.clear();
        result.clear();
        full = {spec: {key: "kerio", name: "Full VPN"}, canToggle: true, isOn: true, connected: true};
        selected = {spec: {key: "kerio-selected", name: "Selected VPN"}, canToggle: true, isOn: false};
    }

    function request(index, key, wanted) {
        compare(requests.signalArguments[index][0], key);
        compare(requests.signalArguments[index][1], wanted);
    }

    function test_missing_helper_keeps_full_running() {
        selected.canToggle = false;
        verify(!modeSwitch.begin(full, selected));
        compare(requests.count, 0);
    }

    function test_waits_for_stop_and_tunnel_readiness() {
        verify(modeSwitch.begin(full, selected));
        request(0, "kerio", false);
        full.busy = true;
        modeSwitch.triggered();
        compare(requests.count, 1);
        full.busy = false;
        full.isOn = false;
        modeSwitch.triggered();
        request(1, "kerio-selected", true);
        selected.isOn = true;
        modeSwitch.triggered();
        compare(result.count, 0);
        selected.connected = true;
        modeSwitch.triggered();
        compare(result.signalArguments[0][0], "kerio-selected");
        compare(modeSwitch.phase, "");
    }

    function test_timeout_stops_selected_before_restoring_full() {
        verify(modeSwitch.begin(full, selected));
        full.isOn = false;
        full.connected = false;
        modeSwitch.triggered();
        selected.isOn = true;
        modeSwitch.deadline = 0;
        modeSwitch.triggered();
        request(2, "kerio-selected", false);
        selected.isOn = false;
        modeSwitch.triggered();
        request(3, "kerio", true);
        full.isOn = true;
        full.connected = true;
        modeSwitch.triggered();
        compare(result.signalArguments[0][0], "");
        verify(result.signalArguments[0][1].includes("Restored"));
    }

    function test_timeout_while_stopping_never_starts_selected() {
        verify(modeSwitch.begin(full, selected));
        full.busy = true;
        modeSwitch.deadline = 0;
        modeSwitch.triggered();
        compare(requests.count, 1);
        compare(modeSwitch.phase, "");
        verify(result.signalArguments[0][1].includes("timed out"));
    }
}
