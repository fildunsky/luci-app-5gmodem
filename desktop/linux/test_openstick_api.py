"""Loopback HTTP and real OpenWrt decoders, with a synthetic ModemManager bus."""
from http.client import HTTPConnection
from http.cookies import SimpleCookie
from ipaddress import IPv4Interface
import json
from pathlib import Path
import shutil
import socket
import subprocess
from tempfile import TemporaryDirectory
from threading import Thread
from time import monotonic
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from features import Features, GPS_NMEA, GPS_RAW
from luci_adapter import LuCIAdapter, metrics
from modem import BUS_NAME, LOCATION, MESSAGING, MODEM, SMS, ModemManager
from openstick import OpenStick, Panel
from openstick_api import modes
from profile_probes import ProfileProbes, proxy_lte, proxy_transport, soc_modem_temperature, soc_temperatures
from radio_common import RES
from web import Website, WebServer
from web_net import auto_panel


PATH = "/org/freedesktop/ModemManager1/Modem/0"
CARD = "/org/freedesktop/ModemManager1/SIM/0"
INBOX = "/org/freedesktop/ModemManager1/SMS/0"
SENT = "/org/freedesktop/ModemManager1/SMS/1"
BANDS = ["egsm", "utran-1", "utran-8", "eutran-1", "eutran-3", "ngran-78"]
RADIO = dict(available=BANDS, selected=["any"], current="4g:none",
             modes=["2g|3g:none", "2g|3g|4g:4g", "3g:none", "4g:none"])


class Bus(ModemManager):
    def __init__(self):
        super().__init__()
        self.calls = []
        self.location = dict(Capabilities=7, Enabled=1, SignalsLocation=True)
        self.items = {
            PATH: {MODEM: dict(DeviceIdentifier="fixture", Sim=CARD), LOCATION: self.location,
                   MESSAGING: {"Messages": [INBOX, SENT]}},
            CARD: {BUS_NAME + ".Sim": dict(SimIdentifier="000000000000000")},
            INBOX: {SMS: dict(Number="000", Text="Fixture A", State=3, Timestamp="2026-01-01T10:00:00Z")},
            SENT: {SMS: dict(Number="000", Text="Fixture B", State=5)}}

    def objects(self):
        return self.items

    def call(self, path, interface, method, args=None, **kw):
        self.calls.append(method)
        if method == "Setup":
            self.location["Enabled"], signals = args.unpack()
            assert signals
        if method == "GetLocation":
            return {GPS_NMEA: "$GNGGA,120000,,,,,0,00,,,,,,,*00\r\n$GPGSV,1,1,03",
                    GPS_RAW: dict(latitude=1.5, longitude=2.5, altitude=10)},
        if method == "Delete":
            self.items[PATH][MESSAGING]["Messages"].remove(args.unpack()[0])
        if method == "Create":
            return (SENT,)
        if method in ("Initiate", "Respond"):
            return ("Fixture",)
        if method == "Get":
            return (3,)
        if method not in ("Setup", "SetGpsRefreshRate", "Delete", "Send", "Cancel"):
            raise AssertionError(method)
        return ()


class BridgeTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.bus = Bus()
        features = Features(SimpleNamespace(modemmanager=self.bus), tmp.name)
        self.adapter = LuCIAdapter(features)
        self.addCleanup(self.adapter.close)
        self.modem = dict(id="mm:" + PATH, statistics_id="mm:fixture", name="Example", transport="mm",
                          details=dict(identity=dict(iccid="000000000000000")), sim_state="ready",
                          operator="Example", operator_code="00101", mode="4G", state="connected",
                          signal=0, metrics={"values": dict(rsrp=-93, rssi=-74, sinr=0)},
                          serving_cell=dict(id=256, pci=0, earfcn=1200, tac=1),
                          neighbors=[dict(pci=12, earfcn=1200, band="B3", rsrp=-84)],
                          band="B3", temp=42, connection=dict(seconds=1, rx_bytes=0, tx_bytes=7),
                          capabilities=["sms_read", "sms_write", "ussd", "gps"])
        self.adapter.snapshots = ([self.modem], monotonic())
        desktop = SimpleNamespace(features=features, adapter=self.adapter)
        with patch("web.russian_catalog", return_value={}):
            self.site = Website(Path(tmp.name), "127.0.0.1", desktop=desktop, openstick_api=True)
        server = WebServer(self.site, 0)
        self.addCleanup(server.server_close)
        self.port = server.server_port
        worker = Thread(target=server.serve_forever, args=(0.03,), daemon=True)
        worker.start()
        self.addCleanup(worker.join)
        self.addCleanup(server.shutdown)
        self.headers = {"Origin": self.site.origin, "Content-Type": "application/json"}
        self.credentials = {"login": "root", "password": "fixture-only"}

    def request(self, name, data=None, code=200, **extra):
        client = HTTPConnection(self.site.address, self.port, timeout=5)
        try:
            client.request("GET" if data is None else "POST", "/api/" + name,
                           None if data is None else json.dumps(data), {**self.headers, **extra})
            reply = client.getresponse()
            body = reply.read()
            self.assertEqual(reply.status, code, name)
            if reply.getheader("Set-Cookie"):
                cookie = SimpleCookie(reply.getheader("Set-Cookie"))
                self.headers["Cookie"] = "openstick_session=" + cookie["openstick_session"].value
            return json.loads(body) if body else {}
        finally:
            client.close()

    def login(self):
        self.site.access.save(self.credentials["password"])
        result = self.request("login", self.credentials)
        self.headers["X-CSRF-Token"] = result["csrf"]

    def linux_peer(self):
        # Substitute the physical USB link only. Exercise the panel client,
        # HTTP server, cookies and command handlers on a real loopback socket.
        self.site.access.save(self.credentials["password"])
        def usb(name, address, timeout):
            return socket.create_connection((self.site.address, self.port), timeout)
        for stub in (patch("openstick.usb_socket", usb), patch.object(Panel, "peer_id", return_value="1")):
            stub.start()
            self.addCleanup(stub.stop)
        panel = Panel(self.site.origin.removeprefix("http://"), "usb0")
        panel.request("login", self.credentials)
        return OpenStick(panel)

    def tls_gadget(self):
        from usb_pair import Listener
        # Substitute loopback and an ephemeral port for the physical gadget.
        def local(server, iface, link, ctx, api):
            from http.server import ThreadingHTTPServer
            from threading import BoundedSemaphore
            ThreadingHTTPServer.__init__(server, ('127.0.0.1', 0), __import__('usb_pair').Handler)
            server.slots = BoundedSemaphore(6)
            server.network, server.context, server.api = link.network, ctx, api
            server.authority = '127.0.0.1:9443'
        self.enterContext(patch('usb_pair.gadget', return_value=('lo', IPv4Interface('127.0.0.1/8'))))
        self.enterContext(patch.object(Listener, '__init__', local))
        self.site.usb.manage('enable')
        self.addCleanup(self.site.usb.close)
        def usb(name, address, timeout, port):
            self.assertEqual((name, address, port), ('lo', '127.0.0.1', 9443))
            return socket.create_connection((address, self.site.usb.listener.server_port), timeout)
        for ctx in (patch('usb_pair.usb_socket', usb), patch('openstick.usb_socket', usb),
                    patch.object(Panel, 'peer_id', return_value='1')):
            self.enterContext(ctx)
        from web_modems import USBPanel
        return USBPanel('1-1', '1', '0525:a4a1', 'lo', '127.0.0.1', 'cdc_ncm')

    @unittest.skipUnless(shutil.which('openssl'), 'openssl required')
    def test_paired_cell_trial_runs_on_server(self):
        from web_peer import RouterSession
        from unittest.mock import Mock
        import luci_adapter
        panel = self.tls_gadget()
        self.modem['capabilities'].append('at')
        self.modem['details']['imei'] = '000000000000000'
        record = self.site.controllers.enroll(panel, self.site.usb.manage('issue')['code'])
        client = Mock()
        client.modem.return_value = {'id': panel.key}
        client.features.provider.web.device.return_value.panel = panel
        session = RouterSession(client, panel, record=record)
        self.assertTrue(session.remote.data['modem']['cell_trials'])
        self.modem['luci'] = dict(s1band='B7', s1rsrp=-92)
        self.adapter.update({'modems':[self.modem]})
        rows = session.exec('/usr/share/5gmodem/5gmodem.sh', ['hist', 'for='+panel.key])
        self.assertEqual(rows[0][8][0][:2], [1, '-92'])
        def invoke(*args):
            return session.exec('/usr/share/5gmodem/bands.sh', ['celltrial', *args, 'for='+panel.key])
        with patch.object(self.adapter, 'profile_cell', return_value={'celllock':'off'}):
            with patch('openstick_api.band_call', return_value={'enabled':[3]}):
                self.assertEqual(invoke('info'), 'cell mask')
        for bad in ['1900:504','for=other','1900:0;']:
            with self.assertRaises(ValueError):
                invoke('scan','ping','keep',bad)
        with TemporaryDirectory() as work:
            folder = Path(work)
            (folder/'lte-earfcn.tsv').symlink_to(luci_adapter.RES/'lte-earfcn.tsv')
            script = (luci_adapter.RES/'cell-trial.sh').read_text().replace('sleep 1\n','sleep 0.001\n')
            (folder/'cell-trial.sh').write_text(script.replace('latency=$(ping_ms)', 'latency=12'))
            lock = ['off']
            def rpc(key, req):
                if req.startswith('apply '):
                    op, expected = req[6:].split(' expected ')
                    self.assertEqual(lock[-1], expected)
                    lock.append(op)
                    return op
                return dict(identity='selected', lock=lock[-1], sample='1 1900 0 -88 12 test0 999999999')[req]
            with patch.object(luci_adapter, 'RES', folder), patch.object(self.adapter, 'trial_rpc', side_effect=rpc):
                self.assertEqual(invoke('scan','ping','keep','1900:0'), 'ok')
                self.adapter.trials['000000000000000'][1].join(5)
                session = RouterSession(client, panel, record=record)
                report = invoke('status')
                self.assertTrue(report.startswith('done'), report)
                self.assertIn('yes 1900 0 -88 12 12', report)
                self.assertEqual(lock, ['off','cell 1900 0','off'])
                self.assertEqual(invoke('hard','ping','keep','1900:0'), 'ok')
                session = RouterSession(client, panel, record=record)
                self.assertEqual(invoke('info'), 'active')
                self.assertEqual(invoke('stop'), 'ok')
                self.adapter.trials['000000000000000'][1].join(5)
                self.assertTrue(invoke('status').startswith('cancelled'))
                self.assertEqual(lock[-1], 'off')
        client.exec.assert_not_called()

    @unittest.skipUnless(shutil.which('openssl'), 'openssl required')
    def test_paired_native_adapter(self):
        from web_peer import RouterSession
        panel = self.tls_gadget()
        self.modem.update(transport='direct', control='mbim', direct_bands=True, id='direct:fixture')
        record = self.site.controllers.enroll(panel, self.site.usb.manage('issue')['code'])
        session = RouterSession(self.adapter, panel, record=record)
        self.assertTrue(session.remote.data['modem']['native_controls'])
        with patch.object(self.adapter, 'exec', return_value={'id':'1'}) as execute:
            api = session.remote.panel
            api.request('native-bands', dict(action='setall', args=['lte=1 3']))
            execute.assert_called_once_with('/usr/share/5gmodem/bands.sh', ['setall','lte=1 3','for=direct_fixture'])
            with self.assertRaises(ValueError):
                api.request('native-bands', dict(action='setall', args=['for=other']))
        inbox = dict(msg=[dict(sender='000', content='Fixture', timestamp='', reference=7, part=2, total=2)])
        with patch.object(self.adapter, 'sms_call', return_value=inbox):
            row = session.remote.messages()[0]
            self.assertEqual((row['reference'], row['part'], row['total']), (7, 2, 2))

    @unittest.skipUnless(shutil.which('openssl'), 'openssl required')
    @patch('openstick_api.read_radio', return_value=RADIO)
    def test_persistent_tls_pair(self, _):
        from usb_pair import Controllers, USBService, certificate, discover
        from web_peer import RouterSession
        from openstick import Expired
        panel = self.tls_gadget()
        self.assertEqual(self.site.access.state(), 'open')
        self.request('login', self.credentials, 403)
        with self.assertRaises(Expired):
            Panel(panel.address, panel.interface, certificate=certificate(panel)).request(
                'login', dict(login='root', password='', id='0'*16))
        self.assertTrue(discover(panel))
        client = self.site.controllers
        value = self.site.usb.manage('issue')['code']
        with self.assertRaises(ValueError):
            client.enroll(panel, ('0' if value[0] != '0' else '1') + value[1:])
        self.assertEqual(self.site.usb.pair.pending[2], 5)
        record = client.enroll(panel, value)
        self.assertNotIn('unlock', record)
        self.assertEqual(client.path(panel).stat().st_mode & 0o777, 0o600)
        with self.assertRaises(ValueError):
            client.enroll(panel, value)
        self.site.usb.manage('issue')
        self.site.usb.close()
        self.site.usb = USBService(self.site, self.site.desktop.features.directory)
        self.addCleanup(self.site.usb.close)
        self.site.usb.refresh()
        self.assertIsNone(self.site.usb.pair.pending)
        client = Controllers(self.site.desktop.features.directory)
        saved = client.saved(panel)
        self.assertEqual(saved, record)
        session = RouterSession(self.adapter, panel, record=saved)
        self.assertEqual(len(session.remote.panel.request('sms')), 1)
        self.site.usb.manage('revoke', saved['id'])
        with self.assertRaises(Expired):
            session.remote.panel.request('sms')
        with self.assertRaises(ValueError):
            RouterSession(self.adapter, panel, record=saved)
        client.forget(panel)
        self.assertFalse(client.get(panel))

    @unittest.skipUnless(shutil.which('openssl'), 'openssl required')
    @patch('openstick_api.read_radio', return_value=RADIO)
    def test_controller_only_uses_web_access(self, _):
        from usb_pair import save
        panel = self.tls_gadget()
        # A browser on the controller and a separate modem host, connected
        # through the pinned TLS listener. Only the USB link is simulated.
        with TemporaryDirectory() as tmp, patch('web.russian_catalog', return_value={}):
            provider = SimpleNamespace(web=SimpleNamespace(device=lambda _: SimpleNamespace(panel=panel)))
            features = Features(provider, tmp)
            adapter = LuCIAdapter(features)
            self.addCleanup(adapter.close)
            desktop = SimpleNamespace(features=features, adapter=adapter, provider=provider)
            controller = Website(Path(tmp), '127.0.0.1', desktop=desktop)
            adapter.snapshots = ([dict(id=panel.key, name='Fixture', transport='router')], monotonic())
            adapter.active = panel.key
            server = WebServer(controller, 0)
            self.addCleanup(server.server_close)
            worker = Thread(target=server.serve_forever, args=(0.03,), daemon=True)
            worker.start()
            self.addCleanup(worker.join)
            self.addCleanup(server.shutdown)

            def post(route, expected=200, **data):
                client = HTTPConnection(controller.address, server.server_port, timeout=5)
                try:
                    client.request('POST', '/'+route, json.dumps(data),
                                   {'Origin': controller.origin, 'Content-Type': 'application/json'})
                    res = client.getresponse()
                    self.assertEqual(res.status, expected, route)
                    return json.loads(res.read() or '{}')
                finally:
                    client.close()

            token = post('login')['token']
            post('usb-panel', 401, token='', launch=True, path=panel.key)
            post('usb-panel', 409, token=token, launch=True, path='removed')
            with patch('usb_window.launch', return_value={'url': 'fixture'}) as show:
                # The launcher must work before the stick issues a code.
                self.assertEqual(post('usb-panel', token=token, path=panel.key, launch=True)['url'], 'fixture')
                self.assertEqual(show.call_args.args[2:], (panel, '127.0.0.1', True))
            client = controller.controllers
            save(client.path(panel), dict(unlock='legacy', id='0'*16))
            self.assertFalse(post('usb-panel', token=token)['saved'])
            self.assertFalse(client.saved(panel))
            code = self.site.usb.manage('issue')['code']
            post('usb-panel', 401, token='', path=panel.key, code=code)
            token = post('usb-panel', token=token, path=panel.key, code=code)['token']
            info = post('usb-panel', token=token)
            self.assertTrue(info['open'] and info['paired'] and info['saved'])
            self.assertFalse({'password', 'certificate', 'unlock'} & info.keys())
            token = post('password', token=token, password='fixture-only')['token']
            post('login', 401)
            self.assertTrue(post('usb-panel', token=token)['paired'])
            post('logout', token=token)
            token = post('login', password='fixture-only')['token']
            self.assertTrue(post('usb-panel', token=token)['paired'])
            token = post('usb-panel', token=token, path=panel.key, disconnect=True)['token']
            self.assertFalse(post('usb-panel', token=token)['paired'])
            token = post('usb-panel', token=token, path=panel.key)['token']
            self.assertFalse(post('usb-panel', token=token)['open'])
            token = post('password', token=token, old='fixture-only', password='')['token']
            post('logout', token=token)
            token = post('login')['token']
            self.assertTrue(post('usb-panel', token=token)['paired'])
            post('usb-panel', token=token, path=panel.key, forget=True)
            self.assertFalse(client.get(panel))

    @unittest.skipUnless(all(shutil.which(name) for name in ('openssl','curl','ucode','busybox')),
                         'OpenWrt client tools required')
    def test_openwrt_usb_client_pins_linux_server(self):
        self.tls_gadget()
        code = self.site.usb.manage('issue')['code']
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name, value in {'idVendor':'0525', 'idProduct':'a4a1', 'devnum':'1'}.items():
                (root / name).write_text(value)
            script = (RES / 'usb-client.sh').read_text().replace('/etc/5gmodem-private/usb', './bindings')
            port = self.site.usb.listener.server_port
            script = script.replace('curl -q', f'curl -q --connect-to 127.0.0.1:9443:127.0.0.1:{port}')
            (root/'client').write_text(script)
            runner = """
umask 077
RES=$1
node=.
work=.
sec=m_1_1
gateway=127.0.0.1
net=lo
action=$2
devnum=1
uci() { :; }
. ./client
"""
            def call(action, code=''):
                return subprocess.run(['busybox','ash','-c',runner,'fixture',str(RES),action,code],
                                      cwd=tmp, capture_output=True, timeout=15)
            bad = ('0' if code[0] != '0' else '1') + code[1:]
            self.assertNotEqual(call('join', bad).returncode, 0)
            self.assertEqual(self.site.usb.pair.pending[2], 5)
            result = call('join', code)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout), {'ok':True})
            self.assertEqual(call('snapshot').returncode, 0)
            identity = json.loads((root/'login').read_text())
            self.assertTrue(self.site.usb.pair.verify(identity['id'], identity['password']))
            self.assertEqual(self.site.usb.manage('status')['peers'][0]['name'], 'OpenWrt')

    def test_auto_discovery_requires_api_advertisement(self):
        local = IPv4Interface("192.0.2.2/24")
        self.site.origin = "http://192.0.2.1"  # HTTP Host of the synthetic gateway.
        with patch("web_net.usb_sticks", return_value=[("usb0", local)]), \
                patch("web_net.usb_socket", side_effect=lambda *a: socket.create_connection(
                    (self.site.address, self.port), timeout=2)):
            self.assertEqual(auto_panel(), ("192.0.2.1", "usb0"))
            self.site.bridge = None
            self.assertIsNone(auto_panel())

    @patch("openstick_api.read_radio", return_value=RADIO)
    def test_legacy_at_is_reserved_and_diagnostic_only(self, _):
        self.login()
        self.modem['capabilities'].append('at')
        self.assertFalse(self.request('status')['modem']['at_supported'])
        with patch.object(self.adapter.features, 'dispatch', return_value={'text': 'OK'}) as send:
            self.request('at', {'command': 'AT'}, 400)
            self.modem.update(reserved_at=True, bus_path='0000000.remoteproc')
            self.request('at', {'command': 'AT'}, 400)
            self.modem['bus_path'] = '1-1'
            self.assertTrue(self.request('status')['modem']['at_supported'])
            for cmd in ('AT+CFUN=0', 'ATI\rAT', 'ATI;AT', ''):
                self.request('at', {'command': cmd}, 400)
            send.assert_not_called()
            self.assertEqual(self.request('at', {'command': 'AT+CSQ'}), {'reply': 'OK'})
            send.assert_called_once_with('at.send', {'command': 'AT+CSQ'}, self.modem)

    @unittest.skipUnless(shutil.which('openssl'), 'openssl required')
    @patch("openstick_api.read_radio", return_value=RADIO)
    def test_paired_at_reserved_port(self, _):
        from web_peer import RouterSession
        panel = self.tls_gadget()
        self.modem['capabilities'].append('at')
        self.modem.update(reserved_at=True, bus_path='1-1')
        record = self.site.controllers.enroll(panel, self.site.usb.manage('issue')['code'])
        api = RouterSession(self.adapter, panel, record=record).remote.panel
        with patch.object(self.adapter.features, 'dispatch', return_value={'text': 'OK'}) as send:
            self.assertEqual(api.request('at', dict(command='AT+CFUN?')), {'reply':'OK'})
            with self.assertRaises(ValueError):
                api.request('at', dict(command='AT\nAT'))
            send.assert_called_once_with('at.send', {'command': 'AT+CFUN?'}, self.modem)

    @patch("openstick_api.read_radio", return_value=RADIO)
    def test_api_at_linux_client(self, _):
        self.modem['capabilities'].append('at')
        self.modem.update(reserved_at=True, bus_path='1-1')
        peer = self.linux_peer()
        port, = peer.modems()[0]['tty']
        with patch.object(self.adapter.features, 'dispatch', return_value={'text': 'OK'}):
            self.assertEqual(peer.exec('/usr/share/5gmodem/atcmd.sh', [port, 'AT', '5']), 'OK')

    @patch("openstick_api.read_radio", return_value=RADIO)
    def test_linux_peer_radio_traffic_and_disconnect(self, _):
        peer = self.linux_peer()
        self.modem["connection"].update(ipv4="192.0.2.3", ipv6="2001:db8::3", apn="example")
        row = peer.snapshot()
        self.assertEqual((row["mode"], row["signal"], row["pci"], row["sinr"]), ("LTE | B3", "0", "0", "0"))
        self.assertEqual((row["cid_hex"], row["tac_dec"], row["enbid"], row["csq"]), ("100", "1", "1", "19"))
        self.assertEqual((row["ipaddr"], row["ipaddr6"], row["iface_apn"]), ("192.0.2.3", "2001:db8::3", "example"))
        self.assertEqual((row["conn_time_sec"], row["rx"], row["tx"]), (1, "0 B", "7 B"))
        self.assertEqual(row["neighbors"][0]["pci"], "12")
        self.assertEqual(peer.modems()[0]["model"], "Example")
        self.modem["state"] = "registered"
        peer.status(True)
        row = peer.snapshot()
        self.assertEqual(row["ipaddr"], "-")
        self.assertFalse({"conn_time_sec", "rx", "tx", "ipaddr6", "iface_apn"} & row.keys())
        self.adapter.snapshots = ([], monotonic())
        peer.status(True)
        self.assertEqual(peer.snapshot()["error"], "no_modem")
        self.assertFalse(peer.radio)

    @patch("openstick.sleep")
    @patch("profile_bands.mmcli")
    @patch("profile_bands.read_radio")
    @patch("openstick_api.read_radio")
    def test_linux_peer_preserves_other_rats_and_checks_readback(self, status, read, cli, _):
        peer = self.linux_peer()
        current = dict(RADIO)
        read.return_value = status.return_value = current
        view = peer.bands("json", [])
        self.assertEqual((view["enabled"], view["enabled3g"]), ([1, 3], [1, 8]))
        self.assertNotIn("supported5gnsa", view)
        self.assertTrue(peer.bands("setall", ["lte=77"])["failed"])
        self.assertTrue(peer.bands("setall", ["2g=900"])["failed"])
        cli.assert_not_called()
        selected = sorted(set(BANDS) - {"eutran-1"})
        cli.side_effect = lambda *a: current.update(selected=selected)
        self.assertEqual(peer.bands("setall", ["lte=3", "for=openstick"])["failed"], [])
        cli.assert_called_once_with(PATH, "--set-current-bands=" + "|".join(selected))
        self.assertEqual(peer.bands("json", [])["enabled3g"], [1, 8])
        cli.reset_mock()
        self.assertEqual(peer.bands("setall", ["lte=3"])["failed"], [])
        cli.assert_not_called()
        # Simulate the bridge reporting success with a stale mask on the next two reads.
        with patch("openstick_api.band_call", return_value={}) as write:
            self.assertTrue(peer.bands("setall", ["lte=default"])["failed"])
            write.assert_called_once()

    @patch("openstick_api.read_radio", return_value=RADIO)
    def test_linux_peer_receiver_and_sms(self, _):
        peer = self.linux_peer()
        command = "/usr/share/5gmodem/gps.sh"
        self.assertEqual(peer.exec(command, ["caps"]), {"supported": 1})
        self.assertEqual(peer.exec(command, ["on"])["state"], "on")
        # A GGA reporting no fix takes precedence over stale raw coordinates.
        sample = peer.exec(command, ["status"])
        self.assertEqual(sample["fix"], 0)
        self.assertNotIn("lat", sample)
        with patch.object(self.adapter.features, "mm_locations", return_value={
                GPS_RAW: dict(latitude=1.5, longitude=2.5, altitude=10)}):
            sample = peer.exec(command, ["status"])
            self.assertEqual((sample["fix"], sample["lat"], sample["lon"]), (3, 1.5, 2.5))
        with patch.object(self.adapter.features, "mm_locations", return_value={
                GPS_NMEA: "$GNRMC,120000,A,0130.000,N,00230.000,E,0,45,010126,,,A\r\n"
                          "$GNGGA,120000,0130.000,N,00230.000,E,1,07,0.8,12.0,M,0,M,,\r\n"
                          "$GPGSV,1,1,09,01,15,096,25"}):
            sample = peer.exec(command, ["status"])
            self.assertEqual((sample["sats"], sample["inview"], sample["course"]), (7, 9, 45))
            self.assertEqual(sample["utc"], "2026-01-01T12:00:00+00:00")
        self.assertEqual(peer.exec(command, ["off"])["state"], "off")
        self.assertEqual(self.bus.location["Enabled"], 1)
        self.assertEqual(peer.sms("recv", [])["msg"][0]["content"], "Fixture A")
        previous = peer.ids.copy()
        self.assertEqual(peer.sms("sent", [])["msg"][0]["content"], "Fixture B")
        self.assertEqual(peer.ids, previous)
        self.assertEqual(peer.sms("newcount", []), "0")
        peer.logout()

    def test_explicit_access_and_session_lifecycle(self):
        self.request("login", self.credentials, 403)
        self.assertEqual(self.site.access.state(), "open")
        self.site.access.save("")
        self.request("login", self.credentials, 403)
        self.login()
        self.request("login", dict(self.credentials, password="wrong"), 401)
        self.assertTrue(self.request("session")["authenticated"])
        self.request("status", None, 401, Cookie="")
        self.request("gps", {"action": "off"}, 403, Origin="http://example.invalid")
        self.request("gps", {"action": "off"}, 403, **{"X-CSRF-Token": ""})
        self.request("network-mode", {"mode": "bridge"}, 404)
        self.assertEqual(self.bus.calls, [])
        self.request("logout", {})
        self.request("status", None, 401)
        self.site.bridge = None
        self.request("login", self.credentials, 404)
        self.request("status", None, 404)

    @patch("openstick_api.read_radio", return_value=RADIO)
    def test_status_and_device_selection(self, _):
        self.login()
        self.adapter.snapshots = ([], monotonic())
        self.assertFalse(self.request("status")["modem"]["present"])
        self.adapter.snapshots = ([self.modem] * 2, monotonic())
        self.request("gps", {"action": "on"}, 409)
        self.adapter.snapshots = ([self.modem], monotonic() - 31)
        self.request("status", None, 503)
        self.adapter.snapshots = ([self.modem], monotonic())
        data = self.request("status")
        self.assertEqual(data["qmi"]["pci"], 0)
        self.assertEqual(data["qmi"]["enbid"], 1)
        self.assertEqual(data["modem"]["signal"], 0)
        self.assertEqual(data["bearer"]["rx_bytes"], 0)
        self.modem["statistics_id"] = "mm:other"
        self.request("radio", dict(mode="4g"), 409)
        self.assertFalse(self.bus.calls)

    @patch("openstick_api.read_radio", return_value=RADIO)
    def test_5g_carrier_overrides_lte_registration_in_status(self, _):
        self.login()
        self.modem['mode'] = '4G'
        self.modem['luci'] = {'mode': '5G NSA | B3 / n78', 'pband': 'B3',
                              's1band': 'n78', 's1state': 'activated'}
        self.adapter.snapshots = ([self.modem], monotonic())
        payload = self.request("status")
        self.assertEqual(payload["modem"]["technology"], "5G | 4G")
        self.assertIn("5G NSA", self.linux_peer().snapshot()["mode"])
        if shutil.which("ucode"):
            row = subprocess.check_output(["ucode", str(RES / "openstick-api.uc"), "snapshot"],
                                          input=json.dumps(payload), text=True, timeout=5)
            self.assertEqual(json.loads(row)["mode"], "5G NSA | B3")

    @unittest.skipUnless(shutil.which("ucode"), "requires ucode")
    @patch("openstick_api.read_radio", return_value=RADIO)
    def test_openwrt_decodes_wire_responses(self, _):
        def decode(data, *args):
            raw = subprocess.check_output(["ucode", str(RES / "openstick-api.uc"), *args],
                                          input=json.dumps(data), text=True, timeout=5)
            return json.loads(raw)
        self.login()
        self.modem['lte'] = dict(bandwidth=20, txpower=0, rx_chains=[
            dict(port=2, rsrp=-92.4, rssi=-72.1), dict(port=1, rsrp=-91)])
        self.modem['luci'] = {'temps': 'modem=42 cpu0_1=45 cpu2_3=43.5 gpu=44 camera=41 unknown=88'}
        payload = self.request("status")
        row = decode(payload, "snapshot", "", "1-1", "modem", "usb0", "192.0.2.1", "192.0.2.2")
        self.assertEqual((row["mode"], row["rsrp"], row["sinr"], row["mtemp"]), ("LTE | B3", "-93", "0", "42 &deg;C"))
        self.assertEqual(row["neighbors"][0]["pci"], "12")
        self.assertEqual(row['antports'], '1:-91:: 2:-92.4::-72.1')
        self.assertEqual(row['txpower'], '0 dBm')
        self.assertEqual(row['bandwidth'], '20 MHz')
        self.assertCountEqual(row['temps'].split(), 'modem=42 cpu0_1=45 cpu2_3=43.5 gpu=44 camera=41'.split())
        peer = self.linux_peer().snapshot()
        local = metrics(self.modem, 0)
        for field in ('antports', 'txpower', 'bandwidth'):
            self.assertEqual(row[field], peer[field])
            self.assertEqual(row[field], local[field])
        self.assertCountEqual(peer['temps'].split(), row['temps'].split())
        payload['qmi'].update(txpower=999, bandwidth=40, rx_chains=[
            dict(port=1, rsrp=88), dict(port=5, rsrp=-99), None, dict(port=1, rsrp='-99')])
        invalid = decode(payload, 'snapshot')
        self.assertFalse(set(invalid) & {'antports', 'txpower', 'bandwidth'})
        self.assertEqual(decode(payload, "bands")["enabled3g"], [1, 8])
        self.assertEqual(decode(payload, "band-mask", "3"), {"lte": "3", "3g": "1 8"})
        ids = str(self.adapter.features.directory / "ids")
        self.assertEqual(decode(self.request("sms"), "sms", "in", ids)["msg"][0]["content"], "Fixture A")

    def test_sms_ussd_and_changed_message(self):
        self.login()
        incoming, = self.request("sms")
        sent, = self.request("sms/outgoing")
        self.assertEqual((incoming["text"], sent["text"]), ("Fixture A", "Fixture B"))
        self.bus.items[INBOX][SMS]["Text"] = "Replaced"
        self.request("sms/delete", {"id": incoming["id"]}, 400)
        self.assertNotIn("Delete", self.bus.calls)
        self.request("sms/delete", {"id": sent["id"]})
        self.assertEqual(self.bus.items[PATH][MESSAGING]["Messages"], [INBOX])
        self.request("sms/send", {"number": "000", "text": "Test"})
        self.assertEqual(self.bus.calls.count("Send"), 1)
        result = self.request("ussd", {"action": "initiate", "code": "*000#"})
        self.assertEqual(result, {"reply": "Fixture", "actionRequired": True})
        self.request("ussd", {"action": "respond", "code": "1"})
        self.request("ussd", {"action": "cancel"})
        self.assertEqual(self.bus.calls.count("Initiate"), 1)

    @patch("profile_bands.mmcli")
    @patch("profile_bands.read_radio")
    @patch("openstick_api.read_radio", return_value=RADIO)
    def test_modes_and_verified_band_changes(self, _, read, cli):
        self.login()
        self.assertEqual(modes(RADIO)["auto"], "2g|3g|4g:4g")
        read.return_value = RADIO
        self.request("radio", {"mode": "2g"}, 400)
        self.request("bands", {"lte": "77"}, 400)
        cli.assert_not_called()
        self.request("radio", {"mode": "auto"})
        cli.assert_called_once_with(PATH, "--set-allowed-modes=2g|3g|4g", "--set-preferred-mode=4g")
        expected = sorted(set(BANDS) - {"eutran-1"})
        read.side_effect = [RADIO, dict(RADIO, selected=expected)]
        self.request("bands", {"lte": "3"})
        cli.assert_called_with(PATH, "--set-current-bands=" + "|".join(expected))
        read.side_effect = [RADIO, RADIO]
        self.request("bands", {"3g": "1"}, 400)

    def test_gps_read_and_power_preserve_non_gps_sources(self):
        self.login()
        self.assertFalse(self.request("gps")["enabled"])
        self.assertFalse(self.bus.calls)
        self.request("gps", {"action": "on"})
        self.assertEqual(self.bus.location["Enabled"], 7)
        response = self.request("gps")
        gps = response["location"]["modem"]["location"]["gps"]
        self.assertEqual(gps["latitude"], "1.500000")
        self.assertEqual(len(gps["nmea"]), 2)
        self.assertEqual(self.bus.calls.count("SetGpsRefreshRate"), 1)
        self.request("gps", {"action": "off"})
        self.assertEqual(self.bus.location["Enabled"], 1)
        self.assertFalse(self.request("gps")["enabled"])

    @patch("features.proxy_nas", return_value="OK")
    def test_soc_needs_profile_and_own_proxy_port_for_gsv(self, query):
        self.login()
        self.request("gps", {"action": "on"})
        self.modem.update(control="qmi", primary_port="wwan0qmi0", ports=["wwan0qmi0"])
        self.modem["details"]["profile"] = "usb/05c68916"
        features = self.adapter.features
        receiver = SimpleNamespace(call=lambda *args: ({GPS_NMEA: "$GNGGA,120000,,,,,0,00"},))
        features.mm_locations(receiver, PATH, self.modem)
        self.assertFalse(proxy_lte(self.modem))
        self.modem["details"]["profile"] = "soc/05c68916"
        self.assertTrue(proxy_lte(self.modem))
        self.request("gps")  # already includes GSV
        query.assert_not_called()
        for _ in range(3):
            features.mm_locations(receiver, PATH, self.modem)
        query.assert_called_once_with("wwan0qmi0", "--loc-set-nmea-types=gga|rmc|gsa|gsv|vtg", require="qmi")
        self.modem["ports"] = ["wwan1qmi0"]
        self.assertFalse(proxy_lte(self.modem))

    def test_wwan_requires_live_matching_proxy(self):
        listener = "00000000: 00000002 00000000 00010000 0001 01 123 @qmi-proxy\n"
        with patch("profile_probes.Path.exists", return_value=True) as present, \
                patch("profile_probes.Path.read_text", return_value=listener) as sockets:
            self.assertEqual(proxy_transport("wwan1qmi0"), "qmi")
            self.assertIsNone(proxy_transport("wwan1at0"))
            sockets.return_value = listener.replace("qmi-proxy", "mbim-proxy")
            self.assertIsNone(proxy_transport("wwan1qmi0"))
            sockets.return_value = listener
            present.return_value = False
            self.assertIsNone(proxy_transport("wwan1qmi0"))

    def test_soc_temperature_ignores_cpu_and_invalid_samples(self):
        root = self.adapter.features.directory
        zone = root / "thermal_zone0"
        zone.mkdir()
        (zone / "temp").write_text("42500\n")
        (zone / "type").write_text("cpu-thermal\n")
        self.assertIsNone(soc_modem_temperature(root))
        (zone / "type").write_text("modem-thermal\n")
        self.assertEqual(soc_modem_temperature(root), 42.5)
        (zone / "temp").write_text("999999\n")
        self.assertIsNone(soc_modem_temperature(root))

    def test_soc_zones_are_independent_and_only_used_on_the_soc(self):
        root = self.adapter.features.directory
        for i, name in enumerate(('modem', 'cpu0-1', 'cpu2-3', 'camera', 'gpu', 'unrelated')):
            node = root / ('thermal_zone%d' % i)
            node.mkdir()
            (node / 'type').write_text(name + '-thermal\n')
            (node / 'temp').write_text(str(41000 + i * 500))
        temps = soc_temperatures(root)
        self.assertEqual(temps, dict(modem=41, cpu0_1=41.5, cpu2_3=42, camera=42.5, gpu=43))
        probes = ProfileProbes()
        self.addCleanup(probes.close)
        with patch('profile_probes.soc_temperatures', return_value=temps) as read:
            self.modem['details']['profile'] = 'usb/05c68916'
            probes.fill_temperature(self.modem)
            read.assert_not_called()
            self.modem['details']['profile'] = 'soc/05c68916'
            probes.fill_temperature(self.modem)
            self.assertEqual(self.modem['temp'], 41)
            self.assertIn('cpu0_1=41.5', self.modem['luci']['temps'])
            read.assert_called_once()

    def test_unconfirmed_sms_is_not_queued_and_sim_change_stops_send(self):
        self.login()
        message = {"number": "000", "text": "Test"}
        with patch("openstick_api.submit", return_value=False) as send:
            self.request("sms/send", message, 400)
            send.assert_called_once()
            self.bus.items[CARD][BUS_NAME + ".Sim"]["SimIdentifier"] = "123456789012345"
            self.request("sms/send", message, 400)
            send.assert_called_once()
        self.assertFalse(self.adapter.features.outbox.due())

    def test_sim_refresh_endpoint_and_multi_modem_safety(self):
        import openstick_sim
        self.login()
        self.request("sim/refresh", {}, 403, **{"X-CSRF-Token": ""})
        self.adapter.snapshots = ([self.modem, dict(self.modem, id="mm:/org/freedesktop/ModemManager1/Modem/1")], monotonic())
        self.request("sim/refresh", {}, 409)
        self.assertIsNone(self.site.bridge.sim_target())
        self.adapter.snapshots = ([self.modem], monotonic())
        target = openstick_sim.target_from_modem(dict(self.modem, control="qmi", primary_port="cdc-wdm2", active_slot=2))
        self.assertEqual((target["modem_index"], target["qmi_dev"], target["slot"]), ("0", "/dev/cdc-wdm2", 2))
        with patch("openstick_sim._mm_json", return_value={"modem":{"generic":{"primary-port":"cdc-wdm2", "primary-sim-slot":"2", "state":"registered"}}}), patch("openstick_sim.resolve_connection", return_value="test-conn-uuid"), \
             patch("openstick_sim.power_cycle_uim", return_value=(False, "power off failed")) as pwr, \
             patch("openstick_sim._run") as run_cmd:
            ok, result = openstick_sim.refresh_sim(target)
            self.assertEqual((ok, result["ok"]), (False, False))
            self.assertIn("power off failed", result["error"])
            pwr.assert_called_once_with("/dev/cdc-wdm2", 2)
            run_cmd.assert_not_called()
        with patch("openstick_sim.Path.exists", return_value=True), \
             patch("openstick_sim._run", return_value=(0, "Slot [1]:\n\tCard state: 'absent'\nSlot [2]:\n\tCard state: 'present'\n\tApplication state: 'ready'\n", "")):
            self.assertEqual(openstick_sim.read_uim_card_status("/dev/cdc-wdm2", 2), ("ok", "present", "ready"))
        state = {"known_present": True, "known_iccid": "AA:BB", "absent_attempts": 0}
        with patch("openstick_sim.Path.exists", return_value=True), \
             patch("openstick_sim._mm_json", return_value={"modem": {"generic": {"primary-port": "cdc-wdm2", "primary-sim-slot": "2", "state": "connected", "sim": "/org/freedesktop/ModemManager1/Sim/1"}}}), \
             patch("openstick_sim.read_live_sim_iccid", return_value=("error", "")), \
             patch("openstick_sim.reinit_modem_for_sim") as reinit:
            openstick_sim.sim_hotplug_step(target, state)
            reinit.assert_not_called()
        absent_state = {"known_present": False, "known_iccid": "", "absent_attempts": 0}
        with patch("openstick_sim.Path.exists", return_value=True), \
             patch("openstick_sim._mm_json", return_value={"modem": {"generic": {"primary-port": "cdc-wdm2", "primary-sim-slot": "2", "state": "failed", "state-failed-reason": "sim-missing", "sim": ""}}}), \
             patch("openstick_sim.read_uim_card_status", return_value=("ok", "absent", "")), \
             patch("openstick_sim.power_cycle_uim", return_value=(True, "")) as pwr:
            for _ in range(5):
                openstick_sim.sim_hotplug_step(target, absent_state, max_absent_retries=2)
            self.assertEqual(pwr.call_count, 2)
        with patch("openstick_sim.Path.exists", return_value=True), \
             patch("openstick_sim._mm_json", return_value={"modem": {"generic": {"primary-port": "cdc-wdm2", "primary-sim-slot": "2", "state": "locked", "unlock-required": "sim-pin", "sim": "/org/freedesktop/ModemManager1/Sim/1"}}}), \
             patch("openstick_sim.power_cycle_uim") as pwr, \
             patch("openstick_sim.reinit_modem_for_sim") as reinit:
            openstick_sim.sim_hotplug_step(target, state)
            pwr.assert_not_called()
            reinit.assert_not_called()
        with patch("openstick_sim.target_from_modem", return_value=target), \
             patch("openstick_sim.refresh_sim", return_value=(True, {"ok": True, "error": ""})) as refresh:
            self.assertEqual(self.request("sim/refresh", {}), {"ok": True, "error": ""})
            refresh.assert_called_once_with(target)

    def test_network_mode_opt_in_rollback_and_nat_return(self):
        import net_mode
        from tempfile import TemporaryDirectory
        from unittest.mock import Mock
        self.login()
        self.request("network-mode", {"mode": "bridge"}, 404)
        self.request("network-mode", None, 404)
        self.assertEqual(self.site.bridge.allowed_origins(), set())
        self.assertEqual(self.site.bridge.allowed_clients(), set())
        self.site.bridge.netmode = True
        with patch("net_mode.start_mode_job") as start_job:
            res = self.request("network-mode", {"mode": "bridge"})
            self.assertEqual(res, {"ok": True, "state": "running", "mode": "bridge"})
            start_job.assert_called_once_with("bridge", target={"modem_id": self.modem["id"]})
        self.request("network-mode", {"mode": "invalid"}, 400)
        self.request("network-mode", {"mode": "bridge"}, 403, **{"X-CSRF-Token": ""})
        with patch("net_mode.get_job_status", return_value={"state": "done", "op": "mode", "target": "bridge", "error": ""}), \
             patch("net_mode.load_config", return_value={"mode": "bridge", "usb_profile": "openstick"}):
            self.assertEqual(self.request("network-mode")["state"], "done")
        with TemporaryDirectory() as tmp:
            conf = Path(tmp) / "config.json"
            dns = Path(tmp) / "dnsmasq.conf"
            conf.write_text('{"mode":"bridge"}')
            dns.write_text("dhcp-range=192.0.2.2,192.0.2.2,255.255.255.252,300s\ndhcp-option=option:router,192.0.2.1\n")
            with patch.object(net_mode, "CONF_PATH", conf), patch.object(net_mode, "DNSMASQ_CONF", dns):
                self.assertEqual(net_mode.active_bridge_gateway(), "192.0.2.1")
                self.assertEqual(net_mode.active_bridge_peer(), "192.0.2.2")
                self.assertEqual(self.site.bridge.allowed_origins(), {"http://192.0.2.1"})
                self.assertEqual(self.site.bridge.allowed_clients(), {"192.0.2.2"})

    def test_net_mode_carrier_change_and_nat_cleanup(self):
        import net_mode
        from tempfile import TemporaryDirectory
        bearer = {
            "connected": True,
            "interface": "wwan0",
            "ipv4": {"address": "198.51.100.2", "prefix": 30, "gateway": "198.51.100.1", "dns": []},
            "ipv6": {},
        }
        old_usb_link = {"dev": "usb0", "af": "-4", "addresses": ["192.168.5.1/24"], "routes": []}
        old_wwan_link = {"dev": "wwan0", "af": "-4", "addresses": ["192.0.2.2/30"], "routes": ["default via 192.0.2.1"]}
        new_wwan_link = {"dev": "wwan0", "af": "-4", "addresses": ["198.51.100.2/30"], "routes": ["default via 198.51.100.1"]}
        stale_usb_link = {"dev": "usb0", "af": "-4", "addresses": ["192.168.5.1/24"], "routes": ["192.0.2.2 dev usb0 scope link"]}
        old_nm = {"uuid": "00000000-0000-0000-0000-000000000001", "values": {"ipv4.method": "shared", "ipv4.addresses": "192.168.5.1/24", "ipv4.never-default": "yes", "ipv6.method": "auto"}}
        old_snap = {
            "wwan_iface": "wwan0", "usb_iface": "usb0", "nm": old_nm,
            "links": [old_usb_link, old_wwan_link], "sysctls": {"net.ipv4.conf.usb0.proxy_arp": "0"},
            "tables": {}, "dns_running": True, "dnsmasq_conf": "old", "leases": "", "carrier": "192.0.2.2",
        }
        cur_snap = {
            "wwan_iface": "wwan0", "usb_iface": "usb0",
            "nm": {"uuid": old_nm["uuid"], "values": {"ipv4.method": "manual", "ipv4.addresses": "192.168.5.1/24", "ipv4.never-default": "yes", "ipv6.method": "ignore"}},
            "links": [stale_usb_link, new_wwan_link], "sysctls": {"net.ipv4.conf.usb0.proxy_arp": "1"},
            "tables": {}, "dns_running": True, "dnsmasq_conf": "old", "leases": "",
        }
        cfg_bridge = {"mode": "bridge", "usb_profile": "openstick", "mgmt_ip": "192.168.5.1", "mgmt_cidr": "192.168.5.0/24", "ipv6_passthrough": False}
        cfg_nat = dict(cfg_bridge, mode="nat")
        with TemporaryDirectory() as tmp:
            run_dir = Path(tmp)
            base = run_dir / "before-bridge.json"
            dns_conf = run_dir / "dnsmasq.conf"
            dns_leases = run_dir / "dnsmasq.leases"
            base.write_text(json.dumps(old_snap))
            dns_conf.write_text("stale")
            dns_leases.write_text("stale")
            with patch.object(net_mode, "RUN_DIR", run_dir), \
                 patch.object(net_mode, "DNSMASQ_CONF", dns_conf), \
                 patch.object(net_mode, "DNSMASQ_LEASES", dns_leases), \
                 patch("net_mode._preflight", return_value=(bearer, "wwan0", "usb0")), \
                 patch("net_mode._snapshot_state", return_value=cur_snap), \
                 patch("net_mode._restore_state") as restore_fn, \
                 patch("net_mode.addresses", return_value=[]), \
                 patch("net_mode.stop_bridge_dnsmasq") as stop_dns, \
                 patch("net_mode.ensure_nm_usb"), \
                 patch("net_mode.checked") as checked_fn, \
                 patch("net_mode.apply_nft") as apply_nft_fn, \
                 patch("net_mode.save_config") as save_fn:
                self.assertEqual(net_mode._transition(cfg_nat, None, True), {"ok": True, "mode": "nat"})
                self.assertEqual(restore_fn.call_args.args[0]["links"], [old_usb_link, new_wwan_link])
                stop_dns.assert_called_once()
                rules = apply_nft_fn.call_args.args[0]
                self.assertIn("delete table inet openstick_bridge", rules)
                self.assertIn("delete table ip openstick_bridge_nat", rules)
                self.assertFalse(base.exists())
                self.assertFalse(dns_conf.exists())
                self.assertFalse(dns_leases.exists())
                save_fn.assert_called_once_with(cfg_nat)
            dns_conf.write_text("stray")
            with patch.object(net_mode, "RUN_DIR", run_dir), \
                 patch.object(net_mode, "DNSMASQ_CONF", dns_conf), \
                 patch.object(net_mode, "DNSMASQ_LEASES", dns_leases), \
                 patch("net_mode._preflight", return_value=(bearer, "wwan0", "usb0")), \
                 patch("net_mode._snapshot_state", return_value=cur_snap), \
                 patch("net_mode.addresses", return_value=["192.0.2.2/30"]), \
                 patch("net_mode.stop_bridge_dnsmasq") as stop_dns, \
                 patch("net_mode.ensure_nm_usb"), \
                 patch("net_mode.checked"), \
                 patch("net_mode.apply_nft"):
                self.assertEqual(net_mode._transition(cfg_nat, None, False), {"ok": True, "mode": "nat"})
                stop_dns.assert_called_once()
                self.assertFalse(dns_conf.exists())
            base.write_text(json.dumps(old_snap))
            with patch.object(net_mode, "RUN_DIR", run_dir), \
                 patch("net_mode._preflight", return_value=(bearer, "wwan0", "usb0")), \
                 patch("net_mode._snapshot_state", return_value=cur_snap), \
                 patch("net_mode.addresses", return_value=["198.51.100.2/30"]), \
                 patch("net_mode.restore_link") as restore_link_fn, \
                 patch("net_mode._bridge") as bridge_fn:
                self.assertEqual(net_mode._transition(cfg_bridge, None, False), {"ok": True, "mode": "bridge"})
                restore_link_fn.assert_called_once_with(old_usb_link)
                bridge_fn.assert_called_once()
                updated = json.loads(base.read_text())
                self.assertEqual(updated["carrier"], "198.51.100.2")
                self.assertEqual(updated["nm"], old_nm)
                self.assertEqual(updated["sysctls"], old_snap["sysctls"])
                self.assertEqual(updated["links"], [old_usb_link, new_wwan_link])
            original = json.dumps(old_snap)
            base.write_text(original)
            with patch.object(net_mode, "RUN_DIR", run_dir), \
                 patch("net_mode._preflight", return_value=(bearer, "wwan0", "usb0")), \
                 patch("net_mode._snapshot_state", return_value=cur_snap), \
                 patch("net_mode.addresses", return_value=["198.51.100.2/30"]), \
                 patch("net_mode.restore_link"), \
                 patch("net_mode._restore_state") as restore_fn, \
                 patch("net_mode._bridge", side_effect=RuntimeError("boom")):
                with self.assertRaisesRegex(RuntimeError, "boom"):
                    net_mode._transition(cfg_bridge, None, False)
                restore_fn.assert_called_once_with(cur_snap)
                self.assertEqual(base.read_text(), original)
        with patch("net_mode.run", side_effect=[
            (0, "11111111-1111-1111-1111-111111111111:wwan0qmi0\n", ""),
            (0, "wwan0\n", ""),
        ]):
            self.assertEqual(net_mode._resolve_wwan_connection({}, "wwan0"), "11111111-1111-1111-1111-111111111111")
        v6_bearer = dict(bearer, ipv6={"gateway": "2001:db8::1"})
        with TemporaryDirectory() as tmp:
            run_dir = Path(tmp)
            with patch.object(net_mode, "RUN_DIR", run_dir), \
                 patch("net_mode._preflight", return_value=(v6_bearer, "wwan0", "usb0")), \
                 patch("net_mode._snapshot_state", return_value=cur_snap) as snap_fn, \
                 patch("net_mode.addresses", return_value=["198.51.100.2/30"]), \
                 patch("net_mode._bridge"):
                self.assertEqual(net_mode._transition(dict(cfg_bridge, ipv6_passthrough=True), None, False), {"ok": True, "mode": "bridge"})
                self.assertIn("net.ipv6.conf.all.forwarding", snap_fn.call_args.args[2])

    def test_web_network_mode_endpoint(self):
        self.site.access.save(self.credentials["password"])
        def web_post(path, payload):
            client = HTTPConnection("127.0.0.1", self.port, timeout=10)
            try:
                client.request("POST", path, json.dumps(payload),
                               {"Host": self.site.origin.removeprefix("http://"),
                                "Origin": self.site.origin,
                                "Content-Type": "application/json"})
                reply = client.getresponse()
                body = reply.read()
                return reply.status, json.loads(body) if body else {}
            finally:
                client.close()
        self.assertNotIn("netmode", self.site.options())
        token = self.site.login({"password": self.credentials["password"]})
        self.assertEqual(web_post("/network-mode", {"token": token})[0], 404)
        self.site.bridge.netmode = True
        self.assertTrue(self.site.options().get("netmode"))
        with patch("net_mode.get_job_status", return_value={"state": "idle", "op": "", "target": "", "error": ""}), \
             patch("net_mode.load_config", return_value={"mode": "bridge", "usb_profile": "openstick"}):
            code, state = web_post("/network-mode", {"token": token})
            self.assertEqual((code, state["mode"]), (200, "bridge"))
        self.assertEqual(web_post("/network-mode", {"token": token, "mode": "invalid"})[0], 400)
        with patch("net_mode.start_mode_job") as start_job:
            code, res = web_post("/network-mode", {"token": token, "mode": "nat"})
            self.assertEqual((code, res), (200, {"ok": True, "state": "running", "mode": "nat"}))
            start_job.assert_called_once_with("nat", target={"modem_id": self.modem["id"]})
        payload = {"token": token, "mode": "bridge"}
        with patch("net_mode.start_mode_job") as start_job:
            with patch.object(self.adapter, "trial_key", return_value="sample"):
                self.adapter.trials["sample"] = (None, SimpleNamespace(is_alive=lambda: True))
                self.assertEqual(web_post("/network-mode", payload)[0], 409)
                self.adapter.trials.clear()
                with patch("net_mode.get_job_status", return_value={"state": "running"}):
                    self.assertEqual(web_post("/network-mode", payload)[0], 409)
                    with self.assertRaisesRegex(ValueError, "Network operation"):
                        self.adapter.trial(self.modem, ["soft", "ping", "keep", "1200:12"])
            self.adapter.snapshots = ([self.modem], monotonic() - 31)
            self.assertEqual(web_post("/network-mode", payload)[0], 503)
            self.adapter.snapshots = ([], monotonic())
            self.assertEqual(web_post("/network-mode", payload)[0], 409)
            start_job.assert_not_called()
        self.adapter.snapshots = ([self.modem, dict(self.modem, id="mm:/org/freedesktop/ModemManager1/Modem/1")], monotonic())
        self.assertEqual(web_post("/network-mode", {"token": token, "mode": "bridge"})[0], 409)
