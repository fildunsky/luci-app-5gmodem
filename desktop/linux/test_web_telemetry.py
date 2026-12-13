"""Local telemetry checks with synthetic modem data and no outside traffic."""
from http.client import HTTPConnection
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from time import monotonic
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from web import Website, WebServer
from web_telemetry import HTTP_PATH, WebTelemetry, mqtt_messages
from web_widgets import Dashboard


class Publication(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.tele = WebTelemetry(self.root, self.root / 'run')
        self.path = self.tele.tele.path
        self.modem = dict(id='test', name='Test', operator='Example', state='connected',
                          signal=0, sim_state='ready', mode='4G', details=dict(
                              identity=dict(imei='000000000000000', imsi='123456789012345', phone='+00000000000')),
                          connection=dict(interface='test', ipv4='192.0.2.1/24'),
                          luci=dict(pband='B7 @20 MHz', mtemp='32 &deg;C', tac=42, cid=42),
                          metrics={'values':{'rsrq':'-8.5', 'rssi':'-', 'csq':0}})

    def test_file_and_explicit_opt_in(self):
        fix = dict(supported=1, fix=2, lat=0, lon=0, sats=9)
        location = dict(ip='192.0.2.10', ip6='2001:db8::1')
        self.tele.publish(self.modem, location, fix)
        basic = json.loads(self.path.read_text())
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(basic, dict(model='Test', oper='Example', sig=0, sim_state='ready',
                                    band='B7', mode='4G', temp=32, csq=0, rsrq=-9))
        self.assertIsNone(self.tele.public())
        self.tele.settings(dict(http=True, publish_ip=True, publish_phone=True, publish_gps=True))
        self.tele.publish(self.modem, location, fix)
        self.assertEqual(self.tele.public(), dict(basic, wan_ip='192.0.2.1', ext_ip='192.0.2.10',
                         ext_ip6='2001:db8::1', phone='+00000000000', gps_fix=2, gps_lat=0, gps_lon=0, gps_sats=9))
        self.tele.publish(dict(self.modem, sim_state='absent', state='searching'), location, dict(fix,fix=0))
        for field in ('phone','ext_ip','wan_ip','gps_sats','gps_lat'):
            self.assertNotIn(field, self.tele.public())
        self.tele.publish(None)
        self.assertEqual(json.loads(self.path.read_text()), {})
        self.tele.settings(dict(enabled=False))
        self.tele.publish(self.modem)
        self.assertIsNone(self.tele.public())
        self.assertFalse(self.path.exists())
        self.assertFalse(WebTelemetry(self.root, self.root / 'run').config['enabled'])

    def test_active_carriers_only(self):
        self.modem['luci'].update(s1band='B3', s1state='deactivated', s2band='B1 @20 MHz',
                                  s2state='activated', ulcc='B7+B1', battery='42', battery_charging='0')
        self.tele.publish(self.modem)
        row = json.loads(self.path.read_text())
        self.assertEqual((row['ca'], row['ul_ca'], row['bat'], row['chg']), ('B7+B1', 'B7+B1', 42, 0))

    def test_broker(self):
        for opt in (dict(mqtt_host='bad host'),dict(mqtt_port=-1),dict(http='yes'),dict(other=True)):
            with self.assertRaises(ValueError):
                self.tele.settings(opt)
        cfg = self.tele.settings(dict(mqtt_host='broker.invalid', mqtt_pass='example', name='demo'))
        self.assertTrue(cfg['password'])
        self.assertNotIn('mqtt_pass', cfg['config'])
        self.assertEqual(self.tele.path.stat().st_mode & 0o777, 0o600)
        messages = mqtt_messages(self.tele.config, {'sig': 0}, True)
        self.assertEqual(messages[-1],('5gmodem/demo/available','online',1,False))
        self.assertEqual(messages[-2][0], '5gmodem/demo/state')
        self.assertTrue(messages[0][3])
        self.assertNotIn('example', str(messages))
        self.assertFalse(self.tele.settings(dict(mqtt_host='other.invalid'))['password'])

    @patch('web.russian_catalog', return_value={})
    def test_server(self, _):
        adapter = SimpleNamespace(snapshots=([self.modem], monotonic()), modem=lambda: self.modem)
        backend = SimpleNamespace(features=SimpleNamespace(directory=self.root), adapter=adapter)
        host = Website(self.root, '127.0.0.1', desktop=backend)
        host.telemetry = self.tele
        token = host.create(Dashboard(adapter, host.widgets))
        with WebServer(host, 0) as server:
            worker = Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                def request(data=None):
                    conn = HTTPConnection(host.address, server.server_port, timeout=3)
                    try:
                        if data is None:
                            conn.request('GET', HTTP_PATH)
                        else:
                            conn.request('POST','/telemetry', json.dumps(data),
                                         {'Origin':host.origin, 'Content-Type':'application/json'})
                        result = conn.getresponse()
                        return result.status, result.read()
                    finally:
                        conn.close()
                self.assertEqual(request()[0], 404)
                self.assertEqual(request(dict(token='invalid',config=dict(http=True)))[0],401)
                self.assertEqual(request(dict(token=token,config=dict(http=True)))[0],200)
                code, payload = request()
                self.assertEqual(code, 200)
                self.assertEqual(json.loads(payload)['sig'], 0)
                adapter.snapshots = ([self.modem], monotonic()-60)
                host.export()
                self.assertEqual(json.loads(request()[1]), {})
                self.assertEqual(request(dict(token=token,config=dict(http=False)))[0],200)
                self.assertEqual(request()[0], 404)
            finally:
                server.shutdown()
                worker.join(3)
