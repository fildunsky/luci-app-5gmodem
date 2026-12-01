import os
from pathlib import Path
import tempfile
import unittest

from test_runtime_audit import SHARE, shell


FEED = 'https://fildunsky.github.io/luci-app-5gmodem'
SETTINGS = {
    'apk': ('apk/repositories.d/customfeeds.list', f'{FEED}/apk/packages.adb',
            '5gmodem/feed-apk/5gmodem.pem', 'apk/keys/5gmodem.pem'),
    'opkg': ('opkg/5gmodem.conf', f'src/gz 5gmodem {FEED}/opkg',
             '5gmodem/feed-usign.pub', 'opkg/keys/6520e0d695a18964'),
}


class FeedKey(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.temp = Path(directory.name)
        self.etc = self.temp / 'etc'
        self.binary = self.temp / 'bin'
        self.binary.mkdir()
        src = (SHARE / 'feed-key.sh').read_text()
        self.src = src.replace('/usr/share/5gmodem/keys', str(SHARE / 'keys'))
        self.src = self.src.replace('/etc/', str(self.etc) + '/')
        self.env = dict(os.environ, PATH=f'{self.binary}:/usr/bin:/bin')

    def configure(self, manager, signature=True):
        for name, script in ((manager, 'exit 0'), ('usign', 'echo 6520e0d695a18964')):
            path = self.binary / name
            path.write_text(f'#!/bin/sh\n{script}\n')
            path.chmod(0o755)
        if manager == 'opkg':
            self.write('opkg.conf', 'option check_signature\n' if signature else '')

    def write(self, name, contents):
        path = self.etc / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(contents)
        return path

    def assert_configured(self, manager):
        name, entry, first, second = SETTINGS[manager]
        self.assertEqual(shell(self.src, self.env).returncode, 0)
        original_feed = (self.etc / name).stat().st_ino
        self.assertEqual(shell(self.src, self.env).returncode, 0)
        self.assertEqual((self.etc / name).read_text(), entry + '\n')
        self.assertEqual((self.etc / name).stat().st_ino, original_feed)
        key = SHARE / 'keys' / ('5gmodem.pem' if manager == 'apk' else '5gmodem.pub')
        for destination in (first, second):
            self.assertEqual((self.etc / destination).read_bytes(), key.read_bytes())

    def test_registers_apk_feed_with_keys(self):
        self.configure('apk')
        self.assert_configured('apk')

    def test_registers_opkg_feed_with_keys(self):
        self.configure('opkg')
        self.assert_configured('opkg')

    def test_preserves_an_existing_config_file(self):
        self.configure('apk')
        path = self.write('apk/repositories.d/5gmodem.list', '# Feed disabled locally\n')
        self.assertEqual(shell(self.src, self.env).returncode, 0)
        self.assertEqual(path.read_text(), '# Feed disabled locally\n')
        self.assertFalse((self.etc / SETTINGS['apk'][0]).exists())

    def test_moves_previous_apk_feed_into_customfeeds(self):
        self.configure('apk')
        name, entry, *_ = SETTINGS['apk']
        original = '# Third-party packages\nhttps://example.invalid/packages.adb'
        path = self.write(name, original)
        old = self.write('apk/repositories.d/5gmodem.list', entry + '\n')
        for _ in range(2):
            self.assertEqual(shell(self.src, self.env).returncode, 0)
            self.assertFalse(old.exists())
            self.assertEqual(path.read_text(), f'{original}\n{entry}\n')

    def test_removes_duplicate_legacy_apk_feed(self):
        self.configure('apk')
        name, entry, *_ = SETTINGS['apk']
        old = self.write('apk/repositories.d/5gmodem.list', entry + '\n')
        custom = self.write(name, f'@modems {entry}\n')
        self.assertEqual(shell(self.src, self.env).returncode, 0)
        self.assertFalse(old.exists())
        self.assertEqual(custom.read_text(), f'@modems {entry}\n')

    def test_does_not_duplicate_a_tagged_apk_entry(self):
        self.configure('apk')
        entry = f'@modems {SETTINGS["apk"][1]}\n'
        path = self.write('apk/repositories', entry)
        self.assertEqual(shell(self.src, self.env).returncode, 0)
        self.assertEqual(path.read_text(), entry)
        self.assertFalse((self.etc / SETTINGS['apk'][0]).exists())

    def test_respects_existing_opkg_source_name(self):
        self.configure('opkg')
        entry = 'src/gz 5gmodem https://example.invalid/signed-mirror\n'
        path = self.write('opkg/customfeeds.conf', entry)
        self.assertEqual(shell(self.src, self.env).returncode, 0)
        self.assertEqual(path.read_text(), entry)
        self.assertFalse((self.etc / SETTINGS['opkg'][0]).exists())

    def test_does_not_duplicate_the_opkg_url_under_another_name(self):
        self.configure('opkg')
        self.write('opkg/customfeeds.conf', f'src/gz modems {FEED}/opkg/\n')
        self.assertEqual(shell(self.src, self.env).returncode, 0)
        self.assertFalse((self.etc / SETTINGS['opkg'][0]).exists())

    def test_does_not_enable_a_feed_with_an_unexpected_key(self):
        self.configure('apk')
        path = self.write(SETTINGS['apk'][3], 'administrator configured key\n')
        self.assertNotEqual(shell(self.src, self.env).returncode, 0)
        self.assertEqual(path.read_text(), 'administrator configured key\n')
        self.assertFalse((self.etc / SETTINGS['apk'][0]).exists())

    def test_does_not_enable_opkg_feed_when_signature_check_is_disabled(self):
        self.configure('opkg', signature=False)
        self.assertEqual(shell(self.src, self.env).returncode, 0)
        self.assertFalse((self.etc / SETTINGS['opkg'][0]).exists())
