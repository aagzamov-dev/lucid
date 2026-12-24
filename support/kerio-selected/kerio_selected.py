#!/usr/bin/python3
"""Run Kerio and selected desktop apps in a dedicated network namespace."""
import contextlib
import fcntl
import ipaddress
import json
import os
from pathlib import Path
import pwd
import re
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import time

IP = "/usr/bin/ip"
BWRAP = "/usr/bin/bwrap"
SETPRIV = "/usr/bin/setpriv"
CLIENT = "/usr/lib/kerio-control-vpnclient/kvpncsvc"
HELPER = "/usr/local/libexec/lucid-kerio-selected"
DNS_UID = 65534
APP_ENV = ("DISPLAY", "WAYLAND_DISPLAY", "XAUTHORITY", "SSH_AUTH_SOCK", "LANG", "LC_ALL",
           "XDG_CURRENT_DESKTOP", "XDG_SESSION_TYPE", "XDG_CONFIG_HOME", "XDG_DATA_HOME",
           "XDG_CACHE_HOME", "KITTY_CONFIG_DIRECTORY")


def destination_policy(entries, resolve):
    if not isinstance(entries, list) or not entries:
        raise ValueError("Save at least one VPN destination first.")
    allowed = set()
    hosts = ["127.0.0.1 localhost", "::1 localhost"]
    for entry in entries:
        if not isinstance(entry, str) or "%" in entry:
            raise ValueError("Invalid VPN destination.")
        try:
            allowed.add(ipaddress.ip_address(entry))
            continue
        except ValueError:
            pass
        name = entry.lower().removesuffix(".")
        if len(name) > 253 or not all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", part)
                                      for part in name.split(".")):
            raise ValueError("Invalid VPN hostname.")
        addresses = {ipaddress.ip_address(value) for value in resolve(name) if "%" not in value}
        if not addresses:
            raise ValueError(f"Kerio DNS did not resolve {name}.")
        allowed.update(addresses)
        hosts.extend(f"{address} {name}" for address in sorted(addresses, key=str))
    return allowed, "\n".join(hosts) + "\n"


def initial_rules(uid):
    return f"""
table inet lucid_selected {{
    set targets4 {{ type ipv4_addr; }}
    set targets6 {{ type ipv6_addr; }}
    set resolvers4 {{ type ipv4_addr; }}
    set resolvers6 {{ type ipv6_addr; }}
    chain output {{
        type filter hook output priority filter; policy drop;
        oifname "lo" accept
        meta skuid 0 accept
        meta skuid {DNS_UID} oifname "kvnet" meta l4proto {{ udp, tcp }} th dport 53 ip daddr @resolvers4 accept
        meta skuid {DNS_UID} oifname "kvnet" meta l4proto {{ udp, tcp }} th dport 53 ip6 daddr @resolvers6 accept
        meta skuid {uid} oifname "kvnet" ip daddr @targets4 accept
        meta skuid {uid} oifname "kvnet" ip6 daddr @targets6 accept
    }}
    chain forward {{
        type filter hook forward priority filter; policy drop;
        iifname "lucid-apps" oifname "kvnet" accept
        iifname "kvnet" oifname "lucid-apps" ct state established,related accept
    }}
    chain tunnel_nat {{
        type nat hook postrouting priority srcnat; policy accept;
        iifname "lucid-apps" oifname "kvnet" masquerade
    }}
}}
"""


def replace_set(prefix, values):
    lines = []
    for family in (4, 6):
        name = f"inet lucid_selected {prefix}{family}"
        lines.append(f"flush set {name}")
        members = ", ".join(sorted(str(value) for value in values if value.version == family))
        if members:
            lines.append(f"add element {name} {{ {members} }}")
    return "\n".join(lines) + "\n"


def namespace(account, apps=False):
    suffix = "-apps" if apps else ""
    return f"lucid-kerio-{account.pw_uid}{suffix}"


def runtime(account):
    return Path(f"/run/lucid-kerio-selected-{account.pw_name}")


def inside(account, *args, apps=False):
    # nsenter joins only networking. ip netns exec also overlays /etc/netns files.
    return ["/usr/bin/nsenter", f"--net=/run/netns/{namespace(account, apps)}", "--", *args]


def connect_app_namespace(account):
    """Give all-traffic apps one link into the VPN namespace, with no host link."""
    target = namespace(account, apps=True)

    def ip(*args, apps=False):
        subprocess.run(inside(account, IP, *args, apps=apps), check=True, timeout=8)

    ip("link", "add", "lucid-apps", "type", "veth", "peer", "name", "vpn0", "netns", target)
    ip("link", "set", "lucid-apps", "up")
    ip("link", "set", "vpn0", "up", apps=True)
    ip("link", "set", "lo", "up", apps=True)
    for family, gateway, client, prefix in (
        ("-4", "198.19.255.1", "198.19.255.2", "30"),
        ("-6", "fd7e:4c75:6369:6400::1", "fd7e:4c75:6369:6400::2", "64"),
    ):
        flags = ("nodad",) if family == "-6" else ()
        ip(family, "address", "add", f"{gateway}/{prefix}", "dev", "lucid-apps", *flags)
        ip(family, "address", "add", f"{client}/{prefix}", "dev", "vpn0", *flags, apps=True)
        ip(family, "route", "add", "default", "via", gateway, "dev", "vpn0", apps=True)
    subprocess.run(inside(account, "/usr/bin/sysctl", "-qw", "net.ipv4.ip_forward=1",
                          "net.ipv6.conf.all.forwarding=1"), check=True, timeout=8)


def nft(account, rules):
    subprocess.run(inside(account, "/usr/bin/nft", "-f", "-"), input=rules, text=True,
                   check=True, timeout=8)


def tunnel_address(account):
    result = subprocess.run(inside(account, IP, "-j", "address", "show", "dev", "kvnet"),
                            capture_output=True, text=True, timeout=4)
    if result.returncode:
        return ""
    return next((address["local"] for device in json.loads(result.stdout)
                 for address in device.get("addr_info", []) if address.get("scope") == "global"), "")


def tunnel_carries_internet(account):
    # Check the route a forwarded app packet would take on either half of
    # IPv4. Kerio may represent full IPv4 routing as two /1 routes.
    routes = subprocess.run(inside(account, IP, "-j", "-4", "route", "show", "table", "main", "dev", "kvnet"),
                            capture_output=True, text=True, timeout=4)
    if routes.returncode:
        return False
    destinations = {route.get("dst") for route in json.loads(routes.stdout)
                    if route.get("type", "unicast") == "unicast"}
    if "default" not in destinations and not {"0.0.0.0/1", "128.0.0.0/1"}.issubset(destinations):
        return False
    for example in ("1.1.1.1", "208.67.222.222"):
        result = subprocess.run(inside(account, IP, "-j", "-4", "route", "get", example,
                                      "from", "198.19.255.2", "iif", "lucid-apps"),
                                capture_output=True, text=True, timeout=4)
        if result.returncode or not any(route.get("dev") == "kvnet"
                                        for route in json.loads(result.stdout)):
            return False
    return True


def stop_child(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def serve(account):
    state = runtime(account)
    private = state / "private"
    private.mkdir(mode=0o700)
    for name in ("upper", "work"):
        (private / name).mkdir(mode=0o700)

    full = subprocess.run(["/usr/bin/systemctl", "is-active", "--quiet", "kvpnc.service"], timeout=5)
    if full.returncode == 0:
        raise ValueError("Disconnect Full VPN before starting Selected VPN.")

    subprocess.run([IP, "netns", "add", namespace(account)], check=True, timeout=8)
    ready = state / "ready"
    app_namespace_created = False
    try:
        subprocess.run(inside(account, IP, "link", "set", "lo", "up"), check=True, timeout=5)
        nft(account, initial_rules(account.pw_uid))
        subprocess.run([IP, "netns", "add", namespace(account, apps=True)], check=True, timeout=8)
        app_namespace_created = True
        connect_app_namespace(account)
        with contextlib.ExitStack() as cleanup:
            # The parent side opens ordinary outbound sockets. No host routes or
            # forwarding rules are needed for Kerio's isolated uplink.
            slirp = subprocess.Popen(["/usr/bin/slirp4netns", "--configure", "--disable-host-loopback",
                                      "--netns-type=path", f"/run/netns/{namespace(account)}", "tap0"])
            cleanup.callback(stop_child, slirp)
            for _ in range(50):
                if slirp.poll() is not None:
                    raise ValueError("The isolated VPN uplink exited.")
                route = subprocess.run(inside(account, IP, "route", "show", "default", "dev", "tap0"),
                                       capture_output=True, timeout=3)
                if route.stdout:
                    break
                time.sleep(0.2)
            else:
                raise ValueError("The isolated VPN uplink did not come up.")

            daemon = subprocess.Popen(inside(account, BWRAP, "--ro-bind", "/", "/",
                "--overlay-src", "/etc", "--overlay", str(private / "upper"), str(private / "work"), "/etc",
                "--tmpfs", "/var/lib/kerio-control-vpn", "--tmpfs", "/var/log/kerio-kvc",
                "--tmpfs", "/run", "--tmpfs", "/tmp", "--tmpfs", "/var/tmp",
                "--dev", "/dev", "--dev-bind-try", "/dev/net/tun", "/dev/net/tun", "--unshare-pid",
                "--proc", "/proc", "--die-with-parent", "--cap-add", "CAP_NET_ADMIN",
                "--cap-add", "CAP_NET_RAW", "--cap-add", "CAP_DAC_OVERRIDE",
                HELPER, "daemon"))
            cleanup.callback(stop_child, daemon)
            previous = ""
            while daemon.poll() is None and slirp.poll() is None:
                address = tunnel_address(account)
                if address != previous:
                    if address:
                        pending = state / "ready.new"
                        pending.write_text(address + "\n")
                        pending.replace(ready)
                    else:
                        ready.unlink(missing_ok=True)
                    previous = address
                time.sleep(1)
            raise ValueError("The isolated Kerio client or uplink exited.")
    finally:
        ready.unlink(missing_ok=True)
        if app_namespace_created:
            subprocess.run([IP, "netns", "delete", namespace(account, apps=True)], check=False, timeout=8)
        subprocess.run([IP, "netns", "delete", namespace(account)], check=False, timeout=8)


def daemon():
    resolver = Path("/etc/resolv.conf")
    resolver.unlink(missing_ok=True)
    resolver.write_text("nameserver 10.0.2.3\n")
    nsswitch = Path("/etc/nsswitch.conf")
    nsswitch.unlink(missing_ok=True)
    nsswitch.write_text("passwd: files\ngroup: files\nhosts: files dns\n")
    Path("/var/lib/kerio-control-vpn/logs").symlink_to("/var/log/kerio-kvc")
    subprocess.run([CLIENT, "/var/lib/kerio-control-vpn"], check=True, timeout=15)
    mac = ""
    while any(proc.name == "exe" and os.path.realpath(proc) == CLIENT
              for proc in Path("/proc").glob("[0-9]*/exe")):
        # Keep the installed client's negotiated link-layer address inside this
        # namespace, without calling the vendor wrapper's global killall.
        debug = Path("/var/log/kerio-kvc/debug.log")
        if debug.is_file() and not mac:
            with debug.open("rb") as log:
                log.seek(max(0, debug.stat().st_size - 32768))
                matches = re.findall(
                    rb"\bMAC\b[^\r\n]*?((?:[0-9a-fA-F]{2}[:-]){5}[0-9a-fA-F]{2})", log.read())
            if matches:
                candidate = matches[-1].decode().replace("-", ":")
                result = subprocess.run([IP, "link", "set", "dev", "kvnet", "address", candidate],
                                        capture_output=True, timeout=3)
                if result.returncode == 0:
                    mac = candidate
        time.sleep(1)
    raise ValueError("Kerio stopped before the selected session ended.")


def drop_privileges(uid, gid, groups):
    return [SETPRIV, "--reuid", str(uid), "--regid", str(gid), groups,
            "--no-new-privs", "--inh-caps=-all", "--ambient-caps=-all", "--bounding-set=-all"]


def vpn_dns(account):
    path = runtime(account) / "private/upper/resolv.conf"
    try:
        lines = path.read_text().splitlines()
    except FileNotFoundError:
        return set(), []
    servers = set()
    suffixes = []
    for line in lines:
        directive, _, values = line.partition(" ")
        if directive == "nameserver":
            with contextlib.suppress(ValueError):
                server = ipaddress.ip_address(values.strip())
                if "%" not in str(server) and str(server) != "10.0.2.3" and not server.is_loopback:
                    servers.add(server)
        elif directive in ("search", "domain"):
            suffixes = [suffix for suffix in values.split() if re.fullmatch(r"[a-zA-Z0-9.-]+", suffix)]
    return servers, suffixes


def lookup(account, name, servers, suffixes, deadline):
    for query in [name, *(f"{name}.{suffix}" for suffix in suffixes if "." not in name)]:
        addresses = []
        for server in sorted(servers, key=str):
            for record in ("A", "AAAA"):
                if time.monotonic() >= deadline:
                    raise ValueError("Kerio DNS took too long to resolve the saved destinations.")
                command = inside(account, *drop_privileges(DNS_UID, DNS_UID, "--clear-groups"),
                                 "/usr/bin/dig", "-r", "+time=1", "+tries=1", "+short",
                                 f"@{server}", f"{query.rstrip('.')}.", record)
                output = subprocess.run(command, capture_output=True, text=True, timeout=3)
                for line in output.stdout.splitlines():
                    with contextlib.suppress(ValueError):
                        if "%" not in line:
                            addresses.append(str(ipaddress.ip_address(line)))
            if addresses:
                return addresses
    return []


def uses_desktop_keyring(app, argv):
    return app == "rookery" and not argv


def app_command(account, app, env, argv, scope):
    if not isinstance(env, dict) or not all(isinstance(value, str) and "\0" not in value
                                            for value in env.values()):
        raise ValueError("Invalid desktop session.")
    state = runtime(account)
    keyring = uses_desktop_keyring(app, argv)
    if not argv:
        if app == "kitty":
            argv = ["/usr/bin/kitty"]
        elif app == "rookery":
            argv = [str(Path(account.pw_dir) / ".local/opt/rookery/Rookery.AppImage")]
        else:
            raise ValueError("This app has no launch command.")
    if not isinstance(argv, list) or not all(isinstance(arg, str) and "\0" not in arg for arg in argv) or not argv[0]:
        raise ValueError("Invalid app launch command.")
    ui_env = {key: env[key] for key in APP_ENV if env.get(key)}
    user_runtime = f"/run/user/{account.pw_uid}"
    wayland = ui_env.get("WAYLAND_DISPLAY")
    if wayland and not wayland.startswith("/"):
        ui_env["WAYLAND_DISPLAY"] = f"{user_runtime}/{wayland}"
    app_runtime = state / f"app-runtime-{scope}"
    if not app_runtime.exists():
        app_runtime.mkdir(mode=0o700)
        os.chown(app_runtime, account.pw_uid, account.pw_gid)
    ui_env.update(HOME=account.pw_dir, USER=account.pw_name, LOGNAME=account.pw_name,
                  PATH="/usr/local/libexec/lucid-kerio-bin:/usr/local/bin:/usr/bin",
                  XDG_RUNTIME_DIR=str(app_runtime))
    if app.removesuffix(".desktop") == "rookery":
        ui_env["APPIMAGE_EXTRACT_AND_RUN"] = "1"
    browser = app.removesuffix(".desktop").lower()
    if browser in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser"):
        profile = Path(account.pw_dir) / ".local" / "share" / "lucid" / f"vpn-{browser}-{scope}"
        argv = [argv[0], f"--user-data-dir={profile}", *(
            arg for arg in argv[1:] if not arg.startswith("--user-data-dir")
        )]
    elif browser in ("firefox", "org.mozilla.firefox"):
        profile = Path(account.pw_dir) / ".local" / "share" / "lucid" / f"vpn-firefox-{scope}"
        # Runs after setpriv and creates the browser profile as the desktop user.
        argv = ["/usr/local/libexec/lucid-kerio-bin/firefox-profile", str(profile), *argv]
    return (argv if keyring else ["/usr/bin/dbus-run-session", "--", *argv]), ui_env


def desktop_socket_fd(runtime_dir, relative, uid, regular):
    """Pin the exact owned socket or X11 token, without following symlinks."""
    with contextlib.ExitStack() as directories:
        flags = os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC
        parent = os.open(runtime_dir, flags | os.O_DIRECTORY)
        directories.callback(os.close, parent)
        for part in relative.parts[:-1]:
            parent = os.open(part, flags | os.O_DIRECTORY, dir_fd=parent)
            directories.callback(os.close, parent)
        fd = os.open(relative.name, flags, dir_fd=parent)
        info = os.fstat(fd)
        if info.st_uid != uid or not (stat.S_ISREG(info.st_mode) if regular else stat.S_ISSOCK(info.st_mode)):
            os.close(fd)
            raise ValueError("Unexpected desktop session file.")
        return fd


def desktop_runtime_mounts(account, env, files):
    args = ["--tmpfs", "/run", "--bind", env["XDG_RUNTIME_DIR"], env["XDG_RUNTIME_DIR"]]
    fds = []
    user_runtime = Path(f"/run/user/{account.pw_uid}")
    for key in ("WAYLAND_DISPLAY", "SSH_AUTH_SOCK", "XAUTHORITY"):
        value = env.get(key)
        if not value:
            continue
        path = Path(value)
        if not path.is_relative_to(user_runtime) or ".." in path.parts or path == user_runtime:
            continue
        relative = path.relative_to(user_runtime)
        if key == "WAYLAND_DISPLAY" and not re.fullmatch(r"wayland-[0-9]+", str(relative)):
            continue
        if key == "SSH_AUTH_SOCK" and str(relative) not in (
            "ssh-agent.socket", "ssh/socket", "keyring/ssh", "gnupg/S.gpg-agent.ssh", "gcr/ssh"
        ):
            continue
        with contextlib.suppress(OSError, ValueError):
            fd = desktop_socket_fd(user_runtime, relative, account.pw_uid, key == "XAUTHORITY")
            files.callback(os.close, fd)
            fds.append(fd)
            args.extend(["--ro-bind-fd", str(fd), value])
    return args, fds


def keyring_proxy_command(account, path, ready_fd):
    return [*drop_privileges(account.pw_uid, account.pw_gid, "--init-groups"),
            "/usr/bin/xdg-dbus-proxy", f"--fd={ready_fd}",
            f"unix:path=/run/user/{account.pw_uid}/bus", str(path),
            "--filter", "--talk=org.freedesktop.secrets"]


@contextlib.contextmanager
def rookery_keyring_socket(account):
    with tempfile.TemporaryDirectory(prefix="rookery-", dir=runtime(account)) as directory:
        directory = Path(directory)
        os.chown(directory, account.pw_uid, account.pw_gid)
        path = directory / "keyring"
        parent, child = socket.socketpair()
        with parent, child:
            proxy = subprocess.Popen(keyring_proxy_command(account, path, child.fileno()),
                                     pass_fds=(child.fileno(),))
            child.close()
            try:
                parent.settimeout(5)
                try:
                    ready = parent.recv(1)
                except TimeoutError as error:
                    raise ValueError("The Rookery keyring connection did not become ready.") from error
                if not ready:
                    raise ValueError("Could not start the Rookery keyring connection.")
                fd = desktop_socket_fd(directory, Path(path.name), account.pw_uid, False)
                try:
                    yield fd
                finally:
                    os.close(fd)
            finally:
                stop_child(proxy)


def launch(account, app, entries, env, scope="saved", argv=None):
    state = runtime(account)
    if not (state / "ready").is_file() or not tunnel_address(account):
        raise ValueError("Connect Selected VPN before launching an app.")
    if scope not in ("all", "saved"):
        raise ValueError("Invalid app routing mode.")
    if scope == "all" and not tunnel_carries_internet(account):
        raise ValueError("Kerio is not routing public internet traffic. Use saved destinations for this app.")

    with contextlib.ExitStack() as session:
        with (state / "private/launch.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            commands, child_env = app_command(account, app, env, argv, scope)
            servers, suffixes = vpn_dns(account)
            resolver = "nameserver 127.0.0.1\n"
            hosts = "127.0.0.1 localhost\n::1 localhost\n"
            if scope == "saved":
                deadline = time.monotonic() + 20
                nft(account, replace_set("resolvers", servers))
                try:
                    destinations, hosts = destination_policy(
                        entries, lambda name: lookup(account, name, servers, suffixes, deadline))
                finally:
                    nft(account, replace_set("resolvers", set()))
                nft(account, replace_set("targets", destinations))
            elif servers:
                resolver = "".join(f"nameserver {server}\n" for server in sorted(servers, key=str))
            else:
                raise ValueError("Kerio did not provide DNS for all-traffic apps.")

            # The child resolver uses the already-approved addresses. App DNS packets
            # cannot fall back to the host resolver or the isolated uplink.
            with contextlib.ExitStack() as files:
                def data_file(name, contents):
                    fd = os.memfd_create(name)
                    files.callback(os.close, fd)
                    os.write(fd, contents.encode())
                    os.lseek(fd, 0, os.SEEK_SET)
                    return fd

                hosts_fd = data_file("hosts", hosts)
                nss_fd = data_file("nsswitch", "passwd: files\ngroup: files\nhosts: files"
                                   + (" dns\n" if scope == "all" else "\n"))
                resolv_fd = data_file("resolv", resolver)
                desktop_mounts, desktop_fds = desktop_runtime_mounts(account, child_env, files)
                if uses_desktop_keyring(app, argv):
                    bus_path = "/run/rookery-keyring-bus"
                    bus_fd = session.enter_context(rookery_keyring_socket(account))
                    desktop_fds.append(bus_fd)
                    desktop_mounts.extend(["--ro-bind-fd", str(bus_fd), bus_path])
                    child_env["DBUS_SESSION_BUS_ADDRESS"] = f"unix:path={bus_path}"
                command = inside(account, BWRAP, "--bind", "/", "/",
                                 *desktop_mounts,
                                 "--dev", "/dev", "--dev-bind-try", "/dev/dri", "/dev/dri",
                                 "--perms", "1777", "--tmpfs", "/tmp", "--perms", "1777", "--tmpfs", "/var/tmp",
                                 "--ro-bind-try", "/tmp/.X11-unix", "/tmp/.X11-unix",
                                 "--unshare-pid", "--proc", "/proc",
                                 "--perms", "0644", "--ro-bind-data", str(hosts_fd), "/etc/hosts",
                                 "--perms", "0644", "--ro-bind-data", str(nss_fd), "/etc/nsswitch.conf",
                                 "--perms", "0644", "--ro-bind-data", str(resolv_fd), "/etc/resolv.conf",
                                 "--cap-add", "CAP_SETUID", "--cap-add", "CAP_SETGID",
                                 "--cap-add", "CAP_SETPCAP", "--chdir", account.pw_dir,
                                 *drop_privileges(account.pw_uid, account.pw_gid, "--init-groups"), *commands,
                                 apps=scope == "all")
                app_process = subprocess.Popen(command, env=child_env,
                                              pass_fds=(hosts_fd, nss_fd, resolv_fd, *desktop_fds))
        return app_process.wait()


def main(args):
    if os.geteuid() != 0:
        raise ValueError("Selected VPN requires system authorization.")
    action, *values = args
    if action == "launch":
        app, destinations, env, *options = values
        account = pwd.getpwuid(int(os.environ["PKEXEC_UID"]))
        if account.pw_uid <= 0 or account.pw_uid == DNS_UID:
            raise ValueError("Selected VPN requires a desktop user.")
        scope, argv = options if options else ("saved", "[]")
        return launch(account, app, json.loads(destinations), json.loads(env), scope, json.loads(argv))
    if action == "serve" and "PKEXEC_UID" not in os.environ:
        account = pwd.getpwnam(values[0])
        if account.pw_uid <= 0 or account.pw_uid == DNS_UID:
            raise ValueError("Selected VPN requires a desktop user.")
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
        serve(account)
    elif action == "daemon" and "PKEXEC_UID" not in os.environ:
        daemon()
    else:
        raise ValueError("Unsupported Selected VPN operation.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except ValueError as error:
        sys.exit(str(error))
    except (OSError, KeyError, subprocess.SubprocessError):
        sys.exit("Could not run the isolated Kerio session. Check the service journal.")
