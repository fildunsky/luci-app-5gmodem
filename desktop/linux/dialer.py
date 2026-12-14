"""Switch the owner of one physical USB modem from a local desktop session."""
from dataclasses import dataclass
import os
from pathlib import Path
from subprocess import run, TimeoutExpired
from time import monotonic

from connection import NetworkError
from direct_client import WDM
from direct_link import Device
from profile_catalog import capabilities, for_modem

ADMIN = '/usr/sbin/5gmodem-direct'
POLKIT = '/usr/bin/pkexec'
OBSERVER = Path('/usr/lib/5gmodem-direct/desktop/linux/mm_observer.py')
# Protocol keys also used by the shared LuCI protocol labels and inventory.
DIRECT_PROTOCOLS = {'mbim': 'mbim', '802-3': 'qmi', 'raw-ip': 'qmiraw'}


def supported():
    return (os.geteuid() != 0 and bool(os.environ.get('WAYLAND_DISPLAY') or os.environ.get('DISPLAY'))
            and all(os.access(path, os.X_OK) for path in (ADMIN, POLKIT)))


def target(item):
    if (item.get('control') not in ('mbim', 'qmi') or item.get('transport') not in ('mm', 'direct')
            or 'dial' in item or not WDM.fullmatch(item.get('primary_port') or '')):
        return None
    if item['transport'] == 'direct' and not item.get('direct', {}).get('managed'):
        return None
    try:
        dev = Device(item['primary_port'])
        if (dev.protocol != item['control'] or dev.parent.name != item.get('bus_path')
                or dev.profile != item.get('details', {}).get('profile')
                or (item['transport'] == 'direct' and item['id'] != dev.id)):
            return None
        return dev
    except (OSError, ValueError, NetworkError):
        return None


def choices(item, state):
    dev = target(item)
    if not dev:
        return {}
    try:
        framing = dev.format() if dev.protocol == 'qmi' else 'mbim'
    except OSError:
        return {}
    direct = DIRECT_PROTOCOLS.get(framing)
    if not direct:
        return {}
    if for_modem(item).get('mm_only') == '1' and item['transport'] == 'mm':
        return {}
    return dict(driver=direct if item['transport'] == 'direct' else 'modemmanager',
                drivers=['modemmanager', direct],
                driver_busy=bool(state.get('external') or state.get('busy') or state.get('enabled') is not False
                                 or state.get('error_device') or (item['transport'] == 'direct' and not state.get('managed'))))


def authorize(device, switch):
    # Only the installed administrator program can change ownership. No command,
    # APN, route arguments or filesystem paths are provided by the web client.
    device.check()
    action = 'enable' if switch else 'disable'
    if not switch and device.protocol == 'mbim' and OBSERVER.is_file():
        caps = capabilities(device.profile)
        if caps.get('PROFILE_MBIM_NAS') or caps.get('PROFILE_TS_SENSORS'):
            action = 'observe'
    args = [POLKIT, '--disable-internal-agent', ADMIN, action, device.port]
    if switch:
        args += ['--no-dns', '--metric', '900']
    try:
        result = run(args, timeout=100, capture_output=True)
    except (TimeoutExpired, OSError) as exc:
        raise NetworkError('Не удалось запустить системное подтверждение.') from exc
    if result.returncode in (126, 127):
        raise NetworkError('Система не подтвердила смену подключения.')
    if result.returncode:
        raise NetworkError('Не удалось изменить способ подключения. Проверьте состояние службы.')
    device.check()


@dataclass
class Handoff:
    previous: str
    device: Device
    transport: str
    future: object
    started: float

    def poll(self, devices):
        if not self.future.done():
            return None
        self.future.result()
        self.device.check()
        for item in devices:
            if (item['transport'] == self.transport and item.get('primary_port') == self.device.port
                    and (self.transport != 'direct' or item.get('id') == self.device.id)
                    and item.get('bus_path') == self.device.parent.name
                    and item.get('control') == self.device.protocol
                    and item.get('details', {}).get('profile') == self.device.profile):
                return item
        if monotonic() - self.started > 125:
            raise NetworkError('Система ещё не обнаружила модем. Проверьте подключение.')
        return None


def begin(executor, item, state, args):
    options = choices(item, state)
    if (len(args) != 1 or args[0] not in options.get('drivers', ()) or args[0] == options['driver']
            or options['driver_busy'] or not supported()):
        raise NetworkError('Для смены способа подключения отключите модем и проверьте доступность порта.')
    dev = target(item)
    if not dev:
        raise NetworkError('Модем сменился. Обновите страницу.')
    switch = item['transport'] == 'mm'
    if switch:
        with dev.borrow(check=True):
            pass
    return Handoff(item['id'], dev, 'direct' if switch else 'mm',
                   executor.submit(authorize, dev, switch), monotonic())
