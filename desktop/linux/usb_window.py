"""Short-lived, browser-specific access to the selected USB modem's own UI."""
from http.client import HTTPConnection, HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import re
from secrets import compare_digest, token_hex
import socket
import sys
from threading import BoundedSemaphore, Lock, Thread
from time import monotonic

from radio_common import RES
from web_net import usb_socket

START = '/.5gmodem-usb'
LUCI = '/cgi-bin/luci/admin/modem/5gmodem/settings#tele'
REQUEST = {'content-type', 'accept', 'accept-language', 'user-agent', 'x-requested-with',
           '__requestverificationtoken', 'x-csrf-token', 'x-requestverificationtoken', 'authorization'}
RESPONSE = {'content-type', 'content-encoding', 'content-language', 'content-disposition',
            'content-security-policy', 'www-authenticate', 'x-frame-options', 'x-content-type-options',
            '__requestverificationtoken', '__requestverificationtokenone', '__requestverificationtokentwo'}


def current(panel):
    if sys.platform == 'win32':
        from windows_backend import link
        if not panel.interface.startswith('usb'):
            return False
        try:
            item = link(panel.interface)
            return item['device'] == panel.number and item['gateway'] == panel.address
        except OSError:
            return False
    from web_modems import panels
    return panel in panels()


def upstream(panel, port, timeout):
    if not current(panel):
        raise OSError('USB disconnected')
    client = HTTPConnection(panel.address, port)
    client.sock = usb_socket(panel.interface, panel.address, timeout, port)
    return client


def dashboard(panel):
    """Recognize the login page even with public telemetry and pairing disabled."""
    # Some OpenWrt builds replace the LuCI login page with their own UI.
    # Check a small, public 5gmodem module on the same USB peer. Never follow
    # a redirect supplied by an unidentified Ethernet gadget.
    module = '/luci-static/resources/view/modem5g/fresh.js'
    for port, path in [(80, '/cgi-bin/luci/'), (8088, '/'), (80, module)]:
        client = None
        try:
            client = upstream(panel, port, 2)
            client.request('GET', path)
            with client.getresponse() as r:
                body = r.read(4096 if path == module else 16384)
                if path == module:
                    if r.status == 200 and b'5gm_fresh_' in body and b'baseclass.extend(' in body:
                        return port, '/'
                elif port == 80 and b'luci-static/' in body and (b'luci_password' in body or b'/cgi-bin/luci' in body):
                    return port, LUCI
                if port == 8088 and b'<title>5gmodem Web</title>' in body and b'data-mode="linux"' in body:
                    return port, '/settings#tele'
        except (OSError, HTTPException):
            pass
        finally:
            if client:
                client.close()
    return None


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def reply(self, status, body=b'', headers=()):
        self.send_response(status)
        for key, value in headers:
            self.send_header(key, value)
        self.send_header('Referrer-Policy', 'same-origin')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(body)

    def serve(self):
        relay = self.server
        h = self.headers
        if (h.get('Host') != relay.host or h.get('Origin', relay.origin) != relay.origin or
                h.get('Transfer-Encoding') or len(h.get_all('Content-Length', [])) > 1 or
                not self.path.startswith('/') or self.path.startswith('//') or '\\' in self.path):
            return self.reply(403)
        if self.path == START and self.command == 'GET':
            return self.reply(200, (RES / 'usb-window.html').read_bytes(),
                              [('Content-Type', 'text/html'), ('X-Frame-Options', 'DENY')])
        if (h.get('Sec-Fetch-Site', 'same-origin') not in ('same-origin', 'none') or
                self.command not in ('GET', 'HEAD') and h.get('Origin') != relay.origin):
            return self.reply(403)
        size = int(h.get('Content-Length', '0'))
        if not 0 <= size <= 1048576:
            return self.reply(413)
        body = self.rfile.read(size) if size else b''
        if len(body) != size:
            return self.reply(400)
        if self.path == START and self.command == 'POST':
            with relay.lock:
                if not relay.pending or not compare_digest(relay.pending, body):
                    return self.reply(403)
                relay.pending = None
            return self.reply(200, relay.start.encode(), [('Set-Cookie', relay.cookie +
                              '; Path=/; Max-Age=600; HttpOnly; SameSite=Strict')])

        # Browser cookies share a hostname across ports. Only relay this
        # window's prefixed modem cookies, never those of the controller.
        cookies = [c.strip() for c in h.get('Cookie', '').split(';')]
        if relay.pending or relay.cookie not in cookies:
            return self.reply(403)
        args = {k: v for k, v in h.items() if k.lower() in REQUEST}
        upstream_cookies = [c[len(relay.prefix):] for c in cookies if c.startswith(relay.prefix)]
        if upstream_cookies:
            args['Cookie'] = '; '.join(upstream_cookies)
        if 'Origin' in h:
            args['Origin'] = relay.target
        if h.get('Referer', '').startswith(relay.origin + '/'):
            args['Referer'] = relay.target + h['Referer'][len(relay.origin):]
        client = upstream(relay.panel, relay.port, 10)
        try:
            client.request(self.command, self.path, body or None, args)
            with client.getresponse() as r:
                headers = []
                for key, value in r.getheaders():
                    if '\r' in value or '\n' in value:
                        continue
                    if key.lower() == 'set-cookie':
                        if not re.match(r'^[\w.-]+=', value):
                            continue
                        value = relay.prefix + re.sub(r';\s*domain=[^;]*', '', value, flags=re.I)
                    elif key.lower() == 'location':
                        if value.startswith(relay.target + '/'):
                            value = value[len(relay.target):]
                        if not value.startswith('/') and not re.match(r'^[\w.-]+(?:/|$)', value):
                            return self.reply(502)
                        if value.startswith('//') or '\\' in value:
                            return self.reply(502)
                    elif key.lower() not in RESPONSE:
                        continue
                    headers.append((key, value))
                data = r.read(8388609)
                if len(data) > 8388608:
                    return self.reply(502)
                self.reply(r.status, data, headers)
        finally:
            client.close()

    def do_GET(self):
        try:
            self.serve()
        except (OSError, HTTPException, ValueError):
            self.reply(502)

    do_HEAD = do_POST = do_PUT = do_DELETE = do_GET


class Window(ThreadingHTTPServer):
    """One dashboard session and USB attachment per listener. No LAN wildcard."""
    def __init__(self, server, session, panel, browser, router):
        address = server.host.address
        self.browser, self.panel = browser, panel
        self.owner, self.session = server.host, session
        self.lock = Lock()
        self.slots = BoundedSemaphore(8)
        self.port, self.start = (dashboard(panel) if router else None) or (80, '/')
        self.target = 'http://' + panel.address + (':8088' if self.port == 8088 else '')
        self.pending = token_hex(32).encode()
        self.prefix = 'usb_' + token_hex(8) + '_'
        self.cookie = 'grant_' + self.prefix + '=' + token_hex(32)
        self.created = monotonic()
        self.timeout = 1
        super().__init__((address, 0), Handler, bind_and_activate=False)
        try:
            if server.interface:
                self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, server.interface.encode() + b'\0')
            self.server_bind()
            self.server_activate()
        except Exception:
            self.server_close()
            raise
        self.host = f'{address}:{self.server_port}'
        self.origin = 'http://' + self.host

    def valid(self):
        return (monotonic() - self.created < (30 if self.pending else 600)
                and self.owner.sessions.get(self.session.token) is self.session
                and self.session.usb_window is self)

    def run(self):
        with self:
            while self.valid():
                self.handle_request()

    def verify_request(self, request, client_address):
        request.settimeout(12)
        return client_address[0] == self.browser and self.valid() and self.slots.acquire(False)

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()


def launch(server, session, panel, browser, router):
    if not current(panel):
        raise ValueError('USB disconnected')
    window = Window(server, session, panel, browser, router)
    with server.host.lock:
        others = [s.usb_window for s in server.host.sessions.values()
                  if s is not session and s.usb_window and s.usb_window.valid()]
        if server.host.sessions.get(session.token) is not session:
            window.server_close()
            raise ValueError('No window available')
        if len(others) >= 4:
            oldest = min(others, key=lambda w: w.created)
            oldest.session.usb_window = None
        session.usb_window = window
        url = window.origin + START + '#' + window.pending.decode()
    Thread(target=window.run, daemon=True).start()
    return {'url': url}
