import os
from pathlib import Path
import tempfile
import unittest

from test_runtime_audit import SHARE, shell


class FeedKey(unittest.TestCase):
    def test_installs_only_missing_publisher_keys(self):
        for manager, destinations in (
            ('apk', ('5gmodem/feed-apk/5gmodem.pem', 'apk/keys/5gmodem.pem')),
            ('opkg', ('5gmodem/feed-usign.pub', 'opkg/keys/6520e0d695a18964')),
        ):
            with self.subTest(manager=manager), tempfile.TemporaryDirectory() as directory:
                temp = Path(directory)
                binary = temp / 'bin'
                binary.mkdir()
                tools = {manager: '#!/bin/sh\nexit 0\n',
                         'usign': '#!/bin/sh\necho 6520e0d695a18964\n'}
                for name, script in tools.items():
                    path = binary / name
                    path.write_text(script)
                    path.chmod(0o755)
                src = (SHARE / 'feed-key.sh').read_text()
                src = src.replace('/usr/share/5gmodem/keys', str(SHARE / 'keys')).replace('/etc/', str(temp / 'etc') + '/')
                env = dict(os.environ, PATH=f'{binary}:/usr/bin:/bin')
                key = SHARE / 'keys' / ('5gmodem.pem' if manager == 'apk' else '5gmodem.pub')
                first, second = (temp / 'etc' / dst for dst in destinations)
                self.assertEqual(shell(src, env).returncode, 0)
                self.assertEqual(shell(src, env).returncode, 0)
                self.assertEqual(first.read_bytes(), key.read_bytes())
                self.assertEqual(second.read_bytes(), key.read_bytes())
                second.write_text('administrator configured key\n')
                self.assertNotEqual(shell(src, env).returncode, 0)
                self.assertEqual(second.read_text(), 'administrator configured key\n')
                self.assertFalse((temp / 'etc/apk/repositories.d').exists())
                self.assertFalse((temp / 'etc/opkg/5gmodem.conf').exists())
