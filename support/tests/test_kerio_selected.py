import importlib.util
from ipaddress import ip_address
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch


SOURCE = Path(__file__).resolve().parents[2] / "support/kerio-selected/kerio_selected.py"
SPEC = importlib.util.spec_from_file_location("kerio_selected", SOURCE)
selected = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(selected)


class SelectedPolicyTest(unittest.TestCase):
    def test_service_preserves_literal_hyphenated_account(self):
        unit = SOURCE.with_name("lucid-kerio-selected@.service").read_text()
        self.assertIn("ExecStart=/usr/local/libexec/lucid-kerio-selected serve %i\n", unit)
        self.assertIn("RuntimeDirectory=lucid-kerio-selected-%i\n", unit)

    def test_only_the_builtin_rookery_launch_uses_the_keyring_session(self):
        with tempfile.TemporaryDirectory() as folder:
            desktop = SimpleNamespace(pw_uid=os.getuid(), pw_gid=os.getgid(), pw_dir=folder, pw_name="user")
            with (patch.object(selected, "runtime", return_value=Path(folder)),
                  patch.object(selected.os, "chown")):
                rookery, _ = selected.app_command(desktop, "rookery", {}, None, "saved")
                custom, _ = selected.app_command(desktop, "rookery", {}, ["/usr/bin/other-app"], "saved")
                kitty, _ = selected.app_command(desktop, "kitty", {}, None, "saved")
        self.assertEqual(rookery, [str(Path(folder) / ".local/opt/rookery/Rookery.AppImage")])
        self.assertEqual(custom[:2], ["/usr/bin/dbus-run-session", "--"])
        self.assertEqual(kitty[:2], ["/usr/bin/dbus-run-session", "--"])

    def test_keyring_proxy_grants_only_secret_service(self):
        desktop = SimpleNamespace(pw_uid=1000, pw_gid=1000)
        command = selected.keyring_proxy_command(desktop, Path("/run/proxy/bus"), 9)
        self.assertEqual(command[:len(selected.drop_privileges(1000, 1000, "--init-groups"))],
                         selected.drop_privileges(1000, 1000, "--init-groups"))
        self.assertEqual(command[-6:], ["/usr/bin/xdg-dbus-proxy", "--fd=9",
                         "unix:path=/run/user/1000/bus", "/run/proxy/bus",
                         "--filter", "--talk=org.freedesktop.secrets"])

    def test_keyring_socket_survives_until_app_exits_and_then_closes(self):
        with tempfile.TemporaryDirectory() as folder:
            state = Path(folder)
            account = SimpleNamespace(pw_uid=os.getuid(), pw_gid=os.getgid(), pw_name="user", pw_dir=folder)
            (state / "private").mkdir()
            (state / "ready").touch()
            proxy = Mock()
            app = Mock()
            proxy_fd = os.memfd_create("proxy-socket")

            def wait_for_app():
                os.fstat(proxy_fd)
                return 0

            def start(command, *, pass_fds, env=None):
                if env is None:
                    os.write(pass_fds[0], b"\x01")
                    return proxy
                self.assertEqual(env["DBUS_SESSION_BUS_ADDRESS"], "unix:path=/run/rookery-keyring-bus")
                self.assertEqual(pass_fds[-1], proxy_fd)
                self.assertIn(["--ro-bind-fd", str(proxy_fd), "/run/rookery-keyring-bus"],
                              [command[i:i + 3] for i in range(len(command))])
                app.wait.side_effect = wait_for_app
                return app

            with (patch.object(selected, "runtime", return_value=state),
                  patch.object(selected, "tunnel_address", return_value="192.0.2.2"),
                  patch.object(selected, "vpn_dns", return_value=(set(), [])),
                  patch.object(selected, "app_command",
                               return_value=(["/some/Rookery.AppImage"], {"XDG_RUNTIME_DIR": "/run/app"})),
                  patch.object(selected.os, "chown"),
                  patch.object(selected, "desktop_socket_fd", return_value=proxy_fd),
                  patch.object(selected, "nft"),
                  patch.object(selected, "stop_child") as stop,
                  patch.object(selected.subprocess, "Popen", side_effect=start)):
                self.assertEqual(selected.launch(account, "rookery", ["192.168.40.211"], {}), 0)
                app.wait.assert_called_once()
                stop.assert_called_once_with(proxy)
                self.assertEqual(list(state.glob("rookery-*")), [])
                with self.assertRaises(OSError):
                    os.fstat(proxy_fd)

    def test_app_mounts_hide_host_runtime_and_expose_specific_sockets(self):
        desktop = SimpleNamespace(pw_uid=1000)
        env = {"XDG_RUNTIME_DIR": "/run/private-app", "WAYLAND_DISPLAY": "/run/user/1000/wayland-1",
               "SSH_AUTH_SOCK": "/run/dbus/system_bus_socket"}
        with patch.object(selected, "desktop_socket_fd", return_value=67):
            self.assertEqual(selected.desktop_runtime_mounts(desktop, env, Mock()),
                             (["--tmpfs", "/run", "--bind", "/run/private-app", "/run/private-app",
                               "--ro-bind-fd", "67", "/run/user/1000/wayland-1"], [67]))

    def test_desktop_socket_refuses_symlinked_ancestor_and_retains_identity(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            (base / "real").mkdir()
            (base / "alias").symlink_to(base / "real", target_is_directory=True)
            path = base / "real/agent"
            path.touch()
            with self.assertRaises(OSError):
                selected.desktop_socket_fd(base, Path("alias/agent"), os.getuid(), True)
            with self.assertRaises(ValueError):
                selected.desktop_socket_fd(base, Path("real/agent"), os.getuid() + 1, True)
            with self.assertRaises(ValueError):
                selected.desktop_socket_fd(base, Path("real/agent"), os.getuid(), False)
            fd = selected.desktop_socket_fd(base, Path("real/agent"), os.getuid(), True)
            try:
                self.assertEqual(os.fstat(fd).st_ino, path.stat().st_ino)
            finally:
                os.close(fd)

    def test_all_traffic_forwarding_can_only_use_the_tunnel(self):
        rules = selected.initial_rules(1000)
        self.assertIn('iifname "lucid-apps" oifname "kvnet" accept', rules)
        self.assertIn('iifname "kvnet" oifname "lucid-apps" ct state established,related accept', rules)
        self.assertNotIn('oifname "tap0" accept', rules)

    def test_saved_ips_and_hostnames_are_validated_and_resolved(self):
        resolver = Mock(return_value=["192.0.2.20", "2001:db8::20"])
        targets, hosts = selected.destination_policy(["192.0.2.10", "Work.Example."], resolver)
        self.assertEqual(targets, {ip_address(x) for x in ["192.0.2.10", "192.0.2.20", "2001:db8::20"]})
        self.assertIn("192.0.2.20 work.example", hosts)
        self.assertIn("2001:db8::20 work.example", hosts)
        resolver.assert_called_once_with("work.example")

    def test_bad_names_and_failed_lookups_never_produce_a_policy(self):
        for name in ("https://work.example", "work.example;flush ruleset", "unknown.example", "fe80::1%bad"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                selected.destination_policy([name], Mock(return_value=[]))

    def test_rules_require_tunnel_and_destination_for_both_families(self):
        rules = selected.initial_rules(1000)
        self.assertIn('policy drop', rules)
        self.assertIn('meta skuid 1000 oifname "kvnet" ip daddr @targets4 accept', rules)
        self.assertIn('meta skuid 1000 oifname "kvnet" ip6 daddr @targets6 accept', rules)
        self.assertNotIn("flush ruleset", rules)
        update = selected.replace_set("targets", {ip_address("192.0.2.10")})
        self.assertIn("flush set inet lucid_selected targets6", update)
        self.assertIn("add element inet lucid_selected targets4 { 192.0.2.10 }", update)

    def test_launch_refuses_to_start_app_without_tunnel(self):
        with (tempfile.TemporaryDirectory() as folder,
              patch.object(selected, "runtime", return_value=Path(folder)),
              patch.object(selected, "app_command") as app):
            with self.assertRaisesRegex(ValueError, "Connect Selected VPN"):
                selected.launch(Mock(), "kitty", ["192.0.2.10"], {})
            app.assert_not_called()

    def test_all_traffic_launch_rejects_split_tunnel(self):
        with tempfile.TemporaryDirectory() as folder:
            state = Path(folder)
            (state / "ready").touch()
            with (patch.object(selected, "runtime", return_value=state),
                  patch.object(selected, "tunnel_address", return_value="192.0.2.2"),
                  patch.object(selected, "tunnel_carries_internet", return_value=False),
                  patch.object(selected, "app_command") as app):
                with self.assertRaisesRegex(ValueError, "not routing public internet traffic"):
                    selected.launch(Mock(), "firefox", [], {}, "all", ["firefox"])
                app.assert_not_called()

    def test_failed_dns_does_not_start_app_or_add_routes(self):
        with tempfile.TemporaryDirectory() as folder:
            state = Path(folder)
            (state / "private").mkdir()
            (state / "ready").write_text("192.0.2.2")
            with (patch.object(selected, "runtime", return_value=state),
                  patch.object(selected, "tunnel_address", return_value="192.0.2.2"),
                  patch.object(selected, "app_command", return_value=(["/usr/bin/kitty"], {})),
                  patch.object(selected, "vpn_dns", return_value=({ip_address("192.0.2.53")}, [])),
                  patch.object(selected, "lookup", return_value=[]),
                  patch.object(selected, "nft") as rules,
                  patch.object(selected.subprocess, "Popen") as app):
                with self.assertRaisesRegex(ValueError, "did not resolve"):
                    selected.launch(Mock(), "kitty", ["work.example"], {})
                self.assertEqual(rules.call_count, 2)
                self.assertEqual(rules.call_args.args[1], selected.replace_set("resolvers", set()))
                app.assert_not_called()


if __name__ == "__main__":
    unittest.main()
