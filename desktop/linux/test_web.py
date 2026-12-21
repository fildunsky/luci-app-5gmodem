"""Offline regression tests for the standalone Linux server."""

from copy import deepcopy
from ipaddress import IPv4Interface
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import json
import unittest
from unittest.mock import Mock, patch

from openstick import Expired, OpenStick, PATH
from openstick_radio import restart_radio
from web import Session, Website, BASE, LEGACY_BASE, PAGES, NAV_ICONS, page_route
from web_net import auto_panel, stick_interface


class FakePanel:
    interface = None
    address = "192.0.2.1"

    def __init__(self):
        self.modem = dict(present=True, connected=True, signal=78, operator="Example", technology="lte",
                          registration="home", mode="auto", available=["auto", "4g"], internet="offline")
        self.inbox = [dict(id="fake-slot", text="Fixture A", number="000", time="2025-01-02T03:04:05Z")]
        self.sent = []

    def request(self, name, data=None):
        if name == "status":
            return {"modem": self.modem, "temperatures": [
                {"name": "Модем", "celsius": 43}, {"name": "Графика", "celsius": 40},
                {"name": "Ядра 0–1", "celsius": 37}, {"name": "Ядра 2–3", "celsius": 48}]}
        if name == "sms":
            return deepcopy(self.inbox)
        self.sent.append((name, data))
        return {"actionRequired": True, "reply": "Example"}


class OpenStickTest(unittest.TestCase):
    def setUp(self):
        self.panel = FakePanel()
        self.api = OpenStick(self.panel)
        link = patch("openstick.link_info", return_value={"ipaddr": "192.0.2.3", "rx": 1024, "tx": 128})
        self.link = link.start()
        self.addCleanup(link.stop)

    def call(self, cmd, *args):
        return self.api.exec("/usr/share/5gmodem/" + cmd + ".sh", list(args))

    @patch('openstick_radio.sleep')
    @patch('openstick_radio.command')
    def test_radio_restored_after_interrupted_restart(self, command, _sleep):
        command.side_effect = ['+CFUN: 1\nOK', TimeoutError(), 'OK']
        with self.assertRaises(TimeoutError):
            restart_radio()
        self.assertEqual(command.call_args.args, ('AT+CFUN=1',))

    @patch('openstick.openstick_radio.request')
    def test_embedded_radio_only(self, radio):
        api = OpenStick(self.panel, local_radio=True)
        radio.return_value = {'at':True}
        self.assertTrue(api.snapshot()['radio_restart'])
        radio.reset_mock()
        cmd = '/usr/share/5gmodem/reboot_modem.sh'
        self.assertFalse(api.exec(cmd,['soft','for=other'])['success'])
        self.assertFalse(api.exec(cmd,['hard','for='+PATH])['success'])
        radio.assert_not_called()
        radio.return_value = {'success': True}
        self.assertTrue(api.exec(cmd,['soft','for='+PATH])['success'])
        radio.assert_called_once_with(restart=True)

    def test_metrics_and_unplug(self):
        row = self.call("5gmodem", "peek")
        self.assertEqual(row["operator_name"], "Example")
        self.assertEqual(row["mode"], "LTE")
        self.assertEqual(row["signal"], "78")
        self.assertEqual(row["rx"], "1024 B")
        self.assertEqual(row["internet"], "offline")
        self.assertEqual(set(row["temps"].split()), {"cpu=48", "gpu=40", "modem=43"})
        self.panel.modem["connected"] = False
        self.api.status_at = None
        row = self.call("5gmodem", "cached")
        self.assertEqual(row["ipaddr"], "-")
        self.assertNotIn("rx", row)
        self.panel.modem["present"] = False
        self.api.status_at = None
        self.assertEqual(self.call("5gmodem", "cached")["error"], "no_modem")
        self.assertEqual(self.api.modems(), [])
        self.panel.modem.update(connected=True, present=True, signal=150)
        self.api.status_at = None
        row = self.call("5gmodem", "cached")
        self.assertEqual(row["conn_time_sec"], 0)
        self.assertEqual(row["signal"], "-")

    def test_bands_match_luci_and_reject_unavailable_modes(self):
        data = self.call("bands", "mgmtjson")
        self.assertEqual(data["source"], "vendor")
        self.assertEqual(data["bands"]["currentmode"], "1")
        self.assertEqual([x["id"] for x in data["bands"]["modes"]], ["1", "4"])
        with self.assertRaises(ValueError):
            self.call("bands", "setmode", "2")
        self.call("bands", "setmode", "1")
        self.assertEqual(self.panel.sent, [])
        self.call("bands", "setmode", "4")
        self.assertEqual(self.panel.sent, [("radio", {"mode": "4g"})])
        self.panel.modem["mode"] = "4g"
        self.assertEqual(self.call("bands", "getmode"), "4")

    def test_remote_plain_or_incomplete_panels_keep_basic_controls_only(self):
        self.panel.interface = "usb0"
        for selected in (None, [], ["unknown"], ["eutran-7"], ["eutran-1"]):
            self.panel.modem.update(supported_bands=["eutran-1", "utran-1"], current_bands=selected)
            self.api.status(True)
            self.assertEqual(self.call("bands", "json")["nobandctl"], 1)
            self.assertEqual(self.call("gps", "caps"), {"supported": 0})
            self.assertEqual(self.api.snapshot()["ipaddr"], "-")
            with self.assertRaises(ValueError):
                self.call("bands", "setall", "lte=1")
        self.assertEqual(self.panel.sent, [])

    def test_sms_seen_and_delete_check_slot_identity(self):
        first = self.call("smsbridge", "recv")["msg"][0]
        self.assertEqual(first["native_read"], 1)
        self.assertEqual(first["timestamp"], "2025-01-02 03:04:05")
        self.panel.inbox[0]["text"] = "Fixture B"
        with self.assertRaises(ValueError):
            self.call("smsbridge", "delete-start", str(first["index"]))
        self.assertEqual(self.panel.sent, [])
        self.assertEqual(self.call("smsbridge", "newcount"), "1")
        current = self.call("smsbridge", "recv")["msg"][0]
        self.call("smsbridge", "seen-add", current["key"])
        self.assertEqual(self.call("smsbridge", "newcount"), "0")
        self.call("smsbridge", "delete-start", str(current["index"]))
        self.assertEqual(self.panel.sent, [("sms/delete", {"id": "fake-slot"})])

    def test_sms_and_ussd_use_fixed_panel_actions(self):
        self.call("smsbridge", "send", "000", "Test")
        self.call("ussd", "send", "*000#")
        self.assertTrue(self.call("ussd", "status")["continue"])
        self.call("ussd", "reply", "2")
        self.call("ussd", "cancel")
        self.assertEqual([action for action, _ in self.panel.sent], ["sms/send", "ussd", "ussd", "ussd"])
        self.assertEqual([data["action"] for _, data in self.panel.sent[1:]], ["initiate", "respond", "cancel"])
        with self.assertRaises(ValueError):
            self.call("ussd", "send", "invalid")
        with self.assertRaises(ValueError):
            self.api.exec("unavailable", [])

    def test_no_old_snapshot_after_unplug_or_expired_session(self):
        self.api.snapshot()
        self.api.status_at = None
        self.panel.request = Mock(side_effect=OSError())
        self.assertEqual(self.api.snapshot()["error"], "unavailable")
        self.panel.request = Mock(side_effect=Expired())
        with self.assertRaises(Expired):
            self.api.snapshot()

    def test_history(self):
        self.api.snapshot()
        data = self.call("stats", "bundle")
        self.assertEqual(data["series"]["signal.openstick"][0][1], 78)
        self.assertEqual(data["series"]["temp.openstick"][0][1], 43)
        self.assertEqual(data["list"]["persist"], 0)


class BrowserTest(unittest.TestCase):
    @patch("web.russian_catalog", return_value={})
    def test_at_favorites_persist_across_sessions_and_updates(self, _):
        with TemporaryDirectory() as tmp:
            directory = Path(tmp)
            device = SimpleNamespace(features=SimpleNamespace(directory=directory))
            path = "/etc/5gmodem/modem/at-favorites.json"
            favorites = {'5gmodem:at:favorites:["test","model"]': [
                dict(type="cmd", name="Signal", code="AT+CSQ")]}

            def session():
                site = Website(directory, "127.0.0.1", desktop=device)
                return site.session(site.create(FakePanel()))

            first = session()
            self.assertEqual(json.loads(first.file("read", {"path": path})["data"]), {})
            data = dict(path=path, data=json.dumps(favorites))
            self.assertEqual(first.rpc(dict(id=1, method="call",
                params=[first.token, "file", "write", data]))["result"][0], 0)
            self.assertEqual((directory / "at-favorites.json").stat().st_mode & 0o777, 0o600)
            second = session()
            self.assertEqual(json.loads(second.file("read", {"path": path})["data"]), favorites)
            for invalid in (dict(data, path=path + ".other"), dict(data, data="[]"),
                            dict(data, data="invalid")):
                with self.assertRaises(ValueError):
                    second.file("write", invalid)
            self.assertEqual(json.loads(second.file("read", {"path": path})["data"]), favorites)

    def test_short_routes_and_legacy_aliases(self):
        self.assertEqual(NAV_ICONS.keys(), PAGES)
        for key in PAGES:
            for prefix in ("/", LEGACY_BASE):
                self.assertEqual(page_route(prefix + key, PAGES), key)
                self.assertEqual(page_route(prefix + key + "/", PAGES), key)
        for path in ("/", LEGACY_BASE, LEGACY_BASE.rstrip("/")):
            self.assertEqual(page_route(path, PAGES), "")
        for path in (None, "/login", "/cgi-bin/cgi-exec", "/cgi-bin/luci", "/admin",
                     LEGACY_BASE + "unsupported", "/other/detail", "/detail/extra"):
            self.assertIsNone(page_route(path, PAGES))
        self.assertIsNone(page_route("/esim", PAGES - {"esim"}))

    @patch("web.russian_catalog", return_value={})
    def test_sessions_and_pages(self, _):
        panel = FakePanel()
        site = Website(Path("."), panel.address, panel=(panel.address, None))
        session = Session(OpenStick(panel))
        site.sessions[session.token] = session
        self.assertNotIn(session.token.encode(), site.page("detail"))
        self.assertIn(b'href="/sms"', site.page("detail"))
        self.assertNotIn(b'data-tab=', site.page("detail"))
        self.assertNotIn(b'href="/esim"', site.page("detail"))
        self.assertNotIn(LEGACY_BASE.encode(), site.page("detail"))
        self.assertIn(b"view.modem5g.5gdetail", site.page("detail"))
        self.assertIn((BASE + "sms").encode(), site.page("detail"))
        self.assertIn((BASE + "diagnostics").encode(), site.page("detail"))
        self.assertIn(b"view.modem5g.5gdebug", site.page("diagnostics"))
        self.assertNotIn(b'id="peer"', site.page("detail"))
        self.assertNotIn(b"luci.js", site.page(""))
        self.assertEqual(site.session(session.token), session)
        session.last -= 1900
        with self.assertRaises(Expired):
            site.session(session.token)
        with self.assertRaises(Expired):
            site.session("")

    @patch("web_net.usb_sticks")
    @patch("web_net.usb_socket")
    @patch("web_net.HTTPConnection")
    def test_panel_requires_usb_identity_and_matching_page(self, http, sock, devices):
        local = IPv4Interface("192.0.2.2/24")
        devices.return_value = [("usb0", local)]
        reply = http.return_value.getresponse.return_value
        reply.status = 200
        reply.read.return_value = b"Other panel"
        self.assertIsNone(auto_panel())
        reply.read.return_value = b"<title>AI OpenStick</title>"
        self.assertEqual(auto_panel(), ("192.0.2.1", "usb0"))
        with self.assertRaises(ValueError):
            stick_interface(local.ip)
        devices.return_value = []
        self.assertIsNone(auto_panel())
