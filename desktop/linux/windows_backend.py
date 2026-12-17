"""Windows USB network adapters. The paired router owns the radio."""
from ipaddress import IPv4Address, IPv4Interface
import json
import os
from pathlib import Path
import re
import socket
import subprocess
from threading import Event, Thread
from time import monotonic
from types import SimpleNamespace

from openstick import CONFIG, MODEM, PATH

# Use invariant CIM properties instead of localized netsh text. No interpolated input.
QUERY = r"""
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new()
$rows = foreach ($dev in Get-CimInstance Win32_NetworkAdapter -Filter 'NetEnabled=True') {
  if ($dev.PNPDeviceID -notlike 'USB\*') { continue }
  $idx = $dev.InterfaceIndex
  $ip = Get-NetIPAddress -InterfaceIndex $idx -AddressFamily IPv4 -ErrorAction SilentlyContinue |
    Where-Object AddressState -eq Preferred | Select-Object -First 1
  $gateway = Get-NetRoute -InterfaceIndex $idx -AddressFamily IPv4 -DestinationPrefix '0.0.0.0/0' -ErrorAction SilentlyContinue |
    Sort-Object RouteMetric | Select-Object -First 1
  if (!$ip -or !$gateway) { continue }
  $stats = Get-NetAdapterStatistics -Name $dev.NetConnectionID -ErrorAction SilentlyContinue
  [pscustomobject]@{ idx=$idx; name=$dev.Name; id=$dev.PNPDeviceID; ip=$ip.IPAddress;
    prefix=$ip.PrefixLength; gateway=$gateway.NextHop; rx=$stats.ReceivedBytes; tx=$stats.SentBytes }
}
ConvertTo-Json -InputObject @($rows) -Compress
"""
_links = {}


def parse(rows):
    links = {}
    for row in rows:
        try:
            dev = re.match(r'USB\\VID_([0-9A-F]{4})&PID_([0-9A-F]{4})', row['id'], re.I)
            local = IPv4Interface(f"{row['ip']}/{row['prefix']}")
            gateway = IPv4Address(row['gateway'])
            if (not dev or not gateway.is_private or gateway.is_loopback or gateway.is_link_local
                    or gateway not in local.network or gateway in (local.ip, local.network.broadcast_address,
                                                                  local.network.network_address)):
                continue
            idx = int(row['idx'])
            key = f'usb{idx}'
            links[key] = dict(id=key, name=row['name'], vidpid=':'.join(dev.groups()).lower(),
                              transport='router', capabilities=[], state='connected',
                              connection=dict(interface=key, ipv4=str(local.ip)), local=local,
                              gateway=str(gateway), index=idx, device=row['id'],
                              rx=int(row.get('rx') or 0), tx=int(row.get('tx') or 0))
        except (ValueError, KeyError, TypeError):
            continue
    return links


def link(name):
    if name not in _links:
        raise OSError('USB link unavailable')
    return _links[name]


def bind(sock, name, peer):
    item = link(name)
    if peer != item['gateway']:
        raise OSError('USB gateway changed')
    sock.setsockopt(socket.IPPROTO_IP, 31, item['index'].to_bytes(4, 'big'))  # IP_UNICAST_IF
    sock.bind((str(item['local'].ip), 0))


class WindowsBackend:
    def __init__(self):
        self.features = SimpleNamespace(directory=Path(os.environ['LOCALAPPDATA']) / '5gmodem-web', provider=self)
        self.adapter = self.provider = self.web = self
        self.snapshots = ([], 0)
        self.active = ''
        self.stop = Event()
        self.thread = Thread(target=self.poll, daemon=True)
        self.thread.start()

    def poll(self):
        global _links
        ps = Path(os.environ['SystemRoot']) / 'System32/WindowsPowerShell/v1.0/powershell.exe'
        while not self.stop.is_set():
            try:
                reply = subprocess.run([str(ps), '-NoProfile', '-NonInteractive', '-Command', QUERY],
                                       check=True, capture_output=True, timeout=15, creationflags=0x08000000)
                _links = parse(json.loads(reply.stdout.decode('utf-8-sig')))
            except (OSError, ValueError, TypeError, subprocess.SubprocessError):
                _links = {}
            self.snapshots = (list(_links.values()), monotonic())
            self.stop.wait(6)

    def close(self):
        self.stop.set()

    def device(self, item):
        key = item['id']
        if link(key) != item:
            raise ValueError('USB link changed')
        return SimpleNamespace(panel=SimpleNamespace(key=key, interface=key, address=item['gateway'],
                                                     number=item['device']))

    def modem(self, target=None):
        items = _links
        if target:
            return items.get(target.removeprefix('/dev/5gmodem/'))
        return items.get(self.active) or next(iter(items.values()), None)

    def modems(self):
        return [dict(MODEM, path=k, model=v['name'], product=v['name'], vidpid=v['vidpid'], tty=[])
                for k, v in _links.items()]

    def uci(self, method, params):
        if method == 'changes':
            return {'changes': {}}
        if method != 'get':
            raise ValueError('Read-only Windows network configuration')
        if params.get('config') != '5gmodem':
            return {'values': {}}
        active = (self.modem() or {}).get('id', '')
        values = {'main': dict(CONFIG['main'], active_modem=active, show_stats='0'), 'sms': CONFIG['sms']}
        for row in self.modems():
            key = 'm_' + row['path']
            values[key] = {**CONFIG['m_' + PATH], **row, '.name': key, '.index': len(values)}
        return {'values': values}

    def exec(self, command, args, overrides=None):
        name = command.split('/')[-1]
        verb = args[0] if args else ''
        item = self.modem()
        if name == 'listmodems.sh':
            return self.modems()
        if name == 'modemswitch.sh':
            if verb == 'active':
                return item['id'] if item else ''
            if verb == 'switch' and len(args) == 2 and args[1] in _links:
                self.active = args[1]
                return ''
        if name == '5gmodem.sh' and verb in ('peek', 'cached'):
            if not item:
                return {'error': 'no_modem', 'onbus': '0'}
            key = item['id']
            return dict(onbus='1', path=key, modem=item['name'], iface=key, netdev=key,
                        vidpid=item['vidpid'], protocol='dhcp', iface_proto='dhcp', usb_private=True,
                        ipaddr=item['connection']['ipv4'], rx=item['rx'], tx=item['tx'])
        if name == 'netpri.sh' and verb in ('list', 'visibility'):
            return [dict(iface=k, label=v['name'], type='modem', ip=v['connection']['ipv4'])
                    for k, v in _links.items()]
        if name == 'bands.sh' and verb == 'mgmtjson':
            return {'source': 'none'}
        return ''
