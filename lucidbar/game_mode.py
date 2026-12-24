"""One serialized Game Mode transition. No daemon or game-side access required."""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

XWAYLAND = "org.freedesktop.xwayland"
LEXAR = Path("/mnt/games/Games")


def lexar_folder(pid, proc):
    # The outer window is a private Xwayland. Only trust a lexar-game ancestor,
    # not its generic class or the title supplied by a Windows application.
    for _ in range(8):
        if not isinstance(pid, int) or pid < 2:
            break
        directory = proc / str(pid)
        try:
            argv = (directory / "cmdline").read_bytes().rstrip(b"\0").decode().split("\0")
            if len(argv) >= 2 and Path(argv[-2]).name == "lexar-game":
                path = Path(argv[-1])
                if not path.is_absolute():
                    path = (directory / "cwd").readlink() / path
                if path.is_relative_to(LEXAR) and ".." not in path.parts:
                    relative = path.relative_to(LEXAR)
                    if len(relative.parts) >= 2 and path.suffix.lower() == ".exe":
                        return relative.parts[0].lower()
                return ""
            status = (directory / "status").read_text()
            pid = int(status.split("PPid:", 1)[1].split()[0])
        except (OSError, ValueError, IndexError):
            break
    return ""


def native_steam_game(pid, proc):
    if not isinstance(pid, int) or pid < 2:
        return False
    try:
        exe = (proc / str(pid) / "exe").readlink()
    except OSError:
        return False
    # Native games can keep their own Wayland app ID. Exclude shared runtimes.
    _, sep, relative = str(exe).partition("/steamapps/common/")
    folder = relative.partition("/")[0]
    return bool(sep and folder and not folder.startswith(("SteamLinuxRuntime", "Proton ", "Steamworks Shared")))


def match(window, targets, proc=Path("/proc")):
    classes = {str(window.get(k) or "").strip().lower() for k in ("class", "initialClass")}
    classes.discard("")
    nested = XWAYLAND in classes
    classes.discard(XWAYLAND)
    for rule in targets:
        if not rule.startswith("@") and rule in classes:
            return rule
    if "@stellar" in targets and classes.intersection({"sb.exe", "sb-win64-shipping.exe", "stellarblade.exe"}):
        return "@stellar"
    if nested:
        folder = lexar_folder(window.get("pid"), proc)
        if folder == "stellar blade" and "@stellar" in targets:
            return "@stellar"
        if folder and "@lexar:" + folder in targets:
            return "@lexar:" + folder
    if "@steam" in targets:
        if any(re.fullmatch(r"steam_app_[1-9][0-9]*", c) for c in classes):
            return "@steam"
        if native_steam_game(window.get("pid"), proc):
            return "@steam"
    return ""


def hyprctl(*args):
    result = subprocess.run(["hyprctl", *args], check=True, capture_output=True, text=True, timeout=3)
    if args[0] == "eval" and result.stdout.strip() != "ok":
        raise RuntimeError("Game Mode settings were rejected")
    return result.stdout


def apply(profile):
    # Only these internal profile strings reach Lua. Window and rule strings
    # never become commands, even when they contain shell or Lua syntax.
    policy = Path(__file__).with_suffix(".lua").read_text()
    hyprctl("eval", "local apply = (function()\n" + policy + "\nend)()\napply('" + profile + "')")


def update(action, targets, marker, session):
    active = marker.is_file() and marker.read_text().strip() in ("", session)
    if action == "off":
        apply("off")
        marker.unlink(missing_ok=True)
        return {"enabled": False}
    if action != "on" and not active:
        return {"enabled": False}
    if action == "status":
        return {"enabled": True}

    window = json.loads(hyprctl("-j", "activewindow"))
    target = match(window, targets)
    profile = "idle"
    if target:
        profile = "fullscreen" if window.get("fullscreen") in (2, 3) else "game"
    apply(profile)
    if not active:
        try:
            marker.write_text(session)
        except OSError:
            apply("off")
            raise
    return {"enabled": True, "focusedTarget": target, "prioritized": bool(target),
            "focusedTitle": str(window.get("title") or "")[:160] if target and str(window.get("class")).lower() != XWAYLAND else ""}


if __name__ == "__main__":
    try:
        runtime = Path(os.environ["XDG_RUNTIME_DIR"])
        state = update(sys.argv[1], json.loads(sys.argv[2]), runtime / "lucid-gamemode",
                       os.environ["HYPRLAND_INSTANCE_SIGNATURE"])
        print(json.dumps(state))
    except (OSError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError) as exc:
        print(f"Game Mode failed: {exc}", file=sys.stderr)
        sys.exit(1)
