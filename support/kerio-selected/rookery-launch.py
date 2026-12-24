#!/usr/bin/python3
"""Route the normal Rookery launcher according to Lucid's Kerio settings."""

import json
import os
from pathlib import Path
import pwd
import subprocess


HELPER = "/usr/local/libexec/lucid-kerio-selected"
SESSION_ENV = (
    "DISPLAY", "WAYLAND_DISPLAY", "XAUTHORITY", "SSH_AUTH_SOCK", "LANG", "LC_ALL",
    "XDG_CURRENT_DESKTOP", "XDG_SESSION_TYPE", "XDG_CONFIG_HOME", "XDG_DATA_HOME",
    "XDG_CACHE_HOME",
)


def launch_command(prefs, service_state, ready, environment):
    try:
        apps = json.loads(prefs.get("kerioApps") or "null")
    except (ValueError, TypeError):
        apps = None
    app = next((item for item in apps if isinstance(item, dict) and item.get("id") == "rookery"),
               None) if isinstance(apps, list) else {"enabled": True}

    if app is not None and app.get("enabled") is not False:
        state = service_state()
        if state != "inactive":
            if state != "active" or not ready:
                raise ValueError("Selected VPN is unavailable. Check its status in the Kerio menu.")
            scope = "saved" if app.get("scope", "saved") == "saved" else "all"
            destinations = json.loads(prefs.get("kerioDestinations") or "[]")
            if scope == "saved" and (not isinstance(destinations, list) or not destinations):
                raise ValueError("Add a saved destination in the Kerio menu before opening Rookery.")
            session = {name: environment[name] for name in SESSION_ENV if environment.get(name)}
            return ["/usr/bin/pkexec", "--disable-internal-agent", HELPER, "launch", "rookery",
                    json.dumps(destinations), json.dumps(session), scope, "[]"]

    appimage = Path(environment["HOME"]) / ".local/opt/rookery/Rookery.AppImage"
    return ["/usr/bin/env", "APPIMAGE_EXTRACT_AND_RUN=1", str(appimage)]


def main():
    account = pwd.getpwuid(os.getuid())
    home = Path(account.pw_dir)
    prefs_file = home / ".config/quickshell/lucidprefs/prefs.json"
    unit = f"lucid-kerio-selected@{account.pw_name}.service"
    ready_file = Path(f"/run/lucid-kerio-selected-{account.pw_name}/ready")

    def service_state():
        result = subprocess.run(["/usr/bin/systemctl", "is-active", unit],
                                capture_output=True, text=True, timeout=5)
        return result.stdout.strip()

    try:
        prefs = json.loads(prefs_file.read_text()) if prefs_file.exists() else {}
        ready = ready_file.is_file() and ready_file.stat().st_size > 0
        command = launch_command(prefs, service_state, ready, {**os.environ, "HOME": str(home)})
        if command[0] == "/usr/bin/env":
            os.execv(command[0], command)
        result = subprocess.run(command)
        if result.returncode == 0:
            return 0
        message = "Rookery could not open through Selected VPN. Check authorization and the Kerio menu."
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        message = str(error)
    subprocess.run(["/usr/bin/notify-send", "Rookery", message], check=False)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
