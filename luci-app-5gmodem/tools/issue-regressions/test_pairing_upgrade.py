from pathlib import Path
import unittest


class PairingUpgrade(unittest.TestCase):
    def test_shared_install_keeps_identity_and_peers_only(self):
        package = Path(__file__).resolve().parents[2]
        make = (package / 'Makefile').read_text()
        lite = make.split('define Package/luci-app-5gmodem-lite/install')[1].split('endef')[0]
        self.assertIn('$(call Package/luci-app-5gmodem/install,$(1))', lite)
        files = (package / 'root/lib/upgrade/keep.d/5gmodem-pairing').read_text().splitlines()
        self.assertEqual(set(files), {'/etc/5gmodem/usb-api/' + name for name in
                                     ('peer.json', 'peers.json', 'cert.der', 'key.der')})
