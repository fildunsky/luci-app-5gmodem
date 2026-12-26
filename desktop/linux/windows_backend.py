"""Windows network inventory and paired USB/LAN adapters. The paired router owns the radio."""
from http.client import HTTPException
from ipaddress import IPv4Address, IPv4Interface, IPv6Address
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
from threading import Event, Lock, Thread
from time import monotonic
from types import SimpleNamespace

from openstick import CONFIG, MODEM, PATH, Panel, Expired
from usb_pair import Controllers, read, save
from uplink_health import uplinks
from web_net import lan_interface, lan_panels

# Use invariant CIM properties instead of localized netsh text. No interpolated input.
PREAMBLE = r"""
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new()
$ErrorActionPreference = 'Stop'
trap {
  # Only report command metadata. Error messages may contain adapter details.
  $fault = '{0}:{1}:{2}' -f $_.InvocationInfo.ScriptLineNumber, $_.InvocationInfo.MyCommand.Name, $_.Exception.GetType().Name
  [Console]::Error.WriteLine('INVENTORY:' + $fault)
  exit 1
}
"""
QUERY = PREAMBLE + r"""
$addresses = Get-NetIPAddress -AddressState Preferred
$routes = Get-NetRoute -PolicyStore ActiveStore
$devices = Get-NetAdapter -IncludeHidden -ErrorAction SilentlyContinue
$connected = Get-NetIPInterface -ConnectionState Connected
$stats = Get-NetAdapterStatistics -ErrorAction SilentlyContinue
$rows = foreach ($idx in ($connected | Select-Object -ExpandProperty InterfaceIndex -Unique)) {
  $interfaces = $connected | Where-Object InterfaceIndex -eq $idx
  $dev = $devices | Where-Object ifIndex -eq $idx | Select-Object -First 1
  $ips = $addresses | Where-Object InterfaceIndex -eq $idx
  $v4 = $ips | Where-Object AddressFamily -eq IPv4 | Select-Object -First 1
  $v6 = $ips | Where-Object AddressFamily -eq IPv6 | Where-Object IPAddress -NotLike 'fe80:*' | Select-Object -First 1
  if (!$v4 -and !$v6) { continue }
  $paths = $routes | Where-Object InterfaceIndex -eq $idx | Sort-Object RouteMetric
  $default = $paths | Where-Object DestinationPrefix -eq '0.0.0.0/0' | Select-Object -First 1
  $default6 = $paths | Where-Object DestinationPrefix -eq '::/0' | Select-Object -First 1
  $split = ($paths.DestinationPrefix -contains '0.0.0.0/1') -and ($paths.DestinationPrefix -contains '128.0.0.0/1')
  if ($split) { $default = $paths | Where-Object DestinationPrefix -eq '0.0.0.0/1' | Select-Object -First 1 }
  $m4 = $interfaces | Where-Object AddressFamily -eq IPv4 | Select-Object -First 1
  $m6 = $interfaces | Where-Object AddressFamily -eq IPv6 | Select-Object -First 1
  $alias = @($interfaces)[0].InterfaceAlias
  $traffic = $stats | Where-Object Name -eq $alias | Select-Object -First 1
  $metric4 = $null
  $metric6 = $null
  if ($default) { $metric4 = [int]$default.RouteMetric + [int]$m4.InterfaceMetric }
  if ($default6) { $metric6 = [int]$default6.RouteMetric + [int]$m6.InterfaceMetric }
  [pscustomobject]@{ idx=$idx; name=$alias; id=[string]$dev.PnPDeviceID; guid=[string]$dev.InterfaceGuid
    kind=[int]$dev.ifType; virtual=[bool]$dev.Virtual; ip=$v4.IPAddress; ip6=$v6.IPAddress
    prefix=$v4.PrefixLength; gateway=$default.NextHop; split=$split
    metric=$metric4; metric6=$metric6
    rx=$traffic.ReceivedBytes; tx=$traffic.SentBytes }
}
ConvertTo-Json -InputObject @($rows) -Compress
"""
# Older WMI classes are independent of NetTCPIP and NetAdapter cmdlets.
FALLBACK = PREAMBLE + r"""
$devices = Get-CimInstance Win32_NetworkAdapter -Filter 'NetEnabled=True'
$routes = Get-CimInstance Win32_IP4RouteTable -Filter 'Destination=''0.0.0.0'' AND Mask=''0.0.0.0'''
$rows = foreach ($cfg in (Get-CimInstance Win32_NetworkAdapterConfiguration -Filter 'IPEnabled=True')) {
  $idx = $cfg.InterfaceIndex
  $dev = $devices | Where-Object InterfaceIndex -eq $idx | Select-Object -First 1
  if (!$dev) { continue }
  $route = $routes | Where-Object InterfaceIndex -eq $idx | Sort-Object Metric1 | Select-Object -First 1
  $metric = $null
  if ($route) { $metric = [int]$route.Metric1 + [int]$cfg.IPConnectionMetric }
  $kind = 6
  if ($dev.AdapterTypeID -eq 9) { $kind = 71 }
  for ($i = 0; $i -lt $cfg.IPAddress.Count; $i++) {
    if ($cfg.IPAddress[$i] -notmatch '^[0-9.]+$') { continue }
    [pscustomobject]@{ idx=$idx; name=$dev.NetConnectionID; id=[string]$dev.PNPDeviceID
      guid=$dev.GUID; kind=$kind; virtual=(!$dev.PhysicalAdapter); ip=$cfg.IPAddress[$i]
      prefix=$cfg.IPSubnet[$i]; gateway=$route.NextHop; metric=$metric }
    break
  }
}
ConvertTo-Json -InputObject @($rows) -Compress
"""
_links = {}
_adapters = {}


def inventory(rows):
    result = {}
    for row in rows:
        try:
            idx = int(row['idx'])
            if idx <= 0:
                continue
            local = IPv4Interface(f"{row['ip']}/{row['prefix']}") if row.get('ip') else None
            if local and (local.ip.is_loopback or local.ip.is_link_local or local.ip.is_unspecified):
                local = None
            ip6 = IPv6Address(row['ip6']) if row.get('ip6') else None
            if ip6 and (ip6.is_loopback or ip6.is_link_local or ip6.is_unspecified):
                ip6 = None
            if not local and not ip6:
                continue
            kind = int(row.get('kind') or 0)
            proto = 'wifi' if kind == 71 else 'ethernet' if kind == 6 and not row.get('virtual') else 'tunnel'
            name = f'net{idx}'
            metrics = {af: int(row[key]) for af, key, ip in [('4', 'metric', local), ('6', 'metric6', ip6)]
                       if ip and row.get(key) is not None}
            result[name] = dict(iface=name, index=idx, local=local, ip6=ip6, ip=str(local.ip if local else ip6),
                                identity=f"lan-{idx}-{row.get('guid') or row.get('id')}-{local}",
                                label=row.get('name') or name, proto=proto, metrics=metrics,
                                split=bool(row.get('split')), gateway=row.get('gateway'))
        except (ValueError, KeyError, TypeError):
            continue
    return result


def lan_link(peer):
    matches = []
    for adapter in _adapters.values():
        local = adapter['local']
        if not local:
            continue
        if peer == local.ip:
            raise ValueError('Local address')
        if (adapter['proto'] != 'tunnel' and peer in local.network
                and peer not in (local.network.broadcast_address, local.network.network_address)):
            matches.append(adapter)
    if len(matches) != 1:
        raise ValueError('Ambiguous or missing LAN')
    return matches[0]


def routers(directory):
    for panel in lan_panels(directory):
        try:
            adapter = _adapters[panel.interface]
            saved = Controllers(directory).saved(panel)
            if not isinstance(saved, dict) or not saved.get('certificate'):
                continue
            api = Panel(panel.address, panel.interface, certificate=saved['certificate'], lan=True)
            if api.device != panel.number or api.request('session') != {'authenticated': False}:
                continue
            yield dict(id=panel.key, name='5gmodem LAN', vidpid='', transport='router',
                       capabilities=[], state='connected', panel=panel, index=adapter['index'],
                       gateway=panel.address, device=panel.number, local=adapter['local'],
                       connection=dict(interface=panel.interface, ipv4=adapter['ip']))
        except (Expired, OSError, ValueError, KeyError, TypeError, HTTPException):
            continue


def priorities():
    links = list(_links.values())
    rows = []
    for a in _adapters.values():
        modem = next((v for v in links if v['index'] == a['index'] and v['gateway'] == a['gateway']), None)
        iface = modem['connection']['interface'] if modem else a['iface']
        metrics = a['metrics']
        rows.append(dict(iface=iface, label=modem['name'] if modem else a['label'],
                         sub=a['label'] if modem else a['proto'], proto=a['proto'],
                         type='modem' if modem else 'wifi' if a['proto'] == 'wifi' else 'wan',
                         ip=a['ip'], metrics=metrics, metric=metrics.get('4', metrics.get('6')),
                         live=False, has_route=bool(metrics), route_editable=False,
                         visible=True, default_visible=True, split=a['split']))
    candidates = [row for row in rows if row['has_route']]
    if candidates:
        min(candidates, key=lambda r: ('4' not in r['metrics'], not r['split'], r['metric']))['live'] = True
    return rows


def parse(rows):
    links = {}
    for row in rows:
        try:
            if row.get('kind') == 71 or row.get('split'):
                continue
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


def adapter_for(name):
    if name.startswith('usb'):
        name = 'net' + name[3:]
    if name not in _adapters:
        raise OSError('Adapter unavailable')
    return _adapters[name]


def bind_uplink(sock, name):
    item = adapter_for(name)
    if sock.family == socket.AF_INET6:
        if not item['ip6'] or '6' not in item['metrics']:
            raise OSError('No IPv6 uplink')
        sock.setsockopt(socket.IPPROTO_IPV6, 31, item['index'])  # IPV6_UNICAST_IF, host order
        sock.bind((str(item['ip6']), 0))
    else:
        if not item['local'] or '4' not in item['metrics']:
            raise OSError('No IPv4 uplink')
        sock.setsockopt(socket.IPPROTO_IP, 31, item['index'].to_bytes(4, 'big'))
        sock.bind((str(item['local'].ip), 0))


def route_key(name, family):
    return tuple(sorted((a['identity'], str(a['ip6']), a['gateway'], a['metrics'][family], a['split'])
                        for a in ([adapter_for(name)] if name else _adapters.values())
                        if family in a['metrics']))


def bind(sock, name, peer):
    if name.startswith('net'):
        try:
            if lan_interface(peer)[0] != name:
                raise ValueError()
            item = _adapters[name]
        except (ValueError, KeyError):
            raise OSError('LAN changed') from None
    else:
        item = link(name)
        if peer != item['gateway']:
            raise OSError('USB gateway changed')
    sock.setsockopt(socket.IPPROTO_IP, 31, item['index'].to_bytes(4, 'big'))  # IP_UNICAST_IF
    sock.bind((str(item['local'].ip), 0))


def _query(script):
    ps = Path(os.environ['SystemRoot']) / 'System32/WindowsPowerShell/v1.0/powershell.exe'
    reply = subprocess.run([str(ps), '-NoProfile', '-NonInteractive', '-Command', script],
                           capture_output=True, timeout=15, creationflags=0x08000000)
    if reply.returncode:
        fault = re.search(rb'INVENTORY:([0-9]+:[a-zA-Z0-9_-]*:[a-zA-Z0-9_]+)', reply.stderr)
        detail = fault[1].decode() if fault else f'exit {reply.returncode}'
        raise OSError('Windows network inventory: ' + detail)
    rows = json.loads(reply.stdout.decode('utf-8-sig'))
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise ValueError('Unexpected adapter data')
    return rows


def query():
    try:
        return _query(QUERY)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        if sys.stderr:
            detail = str(error) if isinstance(error, OSError) else type(error).__name__
            print('Using IPv4 WMI fallback:', detail, file=sys.stderr)
        return _query(FALLBACK)


class WindowsBackend:
    def __init__(self):
        self.features = SimpleNamespace(directory=Path(os.environ['LOCALAPPDATA']) / '5gmodem-web', provider=self)
        self.adapter = self.provider = self.web = self
        self.snapshots = ([], 0)
        self.active = ''
        self.visibility_lock = Lock()
        self.stop = Event()
        self.thread = Thread(target=self.poll, daemon=True)
        self.thread.start()

    def poll(self):
        global _links, _adapters
        while not self.stop.is_set():
            try:
                rows = query()
                _adapters = inventory(rows)
                paired = {v['id']: v for v in routers(self.features.directory)}
                _links = {**paired, **{k: v for k, v in parse(rows).items()
                                       if not any(r['index'] == v['index'] and r['gateway'] == v['gateway']
                                                  for r in paired.values())}}
            except (OSError, ValueError, TypeError, subprocess.SubprocessError):
                _links, _adapters = {}, {}
            self.snapshots = (list(_links.values()), monotonic())
            self.stop.wait(6)

    def close(self):
        self.stop.set()

    def device(self, item):
        key = item['id']
        current = link(key)
        if any(current.get(k) != item.get(k) for k in ('device', 'gateway', 'local', 'panel')):
            raise ValueError('USB link changed')
        if 'panel' in item:
            return SimpleNamespace(panel=item['panel'])
        return SimpleNamespace(panel=SimpleNamespace(key=key, driver='usb', interface=key, address=item['gateway'],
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
        item = self.modem(args[1] if name == '5gmodem.sh' and verb == 'peek' and len(args) > 1 else None)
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
            if 'panel' in item:
                iface = item['panel'].interface
                return dict(onbus='1', path=key, modem=item['name'], iface=iface, netdev=iface,
                            vidpid='', protocol='lan', iface_proto='lan', usb_private=True)
            return dict(onbus='1', path=key, modem=item['name'], iface=key, netdev=key,
                        vidpid=item['vidpid'], protocol='dhcp', iface_proto='dhcp', usb_private=True,
                        ipaddr=item['connection']['ipv4'], rx=item['rx'], tx=item['tx'])
        if name == 'netpri.sh' and verb in ('list', 'visibility', 'setvisible'):
            rows = priorities()
            path = self.features.directory / 'hidden-interfaces.json'
            with self.visibility_lock:
                hidden = set(read(path))
                if verb == 'setvisible':
                    if len(args) != 3 or args[1] not in {r['iface'] for r in rows} or args[2] not in ('0', '1'):
                        raise ValueError('Unknown interface')
                    (hidden.add if args[2] == '0' else hidden.discard)(args[1])
                    save(path, sorted(hidden))
                    return ''
            for row in rows:
                row['visible'] = row['iface'] not in hidden
            if verb == 'visibility':
                return rows
            active = next((r['iface'] for r in rows if r['live'] and not r['visible']), '')
            return uplinks.decorate([r for r in rows if r['visible']]) + [
                dict(visibility=True, hidden_active=active)]
        if name == 'bands.sh' and verb == 'mgmtjson':
            return {'source': 'none'}
        return ''
