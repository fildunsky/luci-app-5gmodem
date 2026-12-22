import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch

from gi.repository import GLib

from features import Features, NM, UPLOAD_SIZE, android_fix, network_inventory, routes, set_route_priority, speedtest, uplink_visible
from luci_adapter import LuCIAdapter
from luci_host import LuCIHost, split_command

CONFIG = "a{sa{sv}}"


def connection(metric):
    return GLib.Variant(CONFIG, {"ipv4": {"route-metric": GLib.Variant("x", metric)}})


class NetworkManager:
    def __init__(self):
        self.current = {"wan": (connection(0), 1), "usb": (connection(600), 2)}
        self.fail = None

    def routes(self):
        return [{"name": name, "metrics": {"4": config.unpack()["ipv4"]["route-metric"]}}
                for name, (config, _) in self.current.items()]

    def call_sync(self, _bus, path, interface, method, data, *_):
        if interface == NM and method == "GetDeviceByIpIface":
            return GLib.Variant("(o)", ("/" + data.unpack()[0],))
        name = path.lstrip("/")
        config, version = self.current[name]
        if method == "GetAppliedConnection":
            return GLib.Variant.new_tuple(config, GLib.Variant("t", version))
        if method != "Reapply":
            raise AssertionError(method)
        if name == self.fail:
            raise GLib.Error("reapply failed")
        if data.get_child_value(1).unpack() != version:
            raise AssertionError("Reapply used a stale applied connection")
        self.current[name] = data.get_child_value(0), version + 1
        return GLib.Variant("()", ())


class FeatureTest(unittest.TestCase):
    def test_can_switch_routes_and_switch_back(self):
        nm = NetworkManager()
        with patch("features.Gio.bus_get_sync", return_value=nm), patch("features.routes", nm.routes):
            set_route_priority("usb")
            self.assertEqual([10, 0], [r["metrics"]["4"] for r in nm.routes()])
            set_route_priority("wan")
            self.assertEqual([0, 10], [r["metrics"]["4"] for r in nm.routes()])

    def test_priority_can_leave_zero_available_for_watchdog_failover(self):
        nm = NetworkManager()
        with patch("features.Gio.bus_get_sync", return_value=nm), patch("features.routes", nm.routes):
            set_route_priority("usb", minimum=10)
            self.assertEqual([20, 10], [r["metrics"]["4"] for r in nm.routes()])

    def test_selects_gsm_without_reapplying_the_mobile_profile(self):
        nm = NetworkManager()
        nm.fail = "usb"
        with patch("features.Gio.bus_get_sync", return_value=nm), patch("features.routes", nm.routes):
            set_route_priority("usb", minimum=10, pinned=("usb",))
            self.assertEqual([610, 600], [r["metrics"]["4"] for r in nm.routes()])
            set_route_priority("wan", minimum=10, pinned=("usb",))
            self.assertEqual([10, 600], [r["metrics"]["4"] for r in nm.routes()])

    def test_drag_around_a_pinned_mobile_route(self):
        nm = NetworkManager()
        nm.current["wifi"] = (connection(800), 1)
        nm.fail = "usb"
        with patch("features.Gio.bus_get_sync", return_value=nm), patch("features.routes", nm.routes):
            set_route_priority("wifi", ["wifi", "usb", "wan"], minimum=10, pinned=("usb",))
            self.assertEqual([610, 600, 10], [r["metrics"]["4"] for r in nm.routes()])
            set_route_priority("usb", ["usb", "wifi", "wan"], minimum=10, pinned=("usb",))
            self.assertEqual([620, 600, 610], [r["metrics"]["4"] for r in nm.routes()])

    def test_waits_for_networkmanager_to_publish_the_new_routes(self):
        nm = NetworkManager()
        old = nm.routes()
        with (patch("features.Gio.bus_get_sync", return_value=nm),
              patch("features.routes", side_effect=[old, old, [{"name": "usb", "metrics": {"4": 0}}]]),
              patch("features.sleep") as wait):
            set_route_priority("usb")
            wait.assert_called_once_with(0.1)

    def test_drag_reorders_all_requested_routes(self):
        nm = NetworkManager()
        nm.current["wifi"] = (connection(100), 3)
        with patch("features.Gio.bus_get_sync", return_value=nm), patch("features.routes", nm.routes):
            set_route_priority("usb", ["usb", "wifi", "wan"])
        self.assertEqual([20, 0, 10], [r["metrics"]["4"] for r in nm.routes()])

    def test_explicit_order_never_reapplies_an_unlisted_route(self):
        nm = NetworkManager()
        nm.current["vpn"] = (connection(0), 9)
        original = dict(nm.current)
        with patch("features.Gio.bus_get_sync", return_value=nm), patch("features.routes", nm.routes):
            with self.assertRaises(ValueError):
                set_route_priority("usb", ["usb", "wan"])
            self.assertEqual(nm.current, original)
            nm.current["vpn"] = (connection(15), 10)
            set_route_priority("usb", ["usb", "wan"])
            self.assertEqual(nm.current["vpn"][1], 10)
            self.assertEqual([10, 0, 15], [r["metrics"]["4"] for r in nm.routes()])

    def test_explicit_metric_is_applied_to_one_route(self):
        nm = NetworkManager()
        with patch("features.Gio.bus_get_sync", return_value=nm), patch("features.routes", nm.routes):
            set_route_priority("usb", explicit={"4": 700})
        self.assertEqual([0, 700], [r["metrics"]["4"] for r in nm.routes()])

    def test_inventory_shows_connected_lan_without_default_as_read_only(self):
        uplink = {"name": "wifi-test", "metrics": {"4": 600}, "preferred": ["4"]}
        def get(*args, **options):
            if args[0] == "nmcli":
                return SimpleNamespace(stdout="wifi-test:wifi:connected\nlan-test:ethernet:connected\n")
            return SimpleNamespace(stdout=json.dumps([{"ifname": "lan-test", "addr_info": [
                {"family": "inet", "local": "192.0.2.45", "scope": "global"}]}]))
        with patch("features.routes", return_value=[uplink]), patch("features.command", get), \
                patch("features._nm_ssid", return_value=""):
            first, second = network_inventory()
        self.assertTrue(first["editable"])
        self.assertTrue(second["physical"])
        self.assertFalse(second["editable"])
        self.assertEqual({}, second["metrics"])

    def test_wifi_card_uses_current_ssid_without_changing_interface_or_metric(self):
        def commands(*args, **kwargs):
            output = {"nmcli": "sta0:wifi:connected\nap0:wifi:connected\nsta1:wifi:connected\n",
                      "ip": "[]", "iw": "phy#0\n Interface sta0\n  ssid Lab: \\xd0\\xa2\\xd0\\xb5\\xd1\\x81\\xd1\\x82\n  type managed\n"
                                       " Interface ap0\n  type AP\n  ssid Hotspot\n"
                                       " Interface sta1\n  type managed\n"}
            return SimpleNamespace(stdout=output[args[0]])
        route = dict(name='sta0', metrics={'4':600}, preferred=['4'])
        with tempfile.TemporaryDirectory() as path, patch('features.command', commands), \
                patch('features.routes', return_value=[route]), patch('features._nm_ssid', return_value='Other') as nm:
            adapter = LuCIAdapter(Features(None, path))
            self.addCleanup(adapter.close)
            rows = {r['iface']: r for r in adapter.route_list()}
            nm.assert_called_once_with('sta1')
            self.assertEqual((rows['sta0']['label'], rows['sta0']['sub'], rows['sta0']['metric']),
                             ('Lab: Тест', 'sta0', 600))
            self.assertEqual(rows['sta1']['label'], 'Other')
            self.assertFalse(rows['ap0']['visible'])
            self.assertNotEqual(rows['ap0']['label'], 'Hotspot')
            nm.return_value = ''
            self.assertEqual(adapter.route_list()[-1]['label'], 'Wi-Fi')

    def test_default_uplinks_are_not_all_physical_ports(self):
        def shown(name, kind="ethernet", route=False, **fields):
            return uplink_visible(dict(name=name, kind=kind, physical=True,
                                       metrics={"6": 10} if route else {}, **fields))
        self.assertTrue(shown("wan"))
        self.assertTrue(shown("wan2"))
        self.assertFalse(shown("lan1", connected=True, address="192.0.2.1"))
        self.assertFalse(shown("lan1", route=True, link_up=False))
        self.assertTrue(shown("lan1", route=True))
        self.assertFalse(shown("eth0", route=True, master="bridge0"))
        self.assertTrue(shown("wlan0", "wifi", wireless_mode="managed", connected=True))
        self.assertFalse(shown("wlan0", "wifi", wireless_mode="managed", connected=False))
        self.assertFalse(shown("wlan0", "wifi", route=True, wireless_mode="AP", connected=True))
        self.assertFalse(shown("wg0", "wireguard", route=True))
        self.assertTrue(shown("wwan0", "gsm"))

    @patch("luci_adapter.network_inventory")
    def test_single_card_visibility_persists_without_touching_other_routes(self, inventory):
        inventory.return_value = [dict(name=name, kind=kind, physical=True, address="",
                                       metrics={"4": 20}, preferred=[], editable=True)
                                  for name, kind in (("wan", "ethernet"), ("wg0", "wireguard"))]
        with tempfile.TemporaryDirectory() as path:
            adapter = LuCIAdapter(Features(None, path))
            self.addCleanup(adapter.close)
            with patch.object(adapter.features, "dispatch") as network:
                adapter.netpri_call("setvisible", ["wan", "0"])
                for args in (["vanished", "1"], ["wg0", "yes"], [], ["wan", "1", "wg0"]):
                    with self.assertRaises(ValueError):
                        adapter.netpri_call("setvisible", args)
                self.assertFalse(any(row["visible"] for row in adapter.route_list()))
                adapter.netpri_call("setvisible", ["wg0", "1"])
                for action, args in (("order", ["wan"]), ("setmetric", ["wan", "4", "1"])):
                    with self.assertRaises(ValueError):
                        adapter.netpri_call(action, args)
                network.assert_not_called()
            restored = LuCIAdapter(Features(None, path))
            self.addCleanup(restored.close)
            self.assertEqual([r["iface"] for r in restored.route_list() if r["visible"]], ["wg0"])
            restored.netpri_call("setvisible", ["wan", "1"])
            restored.netpri_call("setvisible", ["wg0", "0"])
            self.assertEqual(restored.config["main"]["desktop_hidden"], [])
            self.assertEqual(restored.config["main"]["desktop_shown"], [])

    @patch("luci_adapter.network_inventory")
    def test_visibility_overrides_and_usb_without_a_default_route(self, inventory):
        inventory.return_value = [dict(name=name, kind="ethernet", physical=True, address="",
                                       metrics={}, preferred=[], editable=False)
                                  for name in ("lan1", "lan2", "wan", "usb0")]
        with tempfile.TemporaryDirectory() as path:
            adapter = LuCIAdapter(Features(None, path))
            self.addCleanup(adapter.close)
            adapter.snapshots = ([dict(id="mm:test", name="Example")], 0)
            def visible():
                return [x["iface"] for x in adapter.netpri_call("list", [], peer="usb0") if "iface" in x]
            self.assertEqual(visible(), ["wan", "usb0", "modem_mm_test"])
            adapter.netpri_call("setvisibility", ["lan1", "wan"], peer="usb0")
            self.assertEqual(visible(), ["lan2", "usb0", "modem_mm_test"])
            inventory.return_value[0]["metrics"] = {"4": 20}
            self.assertTrue(next(x["visible"] for x in adapter.route_list() if x["iface"] == "lan1"))

    def test_speedtest_uses_independent_urls_and_rejects_partial_upload(self):
        seen = []
        def get(*args, **options):
            seen.append(args[-1])
            if "input" in options:
                self.assertEqual(UPLOAD_SIZE, len(options["input"]))
                return SimpleNamespace(returncode=0, stdout=b"200 5 1000000")
            return SimpleNamespace(returncode=0, stdout="206 5000000 1.0")
        with patch("features.command", get):
            result = speedtest("http://example.org/download", "https://example.net/upload")
        self.assertEqual(["http://example.org/download", "https://example.net/upload"], seen)
        self.assertEqual(40.0, result["down"])
        self.assertIsNone(result["up"])

    def test_satellites_are_available_during_search(self):
        self.assertEqual({"used": 0, "inview": 32}, android_fix({"fix": None, "used": 0, "inview": 32}))

    def test_luci_settings_save_through_uci_apply(self):
        with tempfile.TemporaryDirectory() as path:
            features = Features(None, path)
            adapter = LuCIAdapter(features)
            try:
                request = {"config": "5gmodem", "section": "main", "values": {"widget_status": "0"}}
                adapter.uci("set", request)
                self.assertIn("5gmodem", adapter.uci("changes", {})["changes"])
                self.assertFalse((Path(path) / "luci.json").exists())
                adapter.uci("apply", {})
                self.assertEqual({}, adapter.uci("changes", {})["changes"])
                self.assertEqual("0", json.loads((Path(path) / "luci.json").read_text())["main"]["widget_status"])
            finally:
                adapter.close()

    def test_sms_page_pins_target_without_parsing_message_text(self):
        from unittest.mock import Mock
        host = object.__new__(LuCIHost)
        host.adapter = Mock()
        cmd = '/usr/share/5gmodem/smsbridge.sh'
        for args in (['recv'], ['send', '000', 'for=other', '/dev/5gmodem/test']):
            host.execute(cmd, ['target', 'test'] + args)
            host.adapter.exec.assert_called_with(cmd, args, {'SMS_MODEM': 'test'})
        with self.assertRaises(ValueError):
            host.execute(cmd, ['target', '', 'recv'])

    def test_cgi_preserves_literal_at_command(self):
        self.assertEqual(['/usr/share/5gmodem/atcmd.sh', '/dev/5gmodem/synthetic', 'AT+TEST="a b"'],
                         split_command(r'/usr/share/5gmodem/atcmd.sh /dev/5gmodem/synthetic AT+TEST="a\ b"'))

    def test_failed_second_reapply_restores_first_route(self):
        nm = NetworkManager()
        nm.fail = "wan"
        with patch("features.Gio.bus_get_sync", return_value=nm), patch("features.routes", nm.routes):
            with self.assertRaises(GLib.Error):
                set_route_priority("usb")
        self.assertEqual([0, 600], [r["metrics"]["4"] for r in nm.routes()])

    def test_android_fix_rejects_old_or_missing_coordinates(self):
        self.assertEqual({}, android_fix({"last": {"lat": 30, "lon": 31, "age_s": 31}}))
        self.assertEqual({}, android_fix({"fix": {"lat": 30}}))
        self.assertEqual({"lat": 30, "lon": 31, "used": 3},
                         android_fix({"last": {"lat": 30, "lon": 31, "age_s": 30}, "used": 3}))

    def test_opt_in_stats_persist_per_modem_once_per_minute(self):
        with tempfile.TemporaryDirectory() as path, patch("features.time", return_value=180):
            features = Features(None, path)
            modem = {"statistics_id": "test", "signal": 30}
            features.record([modem])
            self.assertFalse((Path(path) / "stats.json").exists())
            features.dispatch("settings.save", {"collect": True, "services": ["example.org"]}, None)
            features.record([modem, modem])
            reopened = Features(None, path)
            self.assertTrue(reopened.settings["collect"])
            self.assertEqual([{"at": 180, "signal": 30, "rx": None, "tx": None}],
                             reopened.dispatch("stats.get", {}, modem))

    def test_route_metrics_are_discovered_per_family(self):
        def result(*args, **_kwargs):
            class Output:
                returncode = 0
                stdout = json.dumps([{"dev": "wan", "metric": 100}, {"dev": "usb", "metric": 200}]
                                    if "-4" in args else [{"dev": "usb", "metric": 20}])
            return Output()
        with patch("features.command", result):
            actual = routes()
        self.assertEqual([["4"], ["6"]], [row["preferred"] for row in actual])


if __name__ == "__main__":
    unittest.main()
