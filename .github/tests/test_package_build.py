"""Exercise the release checks against small disposable build trees."""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]


class PackageBuild(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.app = self.root / 'luci-app-5gmodem'
        self.scripts = self.root / '.github/scripts'
        self.scripts.mkdir(parents=True)
        for script in ('check-luci-packages.sh', 'prepare-connectors.sh'):
            shutil.copy(ROOT / '.github/scripts' / script, self.scripts)
        self.src = self.app / 'src'
        self.bundle = self.src / 'qmi-connectors'
        self.bundle.mkdir(parents=True)
        for i in range(13):
            (self.bundle / str(i)).write_text(str(i))

    def test_only_exact_cached_binaries_and_sources_skip_the_build(self):
        recipe = self.scripts / 'build-qmi-connectors.sh'
        recipe.write_text('exit 42\n')
        selector = self.app / 'root/usr/share/5gmodem/hp-qmi-connect.sh'
        selector.parent.mkdir(parents=True)
        sources = [recipe, self.src / 'qmi-connect.c', self.src / 'fg360-mipc.c', selector]
        for path in sources[1:]:
            path.write_text('input')
        helper = self.src / 'fg360-mipc.prebuilt'
        helper.write_text('helper')
        digest = hashlib.sha256()
        for base, files in [(self.root, sources), (self.src, [helper] + sorted(self.bundle.iterdir()))]:
            for path in files:
                checksum = hashlib.sha256(path.read_bytes()).hexdigest()
                digest.update(f'{checksum}  {path.relative_to(base)}\n'.encode())
        script = self.scripts / 'prepare-connectors.sh'
        script.write_text('\n'.join('expected=' + digest.hexdigest() if l.startswith('expected=')
                                    else l for l in script.read_text().splitlines()) + '\n')

        def run():
            return subprocess.run(['bash', script], capture_output=True).returncode

        self.assertEqual(run(), 0)
        selector.write_text('new source')
        self.assertEqual(run(), 42)
        self.assertFalse(helper.exists())
        self.assertFalse(self.bundle.exists())

    def test_reject_damaged_lite_stylesheet_and_partial_js(self):
        views = Path('luci-static/resources/view/modem5g')
        css = self.app / 'htdocs' / views / 'page-design.css'
        css.parent.mkdir(parents=True)
        css.write_text('.card { & .name { color: inherit; } }')
        out = self.root / 'out'
        out.mkdir()
        # The test checks package contents without a cross compiler.
        readelf = self.root / 'readelf'
        readelf.write_text('#!/bin/sh\necho "Machine: AArch64"\n')
        readelf.chmod(0o755)
        env = dict(os.environ, PATH=str(self.root) + os.pathsep + os.environ['PATH'])

        def pack(suffix):
            folder = self.root / ('pkg' + suffix)
            subprocess.run(['tar', 'czf', 'data.tar.gz', 'usr', 'www'], cwd=folder, check=True)
            package = out / ('luci-app-5gmodem' + suffix + '_1.0-r1_all.ipk')
            subprocess.run(['tar', 'czf', package, './data.tar.gz'], cwd=folder, check=True)

        def verify():
            return subprocess.run(['bash', self.scripts / 'check-luci-packages.sh', out],
                                  capture_output=True, text=True, env=env)

        for suffix in ('', '-lite'):
            folder = self.root / ('pkg' + suffix)
            target = folder / 'www' / views
            target.mkdir(parents=True)
            shutil.copy(css, target)
            helper = folder / 'usr/share/5gmodem/fg360-mipc'
            helper.parent.mkdir(parents=True)
            helper.touch(mode=0o755)
            if not suffix:
                shutil.copytree(self.bundle, helper.parent / 'qmi-connectors')
            pack(suffix)
        result = verify()
        self.assertEqual(result.returncode, 0, result.stderr)
        lite = self.root / 'pkg-lite/www' / views
        (lite / css.name).write_text('.card{}')
        pack('-lite')
        result = verify()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('luci-app-5gmodem-lite: page-design.css', result.stderr)
        shutil.copy(css, lite)
        (lite / 'partial.js.o').touch()
        pack('-lite')
        self.assertNotEqual(verify().returncode, 0)
