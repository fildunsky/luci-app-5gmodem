"""Simulate installation over an existing user file with BusyBox ash."""
import json
from pathlib import Path
import tempfile
import unittest

from test_runtime_audit import ROOT, shell


class AtFavorites(unittest.TestCase):
    def test_full_and_lite_do_not_replace_the_runtime_file(self):
        path = '/etc/5gmodem/modem/at-favorites.json'
        root = ROOT / 'root'
        setup = '57-5gmodem-at-favorites.sh'
        make = (ROOT / 'Makefile').read_text()
        self.assertIn('sh /etc/uci-defaults/' + setup, make)
        self.assertIn('Package/luci-app-5gmodem-lite/postinst = $(Package/luci-app-5gmodem/postinst)', make)
        self.assertFalse((root / path.lstrip('/')).exists())
        self.assertIn(path, (root / 'lib/upgrade/keep.d/5gmodem-favorites').read_text().splitlines())
        acl = json.loads((root / 'usr/share/rpcd/acl.d/luci-app-5gmodem.json').read_text())
        for access in ('read', 'write'):
            self.assertEqual(acl['luci-app-5gmodem'][access]['file'][path], [access])
        with tempfile.TemporaryDirectory() as tmp:
            init = (root / 'etc/uci-defaults' / setup).read_text().replace('/etc/', tmp + '/etc/')
            target = Path(tmp + path)
            self.assertEqual(shell(init).returncode, 0)
            self.assertEqual(target.stat().st_mode & 0o777, 0o600)
            self.assertEqual(json.loads(target.read_text()), {})
            content = '{"fixture":[{"type":"cmd","name":"Signal","code":"AT+CSQ"}]}'
            target.write_text(content)
            for _ in range(2):
                self.assertEqual(shell(init).returncode, 0)
                self.assertEqual(target.read_text(), content)
