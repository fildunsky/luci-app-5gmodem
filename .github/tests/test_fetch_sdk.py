import hashlib
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
FETCH = ROOT / '.github/scripts/fetch-sdk.sh'
WORKFLOWS = ROOT / '.github/workflows'


class FetchSDK(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.out = self.root / 'output'
        self.archive = self.root / 'cache/sdk.tar'
        self.script = self.root / 'fetch-sdk.sh'
        self.script.write_bytes(FETCH.read_bytes())
        fake = self.root / 'curl'
        fake.write_text('''#!/bin/sh
echo "$*" >> calls
while [ "$1" != -o ]; do shift; done
printf '%s' "$BODY" > "$2"
''')
        fake.chmod(0o755)

    def fetch(self, version, check=False, body='wrong'):
        env = dict(os.environ, GITHUB_OUTPUT=str(self.out), CHECK_ONLY=str(int(check)),
                   BODY=body, PATH=str(self.root) + os.pathsep + os.environ['PATH'])
        return subprocess.run(['bash', str(self.script), version, 'x86/64', 'cache'],
                              cwd=self.root, env=env, text=True, capture_output=True, timeout=5)

    def test_all_build_matrices_have_pins_without_network(self):
        versions = set(re.findall(r'(\d+\.\d+\.\d+)/x86/64\)', FETCH.read_text()))
        for path in WORKFLOWS.glob('*.yml'):
            workflow = path.read_text()
            if 'fetch-sdk.sh' in workflow:
                entries = re.findall(r'^\s*(?:- )?ver(?:sion)?: (.+)$', workflow, re.M)
                matrix = re.findall(r'\d+\.\d+\.\d+', ' '.join(entries))
                self.assertEqual(set(matrix), versions, path.name)
                for image, archive in re.findall(
                        r'- sdk: x86_64-([\d.]+)\s+ver: ([\d.]+)', workflow):
                    self.assertEqual(image, archive, path.name)
                self.assertNotIn('/sha256sums', workflow)
            for action in re.findall(r'uses: (actions/\S+)', workflow):
                self.assertRegex(action, r'@[0-9a-f]{40}$')
        self.assertTrue(versions)
        for version in versions:
            self.out.write_text('')
            result = self.fetch(version, check=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            info = dict(line.split('=', 1) for line in self.out.read_text().splitlines())
            self.assertRegex(info['sdk_sum'], r'^[0-9a-f]{64}$')
            self.assertTrue(info['sdk_file'].startswith(f'openwrt-sdk-{version}-x86-64_'))
        self.assertNotEqual(self.fetch('0.0.0').returncode, 0)
        self.assertFalse((self.root / 'calls').exists())

    def test_checks_mirrors_and_cache(self):
        version = re.search(r'(\d+\.\d+\.\d+)/x86/64', self.script.read_text())[1]
        digest = hashlib.sha256(b'fixture').hexdigest()
        self.script.write_text(re.sub(r'SUM=[0-9a-f]{64}', 'SUM=' + digest, self.script.read_text()))
        self.assertNotEqual(self.fetch(version).returncode, 0)
        self.assertFalse(self.archive.exists())
        self.assertEqual(len(list(self.archive.parent.iterdir())), 0)
        self.assertEqual(self.fetch(version, body='fixture').returncode, 0)
        self.assertEqual(self.archive.read_bytes(), b'fixture')
        calls = self.root / 'calls'
        calls.unlink()
        self.assertEqual(self.fetch(version).returncode, 0)
        self.assertFalse(calls.exists())
        self.archive.write_bytes(b'wrong')
        self.assertNotEqual(self.fetch(version).returncode, 0)
        self.assertEqual(self.fetch(version, body='fixture').returncode, 0)
        self.assertEqual(self.archive.read_bytes(), b'fixture')
