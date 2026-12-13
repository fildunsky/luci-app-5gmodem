"""Simulate a single USB FM350. Never touch system interfaces or real AT ports."""
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from types import SimpleNamespace
import os
import pty
from time import sleep
import tty
import unittest

from connection import NetworkError
from direct_fibocom import Fibocom, exchange, serial_interface
from profile_audit import FIXTURES, answer


class FibocomTests(unittest.TestCase):
    def setUp(self):
        self.commands = []
        self.rows = {
            'AT+CPIN?': '+CPIN: READY',
            'AT+CEREG?': '+CEREG: 2,1',
            'AT+COPS?': '+COPS: 0,2,"00101",13',
            'AT+CGACT?': '+CGACT: 2,1\n+CGACT: 1,1',
            'AT+CGDCONT?': '+CGDCONT: 2,"IP","other"\n+CGDCONT: 1,"IPV4V6","example"',
            'AT+CGATT?': '+CGATT: 1',
            'AT+CGPADDR=1': '+CGPADDR: 1,"2001:db8::1","192.0.2.10"',
            'AT+CGCONTRDP=1': '+CGCONTRDP: 1,5,"example","192.0.2.10.255.255.255.240","192.0.2.1","192.0.2.2","192.0.2.3"',
            'AT+GTACT?': '+GTACT: 17,3,6,101,103,5078',
            'AT+GTSENRDTEMP=1': '+GTSENRDTEMP: 1,38000',
        }
        def query(cmd, **kwargs):
            self.commands.append(cmd)
            if cmd == 'AT+CGACT=1,1':
                self.rows['AT+CGACT?'] = '+CGACT: 1,1'
                return ''
            if cmd in self.rows:
                return self.rows[cmd]
            return answer(FIXTURES/'0e8d7127/p1361-nsa', cmd)
        self.radio = Fibocom(SimpleNamespace(profile='usb/0e8d7127'), query)

    def test_sim_fields_cached_only_for_ready_card(self):
        self.rows.update({'AT+CGSN': '000000000000000', 'AT+CIMI': '123456789012345',
                          'AT+CCID': None, 'AT+ICCID': '+ICCID: "00000000000000000000"',
                          'AT+CNUM': '+CNUM: "","+00000000000",145'})
        for _ in range(2):
            details = self.radio.read()['details']
            self.assertEqual(details['identity'], dict(imei='0'*15, imsi='123456789012345', iccid='0'*20))
            self.assertEqual(details['phone'], '+00000000000')
        self.assertEqual(self.commands.count('AT+CIMI'), 1)
        self.rows['AT+CPIN?'] = '+CPIN: SIM PIN'
        self.assertNotIn('details', self.radio.read())
        self.rows['AT+CPIN?'] = '+CPIN: READY'
        self.rows['AT+CIMI'] = '0'*15
        self.assertEqual(self.radio.read()['details']['identity']['imsi'], '0'*15)

    def test_existing_link_and_address_change(self):
        setup = self.radio.start('example')
        self.assertEqual(setup, ('192.0.2.10/28', '192.0.2.1', ['192.0.2.2','192.0.2.3']))
        self.assertTrue(self.radio.state())
        self.rows['AT+CGPADDR=1'] = '+CGPADDR: 1,"192.0.2.11"'
        self.assertFalse(self.radio.state())
        self.radio.stop()
        self.assertFalse(any(cmd.startswith('AT+CGACT=') for cmd in self.commands))

    def test_inactive_matching_context_activated_once(self):
        self.rows['AT+CGACT?'] = '+CGACT: 1,0'
        self.radio.start('example')
        self.radio.stop()
        self.assertEqual([x for x in self.commands if x.startswith('AT+CGACT=')], ['AT+CGACT=1,1'])

    def test_ambiguous_context_cannot_change_modem(self):
        for cmd, response in [('AT+CGACT?', '+CGACT: 2,1'), ('AT+CGDCONT?', '+CGDCONT: 1,"IP","other"'),
                              ('AT+CGDCONT?', '+CGDCONT: 1,"IPV6","example"'), ('AT+CGATT?', '+CGATT: 0'),
                              ('AT+CGPADDR=1', '+CGPADDR: 1,"0.0.0.0"'),
                              ('AT+CGCONTRDP=1', '+CGCONTRDP: 1,5,"test","192.0.2.11","192.0.2.1"')]:
            before = self.rows[cmd]
            self.rows[cmd] = response
            with self.subTest(cmd=cmd), self.assertRaises(NetworkError):
                self.radio.start('example')
            self.rows[cmd] = before
        self.assertFalse(any(cmd.startswith(('AT+CGACT=', 'AT+CGDCONT=', 'AT+CFUN=')) for cmd in self.commands))

    def test_shared_parser_and_one_request_per_measurement(self):
        row = self.radio.read()
        self.assertEqual(row['serving_cell'], {'pci':223, 'earfcn':1721})
        self.assertEqual(row['band'], 'B3')
        self.assertEqual(row['temp'], 38)
        self.assertIn('n79', row['luci']['mode'])
        self.assertEqual(row['profile_bands']['enabled'].split(), ['1','3'])
        self.assertIn('78', row['profile_bands']['enabled5gnsa'])
        self.assertEqual(row['signal'], int(row['luci']['signal']))
        self.assertFalse(row['roaming'])
        self.radio.read()
        self.assertEqual(self.commands.count('AT+GTACT?'), 1)
        self.rows['AT+CPIN?'] = '+CPIN: SIM PIN'
        self.assertNotIn('profile_bands', self.radio.read())

    def test_data_interface_is_bound_to_physical_modem(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            usb = root/'1-1'
            port = usb/'1-1:1.6'
            tty_node = port/'ttyUSB3'
            tty_node.mkdir(parents=True)
            (usb/'subsystem').symlink_to(root/'usb')
            (usb/'idVendor').write_text('0e8d')
            (usb/'idProduct').write_text('7127')
            (port/'bInterfaceNumber').write_text('06')
            for n in ('04', '00'):
                data = usb/('1-1:1.'+n[1])
                (data/'net').mkdir(parents=True)
                (data/'bInterfaceNumber').write_text(n)
                (data/'driver').symlink_to(root/'rndis_host')
            self.assertEqual(serial_interface(tty_node), data)
            (usb/'idProduct').write_text('0000')
            with self.assertRaises(NetworkError):
                serial_interface(tty_node)

    def test_serial_fragmented_reply_and_timeout(self):
        master, slave = pty.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        tty.setraw(slave)
        def command():
            os.read(master, 32)
            os.write(master, b'AT+CGATT?\r\n+CGATT: 1\r\nO')
            sleep(.01)
            os.write(master,b'K\r\n')
        worker = Thread(target=command, daemon=True)
        worker.start()
        self.assertEqual(exchange(slave, 'AT+CGATT?', 1), '+CGATT: 1')
        worker.join(1)
        with self.assertRaises(NetworkError):
            exchange(slave, 'AT+CGATT?', .02)
