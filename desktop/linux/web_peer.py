"""Combine an authenticated USB OpenStick and local Linux modem tabs."""
from http.client import HTTPConnection, HTTPException
import json
from pathlib import Path
import re
from threading import RLock
from time import monotonic

from luci_host import target_options
from openstick import measurements, Expired, OpenStick, Panel, PATH
from web_net import usb_socket

BIN = "/usr/share/5gmodem/"


def router_certificate(panel):
    """Only locally enrolled USB gateways can receive an API password."""
    cert = Path('/etc/5gmodem/peers') / (panel.address + '.pem')
    return cert if cert.is_file() else None


class RouterSession:
    """Per-browser permissions on a native USB card. Keep its path and route."""
    def __init__(self, native, panel, password=None, *, record=None):
        cert = record['certificate'] if record else router_certificate(panel)
        if record:
            password = record['password']
        if not cert or not isinstance(password, str) or not re.fullmatch(r'[A-Za-z0-9_-]{32}', password):
            raise ValueError('Missing USB pairing')
        self.native, self.panel = native, panel
        self.paired = bool(record)
        self.path = panel.key
        self.port = '/dev/5gmodem/' + self.path
        api = Panel(panel.address, panel.interface, certificate=cert, **({"lan": True} if getattr(panel, "driver", "") == "lan" else {}))
        if api.device != panel.number:
            raise ValueError('USB device changed')
        self.remote = OpenStick(api)
        try:
            auth = dict(login='root', password=password)
            if record:
                auth['id'] = record['id']
            api.request('login', auth)
            state = self.remote.status()
        except Expired as exc:
            raise ValueError('API login rejected') from exc
        if not state.get('present'):
            self.logout()
            raise ValueError('No modem on USB router')
        self.at = state.get('at_supported') is True

    def __getattr__(self, key):
        return getattr(self.native, key)

    def logout(self):
        with self.remote.lock:
            try:
                self.remote.logout()
            except (OSError, ValueError, Expired):
                pass
            finally:
                self.remote.panel.cookie = self.remote.panel.csrf = ''

    def uci(self, method, params):
        result = self.native.uci(method, params)
        values = result.get('values', {})
        if method == 'get' and values.get('main', {}).get('active_modem') == self.path and 'sms' in values:
            values['sms'] = dict(values['sms'], readport=self.port, sms_via_mm='0', archive='0')
        return result

    def display_model(self, fallback):
        model = self.remote.data['modem'].get('model')
        if not isinstance(model, str) or model.strip().lower() in ('', '-', '--', '0', 'unknown'):
            return fallback
        return model.strip()

    def lan_display(self):
        if getattr(self.panel, 'driver', '') != 'lan':
            return {}
        fields = self.remote.data.get('lan_display')
        return fields if isinstance(fields, dict) else {}

    def router_label(self):
        board = self.lan_display().get('board')
        if not isinstance(board, str) or not re.fullmatch(r'[\w .()+/-]{1,128}', board):
            board = self.display_model('Router')
        if 'AW1000 Ultra' in board:
            board = 'AW1000 Ultra'
        return board.strip() + ' LAN'

    def operator(self):
        state = self.remote.data['modem']
        fields = self.remote.data.get('measurements') or {}
        if (not state.get('present') or state.get('sim_state') == 'absent'
                or fields.get('sim_state') == 'absent' or str(fields.get('waiting_sim')) == '1'):
            return None
        name = state.get('operator')
        if isinstance(name, str) and name.strip().lower() not in ('', '-', '--', 'unknown'):
            return name.strip()

    def overview(self, *options):
        rows = self.native.overview(*options)
        # A paired session may know the model and readings that public
        # telemetry omits. Never merge across a replacement on the same port.
        source = self.native.features.provider.web.modems.get(self.path)
        if not source or source.panel != self.panel:
            return rows
        cached = self.remote.overview(*options)
        for row in rows:
            if row['path'] != self.path or 'age' not in row or not cached or 'age' not in cached[0]:
                continue
            row['modem'] = self.display_model(row.get('modem') or 'Router')
            for key in ('operator_name', 'mode', 'rsrp', 'sinr', 'registration', 'data_connected', 'rsrq', 'pband',
                        'signal', 'mtemp', 'bs_distance', 's1band', 's2band', 's3band', 's4band'):
                if cached[0].get(key) not in (None, '', '-'):
                    row[key] = cached[0][key]
            row['age'] = max(int(row['age']), cached[0]['age'])
        return rows

    def modems(self):
        rows = self.native.modems()
        for row in rows:
            if row['path'] == self.path:
                if row.get('model') in (None, '', '5gmodem USB', '5gmodem LAN'):
                    row['model'] = self.display_model('5gmodem USB')
                if row.get('operator') in (None, '', '-'):
                    row['operator'] = self.operator()
                row.update(tty=[self.port] if self.at else [], at_console='api' if self.at else 'api-unavailable')
        return rows

    def exec(self, command, args, overrides=None):
        args = args or []
        verb = args[0] if args else ''
        if command == BIN + 'listmodems.sh':
            return self.modems()
        if command == BIN + 'netpri.sh' and verb in ('list', 'visibility'):
            rows = self.native.exec(command, args, overrides)
            if getattr(self.panel, 'driver', '') == 'lan':
                for row in rows:
                    if (row.get('type') == 'modem' and row.get('iface') == self.panel.interface
                            and row.get('label') == '5gmodem LAN'):
                        row.update(label=self.router_label(), sub=self.operator() or self.display_model(''))
                return rows
            # Keep paired metadata scoped to this session and its USB interface.
            item = self.native.modem(self.path)
            if not item or item.get('connection', {}).get('interface') != self.panel.interface:
                return rows
            try:
                if self.native.features.provider.web.device(item).panel != self.panel:
                    return rows
            except ValueError:
                return rows
            for row in rows:
                if row.get('type') == 'modem' and row.get('iface') == self.panel.interface:
                    model = self.display_model(item.get('name'))
                    row.update(label=item.get('operator') or self.operator() or model or row['label'],
                               sub=model or row.get('sub'))
            return rows
        options = target_options(command, args)
        target = next((arg[4:] for arg in options if arg.startswith('for=')), None)
        if command == BIN + '5gmodem.sh' and verb == 'peek' and len(args) > 1:
            target = args[1]
        target = target or (overrides or {}).get('SMS_MODEM') or next(
            (a for a in options if a.startswith('/dev/5gmodem/')), None)
        item = self.native.modem(target)
        if not item or item['id'] != self.path or command not in (
                BIN + '5gmodem.sh', BIN + 'bands.sh', BIN + 'smsbridge.sh', BIN + 'atcmd.sh', BIN + 'gps.sh'):
            return self.native.exec(command, args, overrides)
        if self.native.features.provider.web.device(item).panel != self.panel:
            raise ValueError('USB router changed')
        with self.remote.lock:
            if command == BIN + 'gps.sh':
                if getattr(self.panel, 'driver', '') != 'lan' or verb == 'clock':
                    return self.native.exec(command, args, overrides)
                if verb not in ('caps', 'status', 'on', 'off'):
                    raise ValueError('Unsupported GPS command')
                result = self.remote.panel.request('native-gps', {'action': verb})
                if verb in ('status', 'off') and hasattr(self.native, 'remember_position'):
                    self.native.remember_position(item, result)
                return result
            if command == BIN + '5gmodem.sh':
                if verb == 'hist' and self.paired:
                    try:
                        result = self.remote.panel.request('history')
                        if isinstance(result, dict) and isinstance(result.get('rows'), list):
                            rows = result['rows']
                            if getattr(self.panel, 'driver', '') != 'lan':
                                # USB totals belong to the host interface. Never
                                # compute a delta against the peer's WAN counters.
                                for sample in rows:
                                    if (isinstance(sample, list) and len(sample) > 9 and
                                            isinstance(sample[9], list) and len(sample[9]) == 4):
                                        sample[9][1:3] = ['-', '-']
                            return rows
                    except (ValueError, OSError):
                        # Older peers can still have local public telemetry samples.
                        pass
                row = self.native.exec(command, args, overrides)
                if isinstance(row, dict) and row.get('path') == self.path:
                    snapshot = self.remote.snapshot()
                    if snapshot.get('error'):
                        return row
                    if row.get('usb_private'):
                        keep = ('path', 'iface', 'netdev', 'vidpid', 'protocol', 'iface_proto', 'bus_path')
                        if getattr(self.panel, 'driver', '') != 'lan':
                            keep += ('ipaddr', 'ipaddr6', 'rx', 'tx')
                        for key in keep:
                            if key in row:
                                snapshot[key] = row[key]
                        snapshot['modem'] = self.display_model(row['modem'])
                        fields = self.lan_display()
                        if fields.get('thermal_family') == 'fg360':
                            snapshot['thermal_family'] = 'fg360'
                        for field in ('imei', 'imsi', 'iccid'):
                            value = fields.get(field)
                            if isinstance(value, str) and re.fullmatch(r'[0-9]{14,22}', value):
                                snapshot[field] = value
                        for field in ('rx', 'tx'):
                            value = fields.get(field)
                            if isinstance(value, str) and re.fullmatch(r'[0-9]+([.,][0-9]+)? *[KMGTPE]?i?B', value):
                                snapshot[field] = value
                        row.update(snapshot)
                    elif not row.get('waiting_sim'):
                        # Public telemetry is a short summary. Fill the missing
                        # cell, receiver and signal data from the paired API,
                        # keeping the local USB address, traffic and model.
                        for k, v in self.remote.radio.get('metrics', {}).items():
                            if k != 'modem':
                                row[k] = v
                        for k in ('mtemp', 'temps', 'conn_time', 'conn_time_sec'):
                            if snapshot.get(k) not in (None, '', '-'):
                                row[k] = snapshot[k]
                        if row.get('pband') and '|' not in (row.get('mode') or ''):
                            row['mode'] = snapshot['mode']
                    state = self.remote.data['modem']
                    self.at = state.get('at_supported') is True
                    if not row.get('waiting_sim'):
                        row.update(measurements(self.remote.data.get('measurements', {})))
                    supported = state.get('native_controls') or self.remote.radio.get('bands') or state.get('available')
                    row.update(openstick=True, cell_trials=state.get('cell_trials') is True, hl_modes='1' if supported else '0',
                               no_at='0' if self.at else '1')
                return row
            if command == BIN + 'bands.sh':
                extra = [arg for arg in args[1:] if arg != 'for=' + self.path]
                if verb == 'celltrial':
                    if target != self.path or self.remote.data['modem'].get('cell_trials') is not True:
                        raise ValueError('Cell comparison unavailable')
                    return self.remote.panel.request('native-bands', dict(action=verb, args=extra))['value']
                if self.remote.data['modem'].get('native_controls') is True:
                    if verb not in ('json', 'jsonrefresh', 'mgmtjson', 'getmode', 'applyresult', 'setall', 'setmode'):
                        return {}
                    if verb in ('setall', 'setmode') and target != self.path:
                        raise ValueError('Select the USB modem before changing bands')
                    value = self.remote.panel.request('native-bands', dict(action=verb, args=extra))['value']
                    # Paired peers forward bands and modes, not cell lock operations.
                    if isinstance(value, dict):
                        view = value.get('bands', value)
                        if isinstance(view, dict):
                            for name in ('celllock', 'celllock5g'):
                                view.pop(name, None)
                    return value
                return self.remote.bands(verb, extra)
            if command == BIN + 'atcmd.sh':
                if not self.at or len(args) != 3 or args[0] != self.port:
                    raise ValueError('AT unavailable on this modem')
                return self.remote.panel.request('at', {'command': args[1]})['reply']
            if verb == 'status':
                return self.remote.sms(verb, []) + ', read-only: 1, usb-paired: 1'
            # Avoid reading the entire SIM for every badge poll. Opening
            # the SMS page still uses the normal short inbox cache.
            if (verb == 'newcount' and self.remote.messages_at is not None
                    and monotonic() - self.remote.messages_at < 60):
                return str(sum(r['key'] not in self.remote.seen for r in self.remote.rows))
            if verb in ('sent', 'recv', 'seen', 'seen-add', 'markread', 'newcount'):
                return self.remote.sms(verb, args[1:])
            if verb == 'queue-list':
                return {'queued': []}
            if verb in ('send', 'delete', 'delete-start'):
                raise ValueError('SMS storage is read-only')
            return {}


class WebPeer:
    """Use the web service on a directly attached stick, if installed."""
    def __init__(self, panel):
        self.panel = panel
        self.lock = RLock()
        self.token = None
        self.address = panel.address + ":8088"

    def call(self, endpoint, **data):
        if self.panel.device != self.panel.peer_id():
            raise Expired()
        origin = "http://" + self.address
        client = HTTPConnection(self.address, timeout=60)
        try:
            client.sock = usb_socket(self.panel.interface, self.panel.address, 2, 8088)
            client.sock.settimeout(60 if endpoint else 2)
            if not endpoint:
                client.request("GET", "/")
                response = client.getresponse()
                page = response.read(8192)
                return (response.status == 200 and b'<title>5gmodem Web</title>' in page
                        and b'data-mode="stick"' in page and b'data-peer="1"' in page)
            if self.token:
                data["token"] = self.token
            client.request("POST", "/" + endpoint, json.dumps(data).encode(),
                           {"Content-Type": "application/json", "Origin": origin})
            response = client.getresponse()
            if response.status == 401:
                raise Expired()
            if response.status != 200:
                raise ValueError("5gmodem Web на модеме отклонил запрос")
            return json.loads(response.read(2097152))
        except HTTPException as error:
            raise OSError("Нет ответа 5gmodem Web") from error
        finally:
            client.close()

    def status(self):
        return self.call("ready")

    def logout(self):
        self.call("logout")

    def exec(self, command, args, overrides=None):
        return self.call("peer", command=command, args=args)["value"]

    def modems(self):
        return self.exec(BIN + "listmodems.sh", [])

    def uci(self, method, params):
        if method == "get":
            return self.call("peer", config=True) if params.get("config") == "5gmodem" else {"values": {}}
        if method == "changes":
            return {"changes": {}}
        raise ValueError("Настройки OpenWrt недоступны")


def connect(panel, user, password):
    if panel.interface:
        peer = WebPeer(panel)
        try:
            installed = peer.call("")
        except OSError:
            installed = False
        if installed:
            peer.token = peer.call("login", login=user, password=password)["token"]
            return peer
    panel.request("login", {"login": user, "password": password})
    stick = OpenStick(panel, local_radio=user == 'root' and not panel.interface)
    stick.status()
    return stick


class Combined:
    """One selected modem per browser session, independent of other sessions."""
    def __init__(self, stick, native):
        self.stick, self.native = stick, native
        self.lock = RLock()
        self.active = PATH

    def status(self):
        return self.stick.status()

    def logout(self):
        self.stick.logout()

    def modems(self):
        return self.stick.modems() + self.native.modems()

    def overview(self, *options):
        # An older peer may expose only the interactive RPC. Do not call it.
        cached = self.stick.overview(*options) if hasattr(self.stick, 'overview') else []
        return cached + self.native.overview(*options)

    def uci(self, method, params):
        if method != 'get' or params.get('config') != '5gmodem':
            return self.stick.uci(method, params)
        local = self.native.uci(method, params)['values']
        remote = self.stick.uci(method, params)['values']
        values = {k: v for k, v in local.items() if v.get('.type') == 'modem'}
        values.update(remote)
        values['main'] = {**remote['main'], 'active_modem': self.active}
        if self.active != PATH:
            selected = self.native.modem(self.active)
            if selected:
                values['sms'] = {**local['sms'], 'sms_via_mm': str(int(selected['transport'] == 'mm')),
                                 'ussd_via_mm': str(int('ussd' in selected['capabilities']))}
        return {'values': values}

    def routes(self, action, args):
        rows = self.native.netpri_call(action, args, peer=self.stick.panel.interface)
        if action in ('visibility', 'list'):
            stick = next(iter(self.stick.modems()), {})
            for row in rows:
                if row.get('iface') == self.stick.panel.interface:
                    row.update(type='modem', label=stick.get('operator') or stick.get('model'),
                               sub=stick.get('model'))
        return rows

    def peer_location(self, interface):
        # A USB subnet can have no default route on the host. Ask the authenticated
        # peer for its data interface, never substitute the computer's public IP.
        if isinstance(self.stick, WebPeer) and interface == self.stick.panel.interface:
            return self.stick.exec(BIN + 'extip.sh', ['get', 'wwan0'])
        return None

    def exec(self, command, args, overrides=None):
        args = args or []
        verb = args[0] if args else ''
        if command == BIN + 'listmodems.sh':
            return self.modems()
        if command == BIN + 'netpri.sh':
            return self.routes(verb, args[1:])
        if command == BIN + 'modemswitch.sh':
            if verb == 'active':
                return self.active
            if verb == 'switch':
                if args[1] != PATH and not self.native.modem(args[1]):
                    raise ValueError('Модем отключён')
                self.active = args[1]
                return ''
        target = next((arg[4:] for arg in target_options(command, args) if arg.startswith('for=')), None)
        if command == BIN + '5gmodem.sh' and verb == 'peek' and len(args) > 1:
            target = args[1]
        target = target or (overrides or {}).get('SMS_MODEM') or self.active
        if command == BIN + 'esim.sh':
            if target == PATH:
                return dict(available=0, active=0, reason="unsupported")
            return self.native.exec(command, args, {**(overrides or {}), 'SMS_MODEM': target})
        if target == PATH:
            row = self.stick.exec(command, args, overrides)
            if command == BIN + 'stats.sh' and verb == 'bundle' and isinstance(row, dict):
                # Internet priorities belong to the computer, including when
                # the selected modem is a paired stick.
                row = {**row, 'links': self.native.links.snapshot(self.native.config['main'].get('desktop_hidden', []))}
            if command == BIN + '5gmodem.sh' and isinstance(row, dict) and row.get('openstick'):
                row = {**row, 'iface': self.stick.panel.interface}
            return row
        if not self.native.modem(target):
            raise ValueError('Модем отключён')
        return self.native.exec(command, args, {**(overrides or {}), 'SMS_MODEM': target})
