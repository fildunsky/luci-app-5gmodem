"""Known local service units and shared LuCI ping presets. No service activation."""
from functools import lru_cache
import json
from pathlib import Path
import re
from subprocess import run, DEVNULL, SubprocessError

# Match the initial background selected by OpenWrt's seed_widgets.sh.
DEFAULT_CARD_BACKGROUND = 'icon'

SERVICES = {
    'ssclash': ('SSClash-Go', ('ssclash-go',)),
    'clash': ('SSClash', ('ssclash', 'clash')),
    'nikki': ('Nikki', ('nikki',)),
    'zapret': ('Zapret', ('zapret', 'zapret2')),
    'zerotier': ('ZeroTier', ('zerotier-one', 'zerotier')),
}


@lru_cache(maxsize=1)
def presets():
    from luci_host import STATIC
    data = (STATIC / 'resources/view/modem5g/5gsettings.js').read_text()
    block = re.search(r'var PING_HOSTS = \[(.*?)\n\];', data, re.S)
    return dict(re.findall(r"\[\s*'([a-z0-9.-]+)',\s*'([^']+)'\s*\]", block[1])) if block else {}


LCD_PANEL = Path('/run/almond-lcd-ui/ssclash-service')


def panel_config(text):
    """Use only the configured port and scheme. The browser supplies the host."""
    match = re.search(r"""(?m)^\s*(?:addr|(?:export )?SSCLASH_ADDR)=["']?[^\s]*:([0-9]{1,5})(?:["']|\s|$)""", text)
    if not match or not 1 <= int(match[1]) <= 65535:
        return {}
    return {'port': int(match[1]), 'scheme': 'https' if re.search(r'(?m)^\s*(?:export )?SSCLASH_TLS_CERT=.', text) else 'http'}


def go_panel(status):
    if LCD_PANEL.is_file():
        try:
            status.update(present=True, **panel_config(LCD_PANEL.read_text()))
            # The web server and the routing engine have separate lifetimes.
            result = run([str(LCD_PANEL), 'status'], stdin=DEVNULL, capture_output=True,
                         timeout=2, text=True, check=True)
            status['running'] = int(json.loads(result.stdout).get('running') == 1)
        except (OSError, SubprocessError, ValueError, AttributeError):
            pass
        return
    for name in ('ssclash-go', 'ssclash'):
        path = Path('/etc/default') / name
        if path.is_file():
            try:
                config = panel_config(path.read_text())
                if config:
                    status.update(config)
                    return
            except OSError:
                pass


def service_status(requested, selected):
    keys = [key for key in SERVICES if key in selected and key in requested.split(',')]
    if not keys:
        return {'svc': {}}
    units = {unit: key for key in keys for unit in SERVICES[key][1]}
    states = {}
    if Path('/run/systemd/system').is_dir():
        try:
            reply = run(['systemctl', 'show', '-p', 'Id,LoadState,ActiveState',
                         *(unit + '.service' for unit in units)],
                        stdin=DEVNULL, capture_output=True, timeout=3, text=True)
            for section in reply.stdout.split('\n\n'):
                info = dict(line.split('=', 1) for line in section.splitlines() if '=' in line)
                key = units.get(info.get('Id', '').removesuffix('.service'))
                if key and info.get('LoadState') == 'loaded':
                    states[key] = states.get(key, False) or info.get('ActiveState') == 'active'
        except (OSError, SubprocessError):
            pass
    else:
        for unit, key in units.items():
            service = Path('/etc/init.d') / unit
            if service.is_file():
                try:
                    code = run([str(service), 'status'], stdin=DEVNULL, stdout=DEVNULL,
                               stderr=DEVNULL, timeout=2).returncode
                    states[key] = states.get(key, False) or code == 0
                except (OSError, SubprocessError):
                    pass
    result = {key: {'running': int(states.get(key, False)), 'present': key in states} for key in keys}
    if 'ssclash' in result:
        go_panel(result['ssclash'])
    if states.get('zerotier'):
        try:
            rows = json.loads(run(['ip', '-j', '-4', 'addr', 'show'], capture_output=True, timeout=2).stdout)
            result['zerotier']['ip'] = next((a['local'] for r in rows if r['ifname'].startswith('zt')
                                             for a in r.get('addr_info', []) if a.get('scope') == 'global'), '')
        except (OSError, SubprocessError, ValueError, KeyError):
            pass
    return {'svc': result}
