"""Portable builds, signed version selection, and Windows USB attachment."""
import base64
import hashlib
import json
from pathlib import Path
import runpy
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

import web_update as web
import windows_backend as windows


class PortableUpdates(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.release = self.root / 'release'
        self.release.mkdir()
        private = ec.generate_private_key(ec.SECP256R1())
        key = self.root / 'test.pem'
        key.write_bytes(private.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                              serialization.NoEncryption()))
        self.public = private.public_key().public_bytes(serialization.Encoding.PEM,
                                                       serialization.PublicFormat.SubjectPublicKeyInfo)
        self.key = self.root / 'feed/keys/5gmodem.pem'
        self.key.parent.mkdir(parents=True)
        self.key.write_bytes(self.public)
        for target in web.TARGETS:
            with ZipFile(self.root / f'5gmodem-web-99.0.0-{target}.zip', 'w') as archive:
                archive.writestr('app/target', target)
                archive.writestr('app/desktop/linux/build-version', 'PKG_VERSION:=99.0.0\n')
                archive.writestr('app/desktop/linux/web.py', '# test')
                archive.writestr('app/update.pem', self.public)
                archive.writestr('app/origin', 'example/project')
                archive.writestr('app/runtime/python.exe', 'test')
        sign = runpy.run_path(str(web.ROOT / '.github/scripts/sign-web.py'))['sign']
        sign('99.0.0', self.root, self.root, key)
        self.raw = (self.release / '5gmodem-web.json').read_bytes()

    def test_signed_metadata_matches_every_target(self):
        for target in web.TARGETS:
            latest, item = web.verify(self.raw, self.public, target)
            self.assertEqual(latest, '99.0.0')
            data = (self.release / f'5gmodem-web-{latest}-{target}.zip').read_bytes()
            self.assertEqual(item['size'], len(data))
            self.assertEqual(item['sha256'], hashlib.sha256(data).hexdigest())

    def test_tampered_index(self):
        obj = json.loads(self.raw)
        obj['data'] = base64.b64encode(b'{}').decode()
        with self.assertRaises(ValueError):
            web.verify(json.dumps(obj), self.public, 'linux')

    def test_select_only_after_complete_verification(self):
        up = web.Updates(True)
        up.home = self.root
        up.key = self.key
        selector = self.root / 'current'
        selector.write_text('previous')
        def fetch(urls, limit, destination=None, progress=None):
            if destination is None:
                return self.raw if urls[0].endswith('json') else b'notes'
            data = (self.release / urls[0].split('/')[-1]).read_bytes()
            destination.write_bytes(data)
            progress(len(data))
            return hashlib.sha256(data).hexdigest()

        with patch.object(web, 'download', fetch):
            up.worker('check')
            self.assertEqual(up.state['stage'], 'available')
            with self.assertRaises(ValueError):
                up.request('install', '98.0.0')
            with patch.object(web, 'download', return_value='bad'):
                up.worker('install')
                self.assertEqual(up.state['error'], 'invalid')
                self.assertEqual(selector.read_text(), 'previous')
            up.worker('check')
            up.worker('install')
            self.assertEqual(up.state['stage'], 'ready')
            self.assertTrue((self.root / 'versions' / selector.read_text() / 'desktop/linux/web.py').exists())

    def test_checkout_and_remote_are_read_only(self):
        up = web.Updates(False)
        up.item = {}
        up.state.update(latest='99.0.0')
        with self.assertRaises(ValueError):
            up.request('install', '99.0.0')

    def test_no_downgrade(self):
        up = web.Updates(True)
        up.key = self.key
        up.state.update(current='100.0.0')
        with patch.object(web, 'download', return_value=self.raw):
            up.worker('check')
        self.assertEqual(up.state['stage'], 'current')
        self.assertIsNone(up.item)

    def test_archive_cannot_escape_or_cross_platforms(self):
        archive = self.release / '5gmodem-web-99.0.0-linux.zip'
        with self.assertRaises(ValueError):
            web.activate(archive, self.root, '99.0.0', 'windows-amd64', self.public)
        with ZipFile(archive, 'a') as z:
            z.writestr('app/../escape', 'test')
        with self.assertRaises(ValueError):
            web.activate(archive, self.root, '99.0.0', 'linux', self.public)
        self.assertFalse((self.root / 'current').exists())

    def test_download_falls_back_to_release(self):
        from io import BytesIO
        response = BytesIO(b'ok')
        response.status, response.url = 200, 'https://example.invalid/release'
        with patch.object(web, 'urlopen', side_effect=[OSError(), response]):
            self.assertEqual(web.download(['https://example.invalid/feed', response.url], 20), b'ok')


class WindowsUSB(unittest.TestCase):
    def test_only_direct_usb_gateways(self):
        item = dict(idx=3, id=r'USB\VID_0000&PID_0000', name='Test USB', ip='10.1.2.2',
                    gateway='10.1.2.1', prefix=24, rx=10)
        links = windows.parse([item, dict(item, idx=4, id='PCI'), dict(item, idx=5, gateway='10.2.3.1')])
        self.assertEqual(list(links), ['usb3'])
        backend = windows.WindowsBackend.__new__(windows.WindowsBackend)
        backend.active = ''
        with patch.object(windows, '_links', links):
            self.assertEqual(backend.modems()[0]['vidpid'], '0000:0000')
            self.assertEqual(backend.exec('5gmodem.sh', ['cached'])['rx'], 10)
            with self.assertRaises(OSError):
                windows.bind(None, 'usb3', '10.1.2.9')


class WindowsTray(unittest.TestCase):
    def test_signal_uses_only_active_paired_device(self):
        from threading import RLock
        from types import SimpleNamespace
        from unittest.mock import Mock
        import windows_tray
        site = SimpleNamespace(lock=RLock(), sessions={})
        self.assertIsNone(windows_tray.signal(site))
        peer = Mock(spec=windows_tray.RouterSession)
        peer.remote = Mock(lock=RLock(), radio={'metrics': {'signal': '73'}})
        peer.remote.status.return_value = {'present': True, 'signal': 33}
        peer.native = Mock()
        peer.panel = peer.native.device.return_value.panel
        site.sessions[1] = SimpleNamespace(last=1, adapter=SimpleNamespace(inner=peer))
        self.assertEqual(windows_tray.signal(site), 73)
        peer.remote.radio = {}
        self.assertEqual(windows_tray.signal(site), 33)
        peer.remote.status.return_value['signal'] = '-'
        self.assertIsNone(windows_tray.signal(site))
        peer.remote.status.return_value['signal'] = 101
        self.assertIsNone(windows_tray.signal(site))
        peer.panel = None
        peer.remote.status.reset_mock()
        self.assertIsNone(windows_tray.signal(site))
        peer.remote.status.assert_not_called()
