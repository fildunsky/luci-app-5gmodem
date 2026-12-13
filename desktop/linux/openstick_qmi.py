"""Qualcomm SMD on Debian OpenStick. Only use the independent DATA6 control channel."""
from contextlib import contextmanager, suppress
from fcntl import ioctl
import os
from pathlib import Path
import re
from select import select
from struct import pack, unpack_from, error as StructError
from time import monotonic, sleep

from qmi_bands import decode, tlv, masks, manage
from radio_common import band, csq_from_rssi, radio_signal_percent, sim_brand

DMS, NAS = 2, 3
CHANNEL = 'DATA6_CNTL'


def endpoint(controller):
    for path in Path('/sys/class/rpmsg').glob('rpmsg[0-9]*'):
        if (path / 'name').read_text().strip() == CHANNEL and path.resolve().parent == controller.resolve():
            return Path('/dev') / path.name


@contextmanager
def data6():
    # Match the modem edge, never the Wi-Fi or the power-management processor.
    channels = [p for p in Path('/sys/bus/rpmsg/devices').glob('*.DATA6_CNTL.*')
                if not (p / 'driver').exists() and list(p.resolve().parent.glob('*.DATA5_CNTL.*'))]
    if len(channels) != 1:
        raise OSError('No independent QMI port')
    edge = channels[0].resolve().parent
    ctrl, = (c for c in Path('/sys/class/rpmsg').glob('rpmsg_ctrl*') if edge in c.resolve().parents)
    with open(Path('/dev') / ctrl.name, 'rb+', buffering=0) as control:
        if endpoint(ctrl):
            raise OSError('Secondary QMI port is already in use')
        ioctl(control, 0x4028b501, pack('<32sII', CHANNEL.encode(), 0xffffffff, 0xffffffff))
        for _ in range(50):
            device = endpoint(ctrl)
            if device and device.exists():
                break
            sleep(.01)
        if not device:
            raise OSError('No QMI endpoint')
        with open(device, 'rb+', buffering=0) as port:
            try:
                yield port.fileno()
            finally:
                with suppress(OSError):
                    ioctl(port, 0xb502, 0)


class Qmi:
    def __init__(self, fd):
        self.fd = fd
        self.seq = 0

    def request(self, service, cid, message, payload=b''):
        self.seq = self.seq % 255 + 1
        fmt = '<BBBHHH' if service else '<BBBBHH'
        body = pack(fmt, service, cid, 0, self.seq, message, len(payload)) + payload
        packet = pack('<BHB', 1, len(body)+3, 0) + body
        if os.write(self.fd, packet) != len(packet):
            raise OSError('Short QMI write')
        deadline = monotonic() + 1.5
        while monotonic() < deadline and select([self.fd], [], [], max(0, deadline - monotonic()))[0]:
            frame = os.read(self.fd, 8192)
            if not frame:
                raise OSError('QMI disconnected')
            if len(frame) < 12 or frame[0] != 1 or frame[4:6] != body[:2]:
                continue
            _, _, flags, seq, code, size = unpack_from(fmt, frame, 4)
            if flags == (2 if service else 1) and seq == self.seq and code == message:
                offset = 13 if service else 12
                if size != len(frame)-offset or len(frame) != 1 + unpack_from('<H',frame,1)[0]:
                    raise ValueError('Short QMI response')
                return decode(frame[offset:])
        raise TimeoutError('No QMI response')

    @contextmanager
    def client(self, service):
        pair = self.request(0, 0, 0x22, tlv(1, bytes([service])))[1]
        if len(pair) != 2 or pair[0] != service:
            raise ValueError('Unexpected QMI service')
        try:
            yield lambda message, payload=b'': self.request(service, pair[1], message, payload)
        finally:
            with suppress(ValueError, OSError):
                self.request(0, 0, 0x23, tlv(1, pair))


def put(row, name, value, low, high):
    if low <= value <= high:
        row[name] = '%g' % value


def identity(row, plmn, area, cell, lte):
    digits = ''.join('%x%x' % (x & 15, x >> 4) for x in plmn)
    if re.fullmatch(r'\d{3}[0-9f]\d{2}', digits):
        row.update(operator_mcc=digits[:3], operator_mnc=digits[4:] + digits[3].rstrip('f'))
    for field, number in [('tac' if lte else 'lac', area), ('cid', cell)]:
        if number not in (0xffff, 0xffffffff):
            row[field + '_dec'] = str(number)
            row[field + '_hex'] = '%X' % number
    if lte and 0 < cell < 0xfffffff:
        row['enbid'] = str(cell >> 8)


def cells(data, rat, channel):
    row, neighbors = {}, {}
    if rat == 5 and 0x11 in data:
        cell, plmn, area, freq, psc, rscp, ecio = unpack_from('<H3sHHHhh', data[0x11])
        if freq == channel:
            if 0x17 in data:
                cell, = unpack_from('<I', data[0x17])
            identity(row, plmn, area, cell, False)
            put(row, 'rscp', rscp, -140, -20)
            put(row, 'psc', psc, 0, 511)
            row['uarfcn'] = str(freq)
    if rat != 8 or 0x13 not in data:
        return row
    raw = data[0x13]
    plmn, area, cid, freq, serving = unpack_from('<3sHIHH', raw, 1)
    if freq != channel or serving > 503:
        return row
    identity(row, plmn, area, cid, True)
    row.update(pci=str(serving), earfcn=str(freq))

    def group(buf, pos, earfcn):
        count, = unpack_from('B', buf, pos)
        pos += 1
        for _ in range(count):
            pci, rq, rp, rss, _level = unpack_from('<Hhhhh', buf, pos)
            pos += 10
            if pci > 503 or (earfcn, pci) == (channel, serving):
                continue
            entry = dict(earfcn=earfcn, pci=pci, band=band(earfcn))
            put(entry, 'rsrp', rp / 10, -156, -20)
            put(entry, 'rsrq', rq / 10, -50, 0)
            put(entry, 'rssi', rss / 10, -140, -1)
            if 'rsrp' in entry:
                neighbors[earfcn, pci] = entry
        return pos

    group(raw, 18, freq)
    other = data.get(0x14, b'')
    if len(other) >= 2:
        offset = 2
        for _ in range(other[1]):
            freq, = unpack_from('<H', other, offset)
            offset = group(other, offset + 5, freq)
    row['neighbors'] = list(neighbors.values())
    return row


def chains(fields):
    result, ports = {}, []
    if 0x12 in fields:
        active, power = unpack_from('<Bi', fields[0x12])
        if active:
            put(result, 'txpower', power / 10, -60, 40)
    for index, tag in enumerate((16, 17, 21, 22), 1):
        if tag not in fields:
            continue
        tuned, power, _, _, rsrp = unpack_from('<Biiii', fields[tag])
        # UFI003 reports the magnitude in tenths, e.g. 864 for -86.4 dBm.
        if tuned and 200 <= abs(rsrp) <= 1560:
            rssi = '%g' % (power / 10) if -1500 <= power < 0 else ''
            ports.append('%d:%g::%s' % (index, -abs(rsrp) / 10, rssi))
    if ports:
        result['antports'] = ' '.join(ports)
    return result


def radio(nas):
    rf = nas(0x31)
    if not rf.get(1) or not rf[1][0]:
        return {}
    rat, active, channel = unpack_from('<bHH', rf[1], 1)
    signals = nas(0x4f)
    row = {}
    if rat == 8 and 0x14 in signals:
        rssi, rsrq, rsrp, sinr = unpack_from('<bbhh', signals[0x14])
        row.update(mode='LTE', pband=band(channel) or '-', earfcn=str(channel))
        put(row, 'rsrp', rsrp, -156, -20)
        put(row, 'rsrq', rsrq, -50, 0)
        put(row, 'sinr', sinr / 10, -30, 50)
        with suppress(ValueError, StructError, TimeoutError):
            row.update(chains(nas(0x5a, tlv(1, bytes([rat])))))
    elif rat == 5 and 0x13 in signals:
        rssi, ecio = unpack_from('<bh', signals[0x13])
        row.update(mode='WCDMA', uarfcn=str(channel))
        if 80 <= active <= 88:
            row['pband'] = 'B%d' % (active - 79)
        put(row, 'ecio', -ecio / 2, -50, 0)
    elif rat == 4 and 0x12 in signals:
        rssi, = unpack_from('b', signals[0x12])
        row.update(mode='GSM')
    else:
        return {}
    put(row, 'rssi', rssi, -125, -1)
    if 'rssi' in row:
        row['csq'] = str(csq_from_rssi(rssi))
    with suppress(ValueError, StructError, TimeoutError):
        row.update(cells(nas(0x43), rat, channel))
    percent = radio_signal_percent(row['mode'], **{k: row[k] for k in
                                   ('rsrp', 'rsrq', 'rssi', 'sinr', 'ecio', 'rscp') if k in row})
    if percent is not None:
        row['signal'] = str(percent)
    return row


def sample(changes=None):
    info = {}
    with data6() as fd:
        qmi = Qmi(fd)
        with qmi.client(DMS) as dm:
            with suppress(ValueError, KeyError):
                revision = dm(0x23)[1].decode('ascii', 'ignore')
                match = re.match(r'(UFI[0-9]{3}[A-Z]?)\b', revision.replace('_', ' '))
                if match:
                    info['modem'] = match[1]
            for key, message, tag in [('imsi', 0x43, 1), ('iccid', 0x3c, 1), ('imei', 0x25, 0x11)]:
                with suppress(KeyError, ValueError, OSError):
                    value = dm(message)[tag].decode('ascii').strip()
                    if re.fullmatch(r'[0-9]{10,22}', value):
                        info[key] = value
            _, brand = sim_brand(info.get('imsi'))
            if brand:
                info['operator_name'] = brand
            caps = masks(dm(0x45), dms=True)
        with qmi.client(NAS) as nas:
            buttons = manage(nas, caps, changes)
            with suppress(ValueError, StructError, TimeoutError):
                info.update(radio(nas))
    return {'metrics': info, 'bands': buttons}
