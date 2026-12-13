import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from test_android_samsung import Stand
from test_runtime_audit import SHARE


PARSER = SHARE / 'openstick-api.uc'


class OpenStickDetection(unittest.TestCase):
    def test_rndis_replaces_cached_serial_modem(self):
        with tempfile.TemporaryDirectory() as d:
            device = Stand(d, '18d1', 'd001')
            (device.usb / 'product').write_text('HandsomeMod Device\n')
            device.rndis()
            record, = device.listmodems(
                "5gmodem.m_1_1.model='UFI003 (MSM8916)'\n"
                "5gmodem.m_1_1.vidpid='05c6:90b4'\n"
                "5gmodem.m_1_1.at_port='/dev/ttyUSB0'\n")
            self.assertEqual((record['model'], record['vidpid'], record['tether']),
                             ('AI OpenStick', '18d1:d001', 'router'))
            self.assertEqual((record['tty'], record['net']), ([], ['usb0']))
            device.serial()
            result = device.run('openstick_netdev "' + str(device.usb) + '"',
                                ('lib.sh', ('openstick_netdev',)))
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(result.stdout, '')

    def test_argv_works_without_javascript_destructuring(self):
        # The ucode interpreter shipped with OpenWrt rejects this at parse time.
        self.assertNotRegex(PARSER.read_text(), r'\b(?:let|const)\s*\[')


@unittest.skipUnless(shutil.which('ucode'), 'ucode with the fs module is required')
class OpenStickResponses(unittest.TestCase):
    def parse(self, payload, *args):
        result = subprocess.run(['ucode', str(PARSER), *args], input=json.dumps(payload),
                                text=True, capture_output=True, timeout=5)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_status_and_network_modes(self):
        data = {'modem': {'present': True, 'connected': True, 'technology': 'lte',
                          'operator': 'Demo', 'signal': 75, 'mode': '4g',
                          'available': ['auto', '2g', '3g', '4g']}}
        info = self.parse(data, 'snapshot', '', '1-1', 'modem', 'usb0', '192.0.2.1', '192.0.2.2')
        self.assertEqual([info[k] for k in ('path', 'iface', 'netdev', 'gateway', 'ipaddr')],
                         ['1-1', 'modem', 'usb0', '192.0.2.1', '192.0.2.2'])
        self.assertEqual((info['signal'], info['operator_name'], info['mode']), ('75', 'Demo', 'LTE'))
        modes = self.parse(data, 'bands')
        self.assertEqual(modes['currentmode'], '4')
        self.assertEqual([item['label'] for item in modes['modes']], ['Auto', '2G', '3G', '4G'])

    def test_modem_temperature_and_cpu_clusters(self):
        data = {'modem': {'present': True}, 'temperatures': [
            {'name': 'Ядра 2–3', 'celsius': 45}, {'name': 'Ядра 0–1', 'celsius': 43},
            {'name': 'Графика', 'celsius': 41}, {'name': 'Модем', 'celsius': 39},
            {'name': 'Доп. термозона SoC', 'celsius': 51}, None]}
        info = self.parse(data, 'snapshot')
        self.assertEqual(info['mtemp'], '39 &deg;C')
        self.assertCountEqual(info['temps'].split(), ['modem=39', 'cpu=45', 'gpu=41'])
        self.assertNotIn('temps', self.parse(data, 'bands'))
        for value in (None, '45', 255):
            data['temperatures'][3]['celsius'] = value
            info = self.parse(data, 'snapshot')
            self.assertNotIn('mtemp', info)
            self.assertNotIn('temps', info)

    def test_incoming_and_outgoing_sms(self):
        data = [{'id': 'demo', 'text': 'Sample', 'time': '2026-01-02T03:04:05Z'}]
        self.assertEqual(self.parse(data, 'count'), 1)
        with tempfile.TemporaryDirectory() as d:
            seen = set()
            for direction in ('in', 'out'):
                ids = Path(d) / direction
                msg, = self.parse(data, 'sms', direction, str(ids))['msg']
                self.assertEqual(msg['content'], 'Sample')
                self.assertEqual(json.loads(ids.read_text())[str(msg['index'])], 'demo')
                seen.add(msg['index'])
            self.assertEqual(len(seen), 2)
