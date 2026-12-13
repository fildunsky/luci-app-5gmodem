"""Synthetic incoming SMS and read-only direct transport tests."""
import ctypes as c
from ctypes.util import find_library
from pathlib import Path
from struct import pack
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch, Mock

from connection import NetworkError
from direct_sms import inbox, mbim_parse, wms_store
from features import Features
from luci_adapter import LuCIAdapter, port_for
from test_usb_sms import frame

PDU = frame('Тест'.encode('utf-16-be'))
BRIDGE = '/usr/share/5gmodem/smsbridge.sh'


class DirectSMS(unittest.TestCase):
    @unittest.skipUnless(find_library('mbim-glib') and find_library('qmi-glib'), 'needs libmbim and libqmi')
    def test_native_mbim_deserializer(self):
        from qmi_thermal import PTR, U, binding
        lib = c.CDLL(find_library('mbim-glib'))
        uuid = binding(lib, 'mbim_uuid_from_service', PTR, U)
        new = binding(lib, 'mbim_message_new', PTR, c.c_char_p, U)
        release = binding(lib, 'mbim_message_unref', None, PTR)
        record = pack('<4I', 4, 0, 16, len(PDU)) + PDU
        body = pack('<4I', 0, 1, 16, len(record)) + record
        raw = (pack('<5I', 0x80000003, 48 + len(body), 1, 1, 0)
               + c.string_at(uuid(2), 16) + pack('<3I', 2, 0, len(body)) + body)
        reply = new(raw, len(raw))
        try:
            self.assertEqual(mbim_parse(lib, reply), [(4, True, PDU)])
        finally:
            release(reply)

    def test_read_only_wms_sim_and_nv_records(self):
        for store in (0, 1):
            query = Mock(side_effect=[pack('<IIBIB', 2, 4, 1, 7, 2), pack('<BBH', 1, 6, len(PDU)) + PDU])
            self.assertEqual(wms_store(query, store), [(8 + store, True, PDU)])
            self.assertEqual([c.args[0] for c in query.call_args_list], [0x31, 0x22])
            self.assertEqual(query.call_args.args[1][0], (1, pack('<BI', store, 4)))
        with self.assertRaises(ValueError):
            wms_store(lambda *args: pack('<I', 1), 0)

    def test_web_and_unread(self):
        with patch('direct_sms.mbim_read', return_value=[(3, True, PDU)]), patch('direct_sms.qmi_read') as qmi:
            rows = inbox('/dev/cdc-wdm9', 'mbim-qmi')
            self.assertEqual(rows[0]['text'], 'Тест')
            qmi.assert_not_called()
        with TemporaryDirectory() as tmp:
            adapter = LuCIAdapter(Features(None, Path(tmp)))
            self.addCleanup(adapter.close)
            device = dict(transport='direct', control='mbim', capabilities=['sms_read'], name='Test',
                          primary_port='cdc-wdm9', id='direct:cdc-wdm9:1:2', statistics_id='test')
            adapter.update(dict(modems=[device]))
            port = port_for(device)
            with patch('direct_client.request', return_value=dict(messages=rows)) as call:
                self.assertIn('used: 1', adapter.exec(BRIDGE, ['status', 'SM', port]))
                self.assertEqual(adapter.exec(BRIDGE, ['newcount']), '1')
                data = adapter.exec(BRIDGE, ['recv', 'SM', port])
                self.assertTrue(data['read_only'])
                self.assertEqual(data['msg'][0]['content'], 'Тест')
                self.assertEqual(data['msg'][0]['native_read'], 0)
                adapter.exec(BRIDGE, ['markread', '3'])
                self.assertEqual(adapter.exec(BRIDGE, ['newcount']), '0')
                call.assert_called_once()
                with self.assertRaises(ValueError):
                    adapter.exec(BRIDGE, ['delete-start', '3'])
                with self.assertRaises(ValueError):
                    adapter.exec(BRIDGE, ['send', '000', 'test'])
                device['details'] = dict(identity={'iccid': '0'*20})
                call.side_effect = NetworkError('failure')
                self.assertIn('error', adapter.exec(BRIDGE, ['recv', 'SM', port]))
                self.assertEqual(call.call_count, 2)
