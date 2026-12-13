"""One on-demand Qualcomm LOC session, independent of the mobile data channel."""
from datetime import datetime, timezone
from math import isfinite
from select import select
import socket
from struct import pack, unpack_from
from time import monotonic, time

from openstick_qmi import decode, tlv


def position(fields):
    if fields.get(1) != bytes(4) or not all(k in fields for k in (0x10, 0x11)):
        return {}
    lat, = unpack_from('<d', fields[0x10])
    lon, = unpack_from('<d', fields[0x11])
    if not (-90 <= lat <= 90 and -180 <= lon <= 180) or (lat == lon == 0):
        return {}
    result = dict(lat=lat, lon=lon, fix=2)
    for tag, name, scale, limit in [(0x12, 'acc', 1, 100000), (0x18, 'speed', 3.6, 2000),
                                    (0x20, 'course', 1, 360), (0x24, 'hdop', 1, 500)]:
        if tag in fields:
            value = unpack_from('<f', fields[tag], 4 if tag == 0x24 else 0)[0] * scale
            if isfinite(value) and 0 <= value <= limit:
                result[name] = value
    if 0x1b in fields:
        altitude, = unpack_from('<f', fields[0x1b])
        if -12000 < altitude < 50000:
            result.update(alt=altitude, fix=3)
    if fields.get(0x2c):
        result['sats'] = fields[0x2c][0]
    if 0x25 in fields:
        stamp, = unpack_from('<Q', fields[0x25])
        if 946684800000 <= stamp < 4102444800000:
            result.update(utcms=stamp, utc=datetime.fromtimestamp(stamp / 1000, timezone.utc).isoformat())
    return result


class Receiver:
    def __init__(self):
        self.sock = None
        self.seq = 0
        self.active = False
        self.fix = {}
        self.failure = None
        self.visible = None
        self.expiry = self.last = self.sv_at = 0
        self.detected = False
        self.probe_at = 0

    def available(self):
        if self.active or monotonic() < self.probe_at:
            return self.detected
        try:
            self.discover()
            self.detected = True
        except (OSError, AttributeError, ValueError):
            self.detected = False
        finally:
            self.close()
        self.probe_at = monotonic() + (300 if self.detected else 30)
        return self.detected

    def discover(self):
        self.sock = socket.socket(socket.AF_QIPCRTR, socket.SOCK_DGRAM)
        self.sock.settimeout(1.5)
        self.sock.sendto(pack('<IIIII', 10, 16, 0, 0, 0), (self.sock.getsockname()[0], 0xfffffffe))
        data, _ = self.sock.recvfrom(1024)
        if len(data) < 20:
            raise OSError('LOC unavailable')
        cmd, service, _, node, port = unpack_from('<IIIII', data)
        if cmd != 4 or service != 16 or not port:
            raise OSError('LOC unavailable')
        self.peer = (node, port)

    def receive(self):
        buf, peer = self.sock.recvfrom(16384)
        if peer != self.peer or len(buf) < 7:
            return
        flags, seq, msg, length = unpack_from('<BHHH', buf)
        if length != len(buf)-7:
            return
        if flags == 2 and seq == self.seq:
            decode(buf[7:])
            return msg
        if flags == 4:
            fields = decode(buf[7:], result=False)
            if msg == 0x24 and fields.get(2) == b'\x01':
                status, = unpack_from('<I', fields[1])
                if status in (2, 3):
                    # A failed positioning attempt does not end a periodic LOC session.
                    self.fix = {}
                    self.failure = status
                elif status > 3:
                    raise OSError('LOC session ended')
                if status == 0:
                    self.fix = position(fields)
                    self.failure = None
                    self.last = monotonic()
            elif msg == 0x25 and fields.get(0x10):
                self.visible = fields[0x10][0]
                self.sv_at = monotonic()

    def command(self, msg, body):
        self.seq = self.seq % 65535 + 1
        self.sock.sendto(pack('<BHHH', 0, self.seq, msg, len(body)) + body, self.peer)
        end = monotonic() + 2
        while monotonic() < end:
            if self.receive() == msg:
                return
        raise TimeoutError('No LOC response')

    def close(self):
        if self.sock:
            self.sock.close()
        self.sock = None
        self.active = False
        self.failure = None
        self.fix, self.visible = {}, None

    def stop(self):
        try:
            if self.active:
                self.command(0x23, tlv(1, b'\x01'))
        finally:
            self.close()

    def call(self, action):
        if action == 'off':
            self.stop()
        elif action == 'on' and not self.active:
            self.discover()
            self.command(0x21, tlv(1, pack('<Q', 3)))  # Position and satellite reports.
            self.command(0x22, tlv(1, b'\x01') + tlv(0x10, pack('<I', 1)) + tlv(0x13, pack('<I', 2000)))
            self.active = True
        elif action not in ('status', 'caps', 'on'):
            raise ValueError('Unknown receiver operation')
        if self.active:
            if action != 'caps':
                self.expiry = monotonic() + 90
            for _ in range(128):
                if not select([self.sock], [], [], 0)[0]:
                    break
                self.receive()
        row = dict(supported=1, source='qmi', ok=1, state='on' if self.active else 'off',
                   fix=0, ts=int(time()), age=0)
        if self.active and self.failure:
            row['loc_status'] = self.failure
        if self.active and monotonic() - self.last < 10:
            row.update(self.fix)
        if self.active and monotonic() - self.sv_at < 15:
            row['inview'] = self.visible
        return row
