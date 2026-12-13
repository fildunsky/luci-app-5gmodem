"""Simulated QMI DMS and NAS through the direct Linux band adapter."""
from struct import pack
import unittest
from unittest.mock import Mock, patch

import direct_bands
from qmi_bands import decode, masks


class BandSession(unittest.TestCase):
    def setUp(self):
        self.caps = {1: pack('<Q', 1 << 7 | 1 << 22), 0x10: pack('<Q', 69)}
        self.prefs = {0x11: pack('<H', 28), 0x12: self.caps[1], 0x15: pack('<Q', 69 | 1 << 34)}
        self.writes = []

    def dm(self, message):
        self.assertEqual(message, 0x45)
        return self.caps

    def nas(self, message, payload):
        if message == 0x34:
            return dict(self.prefs)
        self.assertEqual(message, 0x33)
        data = decode(payload, False)
        self.assertEqual(data.pop(0x17), bytes([1]))
        self.writes.append(data)
        for tag, value in data.items():
            self.prefs[0x23 if tag == 0x24 else tag] = value
        return {}

    def send(self, action, *args):
        return direct_bands.selection(self.dm, self.nas, action, list(args))

    def test_only_edited_bands_and_mask_confirmation(self):
        before = self.send('read')
        self.assertEqual(before['currentmode'], '28')
        self.assertEqual(before['enabled'], [1, 3, 7])
        self.assertEqual(self.send('setall', 'lte=7'), dict(before, enabled=[7]))
        self.assertEqual(self.writes, [{0x15: pack('<Q', 64 | 1 << 34)}])
        self.send('setall', 'lte=7')
        self.assertEqual(len(self.writes), 1)
        self.assertEqual(self.send('setall', 'lte=default'), before)

    def test_extended_masks_preserve_unknown_high_bits(self):
        self.caps[0x12] = pack('<4H', 3, 3, 7, 66)
        self.prefs[0x23] = (68 | 1 << 65 | 1 << 199).to_bytes(32, 'little')
        self.assertEqual(self.send('read')['enabled'], [3, 7, 66])
        self.assertEqual(self.send('setall', 'lte=66')['enabled'], [66])
        self.assertEqual(self.writes, [{0x24: (1 << 65 | 1 << 199).to_bytes(32, 'little')}])
        del self.prefs[0x23]
        with self.assertRaises(ValueError):
            self.send('setall', 'lte=3')
        with self.assertRaises(ValueError):
            masks({0x23: b'short'})

    def test_mode_never_writes_bands(self):
        self.assertEqual(self.send('setmode', '16')['currentmode'], '16')
        self.assertEqual(self.writes, [{0x11: pack('<H', 16)}])
        self.prefs[0x11] = pack('<H', 16 | 64)
        self.assertFalse(self.send('read')['modes'])
        with self.assertRaises(ValueError):
            self.send('setmode', '16')
        self.assertEqual(len(self.writes), 1)

    def test_no_write_for_bad_selection(self):
        for args in (('setall',), ('setall', 'lte=7', 'lte=1'), ('setall', 'lte='),
                     ('setall', 'lte=20'), ('setmode', '0'), ('setmode', '16', '8'),
                     ('setall', 'nsa=1'), ('read', 'lte=7')):
            with self.assertRaises(ValueError):
                self.send(*args)
        self.assertFalse(self.writes)

    @patch('qmi_bands.sleep')
    def test_no_false_success_for_ignored_command(self, _sleep):
        nas = Mock(side_effect=lambda m, b: self.prefs if m == 0x34 else {})
        with self.assertRaisesRegex(ValueError, 'confirm'):
            direct_bands.selection(self.dm, nas, 'setall', ['lte=7'])
        self.assertEqual(sum(call.args[0] == 0x33 for call in nas.call_args_list), 1)
