"""Fixed, time-limited Linux diagnostics. Never return command lines, raw logs or stderr."""
from collections import Counter
from ipaddress import ip_address
import json
import os
from pathlib import Path
import platform
import re
from shutil import which
from subprocess import DEVNULL, run, TimeoutExpired
from time import monotonic

from radio_common import recovery_ids
from uplink_health import TARGETS, probe


def read(path):
    try:
        return path.read_text(errors='replace').strip()[:256]
    except OSError:
        return ''


def number(value):
    return int(value) if re.fullmatch('[0-9]{1,20}', str(value)) else None


def token(value):
    """For system generated enums and versions, never for arbitrary messages."""
    if isinstance(value, str) and re.fullmatch(r'[\w., +;:()/=-]{1,96}', value):
        if not re.search(r'(?i)password|secret|token|imei|imsi|iccid|ssid|::|(?:[\da-f]{1,4}:){3}'
                         r'|(?:[\da-f]{2}-){5}|\d+(?:\.\d+){3}|(?:\d[ -]?){9}', value):
            return value


def port_name(value):
    return bool(isinstance(value, str) and re.fullmatch(
        r'(?:(?:tty(?:USB|ACM|HS|S)|cdc-wdm|smd|qrtr|USB)\d{1,4}|wwan\d{1,3}(?:(?:mbim|qmi|at|qcdm)\d{1,3})?'
        r'|mhi_(?:MBIM|QMI|DUN|DIAG)\d{0,3})', value))


def net_name(value):
    return value if isinstance(value, str) and re.fullmatch('[a-zA-Z0-9][a-zA-Z0-9_.:-]{0,14}', value) else ''


def address_count(items):
    count = 0
    for value in items if isinstance(items, list) else []:
        try:
            address = ip_address(str(value).split('%')[0])
            count += int(not address.is_unspecified)
        except ValueError:
            pass
    return count


def system():
    tools = ('nmcli', 'mmcli', 'mbimcli', 'qmicli', 'lpac', 'adb', 'ip', 'ping', 'resolvectl', 'journalctl')
    os_release = dict(line.split('=', 1) for line in read(Path('/etc/os-release')).splitlines() if '=' in line)
    return dict(kernel=token(platform.release()), architecture=token(platform.machine()),
                distro=token(os_release.get('ID', '').strip('"')), release=token(os_release.get('VERSION_ID', '').strip('"')),
                python=platform.python_version(), uptime_s=read(Path('/proc/uptime')).split('.')[0],
                tools={key: bool(which(key)) for key in tools})


def port_access(names, root=Path('/dev')):
    """Describe the collector's own access. Do not open the modem or wake serial ports."""
    data = {}
    for name in names:
        if not port_name(name):
            continue
        path = root / name
        if path.is_char_device():
            data[name] = dict(read=os.access(path, os.R_OK), write=os.access(path, os.W_OK))
    return data


def usb_rows(root, selected='', recovery=Path('/run/5gmodem-direct')):
    rows = []
    for path in sorted(root.glob('*')):
        if not re.fullmatch(r'usb\d+|\d+-\d+(?:\.\d+)*', path.name):
            continue
        pair = ':'.join(read(path / field) for field in ('idVendor', 'idProduct'))
        if not re.fullmatch('[a-fA-F0-9]{4}:[a-fA-F0-9]{4}', pair):
            continue
        def value(key):
            return token(read(path / key)) or '-'
        functions = []
        for port in sorted(root.glob(path.name + ':*')):
            cls = '/'.join(read(port / ('bInterface' + k)) for k in ('Class', 'SubClass', 'Protocol'))
            if not re.fullmatch('[a-fA-F0-9]{2}/[a-fA-F0-9]{2}/[a-fA-F0-9]{2}', cls):
                continue
            driver = (port / 'driver').resolve().name if (port / 'driver').is_symlink() else 'unbound'
            functions.append(cls + '=' + (token(driver) or '?'))
        mark = '*' if path.name == selected else ' '
        rows.append(f'{mark}{path.name} {pair} config={value("bConfigurationValue")}/{value("bNumConfigurations")} '
                    f'speed_Mbps={value("speed")} max_power={value("bMaxPower")} '
                    f'power={value("power/control")}/{value("power/runtime_status")} ' + ' '.join(functions))
        normal = recovery_ids().get(pair.lower())
        if normal:
            rows.append(f'  Possible Fastboot mode, expected {normal}. Check boot pins if repeated.')
        elif pair.lower() == '05c6:9008':
            rows.append('  EDL download mode. Automatic restart disabled.')
        generation = read(path / 'devnum')
        if generation.isdigit():
            power = read(recovery / f'fcc_{path.name}_{generation}.power')
            if power in ('hardware-disabled', 'factory-test', 'low-power', 'offline-or-unknown', 'rfkill', 'online'):
                rows.append(f'  Radio at last recovery check: {power}. Low power alone does not prove an FCC lock.')
    return rows


# Translate known symptoms into a bounded timeline. Never pass a journal message
# through a blacklist: service messages can contain arbitrary user-provided data.
EVENTS = (
    (r'USB disconnect', 'USB disconnect'), (r'reset .*USB device', 'USB reset'),
    (r'new .*USB device', 'USB attached'), (r'over.current', 'overcurrent'),
    (r'device descriptor read|unable to enumerate|cannot enable', 'USB enumeration failed'),
    (r'sim.*(?:missing|not inserted|not present)', 'SIM missing'),
    (r'(?:sim|pin).{0,16}(?:lock|required)', 'SIM locked'),
    (r'(?:registration|network).{0,25}(?:denied|reject)', 'registration rejected'),
    (r'(?:failed|error).{0,32}(?:bearer|activat|connect)|activat.{0,32}failed', 'activation failure'),
    (r'no carrier|carrier lost', 'carrier lost'), (r'no suitable apn|unknown apn', 'APN unavailable'),
    (r'timeout|timed out', 'timeout'), (r'not authorized|permission denied', 'access denied'),
    (r'port.*busy|resource busy', 'port busy'), (r'activation: successful', 'activation succeeded'),
    (r'(?:state change[d]?:|state changed \().*?(?:->|=>) *(?:failed|disconnected|registered|connected|activated|connecting|searching)\b',
     'state'),
    (r'failed|error', 'error'), (r'started 5gmodem|stopped 5gmodem', 'service changed'),
)
EVENTS = [(re.compile(expr, re.I), label) for expr, label in EVENTS]


def timeline(raw, kernel=False, selected=''):
    if raw is None:
        return {'available': False}
    events = []
    counts = Counter()
    for line in raw.splitlines():
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if not isinstance(item, dict) or not isinstance(item.get('MESSAGE'), str):
            continue
        msg = item['MESSAGE'][:2048]
        if kernel:
            match = re.search(r'\busb (\d+-\d+(?:\.\d+)*)(?:[: ])', msg)
            if selected and match and selected != match[1]:
                continue
            if not match and not re.search(r'\b(?:cdc_mbim|qmi_wwan|cdc_wdm|wwan\d+|mhi_\w+)\b', msg):
                continue
        for regex, label in EVENTS:
            hit = regex.search(msg)
            if not hit:
                continue
            if label == 'state':
                label = 'state: ' + hit[0].split('>')[-1].strip().lower()
            counts[label] += 1
            timestamp = number(item.get('__MONOTONIC_TIMESTAMP'))
            events.append(dict(boot_s=timestamp // 1000000 if timestamp else None, event=label))
            break
    return dict(available=bool(raw.strip()), counts=dict(counts), latest=events[-20:])


class SystemChecks:
    def __init__(self):
        self.deadline = monotonic() + 10
        self.failures = {}

    def command(self, label, *cmd):
        timeout = min(2, self.deadline - monotonic())
        if timeout <= 0:
            self.failures[label] = 'time budget reached'
            return None
        try:
            p = run(cmd, stdin=DEVNULL, capture_output=True, timeout=timeout, text=True, errors='replace',
                    env={**os.environ, 'LC_ALL': 'C', 'SYSTEMD_PAGER': 'cat'})
        except (OSError, TimeoutExpired) as exc:
            self.failures[label] = 'timeout' if isinstance(exc, TimeoutExpired) else 'unavailable'
            return None
        if p.returncode:
            self.failures[label] = 'exit ' + str(p.returncode)
            return None
        return p.stdout.strip()

    def data(self, label, *cmd):
        try:
            return json.loads(self.command(label, *cmd) or 'null')
        except ValueError:
            self.failures[label] = 'unexpected format'
            return None

    def manager(self, modem, expected_apn=None):
        path = str(modem.get('id', '')).removeprefix('mm:')
        if modem.get('transport') != 'mm' or not re.fullmatch('/org/freedesktop/ModemManager1/Modem/[0-9]+', path):
            return {}
        raw = self.data('ModemManager', 'mmcli', '-J', '-m', path) or {}
        info = raw.get('modem', {})
        radio = info.get('generic', {})
        if not radio or radio.get('primary-port') != modem.get('primary_port'):
            return {'available': False}
        gpp = info.get('3gpp', {})
        result = {k: token(radio.get(k)) for k in ('state', 'state-failed-reason', 'plugin', 'power-state',
                                                   'current-modes', 'unlock-required', 'primary-sim-slot')}
        for k in ('drivers', 'current-bands', 'supported-bands', 'supported-ip-families', 'access-technologies',
                  'current-capabilities', 'supported-modes'):
            result[k] = [token(v) for v in radio[k][:160]] if isinstance(radio.get(k), list) else []
        for k in ('registration-state', 'packet-service-state', 'network-rejection-error'):
            result[k] = token(gpp.get(k))
        if str(radio.get('primary-port')).startswith('tty') and 'cdc_mbim' in result['drivers']:
            result['control_warning'] = 'MBIM driver present but ModemManager selected a serial port'
        if result.get('state-failed-reason') in ('sim-missing', 'sim-error'):
            result['sim_check'] = 'Check the active physical slot, adapter contacts and SIM response (ATR)'
        result['available'] = True
        result['bearers'] = []
        active = (modem.get('connection') or {}).get('bearer')
        paths = radio.get('bearers')
        if not isinstance(paths, list):
            return result
        for bearer in sorted(paths, key=lambda p: p != active)[:4]:
            if not re.fullmatch('/org/freedesktop/ModemManager1/Bearer/[0-9]+', str(bearer)):
                continue
            reply = self.data('bearer', 'mmcli', '-J', '-b', bearer) or {}
            session = reply.get('bearer') or {}
            state, props, stats = (session.get(k, {}) for k in ('status', 'properties', 'stats'))
            if not state:
                continue
            row = {k: token(state.get(k)) for k in ('connected', 'suspended', 'multiplexed', 'ip-timeout')}
            row['requested_ip'] = token(props.get('ip-type'))
            row['apn_set'] = props.get('apn') not in ('', None, '--')
            if expected_apn and row['apn_set']:
                row['apn_matches_operator'] = props['apn'] == expected_apn
            row['authentication'] = [token(v) for v in props.get('allowed-auth', []) if isinstance(v, str)]
            row['error_code'] = token((state.get('connection-error') or {}).get('name'))
            row['stats'] = {k: number(stats.get(k)) for k in ('attempts', 'failed-attempts', 'duration',
                                                             'bytes-rx', 'bytes-tx')}
            for family in ('ipv4', 'ipv6'):
                cfg = session.get(family + '-config') or {}
                row[family] = dict(method=token(cfg.get('method')), assigned=bool(address_count([cfg.get('address')])),
                                   prefix=number(cfg.get('prefix')), mtu=number(cfg.get('mtu')),
                                   gateway=bool(address_count([cfg.get('gateway')])), dns_count=address_count(cfg.get('dns')))
            result['bearers'].append(row)
        return result

    def network_manager(self, port, iface):
        if not port_name(port):
            return {}
        active = self.command('NM device', 'nmcli', '-g', 'GENERAL.CON-PATH', 'device', 'show', port)
        if not active or not re.fullmatch('/org/freedesktop/NetworkManager/ActiveConnection/[0-9]+', active):
            return {'active': False}
        keys = ['ipv4.method', 'ipv4.route-metric', 'ipv4.ignore-auto-dns', 'ipv6.method',
                'ipv6.route-metric', 'ipv6.ignore-auto-dns', 'gsm.home-only']
        text = self.command('NM profile', 'nmcli', '-g', ','.join(keys), 'connection', 'show', 'apath', active)
        values = text.splitlines() if text else []
        result = {'active': True}
        if len(values) == len(keys):
            result.update({k: token(v) for k, v in zip(keys, values)})
        if iface:
            dns = self.command('NM DNS', 'nmcli', '--escape', 'no', '-g', 'IP4.DNS,IP6.DNS',
                               'device', 'show', port)
            if dns is not None:
                result['dns_count'] = address_count(re.split(r'[,;\s]+', dns))
        return result

    def network(self, iface):
        data = {}
        for family in (4, 6):
            key = 'ipv' + str(family)
            routes = self.data(key + ' routes', 'ip', '-j', '-' + str(family), 'route', 'show', 'default')
            if not isinstance(routes, list):
                continue
            rows = [{'selected_modem': bool(iface and r['dev'] == iface), 'metric': r.get('metric', 0),
                     'gateway': bool(r.get('gateway')), 'protocol': token(r.get('protocol'))}
                    for r in routes if isinstance(r, dict) and r.get('dev') and type(r.get('metric', 0)) is int]
            data[key] = sorted(rows, key=lambda r: r['metric'])[:32]
            rules = self.data(key + ' rules', 'ip', '-j', '-' + str(family), 'rule', 'show')
            if isinstance(rules, list):
                data[key + '_extra_rules'] = sum(1 for r in rules if isinstance(r, dict)
                                                 and r.get('priority') not in (0, 32766, 32767))
            if iface and rows:
                # Ask the kernel for an unbound route without sending a packet.
                # Policy routing can override the best metric in the main table.
                route = self.data(key + ' lookup', 'ip', '-j', '-' + str(family),
                                  'route', 'get', TARGETS[family][0])
                if isinstance(route, list) and route and route[0].get('dev'):
                    data[key + '_lookup_via_modem'] = route[0]['dev'] == iface
        if not iface:
            return data
        dev = Path('/sys/class/net') / iface
        data['link'] = {key: token(read(dev / key)) for key in ('operstate', 'carrier', 'mtu', 'qmi/raw_ip')}
        data['counters'] = {key: number(read(dev / 'statistics' / key)) for key in
                            ('rx_bytes', 'tx_bytes', 'rx_packets', 'tx_packets', 'rx_errors', 'tx_errors',
                             'rx_over_errors', 'rx_length_errors', 'rx_dropped', 'tx_dropped')}
        data['ipv6_disabled'] = number(read(Path('/proc/sys/net/ipv6/conf') / iface / 'disable_ipv6'))
        data['accept_ra'] = number(read(Path('/proc/sys/net/ipv6/conf') / iface / 'accept_ra'))
        addresses = self.data('addresses', 'ip', '-j', 'address', 'show', 'dev', iface)
        if isinstance(addresses, list):
            data['addresses'] = [{'family': token(a.get('family')), 'scope': token(a.get('scope')),
                                  'prefix': number(a.get('prefixlen')), 'tentative': bool(a.get('tentative')),
                                  'dadfailed': bool(a.get('dadfailed'))}
                                 for entry in addresses for a in entry.get('addr_info', [])][:32]
        dns = self.command('resolved DNS', 'resolvectl', 'dns', iface)
        if dns is not None:
            data['link_dns_count'] = address_count(dns.partition(':')[2].split())
        return data

    def services(self):
        fields = ('Id', 'ActiveState', 'SubState', 'NRestarts', 'Result', 'ExecMainStatus')
        output = self.command('systemd', 'systemctl', 'show', '--property=' + ','.join(fields),
                              'ModemManager.service', 'NetworkManager.service', '5gmodem-*.service')
        result = {}
        for block in (output or '').split('\n\n'):
            data = dict(line.split('=', 1) for line in block.splitlines() if '=' in line)
            unit = data.get('Id', '').partition('@')[0].removesuffix('.service')
            if unit in ('ModemManager', 'NetworkManager', '5gmodem-direct', '5gmodem-web', '5gmodem-radio'):
                result.setdefault(unit, []).append({k: token(data[k]) for k in fields[1:] if k in data})
        return result

    def logs(self, selected):
        base = ('journalctl', '--no-pager', '-b', '-o', 'json', '--output-fields=MESSAGE', '-n', '160', '-q')
        return {key: timeline(self.command(key, *base, *args), key == 'kernel', selected)
                for key, args in [('kernel', ('-k',)), ('ModemManager', ('-u', 'ModemManager.service')),
                                  ('NetworkManager', ('-u', 'NetworkManager.service')),
                                  ('5gmodem', ('-u', '5gmodem*', '-u', '5gmodem-web-preview.service'))]}

    def connectivity(self, iface, network):
        results = {}
        for family in (4, 6):
            key = 'ipv' + str(family)
            if iface and any(route['selected_modem'] for route in network.get(key, [])):
                if monotonic() < self.deadline:
                    status, ms = probe(iface, (family,))
                    results[key] = {'status': status, 'ms': ms}
        if results:
            answer = self.command('system DNS', 'getent', 'ahosts', 'example.org')
            results['system_dns'] = 'resolved' if answer else 'no result'
        return results
