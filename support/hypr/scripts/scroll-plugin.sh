#!/usr/bin/env bash
# Build locally against the installed Hyprland headers. On login, refresh an
# existing build only when the source or compositor ABI has changed.
set -euo pipefail
# Installed as scroll-plugin.sh and minimize-plugin.sh, each with its own opt-in.
case "${0##*/}" in
    scroll-plugin.sh) kind=scroll ;;
    minimize-plugin.sh) kind=minimize ;;
    *) exit 2 ;;
esac
dir="${XDG_DATA_HOME:-$HOME/.local/share}/lucid/plugins"
so="$dir/lucid-$kind.so"
src="$(dirname "$0")/$kind-plugin.cpp"
case "${1:-}" in
    install) mkdir -p "$dir" ;;
    ensure) [[ -f "$so" ]] || exit 0 ;;
    *) echo "usage: $kind-plugin.sh install|ensure" >&2; exit 2 ;;
esac

exec 9>"$dir/.$kind.lock"
flock 9
header="$(pkg-config --variable=prefix hyprland)/hyprland/src/version.h"
digest=$(cat "$src" "$header" | sha256sum)
digest=${digest%% *}
build="$dir/lucid-$kind-$digest.so"
if [[ ! -f "$build" ]]; then
    tmp=$(mktemp "$dir/.$kind.XXXXXX")
    trap 'rm -f "$tmp"' EXIT
    g++ -std=c++23 -O2 -shared -fPIC "-DLUCID_${kind^^}_VERSION=\"$digest\"" \
        $(pkg-config --cflags hyprland lua libeis-1.0) "$src" -o "$tmp" $(pkg-config --libs lua)
    mv -f "$tmp" "$build"
fi
# Keep the familiar path as the login opt-in marker. Load by immutable build path.
if [[ ! "$so" -ef "$build" ]]; then
    ln -fT "$build" "$so"
fi

[[ -n "${HYPRLAND_INSTANCE_SIGNATURE:-}" ]] || exit 0

loaded_version() {
    hyprctl -j plugin list | python3 -c '
import json, sys
for plugin in json.load(sys.stdin):
    if plugin["name"] == sys.argv[1]:
        print(plugin["version"] or "unknown")
        break
' "lucid-$kind"
}

active=$(loaded_version)
[[ "$active" != "$digest" ]] || exit 0
if [[ -n "$active" ]]; then
    shopt -s nullglob
    candidates=("$so" "$dir"/lucid-$kind-alt-*.so)
    if [[ "$active" =~ ^[0-9a-f]{64}$ ]]; then
        candidates=("$dir/lucid-$kind-$active.so" "${candidates[@]}")
    fi
    for path in "${candidates[@]}"; do
        # Hyprland unloads by the original load path, even after it was replaced.
        hyprctl plugin unload "$path" >/dev/null 2>&1 || true
        active=$(loaded_version)
        [[ -n "$active" ]] || break
    done
    if [[ -n "$active" ]]; then
        echo "Could not unload the previous Lucid $kind plugin" >&2
        exit 1
    fi
fi

hyprctl plugin load "$build"
[[ "$(loaded_version)" == "$digest" ]]
