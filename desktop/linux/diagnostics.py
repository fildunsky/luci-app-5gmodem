"""Allowlisted diagnostic views shared by Linux Web, the GTK app and OpenStick."""
from datetime import datetime, timezone
from pathlib import Path
from threading import BoundedSemaphore
import json
import platform
import re

from diagnostic_system import SystemChecks, net_name, number, port_access, port_name, system, token, usb_rows


# An HTTP retry must not start a storm of journal queries or connectivity checks.
_collecting = BoundedSemaphore(1)
ROOT = Path(__file__).resolve().parents[2]


def devices(root=Path('/sys/bus/usb/devices'), selected=''):
    return usb_rows(root, selected)


def ports(root=Path('/dev')):
    try:
        return sorted(path.name for path in root.iterdir() if port_name(path.name))
    except OSError:
        return []


def report_header():
    # The server collects the report, regardless of the browser's OS.
    os_name = platform.system()
    return '5gmodem Web · ' + ('macOS' if os_name == 'Darwin' else os_name or 'Unknown')


def version():
    for path in (ROOT / 'luci-app-5gmodem/Makefile', Path(__file__).with_name('build-version')):
        try:
            match = re.search(r'^PKG_VERSION:=([0-9.]+)$', path.read_text(), re.M)
            if match:
                return match[1]
        except OSError:
            pass
    return 'unknown'


def metric(value):
    if type(value) in (float, int) and -10000000 < value < 10000000:
        return value
    if isinstance(value, str) and re.fullmatch(r'[-+\d., /:°()A-Za-z&;%|]{1,60}', value):
        if not re.search(r'(?:\d[ -]?){8}|(?:\d+\.){3}|::|(?:[0-9a-fA-F]{1,4}:){3}|[A-Za-z]{7}', value):
            return value


def sample(reading, modem, anonymous):
    fields = ('onbus age mode registration signal rssi csq rsrp rsrq sinr rscp ecio earfcn '
              'pband bandwidth mtemp pmimo pmod rxdiv cqi txpower conn_time_sec '
              'nrband nr5g_rsrp nr5g_rsrq nr5g_sinr nrarfcn').split()
    if not anonymous:
        fields.extend(('operator_mcc', 'operator_mnc', 'enbid', 'cid_dec', 'tac_dec', 'lac_dec', 'pci'))
    fields.extend(k for k in reading if re.fullmatch(
        r'(?:s\d{1,2}(?:band|rsrp|rsrq|sinr|bw|earfcn|mimo|mod)|(?:rsrp|rsrq|sinr|rx)_?\d)', k))
    row = {k: metric(reading[k]) for k in fields if k in reading}
    for key in ('modem', 'vidpid', 'firmware', 'backend', 'protocol', 'iface_proto'):
        row[key] = token(reading.get(key))
    if reading.get('error'):
        row['error'] = reading['error'] if reading['error'] in ('no_modem', 'not_active', 'unavailable') else 'read failure'
    if not anonymous:
        row['operator_name'] = token(reading.get('operator_name'))
        if re.fullmatch(r'\d{1,11}', str(reading.get('cid_dec'))) and int(reading['cid_dec']) < 2**36:
            row['cid_dec'] = str(reading['cid_dec'])
        if port_name(reading.get('cport')):
            row['cport'] = reading['cport']
    neighbors = reading.get('neighbors')
    row['neighbors_count'] = len(neighbors) if isinstance(neighbors, list) else 0
    row['profile'] = token((modem.get('details') or {}).get('profile'))
    row['state'] = token(modem.get('state'))
    row['sim_state'] = token(modem.get('sim_state') or reading.get('sim_state'))
    if modem.get('sim_error') == 'no-atr-received':
        row['sim_error'] = 'no-atr-received'
    row['capabilities'] = [v for v in modem.get('capabilities', []) if v in (
        'at', 'sms_read', 'sms_write', 'ussd', 'gps', 'bands', 'mode', 'restart', 'esim')]
    row['ports'] = [v for v in modem.get('ports', []) if port_name(v)]
    return {k: v for k, v in row.items() if v is not None}


def radio_details(reading, modem, anonymous):
    fields = ('earfcn', 'band', 'rat', 'rsrp', 'rsrq', 'sinr', 'rssi')
    if not anonymous:
        fields += ('pci',)
    cells = reading.get('neighbors')
    result = {'neighbors': [{k: metric(cell[k]) for k in fields if k in cell}
                            for cell in cells[:64] if isinstance(cell, dict)] if isinstance(cells, list) else []}
    bands = modem.get('profile_bands')
    if isinstance(bands, dict):
        result['profile_bands'] = {k: [n for n in v if type(n) is int and 0 < n <= 1024][:128]
                                   for k, v in bands.items() if isinstance(v, list)
                                   and re.fullmatch(r'(?:supported|enabled)(?:2g|3g|nr|sa|nsa)?', k)}
    result['sim_slot'] = number(modem.get('sim_slot'))
    result['sim_slots'] = number(modem.get('sim_slots'))
    result['euicc_reported'] = modem.get('euicc') is True if 'euicc' in modem else None
    result['sms_read_error'] = bool(modem.get('inbox_error'))
    result['sim_ready'] = (modem.get('sim_state') == 'ready') if modem.get('sim_state') else None
    result['roaming'] = modem.get('roaming') is True if 'roaming' in modem else None
    return result


def connection_info(reading, modem):
    owner = modem.get('direct') or modem.get('dial') or {}
    conn = modem.get('connection') or {}
    result = dict(transport=token(modem.get('transport')), control=token(modem.get('control')),
                  lcd_owner=bool(modem.get('dial')), external_connection=bool(owner.get('external')),
                  snapshot_ipv4=bool(conn.get('ipv4') or reading.get('ipaddr') not in ('', None, '-')),
                  snapshot_ipv6=bool(conn.get('ipv6') or reading.get('ipaddr6') not in ('', None, '-')))
    if owner:
        result.update(requested_ip=token(owner.get('ip_type')), metric=number(owner.get('metric')),
                      apn='manual' if owner.get('apn') else 'auto', error_present=bool(owner.get('error')))
        recovery = re.fullmatch(r'recovery \S+ (limited|traffic|silent|overflow|lost|wait|backup|exhausted|unknown) ([0-9]{1,6})\n', str(owner.get('recovery', '')))
        if recovery:
            result.update(recovery=recovery[1], retry_seconds=int(recovery[2]))
        for name in ('enabled', 'automatic', 'managed', 'busy', 'allow_roaming', 'use_dns'):
            if isinstance(owner.get(name), bool):
                result[name] = owner[name]
    return result


def findings(row, link, mm, nm, network, checks, logs):
    notes = []
    if row.get('error') == 'no_modem':
        notes.append('No modem in the current snapshot. Check USB configuration, drivers and ports.')
    elif row.get('error'):
        notes.append('No current reading. Check the connection owner and data port.')
    if row.get('sim_error') == 'no-atr-received':
        notes.append('No ATR received. Check SIM contacts and the active slot on the adapter.')
    if row.get('sim_state') in ('absent', 'locked'):
        notes.append('SIM missing.' if row['sim_state'] == 'absent' else 'SIM locked.')
    if row.get('state') in ('searching', 'failed', 'disabled'):
        notes.append('Modem state: ' + row['state'])
    if mm.get('registration-state') == 'denied':
        notes.append('Registration rejected. Check SIM service, network selection and roaming policy.')
    if mm.get('power-state') in ('low', 'off'):
        notes.append('ModemManager reports low power or radio off. Check radio and airplane mode settings.')
    if link.get('external_connection'):
        notes.append('An external connection owns the data interface. Direct control is limited.')
    if link.get('busy'):
        notes.append('A connection change is pending. Recheck after the transition.')
    if row.get('state') == 'connected' and not link.get('interface_known'):
        notes.append('Connected in the snapshot but the data interface is unknown. Link tests skipped.')
    if mm.get('available') is False:
        notes.append('Cannot match the snapshot to a current ModemManager device.')
    usb = logs.get('kernel', {}).get('counts', {})
    if usb.get('USB disconnect', 0) + usb.get('USB reset', 0) > 1:
        notes.append('Repeated USB disconnects or resets in the kernel journal. Check the cable, power and USB mode.')
    if usb.get('USB enumeration failed'):
        notes.append('USB enumeration errors in the kernel journal. Check power and the USB connection.')
    if row.get('age') is not None and (number(row['age']) or 0) > 30:
        notes.append('Stale modem snapshot. Check the owner service.')
    bearer = next((b for b in mm.get('bearers', []) if b.get('connected') == 'yes'), {})
    requested = bearer.get('requested_ip') or link.get('requested_ip')
    if requested == 'ipv4' and link.get('requested_ip') == 'ipv4v6':
        notes.append('Dual stack selected, active bearer is IPv4.')
    if requested == 'ipv4':
        notes.append('Only IPv4 was requested for this bearer.')
    for family, name in (('ipv4', 'IPv4'), ('ipv6', 'IPv6')):
        offered = bearer.get(family, {})
        if 'addresses' in network:
            assigned = any(a['scope'] == 'global' and a['family'] == ('inet' if family == 'ipv4' else 'inet6')
                           and not a['tentative'] and not a['dadfailed'] for a in network['addresses'])
        else:
            assigned = link.get('snapshot_' + family)
        if not assigned and requested in (family, 'ipv4v6', 'ipv4-and-ipv6'):
            if family == 'ipv6' and network.get('ipv6_disabled') == 1:
                notes.append('IPv6 is disabled on the Linux interface.')
            if offered.get('assigned'):
                notes.append(name + ' address supplied by the modem but missing from the Linux interface.')
            elif offered.get('method') in ('--', 'none', 'unknown'):
                notes.append(name + ' requested but no configuration supplied by the active bearer.')
            else:
                notes.append(name + ' requested, no usable interface address yet.')
        if assigned and link.get('interface_known') and family in network:
            routes = network[family]
            if not any(r['selected_modem'] for r in routes):
                notes.append(name + ' address present, no modem default route in the main table.')
            elif network.get(family + '_lookup_via_modem') is False and routes[0]['selected_modem']:
                notes.append(name + ' lookup selected another link despite the modem metric. Check routing rules.')
            elif not routes[0]['selected_modem']:
                notes.append(name + ' default route via another interface has equal or lower metric.')
        if checks.get(family, {}).get('status') == 'down':
            notes.append(name + ' probe targets did not respond. This alone does not establish a general outage.')
    if link.get('use_dns') is False or nm.get('ipv4.ignore-auto-dns') == 'yes':
        notes.append('Automatic IPv4 DNS disabled by configuration.')
    elif network.get('link_dns_count') == 0 and bearer.get('ipv4', {}).get('dns_count'):
        notes.append('Bearer supplied DNS but systemd-resolved lists no servers for the modem link.')
    return notes or ['No specific fault identified by the available checks.']


def diagnostic(args, reading, modem=None, *, context=None):
    if len(args) not in (2, 3) or args[0] != 'linux' or args[1] not in ('usb', 'ports', 'sample', 'report'):
        raise ValueError('Unsupported diagnostic')
    kind = args[1]
    anonymous = len(args) < 3 or args[2] != 'full'
    if kind == 'usb':
        return '\n'.join(devices()) or 'USB —'
    if kind == 'ports':
        return '\n'.join(ports()) or 'TTY / WDM —'
    modem = modem or {}
    row = sample(reading, modem, anonymous)
    if kind == 'sample':
        return json.dumps(row, ensure_ascii=False, indent=2)
    if not _collecting.acquire(blocking=False):
        raise ValueError('A diagnostic report is already running')
    try:
        return report(reading, modem, row, anonymous, context or {})
    finally:
        _collecting.release()


def report(reading, modem, row, anonymous, context):
    runner = SystemChecks()
    iface = net_name((modem.get('connection') or {}).get('interface') or reading.get('iface'))
    selected = modem.get('bus_path', '')
    def collect(label, fn):
        try:
            return fn()
        except (OSError, ValueError, TypeError, KeyError, AttributeError, IndexError, RuntimeError):
            runner.failures[label] = 'unavailable or invalid response'
            return {}
    link = connection_info(reading, modem)
    mm = collect('ModemManager', lambda: runner.manager(modem, context.get('expected_apn')))
    nm = collect('NetworkManager', lambda: runner.network_manager(modem.get('primary_port'), iface)) if mm.get('available') else {}
    network = collect('Network', lambda: runner.network(iface))
    link['interface_known'] = bool(iface)
    link['collector_port_access'] = collect('Port permissions', lambda: port_access(row['ports']))
    services = collect('Services', runner.services)
    logs = collect('Journal', lambda: runner.logs(selected))
    checks = collect('Connectivity', lambda: runner.connectivity(iface, network))
    settings = {k: context[k] for k in ('collect_stats', 'esim_available', 'esim_lease_active', 'handoff_pending',
                'show_netpri', 'show_ping', 'external_ip', 'telemetry', 'mqtt', 'http', 'publish_gps',
                'publish_ip', 'publish_phone', 'apn_matches_operator') if type(context.get(k)) is bool}
    settings['modems'] = number(context.get('modems'))
    settings['at_transport'] = token(context.get('at_transport'))
    settings['esim_reason'] = token(context.get('esim_reason'))
    if context.get('profile'):
        row['profile'] = token(context['profile'])
    settings['profile_features'] = {k: token(v) for k, v in context.get('features', {}).items()
                                    if k in ('PROFILE_MBIM_NAS', 'PROFILE_QMI_AT_CONFIG', 'PROFILE_USB_CONTEXT',
                                             'PROFILE_IDLE_MBIM_RESET', 'PROFILE_TS_SENSORS')}
    sections = {'Findings': findings(row, link, mm, nm, network, checks, logs), 'System': dict(system(), version=version()),
                'Settings': settings, 'Modem': row, 'Radio and SIM': radio_details(reading, modem, anonymous),
                'Connection': link, 'ModemManager': mm, 'NetworkManager': nm, 'Network': network,
                'Connectivity': checks, 'Services': services, 'Events': logs, 'Unavailable checks': runner.failures}
    usb = collect('USB', lambda: devices(selected=selected))
    serial_ports = collect('Ports', ports)
    lines = [report_header(), datetime.now(timezone.utc).isoformat(timespec='seconds'),
             'Anonymous' if anonymous else 'Extended (operator and cell identifiers included)',
             'Network routes: main table. Probes: modem interface. DNS lookup: system resolver.',
             'Events: recent boot journal, classified and redacted. No raw messages or active AT/eSIM commands.']
    for title, body in sections.items():
        lines.extend(('', '[' + title + ']', json.dumps(body, ensure_ascii=False, indent=2, allow_nan=False)))
    lines.extend(('', '[USB]', *(usb or ['—']), '', '[Ports]', *(serial_ports or ['—']), ''))
    return '\n'.join(lines)
