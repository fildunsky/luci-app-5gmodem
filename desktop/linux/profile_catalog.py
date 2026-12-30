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
    catalog = (RES / 'modem/catalog.sh').read_text()
    return catalog + '\n'.join(shell_functions(source, ('at_strip_ok', 'model_alias')))


def model_text(value):
    if (isinstance(value, str) and len(value) <= 128 and value.isprintable()
            and '\ufffd' not in value):
        return value.strip() or None
    return None


def model_alias(name, key=None):
    # Reject binary log streams before caching or passing a model to the shell.
    return _model_alias(model_text(name), key)


@lru_cache(maxsize=256)
def _model_alias(name, key=None):
    """Use exactly the same normalisation as listmodems and 5gmodem.sh."""
    if not name and not key:
        return None
    # Some built-in QMI modems report the literal model "0". As on OpenWrt,
    # the board identifies the integrated modem, never a USB or PCI device.
    if key and key.startswith('soc/') and (not name or name.strip() == '0'):
        for source in ('/proc/device-tree/model', '/sys/firmware/devicetree/base/model',
                       '/sys/devices/soc0/machine'):
            try:
                board = Path(source).read_text().partition('\0')[0].strip()
            except (OSError, UnicodeError):
                continue
            if board and board != '0' and board.isprintable():
                name = board
                break
    try:
        # USB product strings are data, never part of the shell program.
        reply = run(['/bin/sh', '-c', _model_rules() + '\n_catalog_dir=$3\nmodel_alias "$1" "$2"',
                     '5gmodem', name or '', key or '', RES / 'modem'], capture_output=True, text=True,
                    stdin=DEVNULL, timeout=2, check=True)
        return reply.stdout.strip() or name
    except (OSError, SubprocessError, ValueError):
        return name


def reported_model(modem):
    """Keep the original suffix when looking up a model-specific band profile."""
    return model_text(modem.get('details', {}).get('reported_model')) or model_text(modem.get('name')) or ''


def stage_profiles(target, *, udev=None):
    """Include new profile files, aliases, parsers and band helpers automatically."""
    target.mkdir(parents=True, exist_ok=True)
    for name in ('modem', 'modemband'):
        copytree(RES / name, target / name, dirs_exist_ok=True)
    for name in ('5gmodem.sh', 'bands.sh', 'cell-trial.sh', 'lib.sh', 'lte-earfcn.tsv', 'apn.list', 'operator-brands.list', 'providers.tsv',
                 'iscompal.sh', 'android-probe.sh', 'android-cells.dex', 'gps.sh',
                 'hilink.sh', 'zte-ext.sh', 'extip-common.sh', 'listmodems.sh', 'mccmnc.dat'):
        copy2(RES / name, target / name)
    for parser in RES.glob('*.awk'):
        copy2(parser, target / parser.name)
    if udev is not None:
        generate(target / 'modem/usb', udev)


def _known_profile(key):
    return valid(key) and ((RES / 'modem' / key).is_file()
                           or bool({'metrics', 'bands', 'variants'} & resolve(key).keys())
                           or _conditional_pci(key))


@lru_cache(maxsize=64)
def _conditional_pci(key):
    # Some PCI IDs identify a chipset. Select their reader only after CGMM.
    if not key.startswith('pci/'):
        return False
    try:
        lines = (RES / 'modem/catalog.tsv').read_text().splitlines()
    except OSError:
        return False
    return any(line.startswith(key + '\t') and re.search(r'\smetrics=', line)
               for line in lines)


def _soc_profile(path):
    """Resolve SoC IDs from kernel data, keeping USB/PCI devices on their own bus."""
    mtk = Path('/sys/kernel/ccci').exists()
    vendor = '0e8d' if mtk else '05c6'
    pattern = rb'mediatek,mt([0-9]{4})' if mtk else rb'qcom,(?:msm|apq|sdm|sm)([0-9]{4})'
    for source in (path / 'of_node/compatible', Path('/proc/device-tree/compatible'),
                   Path('/sys/firmware/devicetree/base/compatible')):
        try:
            entries = source.read_bytes().split(b'\0')
        except OSError:
            continue
        for entry in entries:
            match = re.fullmatch(pattern + rb'(?:-.*)?', entry, re.I)
            if match:
                key = 'soc/' + vendor + match[1].decode()
                if _known_profile(key):
                    return key
    if not mtk:
        for source in ('/sys/devices/soc0/machine', '/sys/bus/soc/devices/soc0/machine'):
            try:
                machine = Path(source).read_text()
            except (OSError, UnicodeError):
                continue
            match = re.search(r'(?:msm|apq|sdm|sm)\s*([0-9]{4})(?!\d)', machine, re.I)
            key = 'soc/' + vendor + (match[1] if match else re.sub('[^0-9]', '', machine)[:4])
            if _known_profile(key):
                return key
    return None


def _platform_node(path):
    # MM can point at the bam-dmux child instead of its remote processor.
    for parent in (path, *path.parents):
        if re.fullmatch(r'[^:]+\.remoteproc(?::[^:]+)?', parent.name):
            base = parent.name.split(':', 1)[0]
            return parent.parent if parent.parent.name == base else parent.with_name(base)
    return path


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
                    if re.fullmatch('[0-9a-f]{4}', sub) and _known_profile(result + '_' + sub):
                        result += '_' + sub
                if not _known_profile(result):
                    return None
            else:
                continue
        except OSError:
            return None
        return result.lower() if valid(result.lower()) else None
    node = _platform_node(path)
    if 'platform' in path.parts or node.name.endswith('.remoteproc'):
        return _soc_profile(node)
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
        result = {}
        # A shared metric parser does not imply the same USB configuration.
        def allowed(field):
            return name == key or not (field == 'PROFILE_QMI_AT_CONFIG' or
                                       (field.startswith('PROFILE_USB_') and field != 'PROFILE_USB_CONTEXT'))
        for field, value in resolve(name).items():
            if field.startswith('PROFILE_') and allowed(field):
                result[field] = value
        try:
            lines = (RES / 'modem' / name).read_text().splitlines()
        except OSError:
            return result
        for line in lines:
            # Follow only unconditional, literal aliases. Runtime branches stay
            # in the shell parser and never enable extra probes by inference.
            alias = re.fullmatch(r'\. "\$RES/modem/([a-z]+/[a-f0-9_]+)"', line)
            if alias and valid(alias[1]):
                result.update(inherit(alias[1], visited))
            elif re.fullmatch(r'PROFILE_[A-Z_]+=[a-zA-Z0-9_,.-]+', line):
                field, value = line.split('=', 1)
                if allowed(field):
                    result.setdefault(field, value)
        return result
    return inherit(key, set())


def physical_profile(modem):
    """Some MM plugins report a logical Device UID instead of a sysfs path."""
    for name in ('Physdev', 'Device'):
        physical = modem.get(name) or ''
        if physical.startswith('/sys/'):
            key = profile_key(physical)
            if key:
                return key, str(_platform_node(Path(physical).resolve())) if key.startswith('soc/') else physical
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
                if key.startswith('soc/'):
                    return key, str(_platform_node(path))
                parent = next((p for p in (path, *path.parents) if (p / 'idProduct').is_file()), path)
                return key, str(parent)
    return None, modem.get('Physdev') or modem.get('Device') or ''


def control_type(modem):
    kinds = {name: kind for name, kind in modem.get('Ports', [])}
    # MMModemPortType, not a guess based on a shared vendor ID.
    types = {6: 'qmi', 7: 'mbim', 3: 'at'}
    primary = kinds.get(modem.get('PrimaryPort'))
    return types.get(primary) or next((types[k] for k in types if k in kinds.values()), 'modemmanager')


@lru_cache(maxsize=512)
def _resolve(root, key, model, revision, proto, owner, product, family):
    directory = root / 'modem'
    if not (directory / 'catalog.tsv').is_file():
        return ()
    env = dict(PATH='/usr/bin:/bin', LC_ALL='C', CAT_KEY=key, CAT_MODEL=model,
               CAT_REV=revision, CAT_PROTO=proto, CAT_OWNER=owner, CAT_PRODUCT=product,
               CAT_FAMILY=family)
    result = run(['awk', '-f', directory / 'resolve.awk', directory / 'catalog.tsv'],
                 stdin=DEVNULL, capture_output=True, check=True, text=True, timeout=2, env=env)
    return tuple(line.split('=', 1) for line in result.stdout.splitlines())


def resolve(key, model='', revision='', *, proto='', owner='', product='', family='', directory=None):
    """Same policy as OpenWrt. Never cache by VID:PID alone."""
    if not valid(key):
        return {}
    fields = (model, revision, proto, owner, product, family)
    if any(v and (not isinstance(v, str) or chr(0) in v or len(v) > 1024) for v in fields):
        return {}
    return dict(_resolve(directory or RES, key, *(v or '' for v in fields)))


def for_modem(modem):
    if not modem:
        return {}
    info = modem.get('details', {})
    key = key_for(modem)
    return {**capabilities(key), **resolve(key, reported_model(modem), info.get('firmware'),
                                          proto=modem.get('control'), owner=modem.get('transport'),
                                          product=info.get('product'))}


def handler(key, fields, bands, directory=RES):
    if not valid(key):
        return None
    if bands:
        name = fields.get('bands')
        if not name and not fields.get('variants'):
            # Retain exact, locally installed profiles from before the catalog.
            name = key.split('/')[1]
        if name and re.fullmatch(r'[a-z0-9]{8}[A-Za-z0-9_.-]*', name) and (directory / 'modemband' / name).is_file():
            return name
    else:
        name = fields.get('metrics', key)
        if valid(name) and (directory / 'modem' / name).is_file():
            return name
    return None


def band_file(key, model, revision='', directory=RES):
    return handler(key, resolve(key, model, revision, directory=directory), True, directory)
