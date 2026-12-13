"""No device commands. Use synthetic MBIM frames and a stand-in owner."""
import ctypes as c
from ctypes.util import find_library
from pathlib import Path
from struct import pack
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch, Mock

from connection import NetworkError
from direct_link import Owner
from direct_radio import Radio
from direct_ussd import Transaction, build, decode, encode, parse
from features import Features
from luci_adapter import LuCIAdapter
from sms_common import owner_key
from test_direct_link import Fake


class DirectUSSD(unittest.TestCase):
    def test_service_check(self):
        for service, expected in [("Service: 'ussd'\n CIDs: ussd (1)", True),
                                  ("Service: 'ussd'\n CIDs: unknown (2)", False),
                                  ("Service: 'sms'\n CIDs: read (2)", False)]:
            run = Mock(return_value="Services: (2)\n Service: 'basic-connect'\n " + service)
            radio = Radio(Fake(), run)
            self.assertIs(radio.has_ussd(), expected)
            self.assertIs(radio.has_ussd(), expected)
            run.assert_called_once()
            self.assertIn('-p', run.call_args.args)

    def test_packing(self):
        self.assertEqual(encode('ussd.start', '*100#'), (15, bytes.fromhex('aa180c3602')))
        for code in ('1', '*12345#', '*100#', '12345678', '9'*160):
            self.assertEqual(decode(1, *encode('ussd.reply', code)), dict(text=code, reply=True))
        self.assertEqual(encode('ussd.cancel', ''), (0,b''))
        for code in ('', '1\n2', '1'*161, 'AT'):
            with self.assertRaises(ValueError):
                encode('ussd.start', code)
        self.assertIn('error', decode(5, 0, b''))

    @unittest.skipUnless(find_library('mbim-glib') and find_library('qmi-glib'), 'needs libmbim and libqmi')
    def test_native_libmbim(self):
        from qmi_thermal import PTR, U, binding
        lib = c.CDLL(find_library('mbim-glib'))
        new = binding(lib, 'mbim_message_new', PTR, c.c_char_p, U)
        release = binding(lib, 'mbim_message_unref', None, PTR)
        for action, code in [('ussd.start', '*100#'), ('ussd.reply', '1'), ('ussd.cancel', '')]:
            message = build(lib, action, code, None)
            self.assertTrue(message)
            release(message)
        data = 'Тест'.encode('utf-16-be')
        body = pack('<5I', 1, 0, 0x48, 20, len(data)) + data
        raw = (pack('<5I', 0x80000003, 48 + len(body), 1, 1, 0)
               + bytes.fromhex('e550a0c85e82479e82f710abf4c3351f') + pack('<3I', 1, 0, len(body)) + body)
        reply = new(raw, len(raw))
        try:
            self.assertEqual(parse(lib, reply, False), dict(text='Тест', reply=True))
        finally:
            release(reply)
        raw = raw[:40] + pack('<II', 2, 0)
        raw = raw[:4] + pack('<I', len(raw)) + raw[8:]
        reply = new(raw, len(raw))
        try:
            request = Transaction('ussd.start')
            self.assertIn('MBIM', request.complete(lib, reply)['error'])
            request.indication = {'text': 'Test', 'reply': False}
            self.assertEqual(request.complete(lib, reply), request.indication)
        finally:
            release(reply)

    def test_web_to_owner(self):
        with TemporaryDirectory() as tmp:
            ui = LuCIAdapter(Features(None, Path(tmp)))
            self.addCleanup(ui.close)
            device = Fake()
            device.lease = None
            owner = Owner(device)
            modem = dict(device.snapshot(), sim_state='ready', mode='4G', capabilities=['ussd'])
            owner.publish(modem)
            ui.update(dict(modems=[modem]))
            path = '/usr/share/5gmodem/ussd.sh'
            def send(port, action, ident, args):
                self.assertEqual(port, device.port)
                return owner.request(action, ident, args)
            with patch('direct_client.request', side_effect=send), patch('direct_ussd.exchange', return_value=dict(text='test',reply=True)) as run:
                self.assertFalse(ui.exec(path, ['send','*100#']))
                ui.ussd_jobs[device.id].result(2)
                self.assertTrue(ui.exec(path, ['status'])['continue'])
                self.assertFalse(ui.exec(path, ['reply','2']))
                ui.ussd_jobs[device.id].result(2)
                ui.exec(path, ['cancel'])
                self.assertEqual([x.args[1] for x in run.call_args_list], ['ussd.start','ussd.reply','ussd.cancel'])
                with self.assertRaises(NetworkError):
                    owner.request('ussd.start', device.id, ['wrong-sim', '*100#'])
                owner.publish(modem, external=True)
                with self.assertRaises(NetworkError):
                    owner.request('ussd.start', device.id, [owner_key(modem), '*100#'])
                self.assertEqual(run.call_count, 3)
