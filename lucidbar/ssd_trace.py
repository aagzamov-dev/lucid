"""Build and run the fixed per-drive probe, interactively or through a private socket."""
from collections import Counter
from contextlib import suppress
import argparse
import hashlib
import json
import stat
import re
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import uuid

SOURCE = Path(__file__).resolve().parent
# Allow a 100,000-path burst while bounding memory for unusually long paths.
REPORT_MAX_FILES = 131_072
REPORT_MAX_TEXT_BYTES = 32 * 1024 * 1024


def device_filter(drive, btrfs=Path("/sys/fs/btrfs"), checks=None):
    devices = set(drive["devices"])
    for dev, namespace in drive["devices"].items():
        if checks is not None:
            checks[namespace / "wwid"] = (namespace / "wwid").read_text().strip()
            checks[namespace / "dev"] = dev
        for part in namespace.glob(namespace.name + "p*/dev"):
            number = part.read_text().strip()
            devices.add(number)
            if checks is not None:
                checks[part] = number
    tests = []
    for device in sorted(devices):
        major, minor = map(int, device.split(":"))
        tests.append(f"dev == {(major << 20) | minor}u")
    # Btrfs uses anonymous superblock device IDs. Match the filesystem UUID.
    for fs in btrfs.glob("*-*-*-*-*"):
        members = {p: p.read_text().strip() for p in fs.glob("devices/*/dev")}
        if not members or not set(members.values()) <= devices:
            continue
        if checks is not None:
            checks.update(members)
            checks[fs / "devices"] = len(members)
        raw = uuid.UUID(fs.name).bytes
        words = [int.from_bytes(raw[i:i+4], sys.byteorder) for i in range(0, 16, 4)]
        tests.append("(" + " && ".join(f"uuid[{i}] == {word:#010x}u" for i, word in enumerate(words)) + ")")
    if not tests:
        raise ValueError("Drive disconnected")
    return " || ".join(tests)


def build(work, expression, checks=None):
    def compile_tool(args):
        subprocess.run(args, check=True, cwd=work, timeout=20, capture_output=True)

    compile_tool(["/usr/bin/clang", "-g", "-O2", "-target", "bpf", "-c",
                  "-DDRIVE_FILTER=" + expression, SOURCE / "ssd_trace.bpf.c", "-o", "probe.o"])
    data = (work / "probe.o").read_bytes()
    (work / "probe.h").write_text("static const unsigned char probe[] = {" +
                                  ",".join(map(str, data)) + "};")
    # Embed the same sysfs membership snapshot that produced the probe filter.
    with (work / "probe.h").open("a") as header:
        header.write("\nstatic const struct drive_check drive_checks[] = {\n")
        for path, expected in (checks or {}).items():
            value = "NULL" if isinstance(expected, int) else json.dumps(expected)
            count = expected if isinstance(expected, int) else 0
            header.write(f"    {{{json.dumps(str(path))}, {value}, {count}}},\n")
        header.write("    {NULL, NULL, 0}\n};\n")
    tool = work / "lucid-ssd-trace"
    compile_tool(["/usr/bin/gcc", "-O2", "-Wall", "-Wextra", "-I", work,
                  SOURCE / "ssd_trace.c", "-lbpf", "-o", tool])
    return tool


def reports(lines, limit=100, *, cumulative=False):
    files = Counter()
    stats = {}
    text_bytes = 0
    dropped = 0
    for line in lines:
        if line.strip() == "ready":
            yield {"elapsed": 0, "files": [], "lost": 0}
        elif line.startswith("stats "):
            stats = {k: int(v) for k, v in (part.split("=", 1) for part in line.split()[1:])}
        elif line.startswith("end "):
            _, elapsed, lost = line.split()
            diagnostics = stats | {"report_dropped": dropped} if dropped else stats
            rows = files.items() if limit is None else files.most_common(limit)
            yield {"elapsed": int(elapsed), "lost": int(lost) + dropped,
                   "total": len(files), "stats": diagnostics,
                   "files": [{"pid": pid, "name": name, "path": path, "written": amount}
                             for (pid, name, path), amount in rows]}
            # Older one-shot probes resend cumulative snapshots. The updated
            # probe sends each drained row once, like the history stream.
            if not (cumulative and stats.get("incremental")):
                files.clear()
                text_bytes = 0
        else:
            pid, count, name, path = line.strip().split(" ")
            name = bytes.fromhex(name).decode(errors="replace")
            path = bytes.fromhex(path).decode(errors="replace")
            key = (int(pid), name, path)
            if key not in files:
                size = sys.getsizeof(name) + sys.getsizeof(path)
                if len(files) >= REPORT_MAX_FILES or text_bytes + size > REPORT_MAX_TEXT_BYTES:
                    # This wire row already combines one or more write events.
                    dropped += 1
                    continue
                text_bytes += size
            files[key] += int(count)


def helper_path(drive, expression=None, version="v2:"):
    # Reinstall after a drive or partition mapping changes. No path input from QML.
    identity = version + drive["id"] + ":" + (expression or device_filter(drive))
    tag = hashlib.sha256(identity.encode()).hexdigest()[:24]
    return Path("/usr/local/libexec") / ("lucid-ssd-trace-" + tag)


def trusted(tool):
    try:
        for path in [tool, *tool.parents]:
            info = path.lstat()
            if info.st_uid != 0 or info.st_mode & 0o022:
                return False
            if path == tool:
                if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o6000:
                    return False
            elif not stat.S_ISDIR(info.st_mode):
                return False
        return True
    except OSError:
        return False


def socket_name(tool, uid):
    return f"{tool.name}-{uid}"


def mapping_checks(drive):
    checks = []
    for namespace in drive["devices"].values():
        files = [namespace / "wwid", namespace / "dev", *sorted(namespace.glob(namespace.name + "p*/dev"))]
        for path in files:
            value = path.read_text().strip()
            if not re.fullmatch(r"[A-Za-z0-9.:_-]+", value) or not re.fullmatch(r"[/A-Za-z0-9._-]+", str(path)):
                raise ValueError("Cannot verify NVMe namespace identity")
            checks.append(f"ExecCondition=/usr/bin/grep -Fxq -- {value} {path}\n")
    return "".join(checks)


def units(tool, uid, checks=""):
    # All paths are fixed by the installer. No commands or file descriptors
    # supplied by the connecting client are executed by the helper.
    name = socket_name(tool, uid)
    sock = f"""[Unit]
Description=Lucid private SSD activity socket

[Socket]
ListenStream=/run/{name}.sock
Accept=yes
SocketUser={uid}
SocketMode=0600
MaxConnections=1
RemoveOnStop=yes

[Install]
WantedBy=sockets.target
"""
    service = f"""[Unit]
Description=Lucid SSD kernel events

[Service]
{checks}ExecStart={tool} --stream
StandardInput=socket
StandardOutput=socket
StandardError=journal
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=read-only
RestrictAddressFamilies=AF_UNIX
UMask=0077
"""
    return sock, service


def install(drives, background=False):
    if not drives or os.geteuid() == 0:
        sys.exit("Run setup as your regular user with the NVMe drives connected.")
    checks = mapping_checks(drives[0]) if background else ""
    images = []
    for drive in drives:
        with tempfile.TemporaryDirectory() as folder:
            mapping = {}
            expression = device_filter(drive, checks=mapping)
            tool = build(Path(folder), expression, mapping)
            subprocess.run([tool, "--check"], check=True)
            target = helper_path(drive, expression)
            images.append((target, tool.read_bytes()))

    def put(path, mode, data):
        print(f"Installing {path}", flush=True)
        subprocess.run(["/usr/bin/sudo", "/usr/bin/install", "-D", "-o", "root", "-g", "root",
                        "-m", mode, "/dev/stdin", path], input=data, check=True)

    for target, data in images:
        put(target, "0755", data)
        if background:
            name = socket_name(target, os.getuid())
            sock, service = units(target, os.getuid(), checks)
            put(f"/etc/systemd/system/{name}@.service", "0644", service.encode())
            put(f"/etc/systemd/system/{name}.socket", "0644", sock.encode())
            subprocess.run(["/usr/bin/sudo", "/usr/bin/systemctl", "daemon-reload"], check=True)
            subprocess.run(["/usr/bin/sudo", "/usr/bin/systemctl", "enable", "--now", name + ".socket"], check=True)
    print("Setup complete.")


def capture(tool):
    if not trusted(tool):
        return 3
    process = subprocess.Popen(["/usr/bin/pkexec", tool], stdout=subprocess.PIPE,
                               text=True)
    try:
        for report in reports(process.stdout, cumulative=True):
            print(json.dumps(report, separators=(",", ":")), flush=True)
        return process.wait()
    finally:
        process.stdout.close()
        # Cancel pending authorization. Once elevated the helper independently
        # checks for a closed pipe before loading and throughout the trace.
        if process.poll() is None:
            with suppress(ProcessLookupError, PermissionError):
                process.terminate()


def main():
    import ssd_monitor
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("drive_id", nargs="?")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--install", action="store_true")
    mode.add_argument("--install-history", action="store_true",
                      help="Enable ongoing recording of file paths and process names on one drive")
    args = parser.parse_args()
    drives = ssd_monitor.discover()
    if args.install:
        install(drives)
        return 0
    drive = next((d for d in drives if d["id"] == args.drive_id), None)
    if not drive:
        return 2
    if args.install_history:
        print("Enable file history for", drive["model"], "including all users on this drive.", flush=True)
        install([drive], background=True)
        subprocess.run(["/usr/bin/systemctl", "--user", "try-restart", "lucid-ssd-monitor.service"], check=True)
        return 0
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    tool = helper_path(drive)
    # Keep existing one-shot helpers on drives without a history upgrade.
    return capture(tool if tool.exists() else helper_path(drive, version=""))


if __name__ == "__main__":
    sys.exit(main())
