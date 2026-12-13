"""Synthetic SMS-DELIVER frames only. Never open a serial port."""
from contextlib import nullcontext
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import usb_sms as sms


def frame(body, *, header=b'', dcs=8, length=None):
    stamp = bytes.fromhex('62212110800100')
    prefix = bytes([0, 0x40 if header else 0, 4, 0x91, 0, 0, 0, dcs])
    data = header + body
    return prefix + stamp + bytes([len(data) if length is None else length]) + data


def record(index, flag, pdu):
    return f'+CMGL: {index},{flag},"",{len(pdu) - 1}\r\n{pdu.hex()}\r\n'.encode()


class USBStore(unittest.TestCase):
    def setUp(self):
        self.panel = SimpleNamespace(vidpid='19d2:0581')
        self.buffer = b''
        self.calls = []
        self.ready = record(1, 1, frame('Тест'.encode('utf-16-be')))
        self.extra = record(2, 0, frame('OK'.encode('utf-16-be')))
        self.reply = {'AT+CMGF?': b'+CMGF: 0\r\n',
                      'AT+CPMS?': b'+CPMS: "SM",2,15,"SM",2,15,"SM",2,15\r\n',
                      'AT+CMGL=1': self.ready, 'AT+CMGL=2': b'', 'AT+CMGL=3': b'',
                      'AT+CMGL=4': self.ready + self.extra}
        for change in (patch('usb_at.channel', return_value=(1, 4, 2, 130)),
                       patch('usb_at.claim', return_value=nullcontext(self.transfer))):
            change.start()
            self.addCleanup(change.stop)

    def transfer(self, data, timeout):
        if data:
            cmd = data.decode('ascii').strip()
            self.calls.append(cmd)
            self.buffer = self.reply[cmd] + b'OK\r\n'
            return
        response, self.buffer = self.buffer[:17], self.buffer[17:]
        return response

    def test_passive_poll_preserves_unread(self):
        rows = sms.read(self.panel)
        self.assertEqual((rows.used, rows.capacity, rows.unread, rows.store), (2, 15, 1, 'SM'))
        self.assertEqual(rows[0]['text'], 'Тест')
        self.assertEqual(rows[0]['number'], '+0000')
        self.assertEqual(rows[0]['time'], '2026-12-12 01:08:10')
        self.assertNotIn('AT+CMGL=4', self.calls)
        rows = sms.read(self.panel, include_new=True)
        self.assertEqual([x['text'] for x in rows], ['Тест', 'OK'])
        self.assertEqual(rows.unread, 0)
        self.assertEqual(self.calls.count('AT+CMGL=4'), 1)

    def test_multipart_and_septets(self):
        info = sms.deliver(frame('Б'.encode('utf-16-be'), header=bytes.fromhex('050003010202')))
        self.assertEqual((info['reference'], info['total'], info['part'], info['text']), (1, 2, 2, 'Б'))
        data = bytes.fromhex('e8329bfd06')
        self.assertEqual(sms.deliver(frame(data, dcs=0, length=5))['text'], 'hello')
        self.assertEqual(sms.septets((27 + (101 << 7)).to_bytes(2, 'little'), 0, 2), '€')
        self.assertEqual(sms.deliver(frame(data, dcs=0, length=5).replace(
            b'\x04\x91\0\0', b'\x09\xd0' + data))['number'], 'hello')

    def test_reject_incomplete_and_duplicate_records(self):
        for invalid in (self.ready * 2, self.ready.replace(b',1,', b',0,'), b'+CMGL: missing\r\n'):
            self.reply['AT+CMGL=1'] = invalid
            with self.assertRaises(ValueError):
                sms.read(self.panel)
        self.reply['AT+CMGF?'] = b'+CMGF: 1\r\n'
        with self.assertRaises(ValueError):
            sms.read(self.panel)
        self.assertNotIn('AT+CMGL=4', self.calls)
        self.panel.vidpid = '19d2:0536'
        with self.assertRaises(ValueError):
            sms.read(self.panel)
