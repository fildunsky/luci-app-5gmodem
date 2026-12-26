"""Admin opt-in and systemd service for one idle USB MBIM or QMI modem."""
from argparse import ArgumentParser
from hashlib import sha256
import json
import os
from pathlib import Path
import pwd
import re
from subprocess import run, CalledProcessError
from tempfile import NamedTemporaryFile
from time import sleep

from connection import NetworkError, check_settings, network_options
from direct_link import Device, run_owner

STORE = Path('/etc/5gmodem-direct')


def device_key(device):
    try:
        serial = (device.parent / 'serial').read_text().strip()
    except FileNotFoundError:
        serial = ''
    # WDM numbers change after hotplug. Without a serial, stay on this USB port.
    key = [device.profile, device.protocol, serial or 'port:' + str(device.parent)]
    return sha256(json.dumps(key).encode()).hexdigest()


def find(key, root=Path('/sys/class/usbmisc')):
    matches = []
    for path in root.glob('cdc-wdm*'):
        try:
            dev = Device(path.name)
            if device_key(dev) == key:
                matches.append(dev)
        except (OSError, NetworkError):
            continue
    return matches[0] if len(matches) == 1 else None


def write(path, config):
    try:
        with NamedTemporaryFile('w', dir=path.parent, delete=False) as f:
            tmp = Path(f.name)
            try:
                json.dump(config, f)
                f.flush()
                os.fsync(f.fileno())
                tmp.replace(path)
            finally:
                tmp.unlink(missing_ok=True)
    except OSError as exc:
        raise NetworkError('Не удалось сохранить параметры подключения.') from exc


def supervise(key):
    if not re.fullmatch('[a-f0-9]{64}', key):
        raise ValueError('Некорректный выбор устройства.')
    path = STORE / (key + '.json')
    config = json.loads(path.read_text())
    uid = pwd.getpwnam(config['user']).pw_uid
    if uid != config['uid']:
        raise ValueError('Учётная запись изменилась.')

    def save(enabled, apn, metric, options):
        write(path, dict(config, enabled=enabled, apn=apn, metric=metric, **options))

    previous = None
    requested = False
    while True:
        device = find(key)
        if not device:
            requested = False
        else:
            try:
                # Defer the former systemd Wants until the exact USB owner is
                # present. Both observation and borrowing need MM at this point.
                if not requested:
                    run(['systemctl', '--no-block', 'start', 'ModemManager.service'],
                        check=False, timeout=10)
                    requested = True
                if config.get('observe'):
                    run_owner(device, uid, observe=True)
                    return
                # The lease refuses active bearers, PIN locks and mismatched ports.
                options = network_options([config.get('ip_type', 'ipv4'), '1' if config['use_dns'] else '0',
                                           '1' if config.get('allow_roaming') is True else '0'],
                                          device.protocol == 'mbim')
                initial = (config['enabled'], check_settings(config['apn'], config['metric']), config['metric'], options)
                run_owner(device, uid, borrow=True, use_dns=config['use_dns'], initial=initial, save=save)
                return
            except (NetworkError, OSError) as exc:
                # Ownership can change after unplug. Do not retain the old port.
                reason = str(exc) if isinstance(exc, NetworkError) else 'Ожидание USB-модема.'
                if previous != reason:
                    print(reason, flush=True)
                    previous = reason
                config = json.loads(path.read_text())
        sleep(5)


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('enable', 'observe', 'disable', 'run'))
    parser.add_argument('port')
    parser.add_argument('--connect', action='store_true')
    parser.add_argument('--no-dns', action='store_true')
    parser.add_argument('--apn', default='')
    parser.add_argument('--metric', type=int, default=900)
    args = parser.parse_args()
    if os.geteuid() != 0:
        parser.error('Для изменения системной службы нужны права администратора.')
    try:
        if args.action == 'run':
            supervise(args.port)
            return
        device = Device(args.port)
        key = device_key(device)
        if not find(key):
            raise NetworkError('Не удалось однозначно определить модем.')
        path = STORE / (key + '.json')
        unit = '5gmodem-direct@' + key + '.service'
        if args.action == 'disable':
            run(['systemctl', 'disable', '--now', unit], check=True)
            path.unlink(missing_ok=True)
            return
        observe = args.action == 'observe'
        if observe:
            from mm_observer import eligible
            if not eligible(device) or args.connect:
                raise NetworkError('Для этого подключения режим чтения недоступен.')
        uid = int(os.environ.get('SUDO_UID') or os.environ.get('PKEXEC_UID') or os.getuid())
        old = json.loads(path.read_text()) if path.exists() else None
        if old is not None and (old.get('uid') != uid or bool(old.get('observe')) == observe or old.get('enabled')):
            raise NetworkError('Служба уже настроена. Перед сменой режима отключите соединение.')
        apn = check_settings(args.apn, args.metric)
        device.check()
        config = dict(user=pwd.getpwuid(uid).pw_name, uid=uid, observe=observe)
        if not observe:
            config.update(enabled=args.connect, apn=apn, metric=args.metric, use_dns=not args.no_dns)
        write(path, config)
        try:
            if old is not None:
                run(['systemctl', 'restart', unit], check=True)
            else:
                run(['systemctl', 'enable', '--now', unit], check=True)
        except (OSError, CalledProcessError):
            if old is None:
                path.unlink(missing_ok=True)
            else:
                write(path, old)
                run(['systemctl', 'restart', unit], check=False)
            raise
    except (OSError, KeyError, NetworkError, ValueError, CalledProcessError) as exc:
        parser.error(str(exc))


if __name__ == '__main__':
    main()
