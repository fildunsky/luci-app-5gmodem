"""Resolve the packaged OpenWrt profiles without a second device database."""
from functools import lru_cache
from pathlib import Path
from subprocess import DEVNULL, SubprocessError, run
import re
from shutil import copy2, copytree

from radio_common import RES
from usb_rules import generate, read_layout


def shell_functions(source, names):
    for name in names:
        block = re.search(r'^' + name + r'\(\)\s*\{[^\n]*(?:(?<=\})$|.*?^\})', source, re.M | re.S)
        if not block:
            raise ValueError('Missing shared helper ' + name)
        yield block[0]


@lru_cache(maxsize=1)
def _model_rules():
    # Load pure helpers only. Sourcing the complete OpenWrt library runs init code.
    source = (RES / 'lib.sh').read_text()
    return '\n'.join(shell_functions(source, ('at_strip_ok', 'model_alias')))


@lru_cache(maxsize=256)
def model_alias(name, key=None):
    """Use exactly the same normalisation as listmodems and 5gmodem.sh."""
    if not name and not key:
        return None
    try:
        # USB product strings are data, never part of the shell program.
        reply = run(['/bin/sh', '-c', _model_rules() + '\nmodel_alias "$1" "$2"',
                     '5gmodem', name or '', key or ''], capture_output=True, text=True,
                    stdin=DEVNULL, timeout=2, check=True)
        return reply.stdout.strip() or name
    except (OSError, SubprocessError, ValueError):
        return name


def reported_model(modem):
    """Keep the original suffix when looking up a model-specific band profile."""
    return modem.get('details', {}).get('reported_model') or modem.get('name') or ''


def stage_profiles(target, *, udev=None):
    """Include new profile files, aliases, parsers and band helpers automatically."""
    target.mkdir(parents=True, exist_ok=True)
    for name in ('modem', 'modemband'):
        copytree(RES / name, target / name, dirs_exist_ok=True)
    for name in ('5gmodem.sh', 'bands.sh', 'lib.sh', 'lte-earfcn.tsv', 'apn.list', 'providers.tsv',
                 'iscompal.sh', 'android-probe.sh', 'android-cells.dex', 'gps.sh',
                 'hilink.sh', 'zte-ext.sh', 'listmodems.sh', 'mccmnc.dat'):
        copy2(RES / name, target / name)
    for parser in RES.glob('*.awk'):
        copy2(parser, target / parser.name)
    if udev is not None:
        generate(target / 'modem/usb', udev)


def profile_key(port):
    """Use the nearest physical bus. A USB controller is itself a PCI device."""
    path = Path(port).resolve()
    for dev in (path, *path.parents):
        bus = (dev / 'subsystem').resolve().name
        try:
            if bus == 'usb' and (dev / 'idProduct').exists():
                result = 'usb/' + ''.join((dev / name).read_text().strip() for name in ('idVendor', 'idProduct'))
            elif bus == 'pci':
                result = 'pci/' + ''.join((dev / name).read_text().strip().removeprefix('0x')
                                          for name in ('vendor', 'device'))
                if (dev / 'subsystem_vendor').is_file():
                    sub = (dev / 'subsystem_vendor').read_text().strip().removeprefix('0x')
                    if re.fullmatch('[0-9a-f]{4}', sub) and (RES / 'modem' / (result + '_' + sub)).is_file():
                        result += '_' + sub
                if not (RES / 'modem' / result).is_file():
                    return None
            else:
                continue
        except OSError:
            return None
        return result.lower() if valid(result.lower()) else None
    if '/platform/' in str(path):
        try:
            if Path('/sys/kernel/ccci').exists():
                ident = re.search(rb'mediatek,mt([0-9]{4})\x00', Path('/proc/device-tree/compatible').read_bytes(), re.I)
                key = 'soc/0e8d' + ident[1].decode() if ident else ''
            else:
                key = 'soc/05c6' + re.sub('[^0-9]', '', Path('/sys/devices/soc0/machine').read_text())[:4]
            if valid(key) and (RES / 'modem' / key).is_file():
                return key
        except OSError:
            pass
    return None


def valid(key):
    return isinstance(key, str) and re.fullmatch(r'(?:usb|pci|soc)/[0-9a-f]{8}(?:_[0-9a-f]{4})?', key)


def key_for(modem):
    details = (modem or {}).get('details', {})
    key = details.get('profile')
    if not key:
        key = 'usb/' + (details.get('usb_id') or '').replace(':', '').lower()
    return key if valid(key) else None


@lru_cache(maxsize=256)
def usb_layout(key):
    if not key or not re.fullmatch('usb/[0-9a-f]{8}', key):
        return None
    profile = RES / 'modem' / key
    try:
        return None if profile.is_symlink() else read_layout(profile)
    except (OSError, ValueError):
        return None


@lru_cache(maxsize=256)
def capabilities(key):
    if not valid(key):
        return {}
    def inherit(name, visited):
        if name in visited:
            return {}
        visited.add(name)
        try:
            lines = (RES / 'modem' / name).read_text().splitlines()
        except OSError:
            return {}
        result = {}
        for line in lines:
            # Follow only unconditional, literal aliases. Runtime branches stay
            # in the shell parser and never enable extra probes by inference.
            alias = re.fullmatch(r'\. "\$RES/modem/([a-z]+/[a-f0-9_]+)"', line)
            if alias and valid(alias[1]):
                result.update(inherit(alias[1], visited))
            elif re.fullmatch(r'PROFILE_[A-Z_]+=[a-zA-Z0-9_,.-]+', line):
                field, value = line.split('=', 1)
                # Sharing a parser never opts another USB ID into a port assignment.
                if name != key and (field == 'PROFILE_QMI_AT_CONFIG' or
                                    (field.startswith('PROFILE_USB_') and field != 'PROFILE_USB_CONTEXT')):
                    continue
                result[field] = value
        return result
    return inherit(key, set())


def physical_profile(modem):
    """Some MM plugins report a logical Device UID instead of a sysfs path."""
    for name in ('Physdev', 'Device'):
        physical = modem.get(name) or ''
        if physical.startswith('/sys/'):
            key = profile_key(physical)
            if key:
                return key, physical
    for port, _ in modem.get('Ports', []):
        if not re.fullmatch('[a-zA-Z0-9_.-]{1,63}', port):
            continue
        for bus in ('usbmisc', 'tty', 'wwan', 'net'):
            link = Path('/sys/class') / bus / port / 'device'
            if not link.exists():
                continue
            key = profile_key(link)
            if key:
                path = link.resolve()
                parent = next((p for p in (path, *path.parents) if (p / 'idProduct').is_file()), path)
                return key, str(parent)
    return None, modem.get('Physdev') or modem.get('Device') or ''


def control_type(modem):
    kinds = {name: kind for name, kind in modem.get('Ports', [])}
    # MMModemPortType, not a guess based on a shared vendor ID.
    types = {6: 'qmi', 7: 'mbim', 3: 'at'}
    primary = kinds.get(modem.get('PrimaryPort'))
    return types.get(primary) or next((types[k] for k in types if k in kinds.values()), 'modemmanager')


def band_file(key, model, revision='', directory=RES):
    if not valid(key):
        return None
    code = key.split('/')[1].split('_')[0]
    files = directory / 'modemband'
    model = re.sub(r'[^A-Z0-9]', '', (model or '').upper())
    if '_' in key and (files / key.split('/')[1]).is_file():
        return key.split('/')[1]
    # Prefer the exact model suffix. Ambiguous USB IDs must not pick a sibling.
    matches = [p.name for p in files.glob(code+'?*') if p.is_file() and
               re.fullmatch(r'[A-Za-z0-9_.-]+', p.name) and p.name[8] != '_'
               and model.endswith(re.sub('[^A-Z0-9]', '', p.name[8:].upper()))]
    if matches:
        return max(matches, key=len)
    fallback = code if (files / code).is_file() else None
    if len(model) < 4:
        return fallback
    revision = (revision or '').upper().replace('-', '')
    variants = [p.name for p in files.glob(code + '?*') if p.is_file() and
                re.fullmatch(r'[A-Za-z0-9_.-]+', p.name) and '-' in p.name[8:] and
                model.endswith(p.name[8:].rsplit('-', 1)[0].upper())]
    exact = [v for v in variants if revision.startswith(v[8:].upper().replace('-', ''))]
    return max(exact, key=len) if exact else fallback
