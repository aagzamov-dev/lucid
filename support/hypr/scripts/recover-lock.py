#!/usr/bin/env python3
"""Hand a locked Hyprland session to a fresh Lucid. Never request an unlock."""
from contextlib import contextmanager
import os
from pathlib import Path
import re
import select
import signal
import subprocess
import sys
import time

CONFIG = Path.home() / ".config/quickshell"
LAUNCHER = Path.home() / ".config/lucid/launch-shell.sh"
UNIT = f"lucid-replacement-{os.getpid()}.service"
OPTION = "misc.allow_session_lock_restore"


def run(*args, timeout=3):
    return subprocess.check_output(args, text=True, timeout=timeout).strip()


def instances():
    result = []
    for block in run("qs", "list").split("Instance ")[1:]:
        fields = dict(line.strip().split(": ", 1) for line in block.splitlines() if ": " in line.strip())
        if fields.get("Config path") == str(CONFIG / "shell.qml") and fields.get("Display connection") == "wayland/" + os.environ["WAYLAND_DISPLAY"]:
            result.append(int(fields["Process ID"]))
    return result


def ipc(pid, method):
    return run("qs", "ipc", "--pid", str(pid), "call", "lock", method, timeout=2)


def state(pid):
    if run("loginctl", "show-session", "auto", "-p", "LockedHint", "--value") != "yes":
        return "inactive"
    try:
        return ipc(pid, "recoveryState")
    except subprocess.TimeoutExpired:
        # Only use the frozen path for the same, still locked session.
        if run("loginctl", "show-session", "auto", "-p", "LockedHint", "--value") == "yes":
            return "frozen"
        return "inactive"


def replacement_unit(pid, expected=None):
    groups = Path(f"/proc/{pid}/cgroup").read_text().splitlines()
    units = [line.rsplit("/", 1)[-1] for line in groups]
    if expected:
        return expected in units
    return any(re.fullmatch(r"lucid-replacement-[0-9]+[.]service", unit) for unit in units)


def prepare(old):
    run("systemd-run", "--user", "--collect", "--unit=" + UNIT, "--property=ExitType=cgroup",
        "--setenv=LUCID_LOCK_RECOVERY=1", str(LAUNCHER), "-p", str(CONFIG))
    for _ in range(40):
        time.sleep(0.2)
        others = [pid for pid in instances() if pid != old]
        if len(others) != 1:
            continue
        pid = others[0]
        if not replacement_unit(pid, UNIT):
            return None
        if not re.search(r"^NoNewPrivs:\s+0$", Path(f"/proc/{pid}/status").read_text(), re.M):
            return None
        try:
            if ipc(pid, "recoveryState") == "ready":
                return pid
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
            continue
    return None


def discard():
    run("systemctl", "--user", "stop", UNIT)


def restore_enabled():
    value = run("hyprctl", "getoption", OPTION.replace(".", ":")).splitlines()[0]
    if value not in ("bool: true", "bool: false"):
        raise RuntimeError("Cannot read Hyprland lock recovery setting")
    return value == "bool: true"


def set_restore(enabled):
    run("hyprctl", "eval", f"hl.config({{ ['{OPTION}'] = {str(enabled).lower()} }})")
    if restore_enabled() != enabled:
        raise RuntimeError("Hyprland did not apply the lock recovery setting")


def transfer(old_fd, replacement):
    # A graceful shutdown can release the lock. On disconnect the compositor
    # retains it until the replacement acquires its own secure lock surfaces.
    signal.pidfd_send_signal(old_fd, signal.SIGKILL)
    select.select([old_fd], [], [], 2)
    time.sleep(0.3)
    acquire(replacement)


def acquire(pid):
    # A request can race the compositor processing the old client's exit.
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        try:
            ipc(pid, "lock")
            while time.monotonic() < deadline:
                time.sleep(0.2)
                status = ipc(pid, "recoveryState")
                if status == "secure":
                    return
                if status in ("ready", "unlocked"):
                    break
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
            time.sleep(0.3)
    raise RuntimeError("Lock not confirmed. Retry the recovery shortcut.")


@contextmanager
def allow_restore():
    previous = restore_enabled()
    try:
        if not previous:
            set_restore(True)
        yield
    finally:
        if not previous:
            set_restore(False)


def recover(old):
    status = state(old)
    # logind still reports locked after a disconnected locker. If the request
    # never reached its replacement, resume it without stopping a second shell.
    if status in ("ready", "unlocked") and replacement_unit(old):
        with allow_restore():
            acquire(old)
        return
    if status not in ("secure", "frozen", "acquiring"):
        return
    if status == "acquiring" and not replacement_unit(old):
        return
    committed = False
    fd = os.pidfd_open(old)
    try:
        replacement = prepare(old)
        if not replacement or state(old) != status:
            return
        if old not in instances() or ipc(replacement, "recoveryState") != "ready":
            return
        with allow_restore():
            committed = True
            transfer(fd, replacement)
    finally:
        os.close(fd)
        if not committed:
            discard()


if __name__ == "__main__":
    # A fixed transient unit serializes button presses and survives the old shell.
    if sys.argv[1:] == ["--worker"]:
        shells = instances()
        if len(shells) == 1:
            recover(shells[0])
    else:
        run("systemd-run", "--user", "--collect", "--unit=lucid-lock-recovery",
            str(Path(__file__).resolve()), "--worker")
