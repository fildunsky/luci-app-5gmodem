import tempfile
import unittest
from ipaddress import IPv4Interface
from pathlib import Path
from unittest.mock import patch

from web_peer import RouterSession
from usb_pair import Controllers, save
from web_modems import lan_panel, lan_panels, USBPanel
from web_net import lan_interface


@patch('web_net.socket.if_nameindex', return_value=[(3, 'eth0')])
@patch('web_net.ipv4', return_value=IPv4Interface('192.168.42.2/24'))
class LANTest(unittest.TestCase):
    def test_board_name(self, ipv4, devices):
        session = RouterSession.__new__(RouterSession)
        session.lan_display = lambda: {'board':'Telstra 5G Modem 2 (Arcadyan AW1000 Ultra)'}
        self.assertEqual(session.router_label(), 'AW1000 Ultra LAN')
        session.lan_display = lambda: {'board':'Generic Router'}
        self.assertEqual(session.router_label(), 'Generic Router LAN')

    def test_onlink_only(self, ipv4, devices):
        self.assertEqual(lan_interface('192.168.42.1'), ('eth0', 'lan-3'))
        for value in ('localhost','192.168.42.2','192.168.42.255','192.168.42.0',
                      '192.168.43.1','127.0.0.1','169.254.1.1','192.0.2.1','::1'):
            with self.assertRaises(ValueError):
                lan_interface(value)
        devices.return_value.append((4, 'eth1'))
        with self.assertRaises(ValueError):
            lan_interface('192.168.42.1')

    def test_enrollment_separate_from_usb(self, ipv4, devices):
        panel = lan_panel('192.168.42.1')
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            store = Controllers(directory)
            self.assertEqual(list(lan_panels(directory)), [])
            save(store.path(panel), {'id':'test'})
            self.assertEqual(list(lan_panels(directory)), [panel])
            usb = USBPanel('1-1','1','0000:0000','usb0',panel.address)
            self.assertFalse(store.get(usb))
            ipv4.return_value = IPv4Interface('192.168.43.2/24')
            self.assertFalse(list(lan_panels(directory)))
            store.forget(panel)
            self.assertFalse(store.path(panel).exists())
