"""Private radio service for Debian. The HTTP process never opens device nodes."""
import json
import os
from pathlib import Path
import re
import signal
from select import select
import socket
import struct
from time import monotonic, sleep

SOCKET = '/run/5gmodem-radio/control'
WEB_RUNTIME = Path('/run/5gmodem-web')


def request(changes=None, *, gps=None, at=None, restart=False):
    with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as peer:
        peer.settimeout(58 if restart else 16 if at else 8)
        peer.connect(SOCKET)
        peer.sendall(json.dumps({'bands': changes, 'gps': gps, 'at': at, 'restart': restart}).encode())
        data = json.loads(peer.recv(65536))
        if not data:
            raise OSError('Radio unavailable')
        return data


AT_PORT = '/dev/wwan0at0'


def command(line):
    if not isinstance(line, str) or not re.fullmatch(r'AT[ -~]{0,254}', line, re.I):
        raise ValueError('Expected a single AT command')
    with open(AT_PORT, 'rb+', buffering=0) as port:
        # This is a WWAN character device, not a serial tty.
        data = (line + '\r').encode('ascii')
        if port.write(data) != len(data):
            raise OSError('AT write failed')
        end = monotonic() + 12
        out = b''
        while len(out) < 32768 and select([port], [], [], max(0, end - monotonic()))[0]:
            chunk = port.read(4096)
            if not chunk:
                break
            out += chunk
            if re.search(rb'(?:^|[\r\n])(?:OK|ERROR|NO CARRIER|\+CM[ES] ERROR: [^\r\n]+)\s*$', out):
                return out.decode('utf-8', 'replace').replace('\r', '').strip()
        raise TimeoutError('No complete AT response')


def restart_radio():
    """Keep both operations in the owner, even if the HTTP client disappears."""
    if not re.search(r'(?m)^\+CFUN:\s*1\s*$', command('AT+CFUN?')):
        return False
    try:
        disabled = command('AT+CFUN=4').endswith('OK')
    finally:
        sleep(1)
        try:
            enabled = command('AT+CFUN=1').endswith('OK')
        except OSError:
            enabled = False
        if not enabled:
            sleep(1)
            enabled = command('AT+CFUN=1').endswith('OK')
    return disabled and enabled


def serve():
    from openstick_qmi import sample
    from openstick_loc import Receiver
    gps = Receiver()
    stopping = False

    def shutdown(*_):
        # Allow in-flight requests to release their QMI clients and RPMsg endpoint.
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGTERM, shutdown)
    cached = None
    expires = 0
    with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as server:
        Path(SOCKET).unlink(missing_ok=True)
        server.bind(SOCKET)
        os.chmod(SOCKET, 0o666)  # Access checked by SO_PEERCRED below, including dynamic UID changes.
        server.listen(4)
        while not stopping:
            if gps.active and monotonic() >= gps.expiry:
                try:
                    gps.stop()
                except (OSError, ValueError, struct.error):
                    gps.close()
            if not select([server], [], [], 2)[0]:
                continue
            conn, _ = server.accept()
            with conn:
                try:
                    # systemd creates and owns the runtime directory for the dynamic web UID.
                    _, uid, _ = struct.unpack('3i', conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
                    if uid != 0 and uid != WEB_RUNTIME.stat().st_uid:
                        continue
                    conn.settimeout(2)
                    payload, _, flags, _ = conn.recvmsg(1024)
                    query = json.loads(payload)
                    if flags & socket.MSG_TRUNC or not isinstance(query, dict):
                        continue
                    if query.get('restart') is True:
                        expires = 0
                        conn.sendall(json.dumps({'success':restart_radio()}).encode())
                        continue
                    if query.get('at') is not None:
                        expires = 0
                        conn.sendall(json.dumps({'reply': command(query['at'])}).encode())
                        continue
                    if query.get('gps'):
                        try:
                            reply = gps.call(query['gps'])
                        except (OSError, ValueError, struct.error, KeyError):
                            gps.close()
                            reply = {'supported': 1, 'source': 'qmi', 'ok': 0, 'state': 'off', 'error': 'loc'}
                        conn.sendall(json.dumps(reply).encode())
                        continue
                    changes = query.get('bands')
                    if changes or monotonic() >= expires:
                        expires = 0
                        cached = sample(changes)
                        cached['at'] = Path(AT_PORT).is_char_device()
                        cached['gps'] = gps.available()
                        expires = monotonic() + 2
                    conn.sendall(json.dumps(cached).encode())
                except (OSError, ValueError, KeyError, struct.error, IndexError, RecursionError):
                    continue
        try:
            gps.stop()
        except (OSError, KeyError, ValueError, struct.error):
            gps.close()


if __name__ == '__main__':
    serve()
