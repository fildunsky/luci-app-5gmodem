"""USB pairing v1, shared wire format with OpenWrt's usb-pair.uc."""
from hashlib import sha256
from hmac import compare_digest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from ipaddress import IPv4Address
import json
import os
from pathlib import Path
import re
import secrets
import socket
import ssl
import subprocess
from tempfile import NamedTemporaryFile
from threading import BoundedSemaphore, RLock, Thread
from time import monotonic

from web_net import ipv4, usb_socket


def save(path, data):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        temp = Path(handle.name)
        try:
            handle.write(json.dumps(data).encode())
            handle.close()
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)


def read(path):
    try:
        return json.loads(path.read_bytes())
    except FileNotFoundError:
        return {}


def fingerprint(der):
    return sha256(der).hexdigest()[:24]


def code_parts(value):
    if not isinstance(value, str):
        raise ValueError('Missing pairing code')
    raw = re.sub(r'[\s-]', '', value.lower())
    if not re.fullmatch('[a-f0-9]{32}', raw):
        raise ValueError('Invalid pairing code')
    return raw[:24], raw[24:]


def certificate(panel, expected=None):
    # This first handshake only fetches the public leaf. No application data,
    # cookies or secret ever cross the socket before the pin is checked.
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    with usb_socket(panel.interface, panel.address, 4, 9443) as raw:
        with ctx.wrap_socket(raw, server_hostname=panel.address) as sock:
            der = sock.getpeercert(binary_form=True)
    if not der or (expected and not compare_digest(fingerprint(der), expected)):
        raise ValueError('USB certificate mismatch')
    return ssl.DER_cert_to_PEM_cert(der)


def discover(panel):
    from openstick import Expired, Panel
    try:
        # Discovery carries no authority. Enrollment independently pins the
        # certificate from the code even if the device has changed since.
        pem = certificate(panel)
        api = Panel(panel.address, panel.interface, certificate=pem, **({"lan": True} if getattr(panel, "driver", "") == "lan" else {}))
        return api.device == panel.number and api.request('session') == {'authenticated': False}
    except (OSError, ValueError, Expired):
        return False


class Controllers:
    """Only the controller holds a reusable secret. Never expose it to JS."""
    def __init__(self, directory):
        self.home = directory / 'usb-controllers'
        self.lock = RLock()

    def path(self, panel):
        folder = self.home / 'lan' if getattr(panel, 'driver', '') == 'lan' else self.home
        return folder / (str(IPv4Address(panel.address)) + '.json')

    def get(self, panel):
        return read(self.path(panel))

    def forget(self, panel):
        with self.lock:
            self.path(panel).unlink(missing_ok=True)

    def enroll(self, panel, value):
        from openstick import Panel
        pin, otp = code_parts(value)
        with self.lock:
            previous = self.get(panel)
            if previous and 'unlock' not in previous:
                raise ValueError('Forget the existing pairing first')
            pem = certificate(panel, pin)
            api = Panel(panel.address, panel.interface, certificate=pem, **({"lan": True} if getattr(panel, "driver", "") == "lan" else {}))
            if api.device != panel.number:
                raise ValueError('USB device changed')
            result = api.request('pair', {'code': otp, 'name': 'Windows' if os.name == 'nt' else 'Linux'})
            if (not isinstance(result, dict) or not re.fullmatch('[a-f0-9]{16}', str(result.get('id'))) or
                    not re.fullmatch('[a-f0-9]{32}', str(result.get('password')))):
                raise ValueError('Invalid pairing reply')
            record = dict(id=result['id'], password=result['password'], certificate=pem)
            save(self.path(panel), record)
            return record

    def saved(self, panel):
        # A preview build allowed a separate local password. Never silently
        # open those pairings. A fresh code can replace them in the UI.
        record = self.get(panel)
        return {} if 'unlock' in record else record


def gadget():
    # Linux only serves a directly addressed USB gadget, never a bridge,
    # a USB host NIC, a Wi-Fi adapter or the Web UI listener.
    matches = []
    for path in Path('/sys/class/net').iterdir():
        if not re.fullmatch(r'(usb|rndis|ncm|ecm)[0-9]+', path.name):
            continue
        if (path / 'device/../idVendor').exists() or (path / 'master').exists():
            continue
        try:
            local = ipv4(path.name)
        except OSError:
            continue
        ip = local.ip
        if ip.is_private and not (ip.is_loopback or ip.is_unspecified or ip.is_link_local):
            matches.append((path.name, local))
    return matches[0] if len(matches) == 1 else None


class PairServer:
    def __init__(self, home):
        self.path = home / 'peers.json'
        self.peers = read(self.path)
        self.lock = RLock()
        self.pending = None
        self.der = None

    def issue(self):
        with self.lock:
            if len(self.peers) >= 16 or not self.der:
                raise ValueError('Cannot issue code')
            otp = secrets.token_hex(4)
            self.pending = (otp, monotonic() + 120, 5)
            return dict(code=fingerprint(self.der) + otp, expires=120)

    def consume(self, data):
        with self.lock:
            if not self.pending:
                return None
            otp, until, left = self.pending
            self.pending = None
            if monotonic() >= until:
                return None
            code = data.get('code')
            if not isinstance(code, str) or not compare_digest(otp.encode(), code.encode()):
                if left > 1:
                    self.pending = (otp, until, left - 1)
                return None
            peer, password = secrets.token_hex(8), secrets.token_hex(16)
            value = dict(name=data.get('name') if data.get('name') in ('OpenWrt', 'Windows') else 'Linux',
                         digest=sha256(password.encode()).hexdigest())
            self.replace({**self.peers, peer: value})
            return dict(id=peer, password=password)

    def replace(self, entries):
        save(self.path, entries)
        self.peers = entries

    def revoke(self, key):
        with self.lock:
            if key not in self.peers:
                raise ValueError('Unknown controller')
            self.replace({k: v for k, v in self.peers.items() if k != key})

    def verify(self, key, password):
        peer = self.peers.get(key)
        return bool(peer and isinstance(password, str) and compare_digest(
            peer['digest'], sha256(password.encode()).hexdigest()))


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self.process(None)

    def do_POST(self):
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if (not 0 < size <= 16384 or self.headers.get('Transfer-Encoding') or
                    self.headers.get('Content-Type') != 'application/json' or
                    self.headers.get('Origin') != 'https://' + self.server.authority):
                return self.send_error(403)
            data = json.loads(self.rfile.read(size))
            if not isinstance(data, dict):
                return self.send_error(400)
        except (ValueError, RecursionError):
            return self.send_error(400)
        self.process(data)

    def process(self, data):
        server = self.server
        if self.headers.get('Host') != server.authority or not self.path.startswith('/api/'):
            return self.send_error(403)
        headers = dict(self.headers)
        headers['Cookie'] = self.headers.get('Cookie', '')
        headers['X-CSRF-Token'] = self.headers.get('X-CSRF-Token', '')
        if data is not None and '_csrf' in data:
            headers['X-CSRF-Token'] = data.pop('_csrf')
        try:
            status, result, cookie = server.api.request(self.path[5:], data, headers)
            body = json.dumps(result).encode()
        except (OSError, KeyError, TypeError, ValueError, RuntimeError, subprocess.SubprocessError):
            return self.send_error(409)
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('X-5gmodem-API', 'openstick')
        if cookie:
            self.send_header('Set-Cookie', cookie + '; Secure')
        self.end_headers()
        self.wfile.write(body)


class Listener(ThreadingHTTPServer):
    def __init__(self, iface, local, context, api):
        super().__init__((str(local.ip), 9443), Handler, bind_and_activate=False)
        self.api, self.context = api, context
        self.authority = f'{local.ip}:9443'
        self.network = local.network
        self.slots = BoundedSemaphore(6)
        try:
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, iface.encode() + b'\0')
            self.server_bind()
            self.server_activate()
        except Exception:
            self.server_close()
            raise

    def verify_request(self, request, address):
        return IPv4Address(address[0]) in self.network

    def process_request(self, request, address):
        if not self.slots.acquire(False):
            return self.shutdown_request(request)
        super().process_request(request, address)

    def process_request_thread(self, request, address):
        try:
            request.settimeout(8)
            with self.context.wrap_socket(request, server_side=True) as tls:
                self.finish_request(tls, address)
        except OSError:
            pass
        finally:
            self.slots.release()
            request.close()


class USBService:
    def __init__(self, host, directory):
        self.host = host
        self.home = directory / 'usb-api'
        self.pair = PairServer(self.home)
        self.listener = None
        self.lock = RLock()

    def close(self):
        with self.lock:
            with self.pair.lock:
                self.pair.pending = None
            if self.listener:
                self.listener.shutdown()
                self.listener.server_close()
                self.listener = None

    def refresh(self):
        with self.lock:
            config = read(self.home / 'enabled')
            link = gadget() if config else None
            if not link or config != dict(interface=link[0], address=str(link[1].ip)):
                if self.listener:
                    self.close()
                return
            if self.listener:
                return
            from openstick_api import OpenStickAPI
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            ctx.load_cert_chain(self.home / 'cert.pem', self.home / 'key.pem')
            self.pair.der = ssl.PEM_cert_to_DER_cert((self.home / 'cert.pem').read_text())
            self.listener = Listener(*link, ctx, OpenStickAPI(self.host, self.pair))
            Thread(target=self.listener.serve_forever, daemon=True).start()

    def manage(self, action, peer=None):
        with self.lock:
            link = gadget()
            if action == 'disable':
                (self.home / 'enabled').unlink(missing_ok=True)
                self.close()
            elif action == 'revoke':
                self.pair.revoke(peer)
            elif action == 'cancel':
                with self.pair.lock:
                    self.pair.pending = None
            elif action == 'enable':
                if not link:
                    raise ValueError('USB gadget required')
                ip = str(link[1].ip)
                config = dict(interface=link[0], address=ip)
                if read(self.home / 'identity') != config:
                    if self.pair.peers:
                        raise ValueError('USB address changed')
                    self.home.mkdir(mode=0o700, parents=True, exist_ok=True)
                    subprocess.run(['openssl', 'req', '-new', '-x509', '-newkey', 'rsa:2048', '-nodes',
                                    '-days', '3650', '-subj', '/CN=5gmodem USB', '-addext',
                                    'subjectAltName=IP:' + ip, '-addext', 'basicConstraints=critical,CA:FALSE',
                                    '-out', self.home / 'cert.pem', '-keyout', self.home / 'key.pem'],
                                   check=True, capture_output=True, timeout=30)
                    save(self.home / 'identity', config)
                save(self.home / 'enabled', config)
                self.refresh()
            elif action == 'issue' and self.listener:
                return self.pair.issue()
            elif action != 'status':
                raise ValueError('USB listener inactive')
            return dict(available=bool(link or self.pair.peers), enabled=bool(self.listener),
                        peers=[dict(id=k, name=v['name']) for k, v in self.pair.peers.items()])
