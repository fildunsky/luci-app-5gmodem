"""AT measurements and explicit profile-backed LTE selection on an unbound USB function of a web modem."""
from contextlib import contextmanager
from ctypes import CDLL, Structure, addressof, c_int, c_long, c_uint, c_void_p, byref, create_string_buffer, sizeof
from fcntl import ioctl
from functools import lru_cache
from os import uname
from pathlib import Path
import re
from select import select
from subprocess import Popen, PIPE, DEVNULL, run, SubprocessError
from time import monotonic, sleep

from profile_catalog import handler, resolve, shell_functions
from radio_common import RES


@lru_cache(maxsize=32)
def interface_for(vidpid):
    # Only use a port explicitly declared for this exact USB ID. A band
    # profile alias does not imply the same USB layout.
    if not re.fullmatch('[a-f0-9]{4}:[a-f0-9]{4}', vidpid):
        return None
    value = resolve('usb/' + vidpid.replace(':', '')).get('usb_at', '')
    return int(value, 16) if re.fullmatch('[0-9a-f]{2}', value) else None


def _usb_handler(vidpid, field, expected):
    if interface_for(vidpid) is None:
        return None
    key = 'usb/' + vidpid.replace(':', '')
    profile = resolve(key)
    name = handler(key, profile, True)
    if profile.get(field) == expected and name:
        return (RES / 'modemband' / name).read_text()
    return None


def channel(panel, root=Path('/sys/bus/usb/devices')):
    number = interface_for(panel.vidpid)
    if number is None or not re.fullmatch(r'[0-9]+-[0-9.]+', panel.bus):
        return None
    usb = root / panel.bus
    vidpid = ':'.join((usb / key).read_text().strip() for key in ('idVendor', 'idProduct'))
    if vidpid != panel.vidpid or (usb / 'devnum').read_text().strip() != panel.number:
        return None
    config = (usb / 'bConfigurationValue').read_text().strip()
    function = usb / f'{panel.bus}:{config}.{number}'
    if (function / 'driver').is_symlink():
        return None
    if any((function / f'bInterface{key}').read_text().strip() != 'ff' for key in ('Class', 'SubClass', 'Protocol')):
        return None
    endpoints = [int((p / 'bEndpointAddress').read_text(), 16) for p in function.glob('ep_*')
                 if (p / 'type').read_text().strip() == 'Bulk']
    if len(endpoints) != 2 or not (0 < min(endpoints) < 16 and 128 < max(endpoints) < 144):
        return None
    bus = int((usb / 'busnum').read_text())
    node = Path('/dev/bus/usb') / f'{bus:03d}' / f'{int(panel.number):03d}'
    return node, number, min(endpoints), max(endpoints)


class _Bulk(Structure):
    # linux/usbdevice_fs.h, native pointer alignment (including 32-bit ARM).
    _fields_ = [('ep', c_uint), ('length', c_uint), ('timeout', c_uint), ('data', c_void_p)]


@contextmanager
def _usbfs(panel, channel_info):
    """Use synchronous USBDEVFS transfers on minimal Linux images without libusb."""
    # USBDEVFS_CLAIMINTERFACE and RELEASEINTERFACE use _IOR, which has
    # different direction bits on some architectures (e.g. MIPS).
    if not re.fullmatch(r'x86_64|i[3-6]86|aarch64|armv[5-8]l|riscv64', uname().machine):
        raise OSError('Unsupported usbfs ABI')
    node, number, out_ep, in_ep = channel_info
    bulk = 0xc0005502 | (sizeof(_Bulk) << 16)
    with node.open('r+b', buffering=0) as dev:
        if channel(panel) != channel_info:
            raise OSError('USB unavailable')
        ioctl(dev, 0x8004550f, c_uint(number))
        try:
            def transfer(data, timeout):
                length = len(data) or 4096
                buf = create_string_buffer(data or length)
                request = _Bulk(out_ep if data else in_ep, length, timeout, addressof(buf))
                try:
                    size = ioctl(dev, bulk, request)
                except TimeoutError:
                    if not data:
                        return b''
                    raise
                if data and size != length:
                    raise OSError('Incomplete USB transfer')
                return buf.raw[:size]
            yield transfer
        finally:
            ioctl(dev, 0x80045510, c_uint(number))


@contextmanager
def claim(panel, channel_info):
    """Wrap the exact enumerated device. Never detach a driver or reset USB."""
    node, number, out_ep, in_ep = channel_info
    try:
        usb = CDLL('libusb-1.0.so.0')
        wrap = usb.libusb_wrap_sys_device
    except (OSError, AttributeError):
        # Never try a second transport after a claim or a command has started.
        with _usbfs(panel, channel_info) as transfer:
            yield transfer
        return
    ctx = c_void_p()
    handle = c_void_p()
    with node.open('r+b', buffering=0) as dev:
        if channel(panel) != channel_info or usb.libusb_init(byref(ctx)):
            raise OSError('USB unavailable')
        try:
            if wrap(ctx, c_long(dev.fileno()), byref(handle)):
                raise OSError('USB unavailable')
            try:
                if usb.libusb_claim_interface(handle, number):
                    raise OSError('USB function in use')
                try:
                    def transfer(data, timeout):
                        buf = create_string_buffer(data if data else 4096)
                        size = c_int()
                        code = usb.libusb_bulk_transfer(handle, out_ep if data else in_ep,
                                                        buf, len(data) or len(buf), byref(size), timeout)
                        if code == -7 and not data:
                            return b''
                        if code or (data and size.value != len(data)):
                            raise OSError('USB transfer failed')
                        return buf.raw[:size.value]
                    yield transfer
                finally:
                    usb.libusb_release_interface(handle, number)
            finally:
                usb.libusb_close(handle)
        finally:
            usb.libusb_exit(ctx)


METRICS = {'AT+ZEMSCIQ=1': 'ZEMSCIQ', 'AT+ZSINR': 'ZSINR', 'AT+ZRSSI': 'ZRSSI', 'AT+CGACT?': 'CGACT'}
BANDS = {'AT+ZLTEAMTBAND?': 'ZLTEAMTBAND', 'AT+ZLTEBAND?': 'ZLTEBAND'}


def read_reply(transfer, command, field):
    transfer((command + '\r').encode('ascii'), 350)
    result = b''
    # CFUN=0 answers well after the short telemetry timeout. Do not let its
    # trailing OK become the answer to the next command.
    deadline = monotonic() + (5 if field is None or field == 'CFUN' else 0.8)
    while monotonic() < deadline and len(result) < 65536:
        chunk = transfer(b'', max(1, int((deadline - monotonic()) * 1000)))
        if not chunk:
            return ''
        result += chunk
        lines = result.replace(b'\r', b'\n').split(b'\n')
        if any(line.startswith((b'ERROR', b'+CME ERROR:', b'+CMS ERROR:')) for line in lines[:-1]):
            return ''
        if b'OK' in lines[:-1]:
            if field is None:
                return 'OK'
            # Unsolicited messages can include SIM identifiers. Forward only
            # the requested numeric record to the OpenWrt parser.
            prefix = rb'\^' if field == 'SYSCONFIG' else rb'\+'
            allowed = rb'[ "SMTE,0-9]' if field == 'CPMS' else rb'[ ",0-9.+-]'
            pattern = prefix + field.encode('ascii') + b':' + allowed + rb'{1,512}'
            return '\n'.join(line.decode('ascii') for line in lines[:-1] if re.fullmatch(pattern, line))
    return ''


def drain(transfer):
    for _ in range(32):
        if not transfer(b'', 8):
            return
    raise OSError('USB function busy')


def manual(panel, command):
    """Run one user command only on the same verified function as telemetry."""
    if not isinstance(command, str) or not re.fullmatch(r'AT[ -~]{0,510}', command, re.I):
        raise ValueError('Введите одну AT-команду.')
    info = channel(panel)
    if not info:
        raise ValueError('AT-порт недоступен.')
    with claim(panel, info) as transfer:
        drain(transfer)
        transfer((command + '\r').encode('ascii'), 350)
        deadline = monotonic() + 8
        reply = bytearray()
        while monotonic() < deadline and len(reply) < 65536:
            packet = transfer(b'', max(1, int((deadline - monotonic()) * 1000)))
            if not packet:
                break
            reply.extend(packet)
            end = re.search(rb'(?:^|[\r\n])(?:OK|ERROR|NO CARRIER|\+CM[ES] ERROR:[^\r\n]*)[\r\n]', reply)
            if end:
                return reply[:end.end()].decode('utf-8', 'replace').strip()
    raise ValueError('Модем не ответил на AT-команду.')


def sample(panel, bands=False):
    try:
        info = channel(panel)
        if not info:
            return {}
        with claim(panel, info) as transfer:
            # Drop outstanding reports from the previous owner of the channel.
            drain(transfer)
            result = {}
            for command, field in (BANDS if bands else METRICS).items():
                reply = read_reply(transfer, command, field)
                if reply:
                    result[field] = reply
                elif not result:
                    return {}
            result['PROFILE_PORT'] = str(info[0])
            return result
    except (OSError, ValueError, AttributeError):
        return {}


@lru_cache(maxsize=32)
def band_writer(vidpid):
    """Only explicitly opted-in profiles may use the ZLTEBAND transport."""
    source = _usb_handler(vidpid, 'usb_bands', 'ZLTEBAND')
    if not source:
        return None
    return '\n'.join(shell_functions(source, ('_zx_mask', 'setbands')))


def mask(reply, field):
    match = re.fullmatch(r'\+' + field + r': *([0-9]{1,3}(?: *, *[0-9]{1,3}){7})(?: *, *0)? *', reply)
    if not match:
        raise ValueError('Unrecognized LTE mask')
    return int.from_bytes(bytes(map(int, match[1].split(','))), 'little')


def selection(masks):
    available = mask(masks['ZLTEAMTBAND'], 'ZLTEAMTBAND')
    current = mask(masks['ZLTEBAND'], 'ZLTEBAND')
    # Never erase unknown bits by round-tripping a filtered display list.
    if not current or current & ~available or current & (3 << 54):
        raise ValueError('Unknown active LTE bands')
    return available & ~(3 << 54), current


def target(masks, args):
    available, _ = selection(masks)
    if len(args) != 1 or not args[0].startswith('lte='):
        raise ValueError('Expected one LTE selection')
    value = args[0][4:]
    if value == 'default':
        return available
    if not re.fullmatch(r'[1-9][0-9]?( [1-9][0-9]?){0,63}', value):
        raise ValueError('Invalid LTE bands')
    wanted = 0
    for band in map(int, value.split()):
        bit = 1 << (band - 1)
        if not available & bit or wanted & bit:
            raise ValueError('Unsupported or duplicate LTE band')
        wanted |= bit
    return wanted


# The OpenWrt profile owns encoding, write retries, busy waits and mask checks.
# Its dedicated pipe cannot send any command outside this one confirmed edit.
_BRIDGE = r"""
exec 3>&1 4<&0 >/dev/null </dev/null
_DEVICE=/dev/null
sms_tool() {
    [ "$1 $2 $3" = "-d /dev/null at" ] && [ "$#" = 4 ] || return 1
    printf '%s\n' "$4" >&3
    IFS= read -r answer <&4 || return 1
    printf '%s\n' "$answer"
}
setbands "$1"
"""


def _wait_power(transfer, value, attempts=8):
    # This firmware can report busy for several seconds during a CFUN transition.
    # A missing OK is not enough to decide whether the radio actually changed.
    for attempt in range(attempts):
        if attempt:
            sleep(1)
        if read_reply(transfer, 'AT+CFUN?', 'CFUN').replace(' ', '') == '+CFUN:' + value:
            return True
    return False


def _current_mask(transfer):
    for attempt in range(6):
        if attempt:
            sleep(1)
        reply = read_reply(transfer, 'AT+ZLTEBAND?', 'ZLTEBAND')
        if reply:
            return mask(reply, 'ZLTEBAND')
    raise OSError('LTE mask unavailable')


def _apply(transfer, script, wanted):
    values = ' '.join(str(i + 1) for i in range(64) if wanted & (1 << i))
    command = 'AT+ZLTEBAND=' + ','.join(map(str, wanted.to_bytes(8, 'little')))
    deadline = monotonic() + 96
    off = restored = False
    with Popen(['/bin/sh', '-c', script + '\n' + _BRIDGE, 'bands', values],
               stdin=PIPE, stdout=PIPE, stderr=DEVNULL, bufsize=0,
               env={'PATH': '/usr/bin:/bin', 'LC_ALL': 'C'}) as child:
        try:
            while True:
                left = deadline - monotonic()
                if left <= 0 or not select([child.stdout], [], [], left)[0]:
                    raise OSError('LTE profile timed out')
                line = child.stdout.readline(128)
                if not line:
                    break
                cmd = line.decode('ascii').strip().upper()
                if cmd == 'AT+CFUN=0' and not off:
                    off = True
                    read_reply(transfer, cmd, None)
                    if not _wait_power(transfer, '0'):
                        raise OSError('Radio did not stop')
                    # A busy modem can answer CFUN before accepting ZLTEBAND.
                    _current_mask(transfer)
                    answer = 'OK'
                elif cmd == 'AT+CFUN=1' and off:
                    answer = read_reply(transfer, cmd, None)
                    restored = answer == 'OK'
                elif cmd == command and off and not restored:
                    answer = read_reply(transfer, cmd, None)
                elif cmd == 'AT+ZLTEBAND?' and off:
                    answer = read_reply(transfer, cmd, 'ZLTEBAND')
                else:
                    raise ValueError('Unexpected LTE profile request')
                if '\n' in answer:
                    raise ValueError('Ambiguous modem response')
                child.stdin.write((answer or 'ERROR').encode('ascii') + b'\n')
            if child.wait(timeout=2) or not restored:
                raise OSError('LTE profile did not finish')
        finally:
            if child.poll() is None:
                child.kill()
            # Even a failed write or a broken profile must not leave the radio off.
            if off:
                for _ in range(5):
                    try:
                        if not restored:
                            read_reply(transfer, 'AT+CFUN=1', None)
                        sleep(1)
                        if _wait_power(transfer, '1', 2):
                            sleep(1)
                            if _wait_power(transfer, '1', 1):
                                break
                        restored = False
                    except OSError:
                        pass
                    sleep(1)
                else:
                    raise OSError('Could not confirm radio recovery')
    if _current_mask(transfer) != wanted:
        raise OSError('Modem did not retain the requested LTE bands')


def apply_bands(panel, expected, args):
    script = band_writer(panel.vidpid)
    info = channel(panel) if script else None
    if not info:
        raise ValueError('No writable USB band profile')
    with claim(panel, info) as transfer:
        drain(transfer)
        masks = {field: read_reply(transfer, cmd, field) for cmd, field in BANDS.items()}
        if selection(masks) != selection(expected):
            raise ValueError('LTE selection changed')
        wanted = target(masks, args)
        if wanted == selection(masks)[1]:
            return
        if read_reply(transfer, 'AT+CFUN?', 'CFUN').replace(' ', '') != '+CFUN:1':
            raise ValueError('Radio is not active')
        _apply(transfer, script, wanted)


@lru_cache(maxsize=32)
def mode_profile(vidpid):
    source = _usb_handler(vidpid, 'usb_mode', 'SYSCONFIG')
    if source:
        return '\n'.join(shell_functions(source, ('getmode', 'setmode')))


def _mode_command(profile, raw, request):
    # The profile maps the mode identifiers and preserves all other parameters.
    # Produce a candidate command without granting a profile write access.
    config = raw.replace(' ', '').removeprefix('^SYSCONFIG:')
    if not re.fullmatch(r'[0-9]{1,3}(,[0-9]{1,3}){3}', config):
        raise ValueError('Missing radio configuration')
    script = profile + """
    _zx_sys() { printf '%s\\n' "$config"; }
    sms_tool() { printf '%s\\n' "$4" >&3; }
    _DEVICE=/dev/null
    config=$1
    exec 3>&1
    getmode
    [ -z "$2" ] || setmode "$2"
    """
    try:
        lines = run(['/bin/sh', '-c', script, 'mode', config, request], stdout=PIPE,
                    stderr=DEVNULL, timeout=2, check=True, text=True,
                    env={'PATH': '/usr/bin:/bin', 'LC_ALL': 'C'}).stdout.splitlines()
    except SubprocessError:
        raise ValueError('Mode profile failed') from None
    if not lines or lines[0] not in ('1', '2', '4', '8'):
        raise ValueError('Unknown mode')
    if not request or lines[0] == request:
        return lines[0], None
    command = lines[1].upper() if len(lines) == 2 else ''
    if (not re.fullmatch(r'AT\^SYSCONFIG=[0-9]{1,3}(,[0-9]{1,3}){3}', command)
            or command.split(',')[1:] != config.split(',')[1:]):
        raise ValueError('Invalid radio configuration')
    return lines[0], command


def mode(panel, request=''):
    profile = mode_profile(panel.vidpid)
    info = channel(panel) if profile else None
    if not info:
        return None
    with claim(panel, info) as transfer:
        drain(transfer)
        query = 'AT^SYSCONFIG?'
        actual, command = _mode_command(profile, read_reply(transfer, query, 'SYSCONFIG'), request)
        if command is None:
            return actual
        read_reply(transfer, command, None)
        for _ in range(5):
            sleep(0.5)
            raw = read_reply(transfer, query, 'SYSCONFIG')
            if raw and _mode_command(profile, raw, '')[0] == request:
                return request
        raise ValueError('Modem did not confirm mode')


@lru_cache(maxsize=32)
def sms_enabled(vidpid):
    if interface_for(vidpid) is None:
        return False
    return resolve('usb/' + vidpid.replace(':','')).get('usb_sms') == 'PDU'
