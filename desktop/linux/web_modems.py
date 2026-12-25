"""Direct USB data interfaces that expose the installed web-API modem profiles."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from functools import lru_cache
from hashlib import sha256
from http.client import HTTPConnection, HTTPException
from ipaddress import IPv4Address, IPv6Address
import json
import os
from pathlib import Path
import re
from shutil import which
from signal import SIGKILL
from subprocess import Popen, PIPE, DEVNULL, SubprocessError, TimeoutExpired
import sys
from tempfile import TemporaryDirectory
from threading import RLock, Thread
from time import monotonic, sleep

from profile_catalog import model_alias, resolve, shell_functions
from profile_bands import shared_view
from profile_runtime import run_profile
import usb_at
import usb_sms
from radio_common import RES
from android_details import activation_time, interface_network
from telemetry import HTTP_PATH, router_fields
from web_net import ipv4, usb_socket, PRODUCT, USB_ID

DRIVER = Path(__file__).with_name('web-profile.sh')
PANEL_USER = 'admin'


@dataclass(frozen=True)
class WebProfile:
    mode: str
    api: str
    product: str = ''
    exact: bool = False


def web_profile(vidpid):
    if not re.fullmatch('[a-f0-9]{4}:[a-f0-9]{4}', vidpid):
        return None
    if vidpid == USB_ID:
        return WebProfile('net', 'router', PRODUCT)
    fields = resolve('usb/' + vidpid.replace(':', ''))
    web = fields.get('web')
    if not web and fields.get('tether') == 'router':
        return WebProfile('net', 'router')
    return WebProfile(*web.split(','), exact=fields.get('web_exact') == '1') if web else None


def panel_profile(usb, vidpid):
    if not re.fullmatch('[a-f0-9]{4}:[a-f0-9]{4}', vidpid):
        return None
    rule = web_profile(vidpid)
    if not rule or any(usb.glob('*:*/usbmisc/cdc-wdm*')):
        return None
    if rule.product:
        product = (usb / 'product').read_text().strip()
        if product not in rule.product.split('/'):
            return None
        if rule.api == 'mm200' and product == 'Android':
            rule = WebProfile('probe', rule.api, rule.product)
    if rule.mode in ('net', 'probe') and any(
            any(usb.glob(pattern)) for pattern in ('*:*/ttyUSB*', '*:*/tty/tty*', '*:*/ttyACM*')):
        return None
    return rule


def web_first(bus, root=Path('/sys/bus/usb/devices')):
    if not re.fullmatch(r'[0-9]+-[0-9.]+', bus):
        return False
    try:
        device = root / bus
        vidpid = ':'.join((device / key).read_text().strip() for key in ('idVendor', 'idProduct'))
        rule = panel_profile(device, vidpid)
        return bool(rule and rule.mode == 'hybrid' and any(device.glob('*:*/net/*')))
    except OSError:
        return False


def normal_usb_layout(panel, root=Path('/sys/bus/usb/devices')):
    """Only switch an intact Ethernet layout. ADB and AT can be driverless."""
    usb = root / panel.bus
    try:
        interfaces = list(usb.glob('*:*'))
        if not interfaces or len(interfaces) != int((usb / 'bNumInterfaces').read_text()):
            return False
        if any((function / 'bInterfaceClass').read_text().strip() == 'ff' for function in interfaces):
            return False
        vidpid = ':'.join((usb / key).read_text().strip() for key in ('idVendor', 'idProduct'))
        rule = panel_profile(usb, vidpid)
        return (vidpid == panel.vidpid and (usb / 'devnum').read_text().strip() == panel.number
                and any((function / 'net' / panel.interface).exists() for function in interfaces)
                and rule is not None and rule.mode == 'net' and rule.api == 'zte')
    except (OSError, ValueError):
        return False


class DebugSwitch:
    """Keep the reboot guard across DHCP changes and USB re-enumeration."""
    def __init__(self):
        self.lock = RLock()
        self.attempts = {}

    def reserve(self, panel):
        with self.lock:
            now = monotonic()
            last, number = self.attempts.get(panel.bus, (None, None))
            if number == panel.number:
                return False
            if last is not None and now - last < 120:
                # If a reboot returns in normal mode, do not reboot again
                # when the grace period expires.
                self.attempts[panel.bus] = last, panel.number
                return False
            if not normal_usb_layout(panel):
                return False
            self.attempts[panel.bus] = now, panel.number
            return True


@lru_cache(maxsize=1)
def shared_driver():
    lib = (RES / 'lib.sh').read_text()
    source = (RES / 'hilink.sh').read_text()
    # Do not run OpenWrt init, hotplug or command dispatch on a Linux host.
    start = source.index('_hl_path()')
    end = source.index('\nif [ "$2" = mt60 ]', start)
    helpers = '\n'.join(shell_functions(lib, ('usb_web_profile', 'sig_percent', 'opname_brand', 'operator_clean', 'opname_pretty', 'uptime_s')))
    driver = '\n'.join((helpers, source[start:end], (RES / 'zte-ext.sh').read_text()))
    return driver.replace('/usr/share/5gmodem/', '$RES/').replace('/tmp/5gmodem/', './')


@dataclass(frozen=True)
class USBPanel:
    bus: str
    number: str
    vidpid: str
    interface: str
    address: str
    driver: str = ''

    @property
    def key(self):
        return 'web_' + self.bus if self.driver == 'lan' else 'web_' + self.bus + '_' + self.number


def lan_panel(address):
    from web_net import lan_interface
    name, number = lan_interface(address)
    return USBPanel('lan_' + address.replace('.', '_'), number, '', name, address, 'lan')


def lan_panels(directory):
    if not directory or sys.platform != 'linux':
        return
    for path in (directory / 'usb-controllers' / 'lan').glob('*.json'):
        try:
            yield lan_panel(path.stem)
        except (ValueError, OSError):
            continue


def gateway(interface, local, routes):
    for line in routes:
        fields = line.split()
        if len(fields) >= 4 and fields[0] == interface and fields[1] == '00000000' and int(fields[3], 16) & 3 == 3:
            return IPv4Address(bytes.fromhex(fields[2])[::-1])
    if local.network.prefixlen == 24:
        return local.network.network_address + 1


def panels(exclude=(), root=Path('/sys/class/net'), route=Path('/proc/net/route')):
    can_run_shell = which('curl') and (RES / 'hilink.sh').is_file()
    try:
        routes = route.read_text().splitlines()[1:]
    except OSError:
        return
    for interface in root.glob('*'):
        try:
            dev = (interface / 'device').resolve(strict=True)
            driver = (dev / 'driver').resolve().name
            if driver not in ('cdc_ether', 'cdc_ncm', 'rndis_host', 'huawei_cdc_ncm'):
                continue
            usb = dev.parent
            if usb.name in exclude or not re.fullmatch(r'[0-9]+-[0-9.]+', usb.name):
                continue
            vendor = (usb / 'idVendor').read_text().strip()
            product = (usb / 'idProduct').read_text().strip()
            rule = panel_profile(usb, vendor + ':' + product)
            if not rule or (rule.mode == 'rndis' and driver != 'rndis_host'):
                continue
            if (not rule.exact and driver != 'rndis_host' and
                    any(f.read_text().strip() == 'ff' for f in usb.glob('*:*/bInterfaceClass'))):
                continue
            # NAT sticks with an AT interface are handled by the radio provider.
            # Their Ethernet gateway does not implement a HiLink API.
            if rule.api == 'at' or (rule.api != 'router' and not can_run_shell):
                continue
            number = (usb / 'devnum').read_text().strip()
            if not number.isdecimal() or not re.fullmatch(r'[A-Za-z0-9_.-]{1,15}', interface.name):
                continue
            local = ipv4(interface.name)
            peer = gateway(interface.name, local, routes)
            if (peer and peer in local.network and peer.is_private and not peer.is_loopback and
                    peer not in (local.ip, local.network.broadcast_address, local.network.network_address)):
                yield USBPanel(usb.name, number, vendor + ':' + product, interface.name, str(peer), driver)
        except (OSError, ValueError):
            continue


def read_router(panel):
    """Only GET the public endpoint on this USB link. Never follow a redirect."""
    client = HTTPConnection(panel.address, timeout=3)
    try:
        client.sock = usb_socket(panel.interface, panel.address, 3)
        client.request('GET', HTTP_PATH)
        reply = client.getresponse()
        if 500 <= reply.status < 600:
            raise OSError('USB router temporarily unavailable')
        if reply.status != 200:
            return None
        raw = reply.read(16385)
        if len(raw) > 16384:
            return None
        return router_fields(json.loads(raw))
    except HTTPException as error:
        raise OSError('Incomplete USB router response') from error
    except (ValueError, RecursionError):
        return None
    finally:
        client.close()


class WebModem:
    def __init__(self, panel, debug_switch=None, directory=None):
        self.panel = panel
        self.debug_switch = debug_switch
        self.directory = directory
        self.login_attempted = False
        self.lock = RLock()
        self.closed = False
        self.at_ready = False
        self.profile = WebProfile('net', 'router') if panel.driver == 'lan' else web_profile(panel.vidpid)
        self.router = self.profile.api == 'router'
        self.link_since = None
        self.work = None
        if not self.router:
            self.work = TemporaryDirectory(prefix='5gm-usb-')
            (Path(self.work.name) / 'shared.sh').write_text(shared_driver())
        self.huawei = self.profile.api == 'hilink'
        self.zte = self.profile.api in ('zte', 'mt60')
        self.asr = self.profile.api == 'asr'
        self.stamp = 0
        self.sample = self.pending = None
        self.band_result = dict(state='none')
        self.next_poll = 0

    def close(self):
        with self.lock:
            self.closed = True
            if self.work:
                self.work.cleanup()

    def run(self, action, *args, login=None):
        with self.lock:
            p = self.panel
            if self.router:
                raise ValueError('USB router telemetry is read-only')
            if self.closed or p not in panels():
                raise ValueError('USB-модем отключён')
            env = dict(PATH='/usr/bin:/bin:/usr/sbin:/sbin', LC_ALL='C.UTF-8', RES=str(RES),
                       PYTHON=sys.executable, USB_ID=p.vidpid, USB_PATH=p.bus, USB_INTERFACE=p.interface,
                       PEER=p.address, WEB_API=self.profile.api)
            if action == 'metrics' and self.profile.mode == 'hybrid':
                env.update(usb_at.sample(p))
                self.at_ready = bool(env.get('PROFILE_PORT'))
            process = Popen(['/bin/sh', str(DRIVER), action, *args], env=env, cwd=self.work.name,
                            text=True, errors='replace', stdin=PIPE, stdout=PIPE, stderr=DEVNULL,
                            start_new_session=True)
            try:
                # The shared ZTE handler can wait for an SMS acknowledgement
                # or restore the original data connection after a mode write.
                timeout = 44 if action == 'ussd' or (self.zte and action in ('smssend', 'setmode', 'debug')) else 16
                output, _ = process.communicate(login, timeout=timeout)
            except TimeoutExpired:
                try:
                    os.killpg(process.pid, SIGKILL)
                except ProcessLookupError:
                    pass
                process.communicate()
                raise ValueError('USB-модем не ответил') from None
            if process.returncode:
                raise ValueError('Операция недоступна на USB-модеме')
            return output.strip()

    def panel_policy(self, item):
        """The model owns the account preference. Only exceptions are per stick."""
        if (not self.directory or not item or item.get('id') != self.panel.key
                or self.profile.api not in ('zte', 'hilink')):
            return None, None
        row = item.get('luci') or {}
        key = 'usb/' + self.panel.vidpid.replace(':', '')
        model = row.get('modem') or item.get('name') or ''
        profile = resolve(key, model, row.get('firmware'))
        if profile.get('web_login') != 'factory':
            return None, None
        folder = self.directory / 'panel'
        account = profile.get('web_account', '')
        # Catalog model rules can also match an OEM suffix. An account requires
        # the exact advertised model, even in a different USB composition.
        if (not re.fullmatch('[A-Z0-9-]+', account) or
                model.strip().upper() not in (account, 'ZTE ' + account)):
            account = ''
        identity = str(row.get('imei') or '')
        stable = bool(re.fullmatch('[0-9]{15}', identity) and len(set(identity)) > 1)
        digest = sha256(((account or model) + '\0' + (identity or self.panel.bus)).encode()).hexdigest()
        manual = folder / (digest + '.manual')
        preference = folder / (account + '.enabled') if account and stable else None
        return manual, preference

    def login_options(self, item):
        with self.lock:
            manual, preference = self.panel_policy(item)
            blocked = bool(manual and manual.exists())
            return dict(preset=bool(manual and not blocked), manual=blocked,
                        account=preference.stem if preference else '',
                        automatic=bool(preference and preference.is_file()))

    def forget_login(self, item):
        with self.lock:
            _, preference = self.panel_policy(item)
            if not preference:
                raise ValueError('Не удалось определить модель модема')
            preference.unlink(missing_ok=True)

    def restore_login(self, item):
        """Use an owner-enabled model account at most once per connection."""
        if not self.directory or self.login_attempted:
            return
        with self.lock:
            if self.login_attempted or self.closed:
                return
            try:
                manual, preference = self.panel_policy(item)
                if not preference or not preference.is_file():
                    return
                self.login_attempted = True
                # Claim this stick before any I/O. A rejection, power loss or
                # timeout leaves it in manual mode, including across restarts.
                manual.touch(mode=0o600, exist_ok=False)
                self.login(PANEL_USER, PANEL_USER)
                manual.unlink()
            except (OSError, SubprocessError, ValueError):
                # Authentication is optional. Public and AT readings still work.
                return

    def login(self, user, password, *, item=None, preset=False, remember=False):
        if (not (self.huawei or self.zte) or not user or not all(isinstance(s, str) and len(s) <= 512 and not re.search(r'[\r\n\x00]', s)
                                for s in (user, password))):
            raise ValueError('Проверьте логин и пароль модема')
        with self.lock:
            marker, preference = self.panel_policy(item)
            if preset and (not marker or marker.exists()):
                raise ValueError('Введите пароль модема вручную')
            # A previous login failure or an old cookie must not mask a
            # correction made by the user. Keep this isolated to this panel.
            if self.closed or self.panel not in panels():
                raise ValueError('USB-модем отключён')
            self.login_attempted = True
            old = self.work
            self.work = TemporaryDirectory(prefix='5gm-usb-')
            try:
                (Path(self.work.name) / 'shared.sh').write_text(shared_driver())
                if self.run('login', login=user+'\n'+password+'\n') != 'ok':
                    raise ValueError('Проверьте логин и пароль модема')
            except (OSError, SubprocessError, ValueError):
                self.work.cleanup()
                self.work = old
                if marker:
                    marker.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                    marker.touch(mode=0o600)
                raise
            old.cleanup()
            self.next_poll = 0
            if preference and remember and preset and user == password == PANEL_USER:
                preference.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                preference.touch(mode=0o600)
            elif marker and not preset:
                marker.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                marker.touch(mode=0o600)

    def messages(self):
        rows = []
        for box in ('in','out'):
            data = json.loads(self.run('smsread', box))
            if not isinstance(data.get('msg'), list):
                raise ValueError('Не удалось получить SMS из панели модема')
            for entry in data['msg']:
                index = int(entry['index'])
                signature = sha256(json.dumps([box,entry['sender'],entry['timestamp'],entry['content']]).encode()).hexdigest()
                rows.append(dict(id=f'{signature}/{index}', number=entry['sender'], time=entry['timestamp'],
                                 text=entry['content'], outgoing=box=='out'))
        return rows

    def dispatch(self, operation, data):
        if self.profile.api == 'mm200':
            with self.lock:
                if operation == 'sms.list':
                    return self.messages()
                if operation == 'ussd.start' and re.fullmatch(r'[0-9*+#]{1,32}', data['code']):
                    return {'text':json.loads(self.run('ussd', data['code']))['content']}
            raise ValueError('Unsupported USB panel operation')
        if not (self.huawei or self.zte):
            raise ValueError('Unsupported USB panel operation')
        with self.lock:
            if operation == 'at.send':
                if self.closed or self.applying or not self.at_ready or self.panel not in panels():
                    raise ValueError('AT-порт недоступен.')
                return {'text': usb_at.manual(self.panel, data['command'])}
            if operation == 'modem.restart':
                return {'success': self.run('restart') == 'OK'}
            if operation == 'sms.status':
                if not self.huawei:
                    return None
                raw = self.run('smscount')
                usage = re.fullmatch(r'<LocalInbox>(\d+)</LocalInbox><LocalMaxInbox>(\d*)</LocalMaxInbox>', raw.strip())
                if usage:
                    return usage.groups()
                return None
            if operation in ('sms.list', 'sms.import'):
                if operation == 'sms.list':
                    try:
                        return self.messages()
                    except ValueError:
                        if not self.zte or not usb_at.sms_enabled(self.panel.vidpid):
                            raise
                if self.closed or self.panel not in panels() or not self.zte:
                    raise ValueError('USB SMS unavailable')
                return usb_sms.read(self.panel, include_new=operation == 'sms.import')
            if operation == 'sms.send' and re.fullmatch(r'\+?[0-9]{3,24}',data['number']) and 0 < len(data['text']) <= 8192:
                reply = json.loads(self.run('smssend',data['number'],data['text']))
            elif operation == 'sms.delete':
                index = data['id'].rsplit('/',1)[-1]
                matches = [r['id'] for r in self.messages() if r['id'].endswith('/' + index)]
                if matches != [data['id']] or not index.isdecimal():
                    raise ValueError('Список SMS изменился')
                reply = json.loads(self.run('smsdel',index))
            elif self.huawei and operation == 'ussd.start' and re.fullmatch(r'[0-9*+#]{1,160}',data['code']):
                reply = json.loads(self.run('ussd',data['code']))
                if reply.get('success'):
                    return {'text':reply['content']}
            else:
                raise ValueError('Unsupported USB panel operation')
            if not reply.get('success'):
                raise ValueError('Модем не подтвердил операцию')
            return reply

    def router_sample(self):
        p = self.panel
        if p.driver == 'lan':
            from usb_pair import Controllers
            from openstick import Expired, Panel
            if self.closed or p not in lan_panels(self.directory):
                return None
            cert = Controllers(self.directory).saved(p).get('certificate')
            if not cert:
                return None
            try:
                api = Panel(p.address, p.interface, certificate=cert, lan=True)
                if api.device != p.number or api.request('session') != {'authenticated': False}:
                    return None
            except (Expired, OSError, ValueError):
                return None
            # Never attribute the PC's Wi-Fi address or counters to the remote modem.
            return dict(backend='router', modem='5gmodem LAN', usb_private=True,
                        tether='router', tether_state='ready', signal='-', mode='-',
                        protocol='lan', data_connected=False)
        if self.closed or p not in panels():
            return None
        try:
            row = read_router(p)
        except OSError:
            if self.sample and not self.sample.get('luci', {}).get('usb_private'):
                raise
            row = None
        if not row:
            # The USB management listener works without public telemetry.
            # Discover by protocol only. No private requests before enrollment.
            # The LCD-only build can use telemetry, but has no Web login.
            if not Path(__file__).with_name('usb_pair.py').is_file():
                return None
            from usb_pair import discover
            from usb_window import dashboard
            if discover(p) or dashboard(p):
                row = dict(backend='router', modem='5gmodem USB', usb_private=True,
                           tether='router', tether_state='ready', signal='-', mode='-')
        if not row or self.closed or p not in panels():
            return None
        link = interface_network(p.interface)
        if not link:
            return None
        proto = {'cdc_ncm':'ncm', 'huawei_cdc_ncm':'ncm', 'cdc_ether':'ecm',
                 'rndis_host':'rndis'}.get(p.driver, 'dhcp')
        # USB LANs often advertise ULA addresses even on an IPv4-only
        # cellular connection. These have no external country to display.
        ip6 = link.get('ipv6')
        if ip6 and not IPv6Address(ip6.split('/')[0]).is_global:
            ip6 = None
        row.update(protocol=proto, gateway=p.address, netdev=p.interface,
                   ipaddr=link.get('ipv4') or '-', ipaddr6=ip6 or '-')
        for key in ('rx', 'tx'):
            # /tele reports rates. Statistics and the Network card use totals.
            row[key + '_bytes'] = link[key + '_bytes']
            row[key] = str(link[key + '_bytes']) + ' B'
        if self.link_since is None:
            try:
                self.link_since = activation_time(p.interface)
            except (OSError, SubprocessError, ValueError, KeyError, TypeError):
                pass
            self.link_since = self.link_since or monotonic()
        row['conn_time_sec'] = str(max(0, int(monotonic() - self.link_since)))
        return row

    def auto_debug(self, row):
        if self.profile.api != 'zte':
            return False
        profile = resolve('usb/' + self.panel.vidpid.replace(':', ''), row.get('modem'), row.get('firmware'))
        row['web_debug'] = profile.get('web_debug', '')
        if (row['web_debug'] != 'enable' or self.profile.mode != 'net' or not self.debug_switch
                or row.get('web_auth') == 'fail' or os.environ.get('FIVEGMODEM_AUTO_DEBUG') == '0'
                or not which('adb')):
            return False
        with self.lock:
            if self.closed or not self.debug_switch.reserve(self.panel):
                return False
            try:
                result = json.loads(self.run('debug'))
                return isinstance(result, dict) and result.get('success') is True
            except (OSError, ValueError, SubprocessError):
                # The stick can drop USB before replying. Do not retry a write
                # on each poll, or hide telemetry if the panel refused it.
                return False

    def read(self):
        p = self.panel
        row = self.router_sample() if self.router else json.loads(self.run('metrics'))
        if not isinstance(row, dict) or row.get('backend') != ('router' if self.router else 'hilink'):
            return None
        if self.asr and row.get('web_auth') == 'fail':
            row['modem'] = 'ASR MiFi'
        if not (row.get('modem') or row.get('imei') or row.get('conn_status') or row.get('operator_name')):
            return None
        if self.auto_debug(row):
            return None  # The returning USB device will have a new key and profile.
        name = model_alias(row.get('modem') or 'HiLink', 'usb/' + p.vidpid.replace(':',''))
        controls = self.huawei or self.zte
        capabilities = ['sms_read', 'sms_write', 'restart', 'web_access'] if controls else []
        if self.profile.api == 'mm200' and row.get('mobile_router'):
            capabilities.extend(['sms_read', 'ussd'])
        if self.asr:
            capabilities.append('web_access')
        if self.huawei:
            capabilities.extend(['ussd', 'bands', 'sms_usage'])
        if self.at_ready and controls:
            capabilities.append('at')
        row.update(path=p.key, modem=name, onbus='1', vidpid=p.vidpid, iface=p.interface,
                   iface_proto=row['protocol'] if self.router else 'dhcp',
                   no_at='0' if 'at' in capabilities else '1', bus_path=p.bus, can_restart=controls,
                   hl_modes='1' if controls else '0', can_debug=False)
        if controls:
            self.restore_login(dict(id=p.key, name=name, luci=row))
        signal = row.get('signal')
        link = dict(interface=p.interface, ipv4=row.get('ipaddr'))
        if row.get('ipaddr6') and row['ipaddr6'] != '-':
            link['ipv6'] = row['ipaddr6']
        for field in ('rx_bytes', 'tx_bytes', 'conn_time_sec'):
            value = str(row.get(field, ''))
            if re.fullmatch(r'[0-9]{1,20}', value):
                link['seconds' if field == 'conn_time_sec' else field] = int(value)
        values = {k: row[k] for k in ('csq','rssi','rsrp','rsrq','sinr') if row.get(k)}
        connected = row.get('data_connected', row.get('registration') in ('1','5'))
        # Keep the original telemetry mode separate from LuCI's formatted band string.
        mode = row.pop('network_mode', None) if self.router else row.get('mode')
        return dict(id=p.key, transport=row['backend'], name=name, bus_path=p.bus, connection=link,
                    statistics_id='web:' + p.bus + ':' + p.vidpid, details=dict(usb_id=p.vidpid),
                    mode=mode, operator=row.get('operator_name'),
                    operator_code=str(row.get('operator_mcc') or '') + str(row.get('operator_mnc') or ''),
                    sim_operator_code=row.get('sim_operator_code'),
                    state='connected' if connected else 'searching',
                    signal=int(signal) if str(signal).isdigit() else None,
                    capabilities=capabilities, sim_state=row.get('sim_state'),
                    metrics={'values':values}, luci=row)

    @property
    def applying(self):
        return self.band_result['state'] == 'pending'

    def _apply_lte(self, masks, args):
        # Called with the per-panel lock held. Publish immutable snapshots so
        # LuCI can poll applyresult while the profile owns the USB function.
        wanted = usb_at.target(masks, args)
        ident = str(monotonic())
        if wanted == usb_at.selection(masks)[1]:
            self.band_result = dict(id=ident, state='done', failed=[])
            return self.band_result

        def worker():
            failed = [dict(what='lte', why='rejected')]
            try:
                with self.lock:
                    if not self.closed and self.panel in panels():
                        usb_at.apply_bands(self.panel, masks, args)
                        failed = []
            except (OSError, ValueError, SubprocessError):
                pass
            finally:
                self.next_poll = 0
                self.band_result = dict(id=ident, state='done', failed=failed)

        result = dict(id=ident, state='pending', busy=True)
        self.band_result = result
        try:
            Thread(target=worker, name='usb-lte', daemon=False).start()
        except RuntimeError:
            self.band_result = dict(state='none')
            raise
        return result

    def bands(self, action, args):
        if not (self.huawei or self.zte):
            return {}
        if action == 'applyresult':
            return self.band_result
        if self.applying and action in ('json', 'jsonrefresh', 'mgmtjson'):
            return dict(pending=True)
        if self.applying:
            raise ValueError('LTE change in progress')
        with self.lock:
            if self.applying:
                raise ValueError('LTE change in progress')
            if action == 'setmode' and (len(args) != 1 or args[0] not in ('1','2','4','8')):
                raise ValueError('Unsupported radio mode')
            current = None
            if self.zte and usb_at.mode_profile(self.panel.vidpid):
                if self.closed or self.panel not in panels():
                    raise ValueError('USB-модем отключён')
                try:
                    current = usb_at.mode(self.panel, args[0] if action == 'setmode' else '')
                except (ValueError, OSError, SubprocessError):
                    if action == 'setmode':
                        raise
                    # A busy AT endpoint is not evidence that Auto is active.
                    current = ''
                if current and action == 'setmode':
                    return 'ok'
            if current is None:
                current = self.run('getmode')
            if action == 'getmode':
                return current
            if action == 'setmode':
                if not json.loads(self.run(action,args[0])).get('success') or self.run('getmode') != args[0]:
                    raise ValueError('Modem did not confirm mode')
                return 'ok'
            def numbers(command):
                try:
                    raw = self.run(command)
                except ValueError:
                    return []
                return sorted({int(x) for x in raw.split() if re.fullmatch(r'[1-9][0-9]{0,3}',x)})
            data = dict(currentmode=current, modes=[dict(id=i,label=t) for i,t in
                                                    [('1','Auto'),('8','2G'),('2','3G'),('4','4G')]])
            if self.zte:
                if self.profile.mode == 'hybrid' and usb_at.interface_for(self.panel.vidpid) is not None:
                    # A transient USB timeout must not turn a band-capable
                    # modem into a mode-only one on the first page load.
                    for attempt in range(2):
                        if attempt:
                            sleep(0.1)
                        masks = usb_at.sample(self.panel, bands=True)
                        if not all(name in masks for name in usb_at.BANDS.values()):
                            continue
                        def query(cmd):
                            return masks.get(usb_at.BANDS.get(cmd.upper()))
                        raw = run_profile('usb/' + self.panel.vidpid.replace(':', ''), query, bands=True)
                        if raw.get('enabled') and raw.get('supported'):
                            data = dict(shared_view(raw), mode_writable=True, **data)
                            if usb_at.band_writer(self.panel.vidpid):
                                try:
                                    usb_at.selection(masks)
                                except ValueError:
                                    break
                                data.pop('readonly', None)
                                if action == 'setall':
                                    return self._apply_lte(masks, tuple(args))
                            break
                if action == 'setall':
                    raise ValueError('Bands unavailable')
                if not data.get('supported'):
                    data['nobandctl'] = 1
                return dict(source='vendor',bands=data) if action == 'mgmtjson' else data
            groups = {'lte':'', '3g':'3g', '2g':'2g'}
            for suffix in groups.values():
                possible = numbers('supbands'+suffix)
                if possible:
                    data['supported'+suffix] = [dict(band=x) for x in possible]
                    data['enabled'+suffix] = numbers('getbands'+suffix)
            if action != 'setall':
                if not any(data.get('supported'+suffix) for suffix in groups.values()):
                    data['nobandctl'] = 1
                return dict(source='vendor',bands=data) if action == 'mgmtjson' else data
            targets = {}
            for arg in args:
                key, _, raw = arg.partition('=')
                suffix = groups.get(key)
                if suffix is None or suffix in targets:
                    raise ValueError('Invalid band group')
                available = {x['band'] for x in data.get('supported'+suffix,())}
                if raw == 'default':
                    chosen = available
                elif re.fullmatch(r'[1-9][0-9]{0,3}( [1-9][0-9]{0,3}){0,255}',raw):
                    chosen = set(map(int,raw.split()))
                else:
                    raise ValueError('Invalid bands')
                if not chosen or not chosen <= available or not data.get('enabled'+suffix):
                    raise ValueError('Unsupported bands')
                targets[suffix] = (raw,chosen)
            if not targets:
                raise ValueError('No bands specified')
            for suffix,(raw,chosen) in targets.items():
                if chosen != set(data['enabled'+suffix]):
                    if not json.loads(self.run('setbands'+suffix,raw)).get('success') or (
                            set(numbers('getbands'+suffix)) != chosen):
                        raise ValueError('Modem did not confirm bands')
            return dict(id=str(monotonic()), state='done', failed=[])


class WebModems:
    """Discover each USB panel independently. Never block MM polling on HTTP."""
    def __init__(self):
        self.pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix='usb-panel')
        self.modems = {}
        self.debug_switch = DebugSwitch()
        self.directory = None

    def device(self, item):
        modem = self.modems.get(item['id'])
        if not modem or modem.panel not in (lan_panels(self.directory) if modem.panel.driver == 'lan' else panels()):
            raise ValueError('USB-модем отключён')
        return modem

    def read(self, occupied):
        found = {p.key:p for p in panels(occupied)}
        found.update((p.key, p) for p in lan_panels(self.directory))
        for key, old in list(self.modems.items()):
            if old.panel != found.get(key):
                del self.modems[key]
                if old.pending:
                    old.pending.cancel()
                self.pool.submit(old.close)
        result = []
        now = monotonic()
        for key,panel in found.items():
            if key not in self.modems:
                self.modems[key] = WebModem(panel, self.debug_switch, self.directory)
            modem = self.modems[key]
            if modem.pending and modem.pending.done():
                try:
                    modem.sample = modem.pending.result()
                except (ValueError, OSError, SubprocessError):
                    # A lost request need not remove a working modem from the UI.
                    # Never renew its timestamp or keep it across USB re-enumeration.
                    if now - modem.stamp >= 25:
                        modem.sample = None
                    modem.next_poll = now + 5
                else:
                    modem.stamp = now
                    # A valid negative probe (e.g. unrelated USB Ethernet) is
                    # distinct from an intermittent failure during startup.
                    delay = 5 if modem.router else 0
                    modem.next_poll = now + (delay if modem.sample else 30)
                modem.pending = None
            if not modem.applying and not modem.pending and now >= modem.next_poll:
                modem.pending = self.pool.submit(modem.read)
            if modem.sample and now - modem.stamp < 25:
                result.append(modem.sample)
        return result

    def close(self):
        for modem in self.modems.values():
            if modem.pending:
                modem.pending.cancel()
        self.pool.shutdown(wait=True, cancel_futures=False)
        for modem in self.modems.values():
            modem.close()
