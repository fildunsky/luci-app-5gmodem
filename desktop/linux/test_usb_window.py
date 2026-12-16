"""Both controller implementations against the same synthetic HTTP modem."""
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import base64
import json
from pathlib import Path
import shutil
import socket
import subprocess
from tempfile import TemporaryDirectory
from threading import Thread
from time import sleep
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

from radio_common import RES
from usb_window import dashboard, launch, LUCI, START
from web_modems import USBPanel


class Modem(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        self.server.requests.append((self.path, self.headers, self.rfile.read(int(self.headers.get('Content-Length', 0)))))
        if hasattr(self.server, 'module'):
            if self.path == '/luci-static/resources/view/modem5g/fresh.js':
                status, body = self.server.module
                self.send_response(status)
            else:
                self.send_response(403)
                body = b'<meta http-equiv="refresh" content="0;url=/panel/">'
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_response(302 if self.path == '/login' else 200)
        if self.path == '/login':
            self.send_header('Set-Cookie', 'sid=fixture; Path=/; HttpOnly')
            self.send_header('Location', 'http://' + self.headers['Host'] + '/home')
        self.send_header('__RequestVerificationToken', 'example')
        self.end_headers()
        if self.path == '/cgi-bin/luci/' and self.server.luci:
            self.wfile.write(b'<link href="/luci-static/style.css"><input name="luci_password">')
        elif self.path == '/' and not self.server.luci:
            self.wfile.write(b'<html data-mode="linux"><title>5gmodem Web</title></html>')
        else:
            self.wfile.write(b'USB\x00fixture')

    do_POST = do_GET


class WindowTest(unittest.TestCase):
    def setUp(self):
        self.up = ThreadingHTTPServer(('127.0.0.1', 0), Modem)
        self.up.requests = []
        self.up.luci = True
        self.addCleanup(self.up.server_close)
        Thread(target=self.up.serve_forever, args=(.02,), daemon=True).start()
        self.addCleanup(self.up.shutdown)

    def verify_panel(self, url, start, cgi=False):
        addr = urlsplit(url)
        origin = 'http://' + addr.netloc

        def request(path, status=200, data=None, **headers):
            client = HTTPConnection(addr.netloc, timeout=4)
            try:
                if data:
                    headers.setdefault('Origin', origin)
                client.request('POST' if data else 'GET', path, data, headers)
                r = client.getresponse()
                body = r.read()
                self.assertEqual(r.status, status, path)
                return body, {k.lower(): v for k, v in r.getheaders()}
            finally:
                client.close()

        n = len(self.up.requests)
        request('/', 403)
        request(START, 403, data='wrong')
        self.assertIn(b'history.replaceState', request(START)[0])
        body, headers = request(START, data=addr.fragment)
        self.assertEqual(body.decode(), start)
        grant = headers['set-cookie'].split(';')[0]
        self.assertIn('HttpOnly', headers['set-cookie'])
        request(START, 403, data=addr.fragment)
        request('/', 403, Cookie=grant, Host='unexpected.invalid')
        request('/', 403, Cookie=grant, Origin='http://elsewhere.invalid')
        self.assertEqual(len(self.up.requests), n)

        body, headers = request('/login', 302, 'fixture', Cookie=grant+'; controller=unrelated')
        self.assertEqual(headers['location'], '/home')
        self.assertEqual(headers['__requestverificationtoken'], 'example')
        upstream = self.up.requests[-1]
        self.assertEqual(upstream[0], '/login')
        self.assertIsNone(upstream[1].get('cookie'))
        self.assertEqual(upstream[2], b'fixture')
        self.assertEqual(upstream[1].get('origin'), 'http://' + upstream[1]['Host'])
        sid = headers['set-cookie'].split(';')[0]
        self.assertNotEqual(sid, 'sid=fixture')
        token = {'__requestverificationtoken': 'fixture-value'}
        if cgi and start == '/':
            self.assertIn(b'XMLHttpRequest', request('/.5gmodem-headers.js', Cookie=grant)[0])
            token = {'X-HTTP-Method-Override': 'usb-' + base64.b64encode(json.dumps(token).encode()).decode()}
        body, _ = request('/home?a=1', Cookie=grant+'; controller=unrelated; '+sid, **token)
        self.assertEqual(self.up.requests[-1][1]['Cookie'], 'sid=fixture')
        if not cgi or start == '/':
            self.assertEqual(self.up.requests[-1][1]['__RequestVerificationToken'], 'fixture-value')
        self.assertEqual(self.up.requests[-1][0], '/home?a=1')
        self.assertEqual(body, b'USB\x00fixture')
        return lambda: request('/home', 502, Cookie=grant)

    def linux(self, router):
        panel = USBPanel('1-1', '1', '0525:a4a1' if router else '12d1:14dc', 'usb0', '192.0.2.1')
        session = SimpleNamespace(token='fixture', usb_window=None)
        from threading import Lock
        host = SimpleNamespace(address='127.0.0.1', lock=Lock(), sessions={'fixture': session})
        server = SimpleNamespace(host=host, interface=None)

        def connect(interface, address, timeout, port):
            self.assertEqual((interface, address, port), ('usb0', '192.0.2.1', 80))
            return socket.create_connection(self.up.server_address, timeout=timeout)

        with patch('web_modems.panels', return_value=[panel]) as panels, patch('usb_window.usb_socket', connect):
            result = launch(server, session, panel, '127.0.0.1', router)
            unplug = self.verify_panel(result['url'], LUCI if router else '/')
            panels.return_value = []
            unplug()
            host.sessions.clear()
            self.assertFalse(session.usb_window.valid())

    def test_linux_hilink(self):
        self.linux(False)

    def test_linux_luci(self):
        self.linux(True)

    def test_linux_panel_without_public_telemetry_or_pairing(self):
        self.up.luci = False
        panel = USBPanel('1-1', '1', '0525:a4a1', 'usb0', '192.0.2.1')
        with patch('web_modems.panels', return_value=[panel]), patch(
                'usb_window.usb_socket', side_effect=lambda *args: socket.create_connection(self.up.server_address)) as usb:
            self.assertEqual(dashboard(panel), (8088, '/settings#tele'))
            self.assertEqual([call.args[-1] for call in usb.call_args_list], [80, 8088])

    def test_custom_login_needs_a_real_public_5gmodem_module(self):
        panel = USBPanel('1-1', '1', '0525:a4a2', 'usb0', '192.0.2.1')
        module = (RES.parents[3] / 'htdocs/luci-static/resources/view/modem5g/fresh.js').read_bytes()
        with patch('web_modems.panels', return_value=[panel]), patch(
                'usb_window.usb_socket', side_effect=lambda *args: socket.create_connection(self.up.server_address)):
            for status, body in [(404, module), (200, b'<html>Access denied</html>'), (200, b'5gm_fresh_')]:
                self.up.module = status, body
                self.assertIsNone(dashboard(panel))
            self.up.module = 200, module
            self.assertEqual(dashboard(panel), (80, '/'))
            self.assertFalse(any(path == '/panel/' for path, *_ in self.up.requests))

    def openwrt(self, router):
        for tool in ('uhttpd', 'ucode', 'busybox', 'ip'):
            if not shutil.which(tool):
                self.skipTest(tool + ' required for the OpenWrt CGI test')
        with TemporaryDirectory() as name:
            folder = Path(name)
            node = folder/'devnum'
            node.write_text('1')
            # Exercise the actual launcher, uhttpd and CGI against a synthetic
            # USB peer. Loopback routes are labelled "local" by Linux.
            src = (RES/'usb-window.uc').read_text()
            src = src.replace('/usr/share/5gmodem/', str(RES)+'/').replace('/var/run/5gmodem-windows/', name+'/')
            src = src.replace("'/sys/bus/usb/devices/' + cfg.path", repr(name))
            src = src.replace("'/sys/class/net/' + cfg.usb + '/device/..'", repr(name))
            src = src.replace('a[0] == 10', 'a[0] == 127')
            src = src.replace('return first[0]', 'shift(first); return first[0]')
            src = src.replace("'nc ' + cfg.gateway + ' ' + port",
                              "'%s nc 127.0.0.1 %d'" % (shutil.which('busybox'), self.up.server_port))
            src = src.replace("'ip -4 route get '", "'%s ip -4 route get '" % shutil.which('busybox'))
            (folder/'usb-window.uc').write_text(src)
            launch = (RES/'usb-window.sh').read_text().split('run=/var/run/5gmodem-windows')[1]
            header = ('umask 077; path=1-1; number=1; net=lo; lan=lo; local_addr=127.0.0.2/8; '
                      'usb_addr=127.0.0.4/8; gateway=127.0.0.3; kind=$1; RES=$2; run=$2')
            cmd = ['busybox', 'ash', '-c', header + launch, 'test', 'tether' if router else 'hilink', name]
            proc = subprocess.run(cmd, capture_output=True, timeout=10, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            window = Path((folder/'1-1').read_text())
            try:
                self.verify_panel(json.loads(proc.stdout)['url'], ('/' if not router else
                                  LUCI if self.up.luci else '/settings#tele'), cgi=True)
            finally:
                node.write_text('2')
                for _ in range(60):
                    if not window.exists():
                        break
                    sleep(.05)
            self.assertFalse(window.exists())

    def test_openwrt_hilink(self):
        self.openwrt(False)

    def test_openwrt_luci(self):
        self.openwrt(True)

    def test_openwrt_linux_panel(self):
        self.up.luci = False
        self.openwrt(True)
