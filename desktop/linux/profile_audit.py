"""Offline cross-check of the Linux adapter against the OpenWrt profile fixtures."""
from collections import Counter
import re
from shutil import which

from profile_catalog import RES, band_file, resolve, valid
from profile_runtime import run_profile

FIXTURES = RES.parents[3] / 'tools/profile-smoke/fixtures'


def profiles(root=RES):
    for path in sorted((root / 'modem').glob('*/*')):
        if path.is_file() and not path.name.startswith('_'):
            key = path.relative_to(root / 'modem').as_posix()
            yield key, '', False, path.name
    for path in sorted((root / 'modemband').iterdir()):
        if path.is_file() and not path.name.startswith('_'):
            name = path.name
            code = name if name[8:9] == '_' else name[:8]
            bus = next((b for b in ('usb', 'pci', 'soc') if (root / 'modem' / b / code).is_file()), 'usb')
            key = bus + '/' + code
            # A legacy unsuffixed handler can still describe a single region.
            model = name[8:] or resolve(key, directory=root).get('base_variant', '')
            yield key, model, True, name


def answer(folder, command):
    lines = []
    for part in command.split(';'):
        name = part.upper().removeprefix('AT').replace('"', '').replace('=?', '_TEST')
        name = re.sub('[^A-Z0-9]+', '_', name.replace('?', '_GET').replace('=', '_SET_')).strip('_')
        file = folder / (name + '.txt')
        if file.is_file():
            lines.extend(line for line in file.read_text(errors='replace').splitlines() if not line.startswith('##'))
    return '\r\n'.join(lines) if lines else None


def replay(key, model, bands, fixture=None):
    context = dict(MODE_NUM='7', MODE='LTE', CSQ='20', CSQ_PER='64', COPS_MCC='250', COPS_MNC='01')
    if fixture and (fixture.parent / 'init').is_file():
        for pair in (fixture.parent / 'init').read_text().split(';'):
            name, _, value = pair.strip().partition('=')
            if name in context:
                context[name] = value.strip('"')
    trace = {}
    run_profile(key, lambda command: answer(fixture.parent, command) if fixture else None,
                model=model, bands=bands, trace=trace, context=context)
    if not trace.get('complete'):
        raise RuntimeError('Profile failed to finish: ' + key + model)
    mismatches = []
    if fixture:
        for line in fixture.read_text().splitlines():
            field, sep, expected = line.partition('=')
            if not sep or field.startswith('#'):
                continue
            if bands:
                field = {'getinfo': 'info', 'getmode': 'currentmode', 'getsupportedmodes': 'modes'}.get(field, field)
                field = field.replace('getsupportedbands', 'supported').replace('getbands', 'enabled')
            actual = trace['fields'].get(field, '').replace('\n', '|')
            # Unsupported groups are omitted by the Linux adapter.
            if bands and expected == 'Unsupported' and not actual:
                continue
            if actual != expected:
                mismatches.append(field)
    return trace, mismatches


def dial_paths(root=RES):
    """Fail the inventory on a new netifd protocol until its Linux owner is known."""
    from dialer import DIRECT_PROTOCOLS
    lib = (root / 'lib.sh').read_text()
    groups = {name: set(values.split('|')) for name, values in
              re.findall(r'^\s*(\w+)\)\s+_PCL="([^"]+)"', lib, re.M)}
    protocols = groups['modem']
    paths = {
        'managed': {'modemmanager'},
        'MM or reserved USB port (driver framing)': set(DIRECT_PROTOCOLS.values()),
        'via MM plugin': {'ncm', '3g', 'wwan', 'ppp'},
        'partial (FM350 USB, configured APN)': {'fibocom'},
        'netifd specific': {'atc', 'mbimp', 'xmm'},
    }
    covered = set().union(*paths.values())
    if covered != protocols or sum(map(len, paths.values())) != len(protocols):
        raise RuntimeError('Review Linux dial support for: ' + ', '.join(sorted(covered ^ protocols)))
    return {name: sorted(values) for name, values in paths.items()}


def audit():
    if not which('busybox') or not FIXTURES.is_dir():
        raise SystemExit('Run from a checkout with BusyBox installed')
    print(dial_paths())
    counts = Counter()
    seen = set()
    for key, model, bands, name in profiles():
        if not valid(key) or (bands and band_file(key, model) != name):
            raise RuntimeError('Unreachable profile ' + name)
        counts['bands' if bands else 'metrics'] += 1
        trace, _ = replay(key, model, bands)
        counts['profiles with skipped commands'] += bool(trace['blocked'])
        for fixture in sorted((FIXTURES / name).glob('*/expect.' + ('band' if bands else 'modem'))):
            seen.add(fixture)
            trace, mismatch = replay(key, model, bands, fixture)
            if mismatch:
                print(fixture.relative_to(FIXTURES), ','.join(mismatch), 'skipped:', len(trace['blocked']))
            counts['different' if mismatch else 'matched'] += 1
    for file in sorted(set(FIXTURES.glob('*/*/expect.*')) - seen):
        print('Missing fixture target', file.relative_to(FIXTURES))
        counts['missing'] += 1
    print(dict(counts))
    return counts['different'] + counts['missing']


if __name__ == '__main__':
    raise SystemExit(bool(audit()))
