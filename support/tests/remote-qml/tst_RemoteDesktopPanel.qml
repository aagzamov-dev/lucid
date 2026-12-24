import QtQuick
import QtTest
import TestBar

Item {
    width: 380
    height: 800
    RemoteDesktopPanel {
        id: panel
        width: parent.width
        stateLabel: "Ready"
        address: "10.10.40.103:3389"
        profile: "balanced"
    }
    SignalSpy { id: profileSpy; target: panel; signalName: "profileRequested" }
    SignalSpy { id: motionSpy; target: panel; signalName: "reduceMotionRequested" }
    TestCase {
        name: "RemoteDesktopPanel"
        when: windowShown
        function test_profile_selection_emits_request() {
            mouseClick(findChild(panel, "remoteProfileperformance"));
            compare(profileSpy.count, 1);
            compare(profileSpy.signalArguments[0][0], "performance");
            compare(panel.profile, "balanced");
        }
        function test_remote_motion_setting() {
            const motion = findChild(panel, "remoteReduceMotion");
            mouseClick(motion);
            compare(motionSpy.count, 1);
            compare(motionSpy.signalArguments[0][0], false);
        }
        function test_external_instance_disables_settings() {
            panel.external = true;
            wait(10);
            verify(findChild(panel, "remoteProfilebalanced").disabled);
            panel.external = false;
        }
    }
}
