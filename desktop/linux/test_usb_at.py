"""Exercise the real band profile with synthetic USB bulk transfers."""
from contextlib import nullcontext
import unittest
from unittest.mock import patch
from types import SimpleNamespace

import usb_at

ALL = '197,0,8,0,32,0,0,0'
ONE = '64,0,0,0,0,0,0,0'


class Radio:
    def __init__(self):
        self.current = ALL
        self.power = 1
        self.buffer = b''
        self.commands = []
        self.failure = ''
        self.resume = 0
        self.config = '17,0,1,2'

    def snapshot(self):
        return dict(ZLTEBAND='+ZLTEBAND: ' + self.current + ',0',
                    ZLTEAMTBAND='+ZLTEAMTBAND: ' + ALL + ',0')

    def transfer(self, data, timeout):
        if not data:
            reply, self.buffer = self.buffer, b''
            return reply
        command = data.decode('ascii').strip()
        self.commands.append(command)
        reply = ''
        if command == 'AT^SYSCONFIG?':
            reply = '^SYSCONFIG: ' + self.config
        elif command.startswith('AT^SYSCONFIG='):
            if self.failure != 'reject':
                self.config = command.partition('=')[2]
        elif command in usb_at.BANDS:
            if self.failure == 'delayed' and self.resume:
                self.failure = ''
                self.buffer = b'\r\n+CME ERROR: 8012\r\n'
                return
            reply = self.snapshot()[usb_at.BANDS[command]]
        elif command == 'AT+CFUN?':
            reply = '+CFUN: ' + str(self.power)
        elif command == 'AT+CFUN=0':
            self.power = 0
        elif command == 'AT+CFUN=1':
            self.resume += 1
            if self.failure == 'busy' and self.resume == 1:
                self.buffer = b'\r\n+CME ERROR: 8012\r\n'
                return
            self.power = 1
            if self.failure == 'lost':
                self.current = ALL
        elif command.startswith('AT+ZLTEBAND=') and not self.power:
            if self.failure == 'io':
                raise OSError('USB unavailable')
            if self.failure != 'reject':
                self.current = command.partition('=')[2]
            if self.failure == 'timeout':
                return
        else:
            raise AssertionError('Unexpected command ' + command)
        self.buffer = (reply + '\r\nOK\r\n').encode()


class USBWriteTest(unittest.TestCase):
    def setUp(self):
        self.radio = Radio()
        self.panel = SimpleNamespace(vidpid='19d2:0581')
        self.original = self.radio.snapshot()
        for change in (patch('usb_at.channel', return_value=(1, 4, 2, 130)),
                       patch('usb_at.claim', return_value=nullcontext(self.radio.transfer)),
                       patch('usb_at.sleep'), patch('usb_at._BRIDGE', 'sleep() { :; }\n' + usb_at._BRIDGE)):
            change.start()
            self.addCleanup(change.stop)

    def apply(self, args):
        usb_at.apply_bands(self.panel, self.original, args)

    def test_manual_requires_one_command_and_present_channel(self):
        self.assertIn('+CFUN: 1', usb_at.manual(self.panel, 'AT+CFUN?'))
        for invalid in ['AT\rAT', 'AT\n', 'not AT', 'AT' + 'x'*511]:
            with self.assertRaises(ValueError):
                usb_at.manual(self.panel, invalid)
        with patch('usb_at.channel', return_value=None), self.assertRaises(ValueError):
            usb_at.manual(self.panel, 'AT')
        self.assertEqual(self.radio.commands, ['AT+CFUN?'])

    def test_select_and_restore(self):
        self.apply(['lte=7'])
        self.assertEqual(self.radio.current, ONE)
        self.assertEqual(self.radio.power, 1)
        self.original = self.radio.snapshot()
        self.apply(['lte=default'])
        self.assertEqual(self.radio.current, ALL)
        self.assertEqual(self.radio.power, 1)

    def test_noop_and_rejected_inputs_do_not_stop_radio(self):
        self.apply(['lte=default'])
        self.apply(['lte=38 20 8 7 3 1'])
        for args in ([], ['lte=0'], ['lte='], ['lte=3 3'], ['3g=1'], ['lte=2'], ['lte=7', 'lte=3'],
                     ['lte=7\n'], ['lte=3;'], ['lte=38', 'nsa=78']):
            with self.assertRaises(ValueError):
                self.apply(args)
        self.radio.current = ONE
        with self.assertRaises(ValueError):
            self.apply(['lte=1'])
        self.radio.current = ALL
        self.radio.power = 0
        with self.assertRaises(ValueError):
            self.apply(['lte=1'])
        self.assertFalse(any('=' in cmd for cmd in self.radio.commands))

    def test_incomplete_or_unrecognized_masks(self):
        for value in (ALL + ',1', ALL + ',0,0', '197,0', '256,0,0,0,0,0,0,0', '0,0,0,0,0,0,0,0',
                      '2,0,0,0,0,0,0,0', ALL + '\n+ZLTEBAND: ' + ONE):
            with self.assertRaises(ValueError):
                usb_at.selection(dict(self.original, ZLTEBAND='+ZLTEBAND: ' + value))
        self.panel.vidpid = '19d2:0536'
        with self.assertRaises(ValueError):
            self.apply(['lte=7'])
        self.assertFalse(self.radio.commands)

    def test_radio_restored_after_failed_write(self):
        for failure in ('io', 'reject', 'lost'):
            self.radio.failure = failure
            with self.assertRaises(OSError):
                self.apply(['lte=7'])
            self.assertEqual(self.radio.power, 1)
            self.assertEqual(self.radio.current, ALL)

    def test_confirm_silent_write_and_retry_busy_radio(self):
        self.radio.failure = 'timeout'
        self.apply(['lte=7'])
        self.assertEqual(self.radio.current, ONE)
        self.radio.resume = 0
        self.radio.failure = 'busy'
        self.original = self.radio.snapshot()
        self.apply(['lte=default'])
        self.assertEqual(self.radio.power, 1)
        self.assertEqual(self.radio.current, ALL)

    def test_confirm_after_transient_busy(self):
        self.radio.failure = 'delayed'
        self.apply(['lte=7'])
        self.assertEqual(self.radio.power, 1)
        self.assertEqual(self.radio.current, ONE)

    def test_shared_mode_preserves_configuration(self):
        self.assertEqual(usb_at.mode(self.panel), '4')
        for number, setting in [('1', '2'), ('8', '13'), ('2', '14'), ('4', '17')]:
            self.assertEqual(usb_at.mode(self.panel, number), number)
            self.assertEqual(self.radio.config, setting + ',0,1,2')
        self.radio.failure = 'reject'
        with self.assertRaises(ValueError):
            usb_at.mode(self.panel, '1')
        self.radio.config = '17,0'
        with self.assertRaises(ValueError):
            usb_at.mode(self.panel, '1')
        self.assertEqual(self.radio.current, ALL)
