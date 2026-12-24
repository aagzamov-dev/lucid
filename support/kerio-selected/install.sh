#!/bin/sh
set -eu

test "$(id -u)" -eq 0 || { echo "Run the Selected Kerio installer as root." >&2; exit 1; }
for program in ip nsenter bwrap setpriv nft slirp4netns dig pkexec dbus-run-session xdg-dbus-proxy; do
    command -v "$program" >/dev/null || { echo "Missing dependency: $program" >&2; exit 1; }
done
test -x /usr/lib/kerio-control-vpnclient/kvpncsvc
bwrap --help | grep -q -- --overlay-src
source_dir=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
install -D -m 0755 "$source_dir/kerio_selected.py" /usr/local/libexec/lucid-kerio-selected
install -D -m 0755 "$source_dir/ssh" /usr/local/libexec/lucid-kerio-bin/ssh
install -D -m 0755 "$source_dir/firefox-profile" /usr/local/libexec/lucid-kerio-bin/firefox-profile
install -D -m 0755 "$source_dir/rookery-launch.py" /usr/local/bin/lucid-rookery
install -D -m 0644 "$source_dir/rookery.desktop" /usr/local/share/applications/rookery.desktop
install -D -m 0644 "$source_dir/lucid-kerio-selected@.service" /etc/systemd/system/lucid-kerio-selected@.service
systemctl daemon-reload
