"""Publish only the active modem's recent, explicitly allowed fields."""
from importlib.util import find_spec
from ipaddress import ip_address
import json
from math import isfinite
import os
from pathlib import Path
import re
import socket
from threading import Lock, Thread
from time import monotonic

from telemetry import HTTP_PATH, Telemetry, write_json

DEFAULTS = dict(enabled=True, http=False, publish_ip=False, publish_phone=False, publish_gps=False,
                mqtt=False, mqtt_host='', mqtt_port=1883, mqtt_user='', mqtt_pass='', name='', mqtt_topic='')
SENSORS = {'sig': ('Signal', '%'), 'oper': ('Operator', ''), 'mode': ('Network mode', ''),
           'band': ('Band', ''), 'rsrp': ('RSRP', 'dBm'), 'rsrq': ('RSRQ', 'dB'), 'sinr': ('SINR', 'dB'),
           'temp': ('Modem temperature', '°C'), 'rx': ('Download rate', 'B/s'), 'tx': ('Upload rate', 'B/s')}


def validate(config):
    if config.keys() != DEFAULTS.keys():
        raise ValueError('Invalid fields')
    for k, v in config.items():
        if type(v) is not type(DEFAULTS[k]):
            raise ValueError('Invalid type')
        if isinstance(v, str) and (len(v) > 256 or not v.isprintable()):
            raise ValueError('Invalid value')
    if (not 1 <= config['mqtt_port'] <= 65535
            or not re.fullmatch(r'[A-Za-z0-9._:-]*', config['mqtt_host'])
            or re.search('[+#]', config['mqtt_topic'] + config['name'])
            or (config['mqtt'] and not config['mqtt_host'])):
        raise ValueError('Invalid broker')
    return config


def optional(values, config, modem, location, gps):
    details = modem.get('details') or {}
    row = modem.get('luci') or {}
    if config['publish_phone'] and modem.get('sim_state') not in ('absent', 'locked'):
        phone = ((details.get('identity') or {}).get('phone') or details.get('phone')
                 or modem.get('phone') or row.get('phone'))
        if isinstance(phone, str) and re.fullmatch(r'\+?[0-9]{3,20}', phone):
            values['phone'] = phone
    if config['publish_ip'] and modem.get('state') == 'connected':
        link = modem.get('connection') or {}
        for field, raw in [('wan_ip', link.get('ipv4')), ('ext_ip', location.get('ip')),
                           ('ext_ip6', location.get('ip6'))]:
            try:
                addr = ip_address(str(raw).split('/')[0])
                if not addr.is_unspecified and not addr.is_loopback and not addr.is_link_local:
                    values[field] = str(addr)
            except ValueError:
                pass
    if config['publish_gps'] and gps.get('supported'):
        values['gps_fix'] = 0
        fix = gps.get('fix')
        coords = {}
        for key in ('lat', 'lon', 'alt', 'speed', 'course', 'hdop', 'sats'):
            v = gps.get(key)
            if type(v) in (float, int) and isfinite(v):
                coords['gps_' + key] = v
        if (fix in (2, 3) and abs(coords.get('gps_lat', 91)) <= 90
                and abs(coords.get('gps_lon', 181)) <= 180):
            values.update(coords, gps_fix=fix)


def mqtt_messages(config, values, discover):
    name = config['name'] or socket.gethostname()
    prefix = config['mqtt_topic'] or '5gmodem/' + name
    result = []
    if discover:
        key = re.sub('[^A-Za-z0-9_-]', '_', name)
        for k, (title, unit) in SENSORS.items():
            entry = dict(name=title, unique_id=name + '_' + k, state_topic=prefix + '/state',
                         availability_topic=prefix + '/available', value_template='{{ value_json.' + k + ' }}',
                         device=dict(identifiers=[name], name=name, model='5gmodem Web'))
            if unit:
                entry['unit_of_measurement'] = unit
            result.append((f'homeassistant/sensor/{key}_{k}/config', json.dumps(entry), 1, True))
    result.append((prefix + '/state', json.dumps(values), 1, False))
    result.append((prefix + '/available', 'online' if values else 'offline', 1, False))
    return result


def send(config, values, discover):
    from paho.mqtt.publish import multiple
    auth = dict(username=config['mqtt_user'], password=config['mqtt_pass']) if config['mqtt_user'] else None
    multiple(mqtt_messages(config, values, discover), hostname=config['mqtt_host'],
             port=config['mqtt_port'], auth=auth, keepalive=15)


class WebTelemetry:
    def __init__(self, directory, runtime=None):
        self.lock = Lock()
        self.path = Path(directory) / 'telemetry.json'
        try:
            self.config = validate(json.loads(self.path.read_text()))
        except FileNotFoundError:
            self.config = DEFAULTS.copy()
        except (ValueError, AttributeError, OSError):
            self.config = dict(DEFAULTS, enabled=False)
        if runtime is None and os.name == 'nt':
            runtime = Path(directory) / 'runtime'
        if runtime is None:
            runtime = os.getenv('RUNTIME_DIRECTORY') or os.getenv('XDG_RUNTIME_DIR')
            if runtime:
                runtime = Path(runtime) / '5gmodem-web'
            else:
                runtime = Path('/run/5gmodem-web' if os.geteuid() == 0 else f'/tmp/5gmodem-web-{os.geteuid()}')
        self.tele = Telemetry(Path(runtime) / 'tele.json')
        self.values = {}
        self.updated = 0
        self.issue = False
        self.sending = False
        self.mqtt_status = ''
        try:
            self.available = find_spec('paho.mqtt.publish') is not None
        except ModuleNotFoundError:
            self.available = False

    def settings(self, change=None):
        with self.lock:
            if change is not None:
                if not isinstance(change, dict):
                    raise ValueError('Invalid telemetry options')
                cfg = validate({**self.config, **change})
                if cfg['mqtt'] and not self.available and not self.config['mqtt']:
                    raise ValueError('Missing MQTT client')
                if (cfg['mqtt_host'], cfg['mqtt_port'], cfg['mqtt_user']) != (
                        self.config['mqtt_host'], self.config['mqtt_port'], self.config['mqtt_user']):
                    cfg['mqtt_pass'] = change.get('mqtt_pass', '')
                write_json(self.path, cfg, 0o600)
                self.config = cfg
                self.values = {}
                self.mqtt_status = ''
            return dict(config={k: v for k, v in self.config.items() if k != 'mqtt_pass'},
                        password=bool(self.config['mqtt_pass']), path=str(self.tele.path), http_path=HTTP_PATH,
                        mqtt_available=self.available, mqtt_status=self.mqtt_status, file_error=self.issue)

    def publish(self, modem, location=None, gps=None, discover=False, scheduled=True):
        with self.lock:
            cfg = self.config
            if discover and not (cfg['enabled'] and cfg['mqtt'] and self.available and not self.sending):
                raise ValueError('Discovery not ready')
            path = self.tele.path
            self.values = {}
            self.issue = False
            try:
                if not cfg['enabled']:
                    self.tele.previous = None
                    if path.parent.is_symlink() or (path.parent.exists() and (os.name != 'nt' and path.parent.stat().st_uid != os.geteuid())):
                        raise PermissionError()
                    path.unlink(missing_ok=True)
                    return
                values = self.tele.sample(modem)
                if modem:
                    optional(values, cfg, modem, location or {}, gps or {})
                write_json(path, values, 0o600)
                self.values, self.updated = values, monotonic()
            except (OSError, ValueError, TypeError):
                self.issue = True
                return
            if (scheduled or discover) and cfg['mqtt'] and self.available and not self.sending:
                self.sending = True
                self.mqtt_status = 'sending'
                Thread(target=self._send, args=(cfg, values, discover), daemon=True).start()

    def _send(self, config, values, discover):
        try:
            send(config, values, discover)
            status = 'ok'
        except Exception:
            # Third-party errors may contain broker credentials.
            status = 'failed'
        with self.lock:
            self.sending = False
            if self.config is config:
                self.mqtt_status = status

    def public(self):
        with self.lock:
            if self.config['enabled'] and self.config['http']:
                return self.values if monotonic() - self.updated <= 30 else {}
            return None
