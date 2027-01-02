"""Offline regression tests for the standalone Linux server."""

from concurrent.futures import ThreadPoolExecutor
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

    def test_standalone_signal_history_is_available(self):
        config = self.api.uci('get', {'config': '5gmodem'})
        self.assertEqual(config['values']['main']['show_history'], '1')

    def test_overview_never_refreshes_stick(self):
        self.api.status()
        with patch.object(self.panel, "request", side_effect=AssertionError("unexpected poll")):
            row, = Session(self.api).execute("/usr/share/5gmodem/setopt.sh", ["overview"])["modems"]
            self.assertEqual((row["path"], row["operator_name"], row["data_connected"]), (PATH, "Example", True))
            self.assertNotIn("ipaddr", row)
            from time import monotonic
            snapshot = Session(self.api)
            self.api.position = (monotonic(), dict(fix=2, lat=0.1, lon=0.2, sats=7))
            def read(detail):
                return snapshot.execute("/usr/share/5gmodem/setopt.sh", ["overview", PATH, detail])["modems"][0]
            self.assertEqual(read("map")["gps"]["sats"], 7)
            self.assertNotIn("lon", read("status")["gps"])
            self.api.position = (monotonic()-601, self.api.position[1])
            self.assertNotIn("gps", read("map"))
            self.api.status_at -= 45
            self.assertNotIn("operator_name", self.api.overview()[0])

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
        history = self.call("5gmodem", "hist")
        self.assertEqual(history[0][1:9], ["-"] * 7 + [[]])
        self.assertEqual(float(history[0][9][0]), 43)
        self.assertEqual(history[0][9][1:3], ["1024B", "128B"])


class BrowserTest(unittest.TestCase):
    def test_signal_history_follows_saved_setting(self):
        from web import DesktopBackend
        with TemporaryDirectory() as tmp, patch('web.Thread'), patch('modem.LinuxProvider'), \
                patch.dict('os.environ', XDG_CONFIG_HOME=tmp):
            directory = Path(tmp) / '5gmodem-web'
            directory.mkdir()
            for saved in (None, '1', '0'):
                if saved is not None:
                    (directory / 'luci.json').write_text(json.dumps({'main': {'show_history': saved}}))
                desktop = DesktopBackend()
                try:
                    self.assertEqual(desktop.adapter.config['main'].get('show_history', '1'), saved or '1')
                finally:
                    desktop.close()

    @patch("web.russian_catalog", return_value={})
    def test_widget_layouts_shared_across_browsers_and_restarts(self, _):
        with TemporaryDirectory() as tmp:
            directory = Path(tmp)
            device = SimpleNamespace(features=SimpleNamespace(directory=directory))

            def website():
                return Website(directory, "127.0.0.1", desktop=device)

            def call(session, *args, valid=True):
                values = dict(command="/usr/share/5gmodem/setopt.sh", params=["widgets", *args])
                result = session.file("exec", values)
                if valid:
                    self.assertEqual(result["code"], 0, result)
                    return json.loads(result["stdout"])
                self.assertNotEqual(result["code"], 0)

            site = website()
            left = site.session(site.create(FakePanel()))
            right = site.session(site.create(FakePanel()))
            self.assertEqual(call(left), {"pro": "0:auto", "simple": "0:auto"})
            data = ("second=16,modems=8-bars,watchdog=4,quality=4,handover=8,gps=2,route=4-b2,ping-abc=2-histogram-h1-b1,services-x=1-b0,speed=12-b2,trial=0,cell=16,ant=2-bars,quota=4-pace,rates=4-plotfixed,sinr=8-delta,"
                    "rsrp=4-ring,rsrq=4-bars,rssi=8-value,carriers=2-value,chart=4-line,ttl=2,hist=4,stack=4-cycle,compare=2-rates")
            call(left, "pro", "0", data)
            self.assertEqual(call(right)["pro"], "1:" + data)
            self.assertTrue(call(right, "pro", "0", "temp=8")["conflict"])
            call(right, "simple", "0", "traffic=4")
            saved = {"pro": "1:" + data, "simple": "1:traffic=4"}
            self.assertEqual(call(left), saved)
            layout = "group1=8-fabcd-h2,checks=4-delay,group4=4-rhi,ant=8-range-fit,timeline=16,stack=4-smart"
            record = "Тест".encode().hex() + ":" + layout
            self.assertEqual(call(left, "sets", "pro", "1", "0", record)["sets"]["1"], "1:" + record)
            self.assertEqual(call(right, "sets", "pro")["sets"]["1"], "1:" + record)
            self.assertEqual(call(right, "sets", "simple"), {"sets": {}})
            self.assertTrue(call(right, "sets", "pro", "1", "0", record)["conflict"])
            self.assertEqual(call(right, "sets", "pro", "1", "1", "none:auto")["sets"]["1"], "2:none:auto")
            for bad in ("quality=2", "gps=1", "handover=0", "modems=0", "watchdog=2", "modems=4-range", "second=8", "group1=8", "group1=8-gabcc", "group1=2-rab", "group4=4-raz",
                        "group5=4-rab", "rsrp=4-fabcd", "checks=4-cycle", "timeline=4"):
                call(left, "pro", "1", bad, valid=False)
                call(right, "sets", "simple", "3", "0", "aa:" + bad, valid=False)
            self.assertEqual(call(right), saved)
            file = directory / "widget-layouts.json"
            self.assertEqual(file.stat().st_mode & 0o777, 0o600)
            site = website()
            reopened = site.session(site.create(FakePanel()))
            self.assertEqual(call(reopened), saved)
            for rev, style in enumerate(('ring', 'value', 'bars', 'smooth')):
                layout = (f'cell=8-{style}-m000040,neighbors=16-{style},trial=4-{style},'
                          f'ant=8-{style}-fit,carriers=2-{style}')
                record = 'aa:' + layout
                call(reopened, 'sets', 'pro', '2', str(rev), record)
                self.assertEqual(call(left, 'sets', 'pro')['sets']['2'], f'{rev+1}:{record}')
            for value in ("route=2", "temp=4-delta", "ping-a=1-histogram", "services-b=2-histogram", "rates=4-pace", "quota=4-fixed", "temp=1", "trial=8-delta", "cell=16-range", "neighbors=8-delta", "route=1-bars", "cell=12", "bad=2", "ping-example.test=2",
                          "route=4-ring", "temp=2-", "rsrp=4-ring-bars", "chart=1-line", "chart=4-wide", "route=8-wide",
                          "rsrp=4-bogus", "time=8-bars", "ping-abc=1-ring", "rssi=2,temp=0-ring",
                          "rsrp=4-ring,rsrp=2-value", "rsrp=4-half", "carriers=8-delta",
                          "traffic=2,traffic=4", "rsrp=2,", "trial=0", "abc" * 3000):
                call(reopened, "pro", "1", value, valid=False)
            call(reopened, "../", "1", "auto", valid=False)
            self.assertEqual(call(reopened), saved)
            self.assertEqual(call(reopened, "pro", "1", "auto")["pro"], "2:auto")
            call(left, "look", "0", "full-value")
            self.assertTrue(call(right, "look", "0", "none-auto")["conflict"])
            call(reopened, "look", "1", "soft-line", valid=False)
            layout = "route=1,speed=1,trial=8-bars,neighbors=16-smooth,rsrp=4-smooth,cell=8-bars"
            call(reopened, "pro", "2", layout)
            current = {"pro": "3:" + layout, "simple": "1:traffic=4", "look": "1:full-value"}
            self.assertEqual(call(right), current)
            phone = ("route=4-wide-b2,hist=2,ttl=4,chart=2-line,rsrp=4-ring-h3,ant=2-h1-fit,carriers=4-fit,stack=16-cycle,compare=8-cellsfixed-h2,"
                     "trial=2-bars,neighbors=4-smooth,cell=2-m000040,reboot=4,freq=2")
            call(left, "phonepro", "0", phone)
            call(right, "phonesimple", "0", "stack=8-session,compare=16-latency")
            current.update(phonepro="1:" + phone, phonesimple="1:stack=8-session,compare=16-latency")
            self.assertEqual(call(reopened), current)
            self.assertTrue(call(right, "phonepro", "0", "auto")["conflict"])
            for bad in ("route=1-h3-b0", "speed=1-b4", "speed=1-b2-b2", "rsrp=4-b2",
                        "services-7=0-b2,route=4", "ping-a=2-b2-h1", "compare=1-rates", "stack=8-bars", "compare=16-temps", "ant=0-fit,temp=8",
                        "route=4-fit", "traffic=8-h4", "carriers=8-h2-h3", "rsrp=4-h1-ring", "stack=8-"):
                call(left, "phonepro", "1", bad, valid=False)
            self.assertEqual(call(left), current)
            self.assertEqual(call(right, "phonepro", "1", "auto")["phonepro"], "2:auto")
            group = "cell=8-bars-h2-m000040,freq=16"
            look = "full-ring-purple-3ff"
            saved = call(left, "pro", "3", group, "1", look)
            self.assertEqual(saved["pro"], "4:" + group)
            self.assertEqual(saved["look"], "2:" + look)
            self.assertTrue(call(right, "simple", "1", "auto", "1", look)["conflict"])
            self.assertTrue(call(right, "pro", "3", group, "2", "none-auto")["conflict"])
            for bad in ("cell=8-mffffff", "freq=8-m000100", "cell=0-m000001,freq=8",
                        "cell=8-m00001", "cell=8-m111111-h1", "cell=8-m1234567"):
                call(left, "pro", "4", bad, valid=False)
            for bad in ("soft-bars-red-099", "full-bars-rose-400", "soft-bars-rose-001-x", "none-auto-rose-"):
                call(left, "pro", "4", group, "2", bad, valid=False)
            self.assertEqual(call(reopened), saved)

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
            key, = favorites

            def save(client, group, row, action="put", previous=None):
                payload = dict(key=group, items=[row], action=action, previous=previous)
                args = dict(command="/usr/share/5gmodem/setopt.sh", params=["favorites"],
                            env=dict(TG_AT_FAVORITES=json.dumps(payload)))
                reply = client.rpc(dict(id=1, method="call",
                    params=[client.token, "file", "exec", args]))["result"]
                self.assertEqual(reply[0], 0)
                return reply[1]

            self.assertEqual(save(first, key, favorites[key][0])["code"], 0)
            self.assertEqual((directory / "at-favorites.json").stat().st_mode & 0o777, 0o600)
            second = session()
            self.assertEqual(json.loads(second.file("read", {"path": path})["data"]), favorites)
            for invalid in (data, dict(data, path=path + ".other"), dict(data, data="[]"),
                            dict(data, data="invalid")):
                with self.assertRaises(ValueError):
                    second.file("write", invalid)
            self.assertEqual(json.loads(second.file("read", {"path": path})["data"]), favorites)
            alt = key.replace("model", "second")
            item = dict(type="cmd", name="Info", code="ATI")
            with ThreadPoolExecutor(max_workers=2) as pool:
                edits = [pool.submit(save, first, key, item), pool.submit(save, second, alt, item)]
                self.assertEqual([edit.result()["code"] for edit in edits], [0, 0])
            self.assertEqual(save(second, key, item, "import")["code"], 0)
            self.assertEqual(save(first, key, item, "remove", "Outdated")["code"], 1)
            self.assertEqual(save(first, key, dict(item, code="AT\nATI"))["code"], 1)
            self.assertEqual(save(first, key, dict(item, name="x" * 32768), previous="Info")["code"], 1)
            favorites[key].insert(0, item)
            self.assertEqual(json.loads(first.file("read", {"path": path})["data"]), {**favorites, alt: [item]})
            self.assertEqual(save(second, alt, item, "remove", "Info")["code"], 0)
            self.assertEqual(json.loads(first.file("read", {"path": path})["data"]), favorites)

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
