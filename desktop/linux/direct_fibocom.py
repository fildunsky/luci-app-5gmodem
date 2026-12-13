"""FM350 USB link with the existing SIM profile and the shared OpenWrt parsers."""
from contextlib import contextmanager, suppress
import csv
import fcntl
import os
import re
from select import select
import termios
from time import monotonic
import tty

from connection import NetworkError
from direct_radio import ipv4_config
from profile_catalog import capabilities, profile_key
from profile_probes import apply_profile, read_profile
from radio_common import sim_brand


def serial_interface(path):
    """Match the explicitly selected tty to the first data function on its USB device."""
    port = path.resolve(strict=True)
    if not (port / 'bInterfaceNumber').is_file():
        port = port.parent
    usb = port.parent
    if (not (port / 'bInterfaceNumber').is_file() or not (usb / 'idProduct').is_file()
            or capabilities(profile_key(usb)).get('PROFILE_USB_CONTEXT') != 'fm350'):
        raise NetworkError('Этот AT-порт не относится к поддерживаемому USB-профилю FM350.')
    choices = [p for p in usb.glob(usb.name + ':*') if (p / 'net').is_dir()]
    if choices:
        data = min(choices, key=lambda p: int((p / 'bInterfaceNumber').read_text(), 16))
        if (data / 'driver').resolve().name in ('rndis_host', 'cdc_ether'):
            return data
    raise NetworkError('Нет сетевого интерфейса RNDIS или ECM для этого AT-порта.')


def exchange(fd, command, timeout):
    deadline = monotonic() + timeout
    termios.tcflush(fd, termios.TCIFLUSH)
    data = (command + '\r').encode('ascii')
    if not select([], [fd], [], timeout)[1] or os.write(fd, data) != len(data):
        raise NetworkError('AT-порт не принял запрос.')
    result, buf, size = [], b'', 0
    while size < 65536:
        left = deadline - monotonic()
        if left <= 0 or not select([fd], [], [], left)[0]:
            break
        chunk = os.read(fd, 4096)
        if not chunk:
            raise OSError('AT-порт отключён.')
        size += len(chunk)
        lines = (buf + chunk).split(b'\n')
        buf = lines.pop()
        for line in lines:
            value = line.strip().decode('utf-8', 'replace')
            if value == 'OK':
                return '\n'.join(result)
            if value.startswith(('ERROR', '+CME ERROR:', '+CMS ERROR:', 'NO CARRIER')):
                return None
            if value and value != command:
                result.append(value)
    raise NetworkError('Нет полного ответа от AT-порта.')


@contextmanager
def open_port(device):
    device.check()
    fd = os.open(device.node, os.O_RDWR | os.O_NONBLOCK | os.O_NOCTTY | os.O_NOFOLLOW)
    try:
        if os.fstat(fd).st_ino != device.identity[1]:
            raise OSError('AT-порт сменился.')
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        fcntl.ioctl(fd, termios.TIOCEXCL)
        try:
            old = termios.tcgetattr(fd)
            tty.setraw(fd, termios.TCSANOW)
            try:
                def query(command, timeout=2):
                    device.check()
                    return exchange(fd, command, timeout)
                if not re.search(r'\bFM350(?:-|\b)', query('AT+CGMM') or '', re.I):
                    raise NetworkError('Порт не подтвердил модель FM350.')
                yield query
            finally:
                with suppress(termios.error):
                    termios.tcsetattr(fd, termios.TCSANOW, old)
        finally:
            with suppress(OSError):
                fcntl.ioctl(fd, termios.TIOCNXCL)
    finally:
        os.close(fd)


def fields(reply, prefix, cid=None):
    for line in (reply or '').splitlines():
        if line.startswith(prefix + ':'):
            try:
                row = next(csv.reader([line.split(':', 1)[1]], skipinitialspace=True, strict=True))
            except (csv.Error, StopIteration):
                continue
            if row and (cid is None or row[0] == cid):
                return row
    return []


def address(reply):
    return next((v for v in fields(reply, '+CGPADDR', '1')[1:]
                 if re.fullmatch(r'(?:\d{1,3}\.){3}\d{1,3}', v) and v != '0.0.0.0'), '')


class Fibocom:
    """Own only the host link. Like netifd, leave the modem context up on teardown."""
    cid = None

    def __init__(self, device, query):
        self.device = device
        self.query = query
        self.owned = False
        self.address = ''
        self.bands = None
        self.refresh = 0
        self.card = None

    def subscriber(self):
        now = monotonic()
        if self.card and now < self.card[0]:
            return self.card[1]

        def optional(cmd):
            try:
                return self.query(cmd) or ''
            except NetworkError:
                return ''

        identity = {}
        for key, command, pattern in (
                ('imei', 'AT+CGSN', r'[0-9]{15}'),
                ('imsi', 'AT+CIMI', r'[0-9]{5,15}'),
                ('iccid', 'AT+CCID', r'[0-9]{18,22}'),
                ('iccid', 'AT+ICCID', r'[0-9]{18,22}')):
            if key not in identity:
                match = re.search(r'^(?:\+\w+:\s*)?"?(' + pattern + r')[Ff]?"?\s*$',
                                  optional(command), re.M)
                if match:
                    identity[key] = match[1]
        numbers = fields(optional('AT+CNUM'), '+CNUM')
        phone = numbers[1] if len(numbers) > 1 and re.fullmatch(r'\+?[0-9]{5,15}', numbers[1]) else None
        self.card = now + 60, dict(identity=identity, phone=phone)
        return self.card[1]

    def read(self):
        pin = fields(self.query('AT+CPIN?'), '+CPIN')
        sim = 'ready' if pin == ['READY'] else 'locked' if pin else 'unknown'
        row = dict(state='searching', sim_state=sim, mode=None, signal=None, metrics=dict(rat=None, values={}))
        if sim != 'ready':
            self.bands = None
            self.card = None
            return row
        row['details'] = self.subscriber()
        for name in ('+CEREG', '+C5GREG', '+CREG'):
            reg = fields(self.query('AT' + name + '?'), name)
            if len(reg) >= 2 and reg[1] in ('1', '5', '6', '7', '9', '10'):
                break
        else:
            return row
        cops = fields(self.query('AT+COPS?'), '+COPS')
        operator = cops[2] if len(cops) > 2 else ''
        code = operator if re.fullmatch(r'[0-9]{5,6}', operator) else ''
        act = cops[3] if len(cops) > 3 else ''
        mode = {'2': '3G', '4': '3G', '5': '3G', '6': '3G', '7': '4G', '11': '5G', '13': '5G | 4G'}.get(act)
        row.update(state='registered', mode=mode, roaming=reg[1] in ('5', '7', '10'),
                   operator=operator, operator_code=code, name='FM350-GL')
        home, brand = sim_brand(row['details']['identity'].get('imsi'))
        if brand:
            row.update(operator=brand, sim_operator_code=home)
        row['metrics']['rat'] = {'3G': 'umts', '4G': 'lte', '5G': 'nr', '5G | 4G': 'lte'}.get(mode)
        cache = {}
        def measurements(cmd):
            if cmd not in ('AT+GTCCINFO?;+GTCAINFO?;+CESQ;+GTRXPATHEN?', 'AT+ETHERMAL?',
                           'AT+GTSENRDTEMP=1', 'AT+GTACT?', 'AT+GTACT=?'):
                return None
            if cmd not in cache:
                cache[cmd] = self.query(cmd)
            return cache[cmd]
        values, bands = read_profile(measurements, row, self.device.profile,
                                     self.bands is None or monotonic() >= self.refresh)
        apply_profile(row, values)
        if (values.get('signal') or '').isdigit() and int(values['signal']) <= 100:
            row['signal'] = int(values['signal'])
        if bands is not None:
            self.bands = bands
            self.refresh = monotonic() + 60
        if self.bands:
            row['profile_bands'] = self.bands
        return row

    def active(self):
        state = fields(self.query('AT+CGACT?'), '+CGACT', '1')
        return {'0': False, '1': True}.get(state[1]) if len(state) > 1 else None

    def state(self):
        active = self.active()
        if active is not True:
            return active
        # The modem may have auto-attached with its saved profile. Ownership
        # refers to the IP link on Linux, not to an automatic PDP context.
        if not self.owned:
            return False
        attached = fields(self.query('AT+CGATT?'), '+CGATT')
        if attached != ['1']:
            return False if attached == ['0'] else None
        current = address(self.query('AT+CGPADDR=1'))
        return current == self.address if current else None

    def start(self, apn):
        profile = fields(self.query('AT+CGDCONT?'), '+CGDCONT', '1')
        if len(profile) < 3 or profile[1].upper() not in ('IP', 'IPV4V6') or profile[2].lower() != apn.lower():
            raise NetworkError('Для FM350 нужен APN уже настроенного профиля IPv4 или IPv4v6.')
        if fields(self.query('AT+CGATT?'), '+CGATT') != ['1']:
            raise NetworkError('FM350 ещё не подключён к пакетной сети.')
        active = self.active()
        if active is False:
            if self.query('AT+CGACT=1,1', timeout=35) is None:
                raise NetworkError('FM350 отклонил активацию.')
            active = self.active()
        if active is not True:
            raise NetworkError('FM350 не подтвердил активное подключение.')
        ip = address(self.query('AT+CGPADDR=1'))
        params = fields(self.query('AT+CGCONTRDP=1'), '+CGCONTRDP', '1')
        if not ip or len(params) < 5 or (params[3] and params[3].split('.')[:4] != ip.split('.')):
            raise NetworkError('FM350 не подтвердил параметры IPv4.')
        parts = params[3].split('.')
        mask = '.'.join(parts[4:]) if len(parts) == 8 else '24'
        cfg = ipv4_config(ip + '/' + mask, params[4], params[5:7])
        self.owned = True
        self.address = ip
        return cfg

    def stop(self, lost=False):
        self.owned = False
        self.address = ''
