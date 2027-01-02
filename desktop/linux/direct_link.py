#!/usr/bin/python3
"""Explicit owner of one unmanaged USB modem, independent of Web."""
import argparse
from contextlib import contextmanager, nullcontext
import fcntl
import json
import os
from pathlib import Path
import pwd
import re
import signal
import socketserver
import sys
from subprocess import SubprocessError
from threading import Event, Lock, Thread
from time import monotonic

from android_details import interface_network
from connection import NetworkError, automatic_apn, check_settings, network_options, route_recovery
from uplink_health import SilentRecovery
from direct_client import WDM, SERIAL, ROOT
from direct_fibocom import Fibocom, serial_interface, open_port
from direct_radio import Radio, command
from radio_common import RES, sim_brand
from profile_catalog import capabilities, model_alias, profile_key, resolve
from profile_probes import ProfileProbes


class Device:
    lease = None

    def __init__(self, port, fibocom=False):
        if not (SERIAL if fibocom else WDM).fullmatch(port):
            raise NetworkError('Порт не соответствует выбранному способу подключения.')
        self.port = port
        self.node = Path('/dev') / port
        self.path = Path('/sys/class') / ('tty' if fibocom else 'usbmisc') / port / 'device'
        if fibocom:
            data = serial_interface(self.path)
            self.parent = data.parent
            self.protocol = 'fibocom'
        else:
            data = self.path.resolve(strict=True)
            self.parent = data.parent
            driver = (data / 'driver').resolve().name
            self.protocol = {'cdc_mbim': 'mbim', 'qmi_wwan': 'qmi'}.get(driver)
        names = [entry.name for entry in (data / 'net').iterdir()]
        if (not self.protocol or len(names) != 1 or not re.fullmatch('[a-zA-Z0-9_.-]{1,15}', names[0])
                or not self.node.is_char_device() or not (self.parent / 'idProduct').is_file()):
            raise NetworkError('Нужен один поддерживаемый сетевой интерфейс USB-модема.')
        self.nic = names[0]
        self.net = data / 'net' / self.nic
        self.identity = self.fingerprint()
        profile = profile_key(self.parent)
        if not profile or not profile.startswith('usb/'):
            raise NetworkError('Не удалось определить USB-модем.')
        self.profile = profile
        product = self.parent / 'product'
        label = product.read_text().strip() if product.exists() else ''
        self.product = label
        self.label = model_alias(label, profile) or self.protocol.upper()
        self.id = f'direct:{port}:{self.identity[2]}:{self.identity[3]}'

    def fingerprint(self):
        return (self.path.resolve(strict=True), self.node.stat().st_ino,
                int((self.parent / 'devnum').read_text()), int((self.net / 'ifindex').read_text()))

    def check(self):
        if self.fingerprint() != self.identity:
            raise OSError('USB-модем сменился.')

    def format(self):
        raw = self.net / 'qmi/raw_ip'
        return 'raw-ip' if raw.is_file() and raw.read_text().strip().upper() == 'Y' else '802-3'

    def idle_modem(self, manager):
        from modem import MODEM, SIM_MISSING, bearer_properties
        self.available()
        objects = manager.objects()
        matches = [(path, obj[MODEM]) for path, obj in objects.items() if MODEM in obj
                   and obj[MODEM].get('PrimaryPort') == self.port]
        if len(matches) != 1:
            raise NetworkError('ModemManager не нашёл выбранный порт.')
        path, item = matches[0]
        ports = dict(item.get('Ports', []))
        if (not item.get('Device') or str(self.parent) not in (item.get('Physdev'), item['Device'])
                or ports.get(self.port) != {'qmi': 6, 'mbim': 7}.get(self.protocol)
                or ports.get(self.nic) != 2 or self.protocol not in ('qmi', 'mbim')):
            raise NetworkError('Не удалось подтвердить USB-порты модема.')
        if resolve(getattr(self, 'profile', None), item.get('Model'), item.get('Revision'),
                   proto=self.protocol, owner='direct', product=getattr(self, 'product', '')).get('mm_only') == '1':
            raise NetworkError('Этот режим модема требует ModemManager.')
        if item.get('StateFailedReason') == SIM_MISSING:
            raise NetworkError('Модем не обнаружил SIM-карту.')
        if item.get('State') == 2:
            raise NetworkError('Разблокируйте SIM-карту перед подключением.')
        if item.get('State') not in (6, 7, 8) or 'Bearers' not in item or any(
                bearer_properties(manager, objects, b).get('Connected') is not False
                for b in item['Bearers']):
            raise NetworkError('Модем занят или ещё не готов.')
        return path, item['Device']

    @contextmanager
    def borrow(self, check=False):
        from gi.repository import GLib
        from modem import ModemLease, ModemManager
        manager = ModemManager()
        try:
            path, device = self.idle_modem(manager)
            if not check:
                self.check()
                self.lease = ModemLease(manager, path, device)
        except (ValueError, GLib.Error) as exc:
            raise NetworkError('ModemManager не передал выбранный модем.') from exc
        try:
            if not check:
                self.reserve()
            yield
        finally:
            if self.lease:
                self.lease.close()
                self.lease = None

    def reserve(self):
        if resolve(getattr(self, 'profile', None), proto=self.protocol, owner='direct',
                   product=getattr(self, 'product', '')).get('mm_only') == '1':
            raise NetworkError('Этот режим модема требует ModemManager.')
        # A persistent exclusion or an explicit temporary per-device lease
        # prevents MM clients from re-activating an owner on demand.
        if (Path('/usr/share/dbus-1/system-services/org.freedesktop.ModemManager1.service').exists()
                or any(Path(p).is_file() for p in ('/usr/sbin/ModemManager', '/usr/bin/ModemManager'))):
            if self.lease:
                if not self.lease.active():
                    raise NetworkError('ModemManager вернул себе управление модемом.')
            elif 'ID_MM_DEVICE_IGNORE=1' not in command(
                    'udevadm', 'info', '-q', 'property', '-p', str(self.parent)).splitlines():
                raise NetworkError('Модем не исключён из ModemManager. Используйте обычное подключение.')
            from gi.repository import GLib
            from modem import MODEM, ModemManager
            owner = ModemManager()
            try:
                items = owner.objects()
            except GLib.Error as exc:
                raise NetworkError('Не удалось проверить владельца USB-порта.') from exc
            for interfaces in items.values():
                item = interfaces.get(MODEM, {})
                ports = {name for name, kind in item.get('Ports', [])}
                if (self.port in ports or self.nic in ports or self.port == item.get('PrimaryPort')
                        or str(self.parent) in (item.get('Physdev'), item.get('Device'))):
                    raise NetworkError('Модем уже занят ModemManager.')
        if Path('/run/NetworkManager/NetworkManager.pid').exists():
            # NM may not export a WWAN netdev at all once MM has released it.
            rows = command('nmcli', '-t', '-f', 'DEVICE,STATE', 'device', 'status')
            if any(row.startswith(self.nic + ':') and row != self.nic + ':unmanaged'
                   for row in rows.splitlines()):
                raise NetworkError('Сетевым интерфейсом управляет NetworkManager.')
        self.available()

    def available(self):
        self.check()
        if int((self.net / 'flags').read_text(), 0) & 1 or (self.net / 'master').exists():
            raise NetworkError('Сетевой интерфейс занят.')
        if command('ip', '-o', 'address', 'show', 'dev', self.nic, 'scope', 'global').strip():
            raise NetworkError('На интерфейсе уже есть IP-адрес.')
        if command('ip', '-4', 'route', 'show', 'dev', self.nic).strip():
            raise NetworkError('У интерфейса уже есть маршруты.')

    def snapshot(self):
        key = self.profile[4:]
        return dict(id=self.id, transport='direct', control=self.protocol, name=self.label,
                    primary_port=self.port, ports=[self.port], bus_path=self.parent.name,
                    capabilities=['sms_read'] if self.protocol in ('qmi','mbim') else [],
                    details=dict(profile=self.profile, usb_id=key[:4] + ':' + key[4:]),
                    statistics_id='direct:' + self.parent.name + ':' + key)


class Link:
    """Only add a mobile route. Never flush addresses or replace another default."""
    def __init__(self, device, execute=command, *, use_dns=True):
        self.device = device
        self.execute = execute
        self.use_dns = use_dns
        self.undo = []
        self.started = None

    def apply(self, setup, rollback):
        self.device.check()
        self.execute(*setup)
        self.undo.append(rollback)

    def start(self, cfg, metric, ipv6=None):
        address, gateway, dns = cfg
        nic = self.device.nic
        route = ('default',) + (('via', gateway) if gateway else ()) + ('dev', nic, 'metric', str(metric))
        if gateway:
            route += ('onlink',)
        self.device.available()
        self.apply(('ip', 'link', 'set', 'dev', nic, 'up'), ('ip', 'link', 'set', 'dev', nic, 'down'))
        self.apply(('ip', 'address', 'add', address, 'dev', nic),
                   ('ip', 'address', 'del', address, 'dev', nic))
        self.apply(('ip', '-4', 'route', 'add', *route), ('ip', '-4', 'route', 'del', *route))
        self.started = monotonic()
        warning = ''
        if ipv6:
            try:
                self.add_ipv6(ipv6, metric)
                dns = [*dns, *ipv6[2]]
            except NetworkError:
                # IPv6 is optional. Do not retry the active IPv4 session.
                warning = 'IPv4 подключён. Не удалось настроить IPv6 на интерфейсе.'
        if dns and self.use_dns:
            try:
                self.apply(('resolvectl', 'dns', nic, *dns), ('resolvectl', 'revert', nic))
            except NetworkError:
                return 'Адрес получен, но не удалось применить DNS через systemd-resolved.'
        return warning

    def add_ipv6(self, cfg, metric):
        from ipaddress import IPv6Interface
        address, gateway, _ = cfg
        nic = self.device.nic
        # A link-local IID alone must not be used as a routable address.
        # Let the kernel accept router advertisements on this link.
        local = IPv6Interface(address).ip.is_link_local
        before = len(self.undo)
        try:
            self.apply(('ip', '-6', 'address', 'add', address, 'dev', nic),
                       ('ip', '-6', 'address', 'del', address, 'dev', nic))
            if not local:
                route = ('default',) + (('via', gateway) if gateway else ()) + ('dev', nic, 'metric', str(metric))
                if gateway:
                    route += ('onlink',)
                self.apply(('ip', '-6', 'route', 'add', *route), ('ip', '-6', 'route', 'del', *route))
        except NetworkError:
            self.rollback(before)
            raise

    def stop(self):
        self.rollback(0)
        self.started = None

    def rollback(self, before):
        while len(self.undo) > before:
            self.device.check()
            rollback = self.undo.pop()
            try:
                if rollback[-1] == 'down' and self.execute(
                        'ip', '-o', 'address', 'show', 'dev', self.device.nic, 'scope', 'global').strip():
                    continue
                self.execute(*rollback)
            except NetworkError:
                # The kernel can already have removed a dependent address/route.
                continue


class Owner:
    """Serialize radio actions and recovery while serving cached status independently."""
    def __init__(self, device, radio=None, *, use_dns=True, save=None):
        self.device = device
        self.save = save
        self.radio = radio or Radio(device)
        self.link = Link(device, use_dns=use_dns)
        self.probes = ProfileProbes()
        self.lock = Lock()
        self.radio_lock = Lock()
        self.band_cache = None
        self.wake = Event()
        self.sample = self.pending = None
        self.enabled = False
        self.radio_checked = False
        self.apn = self.error = self.warning = ''
        self.metric = 700
        self.options = dict(ip_type='ipv4', use_dns=use_dns, allow_roaming=False)
        self.ipv6_retries = []
        self.primary_dns = []
        self.recovery = SilentRecovery()
        self.retry_at = self.misses = 0
        self.last_dial = None
        self.missing_since = None

    def request(self, action, ident, args):
        if action in ('ussd.start', 'ussd.reply', 'ussd.cancel'):
            return self.ussd(action, ident, args)
        if action == 'cell':
            return self.cell(ident, args)
        if action == 'inbox':
            return self.inbox(ident, args)
        if action in ('bands', 'refreshbands', 'setall', 'setmode'):
            return self.bands(action, ident, args)
        with self.lock:
            if not self.sample or (ident is not None and ident != self.device.id):
                raise NetworkError('Модем сменился. Обновите страницу.')
            age = monotonic() - self.sample['at']
            state = self.sample['direct']
            if action == 'status':
                if age > (100 if state['busy'] else 30):
                    raise NetworkError('Состояние модема устарело.')
                return self.sample
            if (ident != self.device.id or state['busy'] or state['external'] or age > 30
                    or not isinstance(args, list)):
                raise NetworkError('Порт занят или устройство сменилось.')
            if action == 'connect' and not self.enabled and len(args) in (2, 5) and isinstance(args[1], str):
                if not re.fullmatch('[0-9]{1,5}', args[1]):
                    raise NetworkError('Некорректная метрика.')
                metric = int(args[1])
                opts = network_options(args[2:], self.device.protocol == 'mbim') if len(args) == 5 else self.options
                requested = True, check_settings(args[0], metric), metric, opts
            elif action == 'disconnect' and self.enabled and not args:
                requested = False, self.apn, self.metric, self.options
            else:
                raise NetworkError('Операция недоступна.')
            if self.save:
                self.save(*requested)
            self.pending = requested
            self.sample = dict(self.sample, direct=dict(state, busy=True))
            self.wake.set()
            return dict(pending=True)

    def ussd(self, action, ident, args):
        from sms_common import owner_key
        from direct_ussd import exchange
        with self.radio_lock:
            row = self.request('status', ident, [])
            device = self.device
            if (ident != device.id or row['direct']['busy'] or row['direct']['external']
                    or device.protocol != 'mbim' or 'ussd' not in row['capabilities']
                    or row.get('sim_state') != 'ready' or not isinstance(args, list)
                    or len(args) != 2 or args[0] != owner_key(row)):
                raise NetworkError('Не удалось подтвердить модем и SIM для USSD.')
            device.check()
            if getattr(device, 'lease', None) and not device.lease.active():
                raise NetworkError('Управление вернулось к ModemManager.')
            result = exchange('/dev/' + device.port, action, args[1])
            device.check()
            return result

    def inbox(self, ident, args):
        from sms_common import owner_key
        with self.radio_lock:
            row = self.request('status', ident, [])
            device = self.device
            if (ident != device.id or row['direct']['busy'] or row['direct']['external']
                    or row.get('sim_state') != 'ready' or device.protocol not in ('mbim', 'qmi')
                    or args != [owner_key(row)]):
                raise NetworkError('Не удалось подтвердить активную SIM.')
            device.check()
            if device.lease and not device.lease.active():
                raise NetworkError('Управление вернулось к ModemManager.')
            mode = device.protocol
            if mode == 'mbim' and capabilities(device.profile).get('PROFILE_MBIM_NAS'):
                mode = 'mbim-qmi'
            rows = json.loads(command(sys.executable, '-EsB', str(Path(__file__).with_name('direct_sms.py')),
                                      '/dev/' + device.port, mode, timeout=15))
            device.check()
            return {'messages': rows}

    def band_access(self, row):
        device = self.device
        key = getattr(device, 'profile', None)
        info = row.get('details', {})
        policy = resolve(key, info.get('reported_model') or row.get('name'), info.get('firmware'),
                         proto=device.protocol, owner='direct', product=getattr(device, 'product', ''))
        if policy.get('mm_only') == '1':
            return 'off'
        if device.protocol != 'qmi' and not (device.protocol == 'mbim' and policy.get('PROFILE_MBIM_NAS') == '1'):
            return 'off'
        return policy.get('nas_access', policy.get('band_access', 'write'))

    def cell(self, ident, args):
        """Keep all serial I/O in the existing owner. No raw AT socket."""
        from profile_bands import cell_call
        if not isinstance(args, list) or len(args) != 2 or not all(isinstance(v, str) for v in args):
            raise ValueError('Invalid cell operation')
        with self.radio_lock:
            with self.lock:
                row = self.sample
                if (not row or ident != self.device.id or not row.get('direct_cell')
                        or row['direct']['busy'] or row['direct']['external']
                        or row.get('sim_state') != 'ready' or monotonic() - row['at'] > 30):
                    raise NetworkError('Порт занят или устройство сменилось.')
            self.device.check()
            if self.device.lease and not self.device.lease.active():
                raise NetworkError('Управление вернулось к ModemManager.')

            def send(command):
                self.device.check()
                value = self.radio.query(command)
                return 'ERROR' if value is None else value or 'OK'

            try:
                return cell_call(row, args[0], send, expected=args[1])
            finally:
                if args[0] != 'get':
                    self.wake.set()

    def bands(self, action, ident, args):
        if not isinstance(args, list) or not all(isinstance(s, str) and '\0' not in s for s in args):
            raise NetworkError('Некорректные параметры диапазонов.')
        if action in ('bands', 'refreshbands') and args:
            raise NetworkError('Некорректный запрос диапазонов.')
        with self.radio_lock:
            device = self.device
            with self.lock:
                row = self.sample
                if (not row or ident != device.id or row['direct']['busy'] or row['direct']['external']
                        or monotonic() - row['at'] > 30 or not row.get('direct_bands')):
                    raise NetworkError('Порт занят или устройство сменилось.')
            device.check()
            if device.lease and not device.lease.active():
                raise NetworkError('Управление вернулось к ModemManager.')
            access = self.band_access(row)
            if access == 'off' or (access != 'write' and action not in ('bands', 'refreshbands')):
                raise NetworkError('В текущем режиме изменение диапазонов недоступно.')
            if action == 'bands' and self.band_cache and self.band_cache[0] > monotonic():
                return self.band_cache[1]
            if not self.radio.owned and self.radio.state() is not False:
                raise NetworkError('Не удалось подтвердить, что порт свободен.')
            self.band_cache = None
            task = 'read' if action in ('bands', 'refreshbands') else action
            view = json.loads(command(sys.executable, '-EsB', str(Path(__file__).with_name('direct_bands.py')),
                                      '/dev/' + device.port, device.protocol, task, *args, timeout=12))
            device.check()
            if access == 'read':
                view.update(readonly=1, modes=[])
            self.band_cache = monotonic() + 45, view
            if task != 'read':
                self.wake.set()
            return view

    def publish(self, row, busy=False, external=False):
        with self.lock:
            state = dict(enabled=self.enabled, automatic=True, apn=self.apn, metric=self.metric,
                         suggested=automatic_apn(row), busy=busy or self.pending is not None,
                         external=external, error=self.error or self.warning, direct=True, managed=bool(self.save))
            state["recovery"] = self.recovery.snapshot()
            if busy and row.get('state') == 'connecting':
                self.last_dial = monotonic()
            if self.last_dial is not None and not external:
                state["last_dial"] = self.last_dial
                if self.enabled and self.error and self.retry_at:
                    state["next_dial"] = self.retry_at
            state.update(self.options, ip_types=['ipv4', 'ipv4v6'] if self.device.protocol == 'mbim' else ['ipv4'])
            if row.get('ip_status') and not state['error']:
                state['notice'] = 'Подключён IPv4. Глобальный адрес IPv6 пока не получен.'
            can_select = self.band_access(row) != 'off'
            self.sample = dict(row, at=monotonic(), direct=state, direct_bands=can_select and not external)
            if isinstance(self.radio, Fibocom) and not external and row.get('sim_state') == 'ready':
                self.sample['direct_cell'] = True

    def stop(self, lost=False):
        self.probes.reset_proxy()
        self.recovery.suspend()
        self.ipv6_retries.clear()
        self.primary_dns = []
        self.link.stop()
        self.warning = ''
        self.radio.stop(lost)
        self.missing_since = None
        self.misses = 0

    def tick(self):
        self.device.check()
        with self.lock:
            if self.pending:
                self.recovery.suspend()
                self.recovery = SilentRecovery()
                self.enabled, self.apn, self.metric, self.options = self.pending
                self.pending = None
                self.retry_at = 0
                self.last_dial = None
                self.error = ''
        if not self.enabled and (self.radio.owned or self.radio.cid):
            self.stop()
        if self.enabled and not self.radio.owned and not self.radio_checked:
            self.radio_checked = True
            profile = getattr(self.device, 'profile', '')
            helper = RES / 'fcc-unlock.sh'
            if (profile and resolve(profile).get('fcc') == 'foxconn'
                    and self.device.protocol in ('mbim', 'qmi') and helper.is_file()):
                self.device.check()
                try:
                    command(str(helper), 'direct', self.device.port, str(self.device.identity[2]),
                            profile, timeout=32)
                except NetworkError:
                    # Optional recovery must not prevent normal registration.
                    pass
                self.device.check()
        row = self.device.snapshot()
        reading = self.radio.read()
        row.setdefault('details', {}).update(reading.pop('details', {}))
        row.update(reading)
        if self.apn and self.radio.owned and row.get('sim_state') == 'ready' and not row.get('roaming'):
            identity = row['details'].get('identity') or {}
            code, brand = sim_brand(identity.get('imsi'), row.get('home_plmn'), apn=self.apn)
            if brand:
                row.update(operator=brand, sim_operator_code=code)
        if row.get('control') == 'mbim' and row.get('sim_state') == 'ready' and isinstance(self.radio, Radio):
            row['mbim_ussd'] = self.radio.has_ussd()
            if row['mbim_ussd']:
                row['capabilities'].append('ussd')
        if not self.radio.owned and row['state'] != 'registered':
            self.publish(row)
            return
        status = self.radio.state()
        if self.radio.owned:
            # Unknown or in-progress replies must not trigger a disconnect.
            self.misses = self.misses + 1 if status is False else 0
            route = ''
            if status is True:
                route = command('ip', '-4', 'route', 'show', 'default', 'dev', self.device.nic)
                if not route.strip() and self.options['ip_type'] == 'ipv4v6':
                    route = command('ip', '-6', 'route', 'show', 'default', 'dev', self.device.nic)
            self.missing_since, recover = route_recovery(
                self.missing_since, status is True and not route.strip(), monotonic())
            # Keep route-loss and confirmed WDS disconnect recovery independent.
            # A bearer established by another program stays under its control.
            if status is not True or not route.strip() or not self.enabled:
                self.recovery.suspend()
            elif self.device.protocol in ('qmi', 'mbim'):
                families = (4, 6) if self.options['ip_type'] == 'ipv4v6' else (4,)
                if (self.recovery.check(self.device.nic, families, backup=None)
                        and self.radio.state() is True and not self.pending):
                    self.device.check()
                    self.stop()
                    self.publish(row)
                    return
            if self.misses >= 2:
                self.stop(lost=True)
            elif recover:
                self.stop()
                self.publish(row)
                return
            else:
                self.connected(row)
                return
        if status is not False:
            if status is True:
                # Another owner established a connection while we were waiting.
                self.enabled = False
            self.publish(row, external=True)
            return
        if not self.enabled or monotonic() < self.retry_at or row['state'] != 'registered':
            self.publish(row)
            return
        apn = self.apn or automatic_apn(row)
        if (row.get('roaming') and not self.options['allow_roaming']) or not apn:
            self.error = 'Укажите APN.' if not apn else 'Проверьте роуминг.'
            self.enabled = False
            self.publish(row)
            return
        self.device.available()
        self.error = ''
        self.publish(dict(row, state='connecting'), busy=True)
        try:
            apn = check_settings(apn, self.metric)
            dual = self.options['ip_type'] == 'ipv4v6'
            try:
                cfg = self.radio.start(apn, 'ipv4v6') if dual else self.radio.start(apn)
            except NetworkError:
                # Retry only on confirmed rejection. Never stop an unknown or
                # activating session to force a change of requested IP family.
                if not dual or self.radio.owned or self.radio.state() is not False:
                    raise
                cfg = self.radio.start(apn)
                dual = False
            self.link.use_dns = self.options['use_dns']
            self.warning = self.link.start(cfg, self.metric, self.radio.ipv6 if dual else None)
            self.primary_dns = list(cfg[2])
            if dual and self.radio.ipv6 is None:
                self.ipv6_retries = [monotonic() + sec for sec in (5, 15, 30)]
        except NetworkError:
            self.retry_at = monotonic() + 60
            self.stop()
            raise
        self.connected(row)

    def connected(self, row):
        link = interface_network(self.device.nic)
        self.error = ''
        if link and self.link.started is not None:
            if link.get('ipv6'):
                self.ipv6_retries.clear()
            elif self.ipv6_retries and monotonic() >= self.ipv6_retries[0]:
                # Many networks report the prefix after the IPv4 leg is up.
                from direct_radio import mbim_ipv6
                self.ipv6_retries.pop(0)
                try:
                    extra = mbim_ipv6(self.radio.cli('--query-ip-configuration=0'))
                    if extra:
                        self.link.add_ipv6(extra, self.metric)
                        self.ipv6_retries.clear()
                        if self.link.use_dns and extra[2]:
                            nic = self.device.nic
                            self.link.apply(('resolvectl', 'dns', nic, *self.primary_dns, *extra[2]),
                                            ('resolvectl', 'revert', nic))
                except NetworkError:
                    pass
            link['seconds'] = int(monotonic() - self.link.started)
            row.update(connection=link, state='connected')
            if self.options['ip_type'] == 'ipv4v6' and not link.get('ipv6') and not self.warning:
                row['ip_status'] = 'connected-v4-only'
            if self.device.protocol == 'mbim':
                self.probes.collect_proxy(row)
        self.publish(row)

    def poll(self):
        try:
            with self.radio_lock:
                self.tick()
        except (NetworkError, SubprocessError, ValueError) as exc:
            self.misses = 0
            self.error = str(exc) if isinstance(exc, NetworkError) else 'Не удалось прочитать состояние модема.'
            # Do not keep refreshing the timestamp of a stale radio snapshot.
            row = self.device.snapshot()
            row.update(metrics=dict(rat=None, values={}), mode=None, signal=None, state='unknown')
            self.publish(row)


class Handler(socketserver.StreamRequestHandler):
    timeout = 1

    def handle(self):
        try:
            action, ident, args = json.loads(self.rfile.readline(512))
            reply = self.server.owner.request(action, ident, args)
        except (ValueError, NetworkError, TypeError) as exc:
            reply = dict(error=str(exc) if isinstance(exc, NetworkError) else 'Некорректный запрос.')
        self.wfile.write(json.dumps(reply, ensure_ascii=False).encode() + b'\n')


def serve(owner, uid, done):
    import socket
    import struct

    class Local(socketserver.ThreadingUnixStreamServer):
        def verify_request(self, request, address):
            peer = request.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
            return struct.unpack('3i', peer)[1] in (0, uid)

        def handle_error(self, request, client_address):
            # A local client may go away while waiting for the result.
            pass

    path = ROOT / (owner.device.port + '.sock')
    path.unlink(missing_ok=True)
    with Local(str(path), Handler) as server:
        server.owner = owner
        path.chmod(0o600)
        os.chown(path, uid, -1)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            while not done.is_set():
                owner.wake.clear()
                owner.poll()
                owner.wake.wait(5)
        finally:
            server.shutdown()
            thread.join()
            path.unlink(missing_ok=True)
            with owner.radio_lock:
                owner.probes.close()
                owner.stop()


def run_owner(device, uid, *, borrow=False, use_dns=True, initial=None, save=None, observe=False):
    ROOT.mkdir(mode=0o755, exist_ok=True)
    if ROOT.is_symlink() or ROOT.stat().st_uid or ROOT.stat().st_mode & 0o022:
        raise NetworkError('Unexpected runtime directory permissions.')
    # A USB modem may have several AT ports controlling one data channel.
    with (ROOT / (device.parent.name + '.lock')).open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if observe:
            from mm_observer import Observer
            run_server(Observer(device), uid)
            return
        if not borrow:
            device.reserve()
        reservation = device.borrow() if borrow else nullcontext()
        serial = open_port(device) if device.protocol == 'fibocom' else nullcontext()
        with reservation, serial as port:
            owner = Owner(device, Fibocom(device, port) if port else None, use_dns=use_dns, save=save)
            if initial:
                owner.enabled, owner.apn, owner.metric, owner.options = initial
            run_server(owner, uid)
    return True


def run_server(owner, uid):
    done = Event()

    def stop(*_):
        done.set()
        owner.wake.set()

    previous = {sig: signal.signal(sig, stop) for sig in (signal.SIGTERM, signal.SIGINT)}
    try:
        serve(owner, uid, done)
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('port', help='Reserved USB port, e.g. cdc-wdm0')
    parser.add_argument('--fibocom', action='store_true', help='Use an explicitly selected FM350 USB AT port')
    parser.add_argument('--user', default='root', help='Local account running Web or GTK')
    parser.add_argument('--check', action='store_true', help='Check device and ownership only')
    parser.add_argument('--borrow', action='store_true', help='Temporarily reserve an idle MBIM/QMI modem from ModemManager')
    parser.add_argument('--no-dns', action='store_true', help='Keep the system resolver configuration unchanged')
    args = parser.parse_args()
    if args.fibocom and args.borrow:
        parser.error('--borrow requires an MBIM or QMI port.')
    try:
        device = Device(args.port, args.fibocom)
        if args.check:
            if args.borrow:
                with device.borrow(check=True):
                    pass
            else:
                device.reserve()
            print(device.protocol, device.nic)
            return
        if os.geteuid() != 0:
            parser.error('The direct link owner requires system privileges.')
        uid = pwd.getpwnam(args.user).pw_uid
        run_owner(device, uid, borrow=args.borrow, use_dns=not args.no_dns)
    except (NetworkError, OSError, KeyError) as exc:
        parser.error(str(exc))


if __name__ == '__main__':
    main()
