"""Build the same Web UI and profiles for distribution outside OpenWrt."""
import argparse
import hashlib
import json
from pathlib import Path
import runpy
import shutil
import sys
import tempfile
from urllib.request import urlopen
from zipfile import ZipFile, ZIP_DEFLATED

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
LINUX = HERE.parent / 'linux'
sys.path.insert(0, str(LINUX))
from luci_host import checkout
from diagnostics import version
from web_update import sources


def windows(runtime, arch, cache):
    runtime.mkdir()
    cache.mkdir(parents=True, exist_ok=True)
    for url, digest in json.loads((HERE / 'windows.json').read_text())[arch].items():
        file = cache / url.split('/')[-1]
        if not file.exists():
            with urlopen(url, timeout=60) as response:
                file.write_bytes(response.read())
        if hashlib.sha256(file.read_bytes()).hexdigest() != digest:
            raise ValueError(f'Checksum failed: {file.name}')
        with ZipFile(file) as package:
            package.extractall(runtime)
    (runtime / 'python314._pth').write_text('python314.zip\n.\n../desktop/linux\n', encoding='ascii')


def build(output, source, target, cache):
    with tempfile.TemporaryDirectory() as work:
        base = Path(work)
        app = base / 'app'
        stage = runpy.run_path(str(LINUX / 'web-stage.py'))['stage']
        stage(app, source, linux=target == 'linux')
        shutil.copyfile(source / 'LICENSE', app / 'LuCI-LICENSE')
        shutil.copyfile(ROOT / 'luci-app-5gmodem/root/usr/share/5gmodem/keys/5gmodem.pem', app / 'update.pem')
        shutil.copyfile(HERE / 'start.py', base / 'start.py')
        shutil.copyfile(HERE / 'README.md', base / 'README.md')
        (app / 'origin').write_text(sources()[1].split('github.com/')[1].removesuffix('/releases'), encoding='ascii')
        (app / 'target').write_text(target, encoding='ascii')
        if target != 'linux':
            windows(app / 'runtime', target.split('-')[1], cache)
            for name in ('windows_backend.py', 'usb_window.py'):
                shutil.copyfile(LINUX / name, app / 'desktop/linux' / name)
            shutil.copyfile(ROOT / 'luci-app-5gmodem/root/usr/share/5gmodem/usb-window.html',
                            app / 'luci-app-5gmodem/root/usr/share/5gmodem/usb-window.html')
            (base / '5gmodem.cmd').write_text(
                '@echo off\ncd /d "%~dp0"\n"app\\runtime\\python.exe" -X utf8 start.py %*\nif errorlevel 1 pause\n',
                encoding='ascii', newline='\r\n')
        output.mkdir(parents=True, exist_ok=True)
        archive = output / f'5gmodem-web-{version()}-{target}.zip'
        with ZipFile(archive, 'w', ZIP_DEFLATED, compresslevel=6) as z:
            for file in sorted(base.rglob('*')):
                if file.is_file():
                    z.write(file, file.relative_to(base).as_posix())
        print(archive)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('output', type=Path)
    parser.add_argument('--luci-source')
    parser.add_argument('--cache', type=Path, default=Path('web-cache'))
    parser.add_argument('--target', choices=['linux', 'windows-amd64', 'windows-arm64'], required=True)
    args = parser.parse_args()
    build(args.output, checkout(args.luci_source), args.target, args.cache)
