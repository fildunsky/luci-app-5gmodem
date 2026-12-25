"""Single-command serial I/O for explicitly owned AT functions."""
from contextlib import contextmanager, suppress
from errno import EAGAIN, EBUSY
import fcntl
import os
from pathlib import Path
import re
from select import select
import termios
from time import monotonic, sleep
import tty

from connection import NetworkError
from profile_catalog import control_type, profile_key, usb_layout


def reserved_port(properties, *, dev=Path('/dev'), sys_class=Path('/sys/class')):
    """Require both explicit udev assignment and MM_MODEM_PORT_TYPE_IGNORED."""
    primary = properties.get('PrimaryPort', '')
    if not re.fullmatch(r'cdc-wdm[0-9]+', primary) or control_type(properties) != 'qmi':
        return None
    for name, kind in properties.get('Ports', []):
        if kind != 9 or not re.fullmatch(r'ttyUSB[0-9]+', name):
            continue
        node = dev / name
        mark = dev / '5gmodem' / ('at-' + name)
        try:
            if not mark.is_symlink() or mark.resolve(strict=True) != node or not node.is_char_device():
                continue
            inode = node.stat().st_ino
            data = (sys_class / 'usbmisc' / primary / 'device').resolve(strict=True)
            usb = data.parent
            function = (sys_class / 'tty' / name / 'device').resolve(strict=True).parent
            layout = usb_layout(profile_key(usb))
            if (function.parent == usb and layout and layout.qmi is not None
                    and (usb / 'bNumConfigurations').read_text().strip() == str(layout.count)
                    and (usb / 'bConfigurationValue').read_text().strip() == str(layout.qmi)
                    and (data / 'bInterfaceNumber').read_text().strip() == f'{layout.data:02x}'
                    and (function / 'bInterfaceNumber').read_text().strip() == f'{layout.at:02x}'):
                return node, inode
        except (OSError, RuntimeError):
            continue
    return None


def exchange(fd, command, timeout, *, manual=False):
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
            if (command.upper() in ('ATI', 'AT+CGMM', 'AT+GMM', 'AT+CGMI', 'AT+GMI')
                    and (size > 1024 or not re.fullmatch(rb'[\r\t -~]*', line))):
                raise NetworkError('Некорректный ответ идентификации модема.')
            if value == 'OK':
                return '\n'.join(result)
            if value.startswith(('ERROR', '+CME ERROR:', '+CMS ERROR:', 'NO CARRIER')):
                return value if manual else None
            if value and value != command:
                # The lt4120 replies to these two identity queries with a
                # single line and no final OK. Never relax write completion.
                if manual and command.upper() in ("AT+CGMM", "AT+CGMR") and value[0].isalnum():
                    return value
                result.append(value)
    raise NetworkError('Нет полного ответа от AT-порта.')


def _lock_port(node, inode, wait):
    # Only wait for ownership. Retrying a command after writing could repeat
    # a modem setting or send a message twice.
    deadline = monotonic() + wait
    while True:
        fd = None
        try:
            fd = os.open(node, os.O_RDWR | os.O_NONBLOCK | os.O_NOCTTY | os.O_NOFOLLOW)
            if os.fstat(fd).st_ino != inode:
                raise OSError('AT-порт сменился.')
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return fd
        except OSError as error:
            if fd is not None:
                os.close(fd)
            if error.errno not in (EAGAIN, EBUSY):
                raise
            if monotonic() >= deadline:
                raise NetworkError('AT-порт занят.') from error
            sleep(0.05)


@contextmanager
def exclusive_port(node, inode, *, wait=0):
    fd = _lock_port(node, inode, wait)
    try:
        fcntl.ioctl(fd, termios.TIOCEXCL)
        try:
            old = termios.tcgetattr(fd)
            tty.setraw(fd, termios.TCSANOW)
            try:
                yield fd
            finally:
                with suppress(termios.error):
                    termios.tcsetattr(fd, termios.TCSANOW, old)
        finally:
            with suppress(OSError):
                fcntl.ioctl(fd, termios.TIOCNXCL)
    except termios.error as error:
        raise NetworkError('AT-порт недоступен.') from error
    finally:
        os.close(fd)
