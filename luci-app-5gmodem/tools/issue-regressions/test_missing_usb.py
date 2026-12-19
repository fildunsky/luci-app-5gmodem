import json
from pathlib import Path
import subprocess
import tempfile
import unittest

from test_runtime_audit import SHARE


class MissingUsb(unittest.TestCase):
    def test_missing_usb_before_cache_and_poll(self):
        src = (SHARE / '5gmodem.sh').read_text()
        start = src.index('_resolve_missing_path()')
        end = src.index('if [ "$1" = "peek" ]; then', start)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / '2-1').mkdir()
            (root / 'selfresolve').write_text('0')
            for port, classes in [('3-1', ['08']), ('4-2', ['08', 'ff']), ('5-2', ['09']), ('6-2', ['02'])]:
                (root / port).mkdir()
                for index, value in enumerate(classes):
                    interface = root / f'{port}:1.{index}'
                    interface.mkdir()
                    (interface / 'bInterfaceClass').write_text(value + '\n')
            script = '''
_POLL_AM=$2
_ACT_AM=$2
cut() { echo 1; }
''' + src[start:end].replace('/sys/bus/usb/devices', tmp).replace('/tmp/5gmodem', tmp) + '''
echo continue
'''
            for mode in ('peek', 'cached', 'json'):
                for path in ('1-1', '10-2.3', '2-1', '3-1', '4-2', '5-2', '6-2', 'ccci', '0000:01:00.0', 'mt60', ''):
                    with self.subTest(mode=mode, path=path):
                        out = subprocess.check_output(['busybox', 'sh', '-ec', script, 'test', mode, path],
                                                      text=True).strip()
                        if path in ('1-1', '10-2.3', '3-1', '5-2'):
                            self.assertEqual(json.loads(out), dict(error='Device not found', onbus='0', path=path))
                        else:
                            self.assertEqual(out, 'continue')
