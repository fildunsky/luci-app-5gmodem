"""One set of web network tools per Linux host, shared by every modem adapter."""
from collections import deque
import json
import os
from pathlib import Path
import re
from socket import if_nametoindex
from tempfile import NamedTemporaryFile
from threading import Event, Lock, Thread
from time import monotonic

from service_cards import DEFAULT_CARD_BACKGROUND, SERVICES, presets, service_status
from web_net import ipv4
from uplink_health import LinkHistory
from web_probes import (CHOICES as PROBE_CHOICES, ERRORS, COUNTRY, YANDEX, LIMIT, UPLOAD,
                        TRANSFER_SECONDS, FULL_SECONDS, external, ipv6_routes, ping, probes, transfer)

CHOICES = {**PROBE_CHOICES, 'netpri_rank': {'0': 'Нет', '1': 'Номер приоритета', 'icon': 'Значки'}}

BIN = '/usr/share/5gmodem/'
FLAGS = ('widget_services', 'widget_netpri', 'widget_status', 'widget_speedtest', 'extip_enabled',
         'extip_in_netpri', 'align_enabled')
MODES = ('click', '30', '60', '300')


def validate(config):
    if not isinstance(config, dict) or set(config) != set(FLAGS) | set(CHOICES) | {'pings', 'services'}:
        raise ValueError('Unexpected settings')
    if any(config[key] not in ('0', '1') for key in FLAGS):
        raise ValueError('Invalid switch')
    if any(not isinstance(config[k], str) or config[k] not in CHOICES[k] for k in CHOICES):
        raise ValueError('Unknown service')
    services = config['services']
    if (not isinstance(services, list) or not all(isinstance(s, str) and s in SERVICES for s in services)
            or len(services) != len(set(services))):
        raise ValueError('Unknown service')
    pings = config['pings']
    if not isinstance(pings, list) or len(pings) > 10:
        raise ValueError('Too many hosts')
    seen = set()
    for item in pings:
        if not isinstance(item, dict) or set(item) != {'host', 'mode'} or item['mode'] not in MODES:
            raise ValueError('Invalid ping settings')
        host = item['host']
        if not isinstance(host, str) or not re.fullmatch(r'[a-z0-9][a-z0-9.-]{0,251}[a-z0-9]', host):
            raise ValueError('Invalid host')
        if host in seen or '.' not in host or '..' in host:
            raise ValueError('Invalid or duplicate host')
        seen.add(host)
    return config


def _default_routes(interface=None):
    if os.name == 'nt':
        from windows_backend import route_key
        return route_key(interface, '4'), route_key(interface, '6')
    # Ignore counters, which can change between identical probes.
    routes = tuple((*fields[:4], fields[6])
                   for line in Path('/proc/net/route').read_text().splitlines()
                   if len(fields := line.split()) >= 7 and fields[1] == '00000000')
    return routes, ipv6_routes(interface)


class Widgets:
    def __init__(self, path, stick):
        self.path = Path(path)
        self.stick = stick
        self.telemetry = None
        self.lock = Lock()
        self.pending = {}
        self.cache = {}
        self.stop = Event()
        self.result = {'running': 0, 'ok': 0}
        self.speed_run = 0
        self.busy = False
        self.generation = 0
        self.ip_revision = 0
        self.ip_owners = None
        self.ip_epochs = {}
        self.ping_routes = None
        self.ping_epoch = 0
        self.ping_log = deque(maxlen=420)
        self.ping_ui = {}
        self.links = LinkHistory()
        self.link_settings = lambda: {}
        self.order = ''
        defaults = {'align_enabled': '0', 'services': [], 'widget_services': '0',
                    'netpri_rank': DEFAULT_CARD_BACKGROUND, 'speedtest_mode': 'full'}
        self.config = {**{k: '1' for k in FLAGS}, **{k: next(iter(v)) for k, v in CHOICES.items()}, **defaults,
                       'extip_ttl': '300', 'extip_url': YANDEX if stick else COUNTRY,
                       'pings': [{'host': h, 'mode': 'click'} for h in ('github.com', 'google.com', 'yandex.ru')]}
        try:
            saved = json.loads(self.path.read_bytes())
            if isinstance(saved, dict):
                self.config = validate({**defaults, **saved})
        except (OSError, ValueError, TypeError):
            pass

    def settings(self, change=None):
        with self.lock:
            if change is not None:
                # A settings tab opened before an upgrade can still submit the old schema.
                if isinstance(change, dict) and 'speedtest_mode' not in change:
                    change = dict(change, speedtest_mode=self.config['speedtest_mode'])
                config = validate(change)
                self.path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
                with NamedTemporaryFile('w', dir=self.path.parent, delete=False) as tmp:
                    temp = Path(tmp.name)
                    try:
                        json.dump(config, tmp)
                        tmp.close()
                        temp.replace(self.path)
                    finally:
                        temp.unlink(missing_ok=True)
                self.config = config
                self.cache.clear()
                self.generation += 1
                keep = {p['host'] for p in config['pings']} if config['widget_status'] == '1' else set()
                self.ping_log = deque((p for p in self.ping_log if p[0] in keep), maxlen=420)
                self.ping_ui = {h: t for h, t in self.ping_ui.items() if h in keep}
            return dict(config=self.config, choices=CHOICES, stick=self.stick,
                        presets=presets(), services={key: spec[0] for key, spec in SERVICES.items()})

    def merge(self, sections):
        cfg = self.config
        vals = {k: v for k, v in sections.items() if v.get('.type') not in ('pingwidget', 'svcwidget')}
        vals['main'] = {**vals['main'], **{k: v for k, v in cfg.items() if k not in ('pings', 'services')}}
        if self.order:
            vals['main']['widget_order'] = self.order
        for i, item in enumerate(cfg['pings']):
            name = 'web_ping_' + str(i)
            vals[name] = {'.type': 'pingwidget', '.name': name, '.index': len(vals), **item}
        for i, key in enumerate(cfg['services']):
            name = 'web_service_' + str(i)
            vals[name] = {'.type': 'svcwidget', '.name': name, '.index': len(vals), 'service': key}
        return vals

    def _expire_links(self, interfaces):
        # Called under lock. A lookup started before unplug may finish much later.
        self.ip_revision += 1
        for iface in interfaces:
            self.ip_epochs[iface] = self.ip_revision
        for key in list(self.cache):
            if key[0] == 'ip' and key[1] in interfaces:
                del self.cache[key]

    def update_modems(self, modems):
        owners = {}
        for modem in modems:
            iface = (modem.get('connection') or {}).get('interface')
            if not iface:
                continue
            try:
                index = if_nametoindex(iface)
            except OSError:
                index = None
            owners[iface] = (modem['id'], modem.get('statistics_id'), modem.get('bus_path'),
                             index, modem.get('state') == 'connected')
        with self.lock:
            old = self.ip_owners or {}
            changed = {key for key in old.keys() | owners.keys() if old.get(key) != owners.get(key)}
            self.ip_owners = owners
            if changed:
                self._expire_links(changed | {None})
                self.ping_epoch += 1

    def _current(self, key):
        if key[0] == 'ping':
            return key[-1] == self.ping_epoch
        return key[0] != 'ip' or key[-1] == self.ip_epochs.get(key[1], 0)

    def cached(self, key, ttl, function, pending, wait=0):
        with self.lock:
            if not self._current(key):
                return pending
            now = monotonic()
            for entry in list(self.cache):
                if self.cache[entry][0] <= now:
                    del self.cache[entry]
            if key in self.cache:
                return self.cache[key][1]
            if key not in self.pending and len(self.pending) < 6:
                gen = self.generation
                def run():
                    result = {}
                    try:
                        result = function()
                    except ERRORS:
                        pass
                    finally:
                        with self.lock:
                            self.pending.pop(key, None)
                            if self.generation == gen and self._current(key):
                                if key[0] == 'ping' and result:
                                    ms = result.get('ms') if result.get('ok') else -1
                                    if (result.get('ok') in (0, 1) and isinstance(ms, (float, int))
                                            and (ms >= 0 or not result['ok'])):
                                        stamp = int(monotonic())
                                        result = dict(result, sample=stamp)
                                        self.ping_log.append((key[1], stamp, ms))
                                self.cache[key] = monotonic() + (ttl if result else min(60, ttl)), result
                self.pending[key] = Thread(target=run, daemon=True)
                self.pending[key].start()
            worker = self.pending.get(key)
        if wait and worker:
            worker.join(wait)
            with self.lock:
                if key not in self.pending and key in self.cache:
                    return self.cache[key][1]
        return pending

    def location(self, interface=None, *, cached_only=False):
        interface = interface or None
        with self.lock:
            if interface and self.ip_owners is not None and interface not in self.ip_owners:
                return {}
            epoch = self.ip_epochs.get(interface, 0)
            cfg = self.config
        if cfg['extip_enabled'] != '1':
            return {}
        try:
            route, routes6 = _default_routes(interface)
        except OSError:
            return {}
        if os.name == 'nt':
            if not route and not routes6:
                return {}
            addr, addresses6 = '', ()
        else:
            try:
                addr = str(ipv4(interface)) if interface else ''
            except OSError:
                if not routes6:
                    with self.lock:
                        if epoch == self.ip_epochs.get(interface, 0) and any(
                                k[:2] == ('ip', interface) for k in (*self.cache, *self.pending)):
                            self._expire_links({interface, None})
                    return {}
                addr = ''
            try:
                addresses6 = tuple((fields[0], fields[5]) for line in Path('/proc/net/if_inet6').read_text().splitlines()
                                   if len(fields := line.split()) == 6 and fields[3] == '00'
                                   and (not interface or fields[5] == interface)) if routes6 else ()
            except OSError:
                addresses6 = ()
        # Invalidate on a reconnect or a changed default route, even inside the TTL.
        key = ('ip', interface, addr, route, routes6, addresses6, epoch)
        if cached_only:
            with self.lock:
                expires, data = self.cache.get(key, (0, {}))
                return data if expires > monotonic() else {}
        return self.cached(key, int(cfg['extip_ttl']), lambda: external(cfg, interface), {}, wait=1)

    def check(self, host, *, background=False):
        try:
            routes = _default_routes()
        except OSError:
            routes = None
        with self.lock:
            target = next((p for p in self.config['pings'] if p['host'] == host), None)
            if self.config['widget_status'] != '1' or not target:
                raise ValueError('Host not configured')
            if background:
                if target['mode'] == 'click' or self.busy or routes is None:
                    return
                period = max(30, int(target['mode']))
                if monotonic() - self.ping_ui.get(host, -1000) <= period + 5:
                    return
            else:
                self.ping_ui[host] = monotonic()
            signature = (routes, self.ip_epochs.get(None, 0))
            if self.ping_routes != signature:
                self.ping_routes = signature
                self.ping_epoch += 1
            key = ('ping', host, self.ping_epoch)
        def measure():
            result = ping(host)
            # A handover can happen even while no tab is polling the route.
            if routes is not None and _default_routes() != routes:
                return {}
            return result
        result = self.cached(key, 15 if background else 3, measure, {'pending': 1, 'busy': 1})
        if 'sample' in result:
            return dict(result, age=max(0, int(monotonic()) - result['sample']))
        return result

    def background(self, layout):
        """One low-priority pass per server, independent of sessions and modems."""
        cfg = self.config
        targets = [p for p in cfg['pings'] if p['mode'] != 'click'] if cfg['widget_status'] == '1' else []
        if not targets and not self.stick:
            return
        try:
            saved = json.loads(layout.read_bytes())
        except (OSError, ValueError):
            return
        if not isinstance(saved, dict) or not any(
                re.search(r'[:,](?:timeline|checks)=[1-9]', str(saved.get(k, '')))
                for k in ('pro', 'simple', 'phonepro', 'phonesimple')):
            return
        if self.stick:
            self.links.sample([])
        with self.lock:
            if self.busy:
                return
            now = monotonic()
            last = {host: stamp for host, stamp, _ in self.ping_log}
            inflight = {key[1] for key in self.pending if key[0] == 'ping'}
            due = [p['host'] for p in targets if p['host'] not in inflight
                   and now - max(last.get(p['host'], -1000), self.ping_ui.get(p['host'], -1000) + 5)
                   >= max(30, int(p['mode']))]
        for host in sorted(due, key=lambda h: last.get(h, -1000))[:max(0, 3-len(inflight))]:
            self.check(host, background=True)

    def connections(self):
        main = self.link_settings()
        links = self.links.snapshot(main.get('desktop_hidden', [])) if main.get('show_stats') != '0' else None
        with self.lock:
            now = int(monotonic())
            while self.ping_log and self.ping_log[0][1] <= now - 600:
                self.ping_log.popleft()
            pings = [p for p in self.ping_log if 0 <= now - p[1] < 600]
        return dict(now=now, links=links, pings=pings)

    def speed(self, action):
        with self.lock:
            if action == 'stop':
                self.stop.set()
                return ''
            if action == 'status':
                return self.result.copy()
            if action != 'start' or self.config['widget_speedtest'] != '1':
                raise ValueError('Speed test unavailable')
            if not self.busy:
                self.busy = True
                self.stop.clear()
                self.speed_run += 1
                cfg = self.config.copy()
                seconds = TRANSFER_SECONDS if cfg['speedtest_mode'] == 'quick' else FULL_SECONDS
                self.result = dict(running=1, phase='down', secs=seconds)
                Thread(target=self.measure, args=(cfg,), daemon=True).start()
            return ''

    def measure(self, cfg):
        full = cfg.get('speedtest_mode') != 'quick'
        seconds = FULL_SECONDS if full else TRANSFER_SECONDS
        urls = [cfg['speedtest_url'], cfg['speedtest_up_url']]
        label = 'Internetometer' if urls[0] == 'internetometer' else CHOICES['speedtest_url'][urls[0]]
        values = {}
        try:
            self.location()
            if 'internetometer' in urls:
                try:
                    node = probes()
                except ERRORS:
                    node = ('', '')
                urls = [node[i] if value == 'internetometer' else value for i, value in enumerate(urls)]
            for phase, url in zip(('down', 'up'), urls):
                if self.stop.is_set():
                    break
                with self.lock:
                    self.result = dict(running=1, phase=phase, service=label, secs=seconds, **values)
                limit = UPLOAD if phase == 'up' else LIMIT
                def update(size, elapsed):
                    if elapsed > 0:
                        with self.lock:
                            self.result['live_' + phase] = round(size*8/elapsed/1e6, 1)
                            self.result['elapsed'] = round(elapsed, 2)
                            if not full:
                                self.result['byte_percent'] = round(100 * size / limit, 1)
                try:
                    value = transfer(url, phase == 'up', self.stop, update, full=full)
                except ERRORS:
                    value = None
                values[phase + '_mbps'] = value
                if phase == 'up' and value is None:
                    values['up_error'] = 'unavailable'
        finally:
            ext = self.location()
            with self.lock:
                # A fast run can finish between two polls, even with identical rates.
                measured = any(values.get(k) is not None for k in ('down_mbps', 'up_mbps'))
                self.result = dict(running=0, ok=int(measured), run=self.speed_run,
                                   service=label, pub_ip=ext.get('ip', ''), cc=ext.get('cc', ''), **values)
                if self.stop.is_set():
                    self.result = {'running': 0, 'cancelled': 1}
                self.busy = False


class Dashboard:
    """Attach machine-wide measurements without granting access to another host."""
    def __init__(self, adapter, widgets):
        self.inner = adapter
        self.widgets = widgets
        self.interfaces = set()

    def __getattr__(self, key):
        return getattr(self.inner, key)

    def uci(self, method, params):
        row = self.inner.uci(method, params)
        if method == 'get' and params.get('config') == '5gmodem' and 'main' in row.get('values', {}):
            return {'values': self.widgets.merge(row['values'])}
        return row

    def exec(self, command, args, overrides=None):
        args = args or []
        verb = args[0] if args else ''
        if command == BIN + 'stats.sh' and args == ['connections']:
            return self.widgets.connections()
        if command == BIN + 'collect.sh' and args[:2] == ['linux', 'report']:
            cfg = self.widgets.config
            settings = dict(show_netpri=cfg['widget_netpri'] == '1', show_ping=cfg['widget_status'] == '1',
                            external_ip=cfg['extip_enabled'] == '1')
            if self.widgets.telemetry:
                tele = self.widgets.telemetry.config
                settings.update(telemetry=tele['enabled'], **{key: tele[key] for key in
                                ('mqtt', 'http', 'publish_gps', 'publish_ip', 'publish_phone')})
            overrides = dict(overrides or {}, report_settings=settings)
        if command == BIN + 'netpri.sh' and verb == 'svcall':
            cfg = self.widgets.config
            return service_status(args[1], cfg['services'] if cfg['widget_services'] == '1' else [])
        if command == BIN + 'netpri.sh' and verb == 'ping' and len(args) == 2:
            return self.widgets.check(args[1])
        if command == BIN + 'netpri.sh' and verb == 'worder':
            order = ' '.join(args[1:])
            if re.fullmatch(r'[a-z0-9_ :.\-]{0,512}', order):
                self.widgets.order = order
            return ''
        if command == BIN + 'speedtest.sh':
            return self.widgets.speed(verb)
        if command == BIN + 'extip.sh':
            iface = args[1] if len(args) > 1 else None
            if verb == 'get' and (not iface or iface in self.interfaces):
                if self.widgets.config['extip_enabled'] != '1':
                    return {}
                if iface and hasattr(self.inner, 'peer_location'):
                    remote = self.inner.peer_location(iface)
                    if remote is not None:
                        return remote
                return self.widgets.location(iface)
            return {}
        row = self.inner.exec(command, args, overrides)
        if command == BIN + 'stats.sh' and verb == 'reset':
            with self.widgets.lock:
                self.widgets.ping_log.clear()
                self.widgets.ping_epoch += 1
        if self.widgets.stick and command == BIN + '5gmodem.sh' and verb == 'cached':
            self.widgets.stick_sample = (row, monotonic())
        if self.widgets.stick and command == BIN + 'gps.sh' and verb in ('status', 'off'):
            self.widgets.stick_gps = (row, monotonic())
        if command == BIN + '5gmodem.sh' and isinstance(row, dict):
            if row.get('iface'):
                self.interfaces.add(row['iface'])
            if self.widgets.ip_owners is not None and verb in ('peek', 'cached'):
                row = dict(row, ip_revision=self.widgets.ip_revision)
        return row
