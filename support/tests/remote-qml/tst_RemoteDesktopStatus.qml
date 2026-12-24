import QtQuick
import QtTest
import qs

TestCase {
    name: "RemoteDesktopStatus"
    when: windowShown
    function test_status_during_start_cannot_replace_new_state() {
        const status = findChild(RemoteDesktop, "remoteStatus");
        const change = findChild(RemoteDesktop, "remoteChange");
        verify(status !== null);
        verify(change !== null);
        RemoteDesktop.setEnabled(true);
        compare(change.command[2], "start");
        status.stdout.text = JSON.stringify({state:"ready", external:true});
        status.stdout.streamFinished();
        status.running = false;
        status.exited(0, 0);
        compare(RemoteDesktop.pending, true);
        compare(RemoteDesktop.external, false);
        change.stderr.text = "Start failed";
        change.running = false;
        change.exited(1, 0);
        compare(RemoteDesktop.error, "Start failed");
        verify(status.running);
        status.stdout.text = JSON.stringify({state:"off", address:"10.10.40.103:3389"});
        status.stdout.streamFinished();
        status.running = false;
        status.exited(0, 0);
        compare(RemoteDesktop.error, "Start failed");
        const poll = findChild(RemoteDesktop, "remotePoll");
        verify(!poll.running);
        RemoteDesktop.setEnabled(true);
        compare(RemoteDesktop.error, "");
        change.running = false;
        change.exited(0, 0);
        status.stdout.text = JSON.stringify({state:"ready", managed:true});
        status.stdout.streamFinished();
        status.running = false;
        status.exited(0, 0);
        compare(RemoteDesktop.state, "ready");
        verify(poll.running);
    }
}
