"""Offline checks for the same verdicts used by the live OpenWrt stand."""
from pathlib import Path
import runpy
import unittest

from test_runtime_audit import shell


STAND = Path(__file__).resolve().parents[1] / 'stand-test'
judge = runpy.run_path(str(STAND / 'judge.py'))


class StandChecks(unittest.TestCase):
    def test_numeric_product_code(self):
        for response in ('ATI\r\n332\r\n', 'Manufacturer: Example', 'Model: Example'):
            self.assertTrue(judge['ati_answered'](response))
        for response in ('ATI\r\nOK', '332\nERROR', 'AT+CSQ', ''):
            self.assertFalse(judge['ati_answered'](response))

    def test_dynamic_dhcp_requires_the_same_device_and_both_links_up(self):
        up = {'up': True, 'l3_device': 'wwan0'}
        addr = {**up, 'ipv4-address': [{'address': '192.0.2.1'}]}
        online = judge['iface_online']
        self.assertTrue(online(addr, None))
        self.assertTrue(online(up, addr))
        self.assertFalse(online({**up, 'up': False}, addr))
        for child in (None, up, {**addr, 'l3_device': 'wwan1'}, {**addr, 'up': False}):
            self.assertFalse(online(up, child))

    def test_ping_waits_for_a_fresh_result(self):
        script = (STAND / 'stand/checks.sh').read_text()
        probe = script[script.index('ping_result()'):script.index('\nAT=$(cfg')]
        result = shell(probe.replace('"$R/netpri.sh"', 'netpri') + r"""
sleep() { :; }
jsonfilter() { cat; }
netpri() {
    case "$n" in
        0) echo pending1 ;;
        1) echo busy1 ;;
        *) echo ready ;;
    esac
}
ping_result example.invalid
""")
        self.assertEqual(result.stdout.strip(), 'ready')
