"""Verify that Web packages and serves the original LuCI views."""
import gzip
import json
from pathlib import Path
import runpy
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from luci_host import MENU, ROOT, STATIC, VIEW_ROOT
from web import Website
from web_widgets import Widgets


class SharedWebAssets(unittest.TestCase):
    def test_menu_tracks_alignment_without_restarting_web(self):
        with TemporaryDirectory() as tmp, patch('web.russian_catalog', return_value={}):
            for stick in (True, False):
                desktop = None if stick else SimpleNamespace(features=SimpleNamespace(directory=Path(tmp)))
                site = Website(Path(tmp), '127.0.0.1', desktop=desktop)
                site.widgets = Widgets(Path(tmp) / 'widgets.json', stick)
                self.assertIn(b'view.modem5g.align', site.page('align'))
                for value in ('0', '1', '0'):
                    site.widgets.settings(dict(site.widgets.config, align_enabled=value))
                    for page in ('detail', 'settings', 'gps', 'sendussd'):
                        html = site.page(page)
                        self.assertIn(b'id="sections" class="icons"', html)
                        self.assertIn(b'id="menu-style" type="button" aria-controls="sections" aria-expanded="false"', html)
                        self.assertNotIn(b'id="menu-toggle"', html)
                        for item in ('gps', 'sendussd'):
                            self.assertIn(f'href="/{item}"'.encode(), html)
                            self.assertNotIn(f'data-web-page="{item}" hidden'.encode(), html)
                        self.assertIn(b'href="/align"', html)
                        self.assertEqual(b'data-web-page="align" hidden' in html, value == '0')
                        self.assertIn(b'aria-label="Alignment" title="Alignment"', html)

    def test_editing_a_luci_resource_refreshes_both_web_cache_variants(self):
        with TemporaryDirectory() as tmp, patch('luci_host.STATIC', Path(tmp)):
            css = Path(tmp) / 'resources/test.css'
            css.parent.mkdir()
            host = Website(Path(tmp), '127.0.0.1')
            url = '/luci-static/resources/test.css'
            for value in (b'.test {color:red}', b'.test {color:blue}'):
                css.write_bytes(value)
                self.assertEqual(host.asset(url, False)[1], value)
                self.assertEqual(gzip.decompress(host.asset(url, True)[1]), value)
            css.unlink()
            self.assertIsNone(host.asset(url, True))

    def test_linux_and_stick_use_the_luci_sources(self):
        with patch('luci_host.russian_catalog', return_value={'test': 'test'}):
            stage = runpy.run_path(str(Path(__file__).with_name('web-stage.py')))['stage']
        menu = json.loads(MENU.read_text())
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            for linux in (False, True):
                with self.subTest(linux=linux):
                    dest = root / ('linux' if linux else 'stick')
                    # The external LuCI checkout and translated catalog are independent
                    # of the application's own views, images and styles.
                    stage(dest, root / 'vendor', linux=linux)
                    # A clean interpreter must not pick up Linux-only imports from
                    # the checkout when starting the Windows / standalone payload.
                    result = subprocess.run(
                        [sys.executable, '-I', '-B', '-c',
                         "import sys; sys.path.insert(0, 'desktop/linux'); import web"],
                        cwd=dest, capture_output=True, text=True, timeout=20)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    rule = Path('desktop/linux/udev/qmi/89-5gmodem-03f09d1d.rules')
                    self.assertTrue((dest / 'desktop/linux/qmi_bands.py').is_file())
                    self.assertTrue((dest / 'desktop/linux/diagnostic_system.py').is_file())
                    self.assertRegex((dest / 'desktop/linux/build-version').read_text(), r'^PKG_VERSION:=[0-9.]+$')
                    self.assertEqual((dest / 'desktop/linux/direct_bands.py').is_file(), linux)
                    self.assertEqual((dest / 'desktop/linux/dialer.py').is_file(), linux)
                    self.assertEqual((dest / 'desktop/linux/direct_sms.py').is_file(), linux)
                    self.assertEqual((dest / 'desktop/linux/mm_outbox.py').is_file(), linux)
                    self.assertEqual((dest / 'desktop/linux/openstick_api.py').is_file(), linux)
                    self.assertEqual((dest / 'desktop/linux/usb_window.py').is_file(), linux)
                    self.assertEqual((dest / 'luci-app-5gmodem/root/usr/share/5gmodem/usb-window.html').is_file(), linux)
                    self.assertEqual((dest / 'luci-app-5gmodem/root/usr/share/5gmodem/extip-common.sh').is_file(), linux)
                    self.assertEqual((dest / rule).is_file(), linux)
                    self.assertEqual((dest / rule.parent.parent / 'mbim' / rule.name).is_file(), linux)
                    self.assertEqual((dest / rule.parent.parent / 'mbim/89-5gmodem-05c69063.rules').is_file(), linux)
                    self.assertEqual((dest / "desktop/linux/usb_rules.py").is_file(), linux)
                    self.assertEqual((dest / "desktop/linux/serial_at.py").is_file(), linux)
                    if linux:
                        self.assertIn('ID_MM_PORT_IGNORE', (dest / rule).read_text())
                    self.assertEqual((dest / MENU.relative_to(ROOT)).read_bytes(), MENU.read_bytes())
                    assets = dest / STATIC.relative_to(ROOT)
                    desktop = SimpleNamespace(features=SimpleNamespace(directory=root)) if linux else None
                    host = Website(root / 'vendor', '127.0.0.1', desktop=desktop)
                    with patch('luci_host.STATIC', assets):
                        for file in STATIC.rglob('*'):
                            if file.is_file():
                                path = '/luci-static/' + file.relative_to(STATIC).as_posix()
                                self.assertEqual(host.asset(path, False)[1], file.read_bytes(), path)
                        prefix = '/luci-static/resources/view/modem5g/'
                        self.assertIn(b'require view.modem5g.privacy ', host.asset(prefix + 'modemtabs.js', False)[1])
                        self.assertIn(b'5gmodem.privacy.v1', gzip.decompress(host.asset(prefix + 'privacy.js', True)[1]))
                        for page in host.pages:
                            self.assertIn(b'/luci-static/resources/luci.js', host.page(page))
                            view = menu[(VIEW_ROOT + page).strip('/')]['action']['path']
                            self.assertIn(f'data-module="view.{view.replace("/", ".")}"'.encode(), host.page(page))
                            self.assertTrue((assets / 'resources/view' / (view + '.js')).is_file())
