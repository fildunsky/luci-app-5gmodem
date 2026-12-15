"""Combine an authenticated USB OpenStick and local Linux modem tabs."""
from http.client import HTTPConnection, HTTPException
import json
from threading import RLock

from luci_host import target_options
from openstick import Expired, OpenStick, PATH
from web_net import usb_socket

BIN = "/usr/share/5gmodem/"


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
            if command == BIN + '5gmodem.sh' and isinstance(row, dict) and row.get('openstick'):
                row = {**row, 'iface': self.stick.panel.interface}
            return row
        if not self.native.modem(target):
            raise ValueError('Модем отключён')
        return self.native.exec(command, args, {**(overrides or {}), 'SMS_MODEM': target})
