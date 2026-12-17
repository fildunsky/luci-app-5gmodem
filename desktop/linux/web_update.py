"""Portable Web updates. Only signed data can select a local build."""
import base64
import hashlib
from http.client import HTTPException
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import sys
import tempfile
from threading import Lock, Thread
from urllib.request import Request, urlopen
from zipfile import ZipFile, BadZipFile

from diagnostics import ROOT, version

RESOURCE = ROOT / 'luci-app-5gmodem/root/usr/share/5gmodem'
DOMAIN = b'5gmodem-web-v1\n'
MAX_SIZE = 96 * 1024 * 1024
TARGETS = ('linux', 'windows-amd64', 'windows-arm64')


def sources():
    path = ROOT / 'origin'
    if path.is_file():
        repo = path.read_text('ascii').strip()
    else:
        repo = re.search(r'^REPO="([^"]+)"', (RESOURCE / 'update.sh').read_text(), re.M)[1]
    if not re.fullmatch(r'[A-Za-z0-9-]+/[A-Za-z0-9._-]+', repo):
        raise ValueError('Invalid source')
    owner, name = repo.split('/')
    return f'https://{owner}.github.io/{name}', f'https://github.com/{repo}/releases'


def number(text):
    if not isinstance(text, str) or not re.fullmatch(r'[0-9]{1,6}(?:\.[0-9]{1,6}){2}', text):
        raise ValueError('Invalid version')
    return tuple(map(int, text.split('.')))


def verify(raw, key, target):
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    wrapper = json.loads(raw)
    payload = base64.b64decode(wrapper['data'], validate=True)
    signature = base64.b64decode(wrapper['signature'], validate=True)
    try:
        serialization.load_pem_public_key(key).verify(signature, DOMAIN + payload, ec.ECDSA(hashes.SHA256()))
    except InvalidSignature as exc:
        raise ValueError('Invalid signature') from exc
    info = json.loads(payload)
    latest = info['version']
    number(latest)
    item = info['packages'][target]
    if (type(item['size']) != int or not 0 < item['size'] <= MAX_SIZE
            or not re.fullmatch('[a-f0-9]{64}', item['sha256'])):
        raise ValueError('Invalid archive metadata')
    return latest, item


def download(urls, limit, destination=None, progress=None):
    for url in urls:
        try:
            with urlopen(Request(url, headers={'User-Agent': '5gmodem-Web'}), timeout=15) as response:
                if not response.url.startswith('https://') or response.status != 200:
                    continue
                if destination is None:
                    data = response.read(limit + 1)
                    if 0 < len(data) <= limit:
                        return data
                    continue
                received = 0
                digest = hashlib.sha256()
                with destination.open('wb') as out:
                    while chunk := response.read(65536):
                        received += len(chunk)
                        if received > limit:
                            raise ValueError('Oversized update')
                        digest.update(chunk)
                        out.write(chunk)
                        progress(received)
                if received == limit:
                    return digest.hexdigest()
        except (HTTPException, OSError):
            continue
    raise OSError('Download failed')


def activate(archive, home, latest, target, key):
    versions = home / 'versions'
    versions.mkdir(mode=0o700, exist_ok=True)
    if versions.is_symlink():
        raise ValueError('Invalid versions directory')
    with tempfile.TemporaryDirectory(dir=versions) as temp, ZipFile(archive) as package:
        folder = Path(temp)
        if sum(f.file_size for f in package.infolist()) > MAX_SIZE * 3:
            raise ValueError('Archive too large')
        for f in package.infolist():
            if not f.filename.startswith('app/'):
                continue
            path = PurePosixPath(f.filename)
            if '..' in path.parts or ':' in f.filename or '\\' in f.filename:
                raise ValueError('Invalid path')
            package.extract(f, folder)
        app = folder / 'app'
        server = app / 'desktop/linux/web.py'
        if ((app / 'target').read_text('ascii') != target or (app / 'update.pem').read_bytes() != key
                or server.with_name('build-version').read_text().strip() != 'PKG_VERSION:=' + latest
                or not server.is_file() or not (app / 'origin').is_file()
                or (target != 'linux' and not (app / 'runtime/python.exe').is_file())):
            raise ValueError('Mismatched build')
        name = f'v{latest}-{os.urandom(6).hex()}'
        app.rename(versions / name)
        selector = folder / 'current'
        selector.write_text(name, encoding='ascii')
        selector.replace(home / 'current')


class Updates:
    def __init__(self, local):
        self.home = None
        self.key = ROOT / 'update.pem'
        self.target = 'linux'
        if (ROOT / 'target').is_file():
            self.target = (ROOT / 'target').read_text('ascii')
            home = os.environ.get('MODEM_WEB_PORTABLE')
            if local and home and (os.name == 'nt' or os.geteuid() != 0):
                home = Path(home).resolve()
                if (home / 'start.py').is_file() and (ROOT == home / 'app' or ROOT.parent == home / 'versions'):
                    self.home = home
        else:
            self.key = RESOURCE / 'keys/5gmodem.pem'
        self.lock = Lock()
        self.state = dict(current=version(), portable=bool(self.home), stage='idle', target=self.target)
        self.item = None

    def request(self, action, expected=None):
        with self.lock:
            if action == 'status':
                return self.state.copy()
            if self.state['stage'] in ('checking', 'download', 'verify', 'ready'):
                raise ValueError('Busy')
            if action == 'check':
                self.item = None
                self.state.update(stage='checking', latest='', notes='', error='')
            elif action == 'install' and self.home and self.item and expected == self.state['latest']:
                self.state.update(stage='download', received=0, total=self.item['size'], error='')
            else:
                raise ValueError('Invalid action')
            Thread(target=self.worker, args=(action,), daemon=True).start()
            return self.state.copy()

    def update(self, **fields):
        with self.lock:
            self.state.update(fields)

    def worker(self, action):
        try:
            feed, releases = sources()
            key = self.key.read_bytes()
            if action == 'check':
                raw = download([feed + '/web/5gmodem-web.json',
                                releases + '/latest/download/5gmodem-web.json'], 32768)
                latest, item = verify(raw, key, self.target)
                newer = number(latest) > number(self.state['current'])
                notes = ''
                if newer:
                    try:
                        notes = download([feed + f'/updates/v{latest}/notes-ru.txt',
                                          releases + f'/download/v{latest}/notes-ru.txt'], 8192).decode()
                    except (OSError, UnicodeError):
                        pass
                self.item = item if newer else None
                self.update(stage='available' if newer else 'current', latest=latest, notes=notes)
                return
            latest = self.state['latest']
            name = f'5gmodem-web-{latest}-{self.target}.zip'
            with tempfile.TemporaryDirectory(dir=self.home) as directory:
                archive = Path(directory) / name
                if shutil.disk_usage(directory).free < self.item['size'] * 4:
                    self.update(stage='error', error='space')
                    return
                digest = download([feed + '/web/' + name, releases + f'/download/v{latest}/' + name],
                                  self.item['size'], archive, lambda n: self.update(received=n))
                self.update(stage='verify')
                if digest != self.item['sha256']:
                    raise ValueError('Wrong digest')
                activate(archive, self.home, latest, self.target, key)
            self.update(stage='ready')
        except ImportError:
            self.update(stage='error', error='dependency')
        except OSError:
            self.update(stage='error', error='io')
        except (ValueError, KeyError, TypeError, BadZipFile, RuntimeError, RecursionError):
            self.update(stage='error', error='invalid')
