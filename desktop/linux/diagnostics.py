"""Read-only diagnostic views for the Linux adapters. No raw shell or journal output."""
from datetime import datetime, timezone
from pathlib import Path
import json
import platform
import re


def devices(root=Path('/sys/bus/usb/devices')):
    rows = []
    for path in sorted(root.glob('*')):
        if ':' in path.name:
            continue
        try:
            pair = ':'.join((path / field).read_text().strip() for field in ('idVendor', 'idProduct'))
            if not re.fullmatch('[a-fA-F0-9]{4}:[a-fA-F0-9]{4}', pair):
                continue
            drivers = sorted({(item / 'driver').resolve().name
                              for item in root.glob(path.name + ':*') if (item / 'driver').is_symlink()})
            rows.append(' '.join([path.name, pair, *drivers]))
        except OSError:
            continue
    return rows


def ports(root=Path('/dev')):
    return sorted(path.name for path in root.iterdir()
                  if re.fullmatch(r'(?:tty(?:USB|ACM|HS)|cdc-wdm|wwan|mhi_|smd|qrtr)[a-zA-Z0-9_.-]*', path.name))


def diagnostic(args, reading, modem=None):
    if len(args) not in (2, 3) or args[0] != 'linux' or args[1] not in ('usb', 'ports', 'sample', 'report'):
        raise ValueError('Unsupported diagnostic')
    kind = args[1]
    anonymous = len(args) < 3 or args[2] != 'full'
    if kind == 'usb':
        return '\n'.join(devices()) or 'USB —'
    if kind == 'ports':
        return '\n'.join(ports()) or 'TTY / WDM —'
    modem = modem or {}
    fields = ('modem vidpid firmware backend protocol iface_proto onbus age mode registration '
              'signal rssi csq rsrp rsrq sinr rscp ecio pci earfcn pband bandwidth mtemp '
              'pmimo pmod rxdiv cqi txpower s1band s2band s3band s4band conn_time_sec error').split()
    if not anonymous:
        fields.extend(('operator_name', 'operator_mcc', 'operator_mnc', 'enbid', 'cid_dec', 'tac_dec', 'lac_dec', 'cport'))
    sample = {k: reading[k] for k in fields if isinstance(reading.get(k), (str, bool, int, float))}
    sample['neighbors_count'] = len(reading.get('neighbors') or [])
    sample['profile'] = modem.get('details', {}).get('profile')
    sample['state'] = modem.get('state')
    sample['sim_state'] = modem.get('sim_state')
    sample['capabilities'] = modem.get('capabilities', [])
    sample['ports'] = modem.get('ports', [])
    data = json.dumps(sample, ensure_ascii=False, indent=2)
    if kind == 'sample':
        return data
    return '\n'.join(['5gmodem Web · Linux', datetime.now(timezone.utc).isoformat(timespec='seconds'),
                      platform.release() + ' ' + platform.machine(), '', '[Modem]', data,
                      '', '[USB]', *devices(), '', '[Ports]', *ports(), ''])
