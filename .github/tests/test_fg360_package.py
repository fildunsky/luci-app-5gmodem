import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class Packaging(unittest.TestCase):
    def test_luci_clean_compile_preserves_cross_built_helper(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp)
            shutil.copy(ROOT / 'luci-app-5gmodem/src/Makefile', src)
            connectors = src / 'qmi-connectors'
            connectors.mkdir()
            (connectors / 'test').write_bytes(b'connector')
            (src / 'fg360-mipc.prebuilt').write_bytes(b'arm64')
            (src / 'fg360-mipc').write_bytes(b'stale')
            dest = src / 'root'
            cmd = ['make', 'clean', 'compile', 'install', 'CC=false', f'DESTDIR={dest}']
            subprocess.run(cmd, cwd=src, check=True, capture_output=True)
            helper = dest / 'usr/share/5gmodem/fg360-mipc'
            self.assertEqual(helper.read_bytes(), b'arm64')
            self.assertTrue(helper.stat().st_mode & 0o111)
            (src / 'fg360-mipc.prebuilt').unlink()
            self.assertNotEqual(subprocess.run(cmd, cwd=src, capture_output=True).returncode, 0)
