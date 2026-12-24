import QtQuick
import QtTest
import TestBar

Item {
    width: 340
    height: 520

    InternetActions {
        id: actions
        width: parent.width
        priorityLabel: "Auto"
        vpnStatus: "Disconnected"
    }

    ConnectionPriorityPanel {
        id: priority
        y: 200
        width: parent.width
        configuration: ({ mode: "auto", names: ["Home Ethernet", "Home Wi-Fi"], profiles: ["wired", "wifi"] })
    }

    SignalSpy { id: vpnSpy; target: actions; signalName: "vpnRequested" }
    SignalSpy { id: prioritySpy; target: actions; signalName: "priorityRequested" }
    SignalSpy { id: settingsSpy; target: actions; signalName: "settingsRequested" }
    SignalSpy { id: saveSpy; target: priority; signalName: "saveRequested" }
    SignalSpy { id: keepSpy; target: priority; signalName: "keepWifiRequested" }
    SignalSpy { id: ethernetSpy; target: priority; signalName: "ethernetRequested" }

    TestCase {
        name: "InternetActions"
        when: windowShown

        function test_navigation_and_settings() {
            mouseClick(findChild(actions, "internetPriority"));
            mouseClick(findChild(actions, "internetKerio"));
            const settings = findChild(actions, "openSettings");
            compare(settings.variant, "text");
            mouseClick(settings);
            compare(prioritySpy.count, 1);
            compare(vpnSpy.count, 1);
            compare(settingsSpy.count, 1);
        }

        function test_profile_change_requires_save() {
            const modes = findChild(priority, "priorityModes");
            mouseClick(modes, modes.width * 0.68, modes.height / 2);
            compare(priority.draftMode, "wifi");
            compare(saveSpy.count, 0);
            wait(20);
            mouseClick(findChild(priority, "savePriority"));
            compare(saveSpy.count, 1);
            compare(saveSpy.signalArguments[0][0], "wifi");
        }

        function test_sticky_wifi_has_a_separate_manual_release() {
            mouseClick(findChild(priority, "keepWifiAfterFailover"));
            compare(keepSpy.count, 1);
            compare(keepSpy.signalArguments[0][0], true);
            const release = findChild(priority, "useEthernet");
            verify(!release.visible);
            priority.wifiHeld = true;
            wait(20);
            mouseClick(release);
            compare(ethernetSpy.count, 1);
        }
    }
}
