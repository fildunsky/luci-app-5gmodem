"""One ModemManager band adapter for the LCD and the web view."""
import os
from subprocess import CalledProcessError, PIPE, check_output, SubprocessError
import re
from time import monotonic

from connection import NetworkError, paused_link

GSM = {'egsm': 900, 'g850': 850, 'dcs': 1800, 'pcs': 1900}
GROUPS = {'lte': '', '3g': '3g', '2g': '2g', 'nsa': '5gnsa'}


def mmcli(path, *args):
    if not re.fullmatch(r'/org/freedesktop/ModemManager1/Modem/[0-9]+', path):
        raise ValueError('Invalid modem')
    return check_output(['mmcli', '--timeout=15', '-m', path, *args], text=True, timeout=18,
                        stderr=PIPE, env={**os.environ, 'LC_ALL': 'C'})


def read_radio(path):
    raw = mmcli(path, '-K')
    data = dict(available=[], selected=[], modes=[], current='')
    for line in raw.splitlines():
        key, _, value = line.partition(':')
        value = value.strip()
        if key.startswith('modem.generic.supported-bands.value['):
            data['available'].append(value)
        elif key.startswith('modem.generic.current-bands.value['):
            data['selected'].append(value)
        elif key.startswith('modem.generic.supported-modes.value[') or key.strip() == 'modem.generic.current-modes':
            match = re.fullmatch(r'allowed: (any|[2-5]g(?:, [2-5]g)*); preferred: (none|[2-5]g)', value)
            if match:
                allowed, preferred = match.groups()
                mode = allowed.replace(', ', '|') + ':' + preferred
                if 'supported-' in key:
                    data['modes'].append(mode)
                else:
                    data['current'] = mode
    return data


def groups(names):
    result = {k: {} for k in GROUPS}
    for name in names:
        if name in GSM:
            result['2g'][GSM[name]] = name
        match = re.fullmatch(r'(utran|eutran|ngran)-([1-9][0-9]{0,2})', name)
        if match:
            group = {'utran': '3g', 'eutran': 'lte', 'ngran': 'nsa'}[match[1]]
            result[group][int(match[2])] = name
    return result


def selection(radio, args):
    allowed = groups(radio['available'])
    selected = set(radio['selected'])
    if selected == {'any'}:
        selected = set(radio['available'])
    if not selected or not selected <= set(radio['available']):
        raise ValueError('No reliable current selection')
    changed = set()
    for arg in args:
        key, _, raw = arg.partition('=')
        if not allowed.get(key) or key in changed:
            raise ValueError('Invalid band group')
        changed.add(key)
        group = allowed[key]
        if raw == 'default':
            values = set(group)
        elif re.fullmatch(r'[1-9][0-9]{0,3}( [1-9][0-9]{0,3}){0,255}', raw):
            values = {int(n) for n in raw.split()}
        else:
            raise ValueError('Empty or invalid band selection')
        if not values <= group.keys():
            raise ValueError('Unsupported band')
        selected.difference_update(group.values())
        selected.update(group[n] for n in values)
    if not changed:
        raise ValueError('Missing band group')
    return sorted(selected)


def band_view(radio):
    data = dict(supported=[], enabled=[], currentmode=radio['current'], modes=[])
    for mode in radio['modes']:
        rats, pref = mode.split(':')
        label = 'Auto' if rats == 'any' else '+'.join(rats.upper().split('|'))
        if pref != 'none':
            label += ' (' + pref.upper() + ')'
        data['modes'].append(dict(id=mode, label=label))
    for group, bands in groups(radio['available']).items():
        suffix = GROUPS[group]
        if bands:
            data['supported' + suffix] = [dict(band=n) for n in sorted(bands)]
            data['enabled' + suffix] = [n for n in sorted(bands) if bands[n] in radio['selected']
                                        or radio['selected'] == ['any']]
    if not radio['selected']:
        data['readonly'] = 1
    return data


def shared_view(raw):
    """Use the vendor snapshot for read-only groups when MM has no band API."""
    view = dict(supported=[], enabled=[], modes=[], readonly=1)
    for suffix in (*GROUPS.values(), '5gsa'):
        for field in ('supported', 'enabled'):
            values = [int(x) for x in raw.get(field + suffix, '').split() if re.fullmatch('[1-9][0-9]{0,3}', x)]
            if values:
                view[field + suffix] = [dict(band=x) for x in values] if field == 'supported' else values
    return view


def band_call(item, action, args):
    path = item['id'].removeprefix('mm:')
    try:
        radio = read_radio(path)
    except (OSError, SubprocessError):
        if not item.get('profile_bands') or action not in ('json', 'jsonrefresh', 'mgmtjson'):
            raise
        radio = dict(available=[], selected=[], modes=[], current='')
    if action == 'getmode':
        return radio['current']
    if action == 'setmode':
        if len(args) != 1 or args[0] not in radio['modes']:
            raise ValueError('Unsupported mode')
        if args[0] != radio['current']:
            allowed, pref = args[0].split(':')
            flags = ['--set-allowed-modes=' + allowed]
            if pref != 'none':
                flags.append('--set-preferred-mode=' + pref)
            try:
                mmcli(path, *flags)
            except CalledProcessError as error:
                if not re.search(r'\bdevice\s*in\s*use\b', error.stderr or error.stdout or '', re.I):
                    raise
                try:
                    with paused_link(item):
                        mmcli(path, *flags)
                except NetworkError as exc:
                    raise ValueError(str(exc)) from exc
        return 'ok'
    if action == 'setall':
        chosen = selection(radio, args)
        if set(chosen) != set(radio['selected']):
            mmcli(path, '--set-current-bands=' + '|'.join(chosen))
            actual = read_radio(path)
            if set(actual['selected']) != set(chosen) and not (
                    actual['selected'] == ['any'] and set(chosen) == set(radio['available'])):
                raise ValueError('Modem did not confirm bands')
        return dict(id=str(monotonic()), state='done', failed=[])
    data = band_view(radio)
    if not any(groups(radio['available']).values()) and item.get('profile_bands'):
        data = dict(shared_view(item['profile_bands']), modes=data['modes'], currentmode=radio['current'])
    return dict(source='vendor', bands=data) if action == 'mgmtjson' else data


def cell_transport(item):
    if not item:
        return None
    if item.get('transport') == 'direct' and item.get('direct_cell'):
        return 'owner'
    if item.get('transport') == 'mm' and 'at' in item.get('capabilities', []):
        return 'manager'


def cell_call(item, operation, send, *, expected=''):
    """Use the installed cell lock profile via the existing managed AT transport."""
    from profile_catalog import key_for, reported_model
    from profile_runtime import run_profile
    key = key_for(item)
    if not key or not cell_transport(item):
        return {}

    restart = radio_down = False

    def query(command):
        nonlocal restart, radio_down
        # Some profiles request a reboot immediately after the write.
        # Verify the setting first, then perform a single restart.
        if command == 'AT+CFUN=1,1':
            restart = True
            return 'OK'
        if command in ('AT+CFUN=4', 'AT+CFUN=0'):
            radio_down = True
        if command.startswith('AT^EFS=') and '",' in command:
            restart = True
        reply = send(command).strip()
        if command == 'AT+CFUN=1' and 'ERROR' not in reply:
            radio_down = False
        if 'ERROR' in reply or reply.endswith('OK'):
            return reply
        return reply + '\nOK'

    details = item.get('details', {})
    try:
        result = run_profile(key, query, bands=True, cell=operation, model=reported_model(item),
                             revision=details.get('firmware') or '', owner=item['transport'], expected=expected,
                             proto=item.get('control') or '', product=details.get('product') or '')
    finally:
        if radio_down and 'ERROR' in send('AT+CFUN=1'):
            raise ValueError('Could not restore the radio')
    if 'earfcn_only' in result:
        result['earfcn_only'] = int(result['earfcn_only'])
    if operation != 'get':
        if result.get('celllock') != operation:
            raise ValueError('Cell lock not confirmed')
        if restart and 'ERROR' in send('AT+CFUN=1,1'):
            raise ValueError('Modem restart failed')
    return result
