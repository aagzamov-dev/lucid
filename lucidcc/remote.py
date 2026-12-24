"""Lucid's opt-in, Kerio-only RDP listener and connection lifecycle."""

import argparse
import json
import os
from pathlib import Path
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import time

sys.dont_write_bytecode = True
import remote_display as display

UNIT = "lucid-remote-desktop.service"
RUNTIME = Path(os.environ["XDG_RUNTIME_DIR"]) / "lucid-remote-desktop"
STATUS = RUNTIME / "status.json"
BACKUP = RUNTIME / "layout.json"
CONNECTED = RUNTIME / "authenticated"
ENDED = RUNTIME / "disconnected"
PROFILES = {
    "performance": ("1920x1200", 30, 8_000_000, "1"),
    "balanced": ("2560x1600", 60, 18_000_000, "1.6"),
    "retina": (None, 60, 35_000_000, "2"),
}


def write_json(path, data):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data))
    temp.replace(path)


def kerio():
    try:
        devices = json.loads(subprocess.check_output(
            ["ip", "-j", "-4", "address", "show", "up", "dev", "kvnet"],
            stderr=subprocess.DEVNULL, timeout=3))
    except (OSError, subprocess.SubprocessError, ValueError):
        return ""
    return next((item["local"] for device in devices for item in device["addr_info"]
                 if item["scope"] == "global"), "")


def status():
    try:
        data = json.loads(STATUS.read_text())
    except FileNotFoundError:
        pass
    else:
        if Path(f"/proc/{data['pid']}").exists():
            return data
    address = kerio()
    external = shutil.which("pgrep") and subprocess.run(
        ["pgrep", "-x", "hypr-rdp"], stdout=subprocess.DEVNULL).returncode == 0
    return {"state": "off", "address": f"{address}:3389" if address else "",
            "external": bool(external)}


def server_command(options, port, output):
    resolution, fps, bitrate, scale = PROFILES[options.profile]
    # Ignore standalone settings, especially user hooks and alternate authentication.
    command = ["hypr-rdp", "--config", "/dev/null", "--auth-mode", "pam",
               "--bind", f"127.0.0.1:{port}", "--audio-mode", "off",
               "--keyboard-layout-policy", "compositor", "--file-transfer-mode", "off",
               "--fps", str(fps), "--bitrate", str(bitrate), "--h264-backend", "auto",
               "--on-session-start", shlex.join(["touch", str(CONNECTED)]),
               "--on-session-end", shlex.join(["touch", str(ENDED)])]
    if options.virtual:
        command.extend(["--scale", scale])
        if resolution:
            command.extend(["--resolution", resolution])
    else:
        command.extend(["--output", output])
    return command


def wallpaper(name):
    picture = Path.home() / ".cache/current_wallpaper"
    daemon = shutil.which("awww") or shutil.which("swww")
    if daemon and picture.is_file():
        image = picture.read_text().strip()
        if image and Path(image).is_file():
            subprocess.run([daemon, "img", image, "-o", name, "--transition-type", "none"],
                           timeout=4, check=False)


def recover():
    if BACKUP.exists():
        saved = json.loads(BACKUP.read_text())
        if saved["instance"] == os.environ["HYPRLAND_INSTANCE_SIGNATURE"]:
            display.restore(saved)
        BACKUP.unlink()


def restore_before_shutdown(server, report):
    if not BACKUP.exists():
        return
    report("restoring")
    while True:
        try:
            recover()
            return
        except RuntimeError as error:
            # Let the virtual output survive a slow wake or a temporarily
            # unplugged monitor. Retry before releasing its owning process.
            if server.poll() is not None or display.local_display_active():
                raise
            report("restoring", error=str(error))
            time.sleep(1)


def terminate(process):
    if process and process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=4)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def wait_for_server(server, port):
    for _ in range(100):
        if server.poll() is not None:
            break
        listeners = subprocess.check_output(
            ["ss", "-Hlnpt", f"sport = :{port}"], text=True, timeout=2)
        if f"pid={server.pid}," in listeners:
            return
        time.sleep(0.08)
    raise RuntimeError("hypr-rdp failed to start. Check the Remote Desktop service log.")


def handle_connection(client, options, report):
    # hypr-rdp creates its output at process startup. Start it on demand and
    # relay the existing TLS stream so Ready never leaves an extra desktop.
    saved = display.snapshot()
    saved["instance"] = os.environ["HYPRLAND_INSTANCE_SIGNATURE"]
    primary = next((m for m in saved["monitors"] if m.get("focused")), None)
    if not primary:
        raise RuntimeError("No focused display")
    with socket.socket() as reserve:
        reserve.bind(("127.0.0.1", 0))
        port = reserve.getsockname()[1]
    CONNECTED.unlink(missing_ok=True)
    ENDED.unlink(missing_ok=True)
    server = subprocess.Popen(server_command(options, port, primary["name"]))
    relay = None
    inhibitor = None
    active = False
    try:
        wait_for_server(server, port)
        relay = subprocess.Popen(["socat", "STDIO", f"TCP4:127.0.0.1:{port},nodelay"],
                                 stdin=client, stdout=client)
        while relay.poll() is None and server.poll() is None and not ENDED.exists():
            if not active and CONNECTED.exists():
                display.activate(saved, options.reduce_motion, options.virtual,
                                 options.disable_monitors, lambda data: write_json(BACKUP, data))
                active = True
                inhibitor = subprocess.Popen(["systemd-inhibit", "--what=idle", "--mode=block",
                                              "--why=Lucid Remote Desktop", "cat"],
                                             stdin=subprocess.PIPE, stdout=subprocess.DEVNULL)
                report("connected", reduced=options.reduce_motion)
                if options.virtual:
                    try:
                        wallpaper(saved["remote_output"])
                    except (OSError, subprocess.SubprocessError) as error:
                        print(f"Remote wallpaper unavailable: {error}", file=sys.stderr)
            time.sleep(0.2)
    finally:
        try:
            if inhibitor:
                inhibitor.stdin.close()
            restore_before_shutdown(server, report)
        finally:
            terminate(inhibitor)
            terminate(relay)
            terminate(server)


def serve(options):
    def shutdown(*_):
        raise SystemExit()

    signal.signal(signal.SIGTERM, shutdown)
    address = kerio()
    if not address:
        raise RuntimeError("Connect Kerio first")

    def report(state, **fields):
        write_json(STATUS, dict(state=state, managed=True, pid=os.getpid(),
                                address=f"{address}:3389", **fields))

    recover()
    with socket.socket() as listener:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, b"kvnet")
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        listener.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPIDLE, 20)
        listener.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPINTVL, 5)
        listener.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPCNT, 3)
        listener.setsockopt(socket.IPPROTO_TCP, socket.TCP_USER_TIMEOUT, 35000)
        listener.bind((address, 3389))
        listener.listen(1)
        listener.settimeout(5)
        report("ready")
        while True:
            try:
                client, _ = listener.accept()
            except TimeoutError:
                if kerio() != address:
                    raise RuntimeError("Kerio disconnected or changed address")
                continue
            with client:
                try:
                    client.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                    client.settimeout(5)
                    if not client.recv(1, socket.MSG_PEEK):
                        continue
                    client.setblocking(True)
                    handle_connection(client, options, report)
                    report("ready")
                except (OSError, RuntimeError, subprocess.SubprocessError) as error:
                    if BACKUP.exists():
                        recover()
                    report("ready", error=str(error))


def start():
    if status().get("external"):
        raise RuntimeError("Stop the manually started hypr-rdp server first")
    if not kerio():
        raise RuntimeError("Connect Kerio first")
    for tool in ("socat", "hypr-rdp", "hyprctl", "ss", "systemd-inhibit"):
        if not shutil.which(tool):
            raise RuntimeError(f"Remote Desktop requires {tool}")
    script = str(Path(__file__).resolve())
    RUNTIME.mkdir(mode=0o700, exist_ok=True)
    cleanup = shlex.join([sys.executable, script, "cleanup"])
    subprocess.run(["systemd-run", "--user", "--quiet", "--collect", "--unit", UNIT,
                    "--property=KillMode=mixed", "--property=TimeoutStopSec=30",
                    "--property=ExecStopPost=" + cleanup, "--property=PartOf=graphical-session.target",
                    "--setenv=HYPRLAND_INSTANCE_SIGNATURE", "--setenv=WAYLAND_DISPLAY",
                    sys.executable, script, "serve", *sys.argv[2:]], check=True)
    try:
        for _ in range(40):
            if STATUS.exists() and status().get("managed"):
                return
            time.sleep(0.1)
        raise RuntimeError("Could not start Remote Desktop. Check port 3389 and the service log.")
    except Exception:
        try:
            subprocess.run(["systemctl", "--user", "stop", UNIT], check=True)
        except subprocess.SubprocessError as error:
            raise RuntimeError("Remote Desktop startup failed and could not confirm the service stopped. Check the service log.") from error
        raise


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("status", "start", "stop", "serve", "cleanup"))
    parser.add_argument("--profile", choices=PROFILES, default="balanced")
    for flag in ("reduce-motion", "virtual", "disable-monitors"):
        parser.add_argument("--" + flag, action="store_true")
    options = parser.parse_args()
    if options.action == "status":
        print(json.dumps(status()))
    elif options.action == "start":
        start()
    elif options.action == "stop":
        subprocess.run(["systemctl", "--user", "stop", UNIT], check=True)
    elif options.action == "serve":
        serve(options)
    elif options.action == "cleanup":
        STATUS.unlink(missing_ok=True)
        recover()


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, OSError, subprocess.SubprocessError) as error:
        sys.exit(str(error))
