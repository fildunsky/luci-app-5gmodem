"""Client for opt-in local USB data links. Ordinary Linux and MM need no helper."""
import json
from pathlib import Path
import re
import socket

from connection import NetworkError

ROOT = Path('/run/5gmodem-direct')
WDM = re.compile(r'cdc-wdm[0-9]{1,4}')
SERIAL = re.compile(r'tty(?:USB|ACM)[0-9]{1,4}')


def request(port, action='status', ident=None, args=()):
    if not (WDM.fullmatch(port) or SERIAL.fullmatch(port)):
        raise NetworkError('Неизвестный управляющий порт.')
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(45 if action == 'cell' or action.startswith('ussd.') else
                        22 if action in ('bands', 'refreshbands', 'setall', 'setmode', 'inbox') else 1)
        sock.connect(str(ROOT / (port + '.sock')))
        sock.sendall(json.dumps([action, ident, args]).encode() + b'\n')
        with sock.makefile('rb') as stream:
            reply = json.loads(stream.readline(4194304 if action == 'inbox' else 65536))
    if reply.get('error'):
        raise NetworkError(reply['error'])
    return reply


def devices(occupied):
    for path in sorted(ROOT.glob('*.sock')):
        try:
            item = request(path.stem)
            if (item.get('transport') == 'direct' and item.get('primary_port') == path.stem
                    and item.get('bus_path') not in occupied):
                yield item
        except (OSError, ValueError, NetworkError):
            continue


def observer_measurements(item):
    """Keep ModemManager's SIM, signal and link. Supplement only this bearer."""
    from profile_probes import merge_radio, apply_lte_measurements
    port = item.get('primary_port') or ''
    if (item.get('transport') != 'mm' or item.get('control') != 'mbim'
            or not WDM.fullmatch(port) or not (ROOT / (port + '.sock')).is_socket()):
        return False
    try:
        sample = request(port, 'radio', item['id'], [])
    except (OSError, ValueError, NetworkError):
        return False
    if not merge_radio(item, sample):
        return False
    apply_lte_measurements(item, item.get('serving_cell') or {})
    return True


def bands(item, action, args):
    from time import monotonic
    methods = {'mgmtjson': 'bands', 'json': 'bands', 'jsonrefresh': 'refreshbands',
               'getmode': 'bands', 'setall': 'setall', 'setmode': 'setmode'}
    data = request(item['primary_port'], methods[action], item['id'], args)
    if action == 'mgmtjson':
        return dict(source='vendor', bands=data)
    if action == 'setall':
        return dict(id=str(monotonic()), state='done', failed=[])
    if action in ('setmode', 'getmode'):
        return 'ok' if action == 'setmode' else data.get('currentmode', '')
    return data


def control(item, action, args):
    if action not in ('status', 'connect', 'disconnect'):
        return {}
    try:
        reply = request(item['primary_port'], action, item['id'], args)
        return reply['direct'] if action == 'status' else reply
    except (ValueError, KeyError) as exc:
        raise NetworkError('Нет ответа от службы подключения.') from exc
