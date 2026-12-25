"""Radio side of an explicitly reserved Linux WDM link. No netifd or MM calls."""
from ipaddress import IPv4Address, IPv4Interface, IPv6Address, IPv6Interface
import re
from subprocess import DEVNULL, run, TimeoutExpired
from time import monotonic, sleep

from connection import NetworkError
from profile_catalog import capabilities
from profile_probes import apply_lte_measurements, proxy_nas, parse_mbim_cells, parse_rf_band
from radio_common import band, csq_from_rssi, radio_signal_percent, sim_brand


def command(*args, timeout=10):
    try:
        result = run(args, stdin=DEVNULL, capture_output=True, timeout=timeout, text=True,
                     errors='replace', env={'LC_ALL': 'C', 'PATH': '/usr/sbin:/usr/bin:/sbin:/bin'})
    except (OSError, TimeoutExpired) as exc:
        raise NetworkError(f'{args[0]} недоступна или не отвечает.') from exc
    if result.returncode:
        # CLI output may contain subscriber information.
        raise NetworkError(f'{args[0]} не выполнила операцию.')
    return result.stdout


def field(text, key):
    match = re.search(r"^[ \t]*(?:\[[^\n\]]+\] )?" + re.escape(key) + r":[ \t]*'?([^'\n]*)", text, re.M)
    return match[1].strip() if match else ''


def subscriber(text, mbim):
    """Return only validated SIM fields. Never include a raw command response."""
    imsi = field(text, 'Subscriber ID' if mbim else 'IMSI')
    iccid = field(text, 'SIM ICCID' if mbim else 'ICCID').rstrip('Ff')
    number = field(text, 'MSISDN')
    if mbim:
        match = re.search(r"Telephone numbers:[ \t]*\([1-9][0-9]*\)[ \t]*'([+0-9]+)", text)
        number = match[1] if match else ''
    identity = {}
    if re.fullmatch(r'[0-9]{5,15}', imsi):
        identity['imsi'] = imsi
    if re.fullmatch(r'[0-9]{18,22}', iccid):
        identity['iccid'] = iccid
    return identity, number if re.fullmatch(r'\+?[0-9]{5,15}', number) else None


def ipv4(text, mbim):
    if mbim:
        text = text.partition('IPv4 configuration available')[2].partition('IPv6 configuration available')[0]
        address, gw = field(text, 'IP [0]'), field(text, 'Gateway')
        servers = [field(text, f'DNS [{n}]') for n in (0, 1)]
    else:
        address = field(text, 'IPv4 address') + '/' + (field(text, 'IPv4 subnet mask') or '32')
        gw = field(text, 'IPv4 gateway address')
        servers = [field(text, 'IPv4 primary DNS'), field(text, 'IPv4 secondary DNS')]
    return ipv4_config(address, gw, servers)


def ipv4_config(address, gw, servers):
    try:
        iface = IPv4Interface(address)
        gateway = IPv4Address(gw or '0.0.0.0')
        peers = list(dict.fromkeys(IPv4Address(v) for v in servers if v and v != '0.0.0.0'))
        if not int(iface.ip) or not iface.network.prefixlen or any(
                ip.is_loopback or ip.is_multicast or ip.is_reserved for ip in [iface.ip, gateway, *peers]):
            raise ValueError
        return str(iface), str(gateway) if int(gateway) else '', list(map(str, peers))
    except ValueError as exc:
        raise NetworkError('Модем не выдал корректные параметры IPv4.') from exc


def mbim_ipv6(text):
    """Extract optional IPv6 parameters without accepting IPv4 fields or a bare DNS reply."""
    data = text.partition('IPv6 configuration available')[2]
    if not data:
        return None
    try:
        addresses = [IPv6Interface(value) for n in range(8) if (value := field(data, f'IP [{n}]'))]
        gateway = IPv6Address(field(data, 'Gateway') or '::')
        servers = [IPv6Address(value) for n in range(2) if (value := field(data, f'DNS [{n}]'))]
    except ValueError:
        return None
    def unicast(ip):
        return not (ip.scope_id or ip.is_unspecified or ip.is_loopback or ip.is_multicast or ip.ipv4_mapped)
    addresses = [a for a in addresses if a.network.prefixlen and unicast(a.ip) and not a.scope_id]
    if not addresses or (int(gateway) and not unicast(gateway)):
        return None
    # Some devices supply the IID for host SLAAC instead of a global address.
    address = min(addresses, key=lambda a: a.ip.is_link_local)
    return (str(address), str(gateway) if int(gateway) else '',
            list(dict.fromkeys(str(s) for s in servers if unicast(s))))


def measurements(mode, text, mbim):
    values = {}
    if mbim:
        raw = field(text, 'RSSI [0-31,99]') or field(text, 'RSSI')
        if raw.isdecimal() and 0 <= int(raw) <= 31:
            values.update(csq=int(raw), rssi=int(raw) * 2 - 113)
    else:
        # NAS may contain more than one technology. Do not mix their readings.
        sections = re.split(r"^([A-Z0-9 -]+):[ \t]*$", text, flags=re.M)
        reports = dict(zip(sections[1::2], sections[2::2]))
        key = {'4G': 'LTE', '5G | 4G': 'LTE', '5G': '5G', '3G': 'WCDMA', '2G': 'GSM'}.get(mode)
        report = reports.get(key, '')
        for name, low, high in [('RSSI', -125, -10), ('RSRP', -160, -20), ('RSRQ', -50, 20), ('SNR', -40, 80)]:
            raw = field(report, name)
            if re.fullmatch(r'-?\d+(?:\.\d+)? dBm?', raw):
                value = float(raw.split()[0])
                if low <= value <= high:
                    values['sinr' if name == 'SNR' else name.lower()] = int(value) if value.is_integer() else value
        if 'rssi' in values:
            values['csq'] = csq_from_rssi(values['rssi'])
    rat = {'4G': 'lte', '5G | 4G': 'lte', '5G': 'nr', '3G': 'umts', '2G': 'gsm'}.get(mode)
    signal = radio_signal_percent(rat, **{k: v for k, v in values.items() if k != 'csq'})
    if signal is None and 'csq' in values:
        signal = values['csq'] * 100 // 31
    return dict(signal=signal, metrics=dict(rat=rat, values=values))


def registration(text, mbim):
    if mbim:
        reg = field(text, 'Register state')
        registered = reg in ('home', 'roaming', 'partner')
        roaming = reg != 'home'
        code, name = field(text, 'Provider ID'), field(text, 'Provider name')
        rat = field(text, 'Available data classes')
    else:
        registered = field(text, 'Registration state') == 'registered'
        plmn = text.partition('Current PLMN:')[2]
        code, name = field(plmn, 'MCC') + field(plmn, 'MNC'), field(plmn, 'Description')
        indicators = re.findall(r"\[\d+\]: '(on|off)'", text.partition('Roaming indicators:')[2])
        roaming = ('on' in indicators if indicators else
                   (field(text, 'Roaming status') or field(text, 'Roaming') or field(text, 'Default roaming status')) != 'off')
        rat = ' '.join(re.findall(r"\[\d+\]: '([^']+)'", text.partition('Radio interfaces:')[2]
                                  .partition('Roaming')[0]))
    mode = None
    if registered:
        rat = rat.lower()
        if '5g' in rat or 'nr5g' in rat:
            mode = '5G | 4G' if 'lte' in rat or 'nsa' in rat else '5G'
        elif 'lte' in rat:
            mode = '4G'
        elif re.search('umts|wcdma|hs[du]pa|hspa', rat):
            mode = '3G'
        elif re.search('gsm|gprs|edge', rat):
            mode = '2G'
    code = code if registered and re.fullmatch('[0-9]{5,6}', code) else ''
    return dict(state='registered' if registered else 'searching', roaming=registered and roaming,
                operator=(name or code) if registered else '', operator_code=code, mode=mode)


class Radio:
    """Hold only our own WDS CID/handle or an explicitly activated MBIM session."""
    def __init__(self, device, execute=command):
        self.device = device
        self.execute = execute
        self.mbim = device.protocol == 'mbim'
        self.ipv6 = None
        self.cid = self.handle = None
        self.owned = False
        self.imei = None
        self.base_retry = 0
        self.base_sample = None
        self.caps_retry = 0
        self.ussd = None
        self.base_supported = False
        self.services_retry = 0
        self.card = None

    def cli(self, option, *flags, timeout=10):
        self.device.check()
        lease = getattr(self.device, 'lease', None)
        if lease is not None and not lease.active():
            raise OSError('ModemManager больше не удерживает порт для 5gmodem.')
        return self.execute('mbimcli' if self.mbim else 'qmicli', '-p', '-d', '/dev/' + self.device.port,
                            option, *flags, timeout=timeout)

    def optional(self, option):
        try:
            return self.cli(option, timeout=4)
        except NetworkError:
            return ''

    def add_identity(self, info, ready_report):
        now = monotonic()
        if not self.imei and now >= self.caps_retry:
            self.caps_retry = now + 60
            data = self.optional('--query-device-caps' if self.mbim else '--dms-get-ids')
            value = field(data, 'Device ID' if self.mbim else 'IMEI')
            if re.fullmatch(r'[0-9]{15}', value):
                self.imei = value
        if info['sim_state'] != 'ready':
            self.card = None
            identity, phone = {}, None
        elif self.mbim:
            # This is already queried on every tick, including after a SIM swap.
            identity, phone = subscriber(ready_report, True)
        else:
            if not self.card or now >= self.card[0]:
                report = '\n'.join(self.optional(option) for option in
                                   ('--dms-uim-get-imsi', '--dms-uim-get-iccid', '--dms-get-msisdn'))
                self.card = now + 60, subscriber(report, False)
            identity, phone = self.card[1]
        if self.imei:
            identity = dict(identity, imei=self.imei)
        info['details'] = dict(identity=identity, phone=phone)
        code, brand = sim_brand(identity.get('imsi'))
        if brand:
            info.update(operator=brand, sim_operator_code=code)

    def has_ussd(self):
        if self.mbim and self.ussd is None and monotonic() >= self.services_retry:
            self.services_retry = monotonic() + 60
            report = self.optional('--query-device-services')
            self.base_supported = 'base-stations-info' in report
            for block in re.split(r"(?m)^\s*Service:\s*", report)[1:]:
                if block.startswith("'ussd'"):
                    self.ussd = bool(re.search(r"\bussd\s*\(1\)", block))
                    break
            else:
                if "'basic-connect'" in report:
                    self.ussd = False
        return self.ussd

    def read(self):
        ready_report = ''
        sim_error = None
        if self.mbim:
            ready_report = self.cli('--query-subscriber-ready-status')
            ready = field(ready_report, 'Ready state')
            sim = {'initialized': 'ready', 'sim-not-inserted': 'absent', 'device-locked': 'locked'}.get(ready, 'unknown')
            text = self.cli('--query-register-state') if sim == 'ready' else ''
        else:
            text = self.cli('--nas-get-serving-system')
            sim = 'ready' if field(text, 'Registration state') == 'registered' else 'unknown'
            if sim == 'unknown' and not self.owned:
                # Match simwait.sh. A second empty slot or an unsupported UIM
                # service is not evidence that the active SIM is absent.
                status = self.optional('--uim-get-card-status')
                if 'no-atr-received' in status.lower():
                    sim_error = 'no-atr-received'
                slots = re.findall(r"^[ \t]*Card state:([^\n]*)", status, re.M)
                if slots and all(slot.strip() == "'absent'" for slot in slots):
                    sim = 'absent'
        info = registration(text, self.mbim)
        info['sim_state'] = sim
        if sim_error:
            info['sim_error'] = sim_error
        signal = ''
        if info['state'] == 'registered':
            signal = self.optional('--query-signal-state' if self.mbim else '--nas-get-signal-info')
            if not self.mbim and info['mode'] in ('4G', '5G | 4G'):
                serving, cells = parse_mbim_cells(self.optional('--nas-get-cell-location-info'))
                info.update(serving_cell=serving, neighbors=cells)
                info['band'] = band(serving.get('earfcn')) or parse_rf_band(self.optional('--nas-get-rf-band-info'))
        info.update(measurements(info['mode'], signal, self.mbim))
        if (self.mbim and self.owned and info['mode'] == '4G'
                and capabilities(getattr(self.device, 'profile', None)).get('PROFILE_MBIM_NAS')):
            self.device.check()
            report = proxy_nas(self.device.port, '--nas-get-signal-info', require='mbim')
            if report:
                # MBIM 1.0 provides only CSQ. Fill missing LTE metrics from
                # the same proxy, retaining the MBIM values when NAS fails.
                nas = measurements('4G', report, False)
                if nas['metrics']['values']:
                    info['metrics']['values'].update(nas['metrics']['values'])
                    info['signal'] = nas['signal'] if nas['signal'] is not None else info['signal']
        elif not self.mbim:
            apply_lte_measurements(info, info.get('serving_cell', {}))
        if self.mbim and self.owned and info['state'] == 'registered':
            self.has_ussd()
        if self.mbim and self.owned and self.base_supported and info['mode'] in ('4G', '5G | 4G') and info['state'] == 'registered':
            now = monotonic()
            if now >= self.base_retry:
                serving, others = parse_mbim_cells(self.optional('--ms-query-base-stations-info'))
                self.base_retry = now + (12 if serving else 120)
                self.base_sample = (serving, others) if serving else None
            if self.base_sample:
                serving, others = self.base_sample
                info.update(serving_cell=serving.copy(), neighbors=others, band=band(serving.get('earfcn')))
                apply_lte_measurements(info, serving)
        else:
            self.base_sample = None
            self.base_retry = 0
        self.add_identity(info, ready_report)
        return info

    def wds(self, option, timeout=10):
        return self.cli(option, '--client-cid=' + self.cid, '--client-no-release-cid', timeout=timeout)

    def state(self):
        if self.mbim:
            value = field(self.cli('--query-connection-state=0'), 'Activation state')
            return {'activated': True, 'deactivated': False}.get(value)
        call = self.wds if self.cid else self.cli
        value = field(call('--wds-get-packet-service-status'), 'Connection status')
        return {'connected': True, 'disconnected': False}.get(value)

    def start(self, apn, ip_type='ipv4'):
        if ip_type != 'ipv4' and not (self.mbim and ip_type == 'ipv4v6'):
            raise NetworkError('Этот режим IP недоступен для текущего протокола.')
        if self.owned or self.cid or self.state() is not False:
            raise NetworkError('Модем уже подключён или занят.')
        if self.mbim:
            if field(self.cli('--query-packet-service-state'), 'Packet service state') != 'attached':
                self.cli('--attach-packet-service', timeout=35)
            self.ipv6 = None
            reply = self.cli('--connect=access-string=' + apn + ',ip-type=' + ip_type, timeout=65)
            if field(reply, 'Activation state') != 'activated':
                raise NetworkError('MBIM не подтвердил подключение.')
            self.owned = True
            config = self.cli('--query-ip-configuration=0')
            primary = ipv4(config, True)
            if ip_type == 'ipv4v6':
                self.ipv6 = mbim_ipv6(config)
            return primary
        fmt = field(self.cli('--wda-get-data-format'), 'Link layer protocol')
        if fmt != self.device.format():
            raise NetworkError('Форматы пакетов QMI и драйвера различаются.')
        reply = self.cli('--wds-noop', '--client-no-release-cid')
        cid = field(reply, 'CID')
        if not cid.isdecimal() or not 1 <= int(cid) < 255:
            raise NetworkError('Не получен идентификатор WDS.')
        self.cid = cid
        reply = self.wds('--wds-start-network=apn=' + apn + ',ip-type=4', timeout=65)
        handle = field(reply, 'Packet data handle')
        if not handle.isdecimal() or not 0 < int(handle) < 0xffffffff:
            raise NetworkError('QMI не подтвердил подключение.')
        self.handle = handle
        self.owned = True
        # WDS may allocate a handle before packet service and IP settings
        # are ready. Retry reads only. The owner unwinds this handle on failure.
        for attempt in range(3):
            if attempt:
                sleep(1)
            try:
                status = self.wds('--wds-get-packet-service-status', timeout=3)
                if field(status, 'Connection status') != 'connected':
                    raise NetworkError('QMI не подтвердил готовность канала данных.')
                return ipv4(self.wds('--wds-get-current-settings', timeout=3), False)
            except NetworkError:
                if attempt == 2:
                    raise

    def stop(self, lost=False):
        self.ipv6 = None
        if self.mbim:
            if self.owned and not lost:
                self.cli('--disconnect=0', timeout=35)
        elif self.cid:
            if self.handle and not lost:
                self.wds('--wds-stop-network=' + self.handle, timeout=35)
                self.handle = None
            self.cli('--wds-noop', '--client-cid=' + self.cid)
        self.owned = False
        self.cid = self.handle = None
