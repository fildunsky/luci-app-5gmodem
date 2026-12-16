"""Run installed OpenWrt profile parsers against a read-only AT transport."""
import atexit
from contextlib import suppress
from functools import lru_cache
import json
import os
from pathlib import Path
import re
from select import select
from shutil import which
from signal import SIGKILL
from subprocess import Popen, PIPE, DEVNULL, TimeoutExpired
from tempfile import TemporaryDirectory
from time import monotonic

from profile_catalog import handler, resolve, valid, shell_functions
from radio_common import RES


@lru_cache(maxsize=2)
def _prepare(resources, busybox):
    # Keep one private tree per runner. Aliases in the packaged profiles source
    # their siblings using both $RES and absolute OpenWrt paths.
    temp = TemporaryDirectory(prefix='5gm-profiles-')
    atexit.register(temp.cleanup)
    root = Path(temp.name)
    (root / 'bin').mkdir()
    for tool in ('awk basename cat cut date dirname echo expr grep head hexdump ls md5sum od '
                 'printf readlink sed seq sort tail tr uniq wc xargs base64 strings').split():
        # Debian's BusyBox awk may be built without log(), used in LTE RSSI.
        binary = which('awk') if tool == 'awk' else None
        (root / 'bin' / tool).symlink_to(binary or busybox)
    (root / 'bin/busybox').write_text('#!/bin/sh\ncase "$1" in awk|sed|grep) exec "'+busybox+'" "$@";; esac\nexit 1\n')
    (root / 'bin/busybox').chmod(0o700)
    def adapt(text):
        return (text.replace('/tmp/', './tmp/').replace('/usr/share/5gmodem', str(root))
                .replace('/var/lock/', './tmp/').replace('/usr/bin/sms_tool', 'sms_tool'))
    for folder in ('modem', 'modemband'):
        for src in (resources / folder).rglob('*'):
            if src.is_file():
                dest = root / src.relative_to(resources)
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_text(adapt(src.read_text()))
    for src in [resources / 'lte-earfcn.tsv', resources / 'iscompal.sh', *resources.glob('*.awk')]:
        if src.is_file():
            (root / src.name).write_text(adapt(src.read_text()))
    source = (resources / '5gmodem.sh').read_text()
    bands = (resources / 'bands.sh').read_text()
    helpers = list(shell_functions(source, ('band3g', 'earfcn2band', 'band4g', 'band5g')))
    helpers.extend(shell_functions((resources / 'lib.sh').read_text(), ('digits_of', 'operator_clean', 'at_strip_ok', 'model_alias', 'sig_percent')))
    helpers.append(bands[bands.index('hextobands() {'):bands.index('_celllock_effective() {')])
    (root / 'framework').write_text(adapt('\n'.join(helpers)))
    fields = {v: k for k, v in re.findall(r'"(\w+)":"\$\{_J_([A-Z][A-Z_0-9]*)\}"', source)}
    fields['NEIGHBORS'] = 'neighbors'
    return temp, fields


def readable(command):
    """Only permit queries, including compound queries used by existing profiles."""
    if command.upper() == 'AT@ERRC:PCELL_SCELL_MEASUREMENT_INFO()':
        return True
    if len(command) > 512 or not command.upper().startswith('AT'):
        return False
    body = command[2:].upper().removesuffix(';')
    for part in body.split(';'):
        # Exact measurement selectors, never a general numeric assignment.
        if part in ('+GTSENRDTEMP=1', '+MTSM=1', '#TEMPSENS=2', '+CMGRMI=4',
                    '^CELLINFO=1', '+XMCI=1', '%GETCFG="BAND"', '+CSYSSEL="LTE_BAND"',
                    '+CSYSSEL="NSA_NR5G_BAND"', '+CSYSSEL="NR5G_BAND"'):
            continue
        if re.fullmatch(r'%MEAS="(?:0|4|5|6|8|97)"', part):
            continue
        if not re.fullmatch(r'(?:I[0-9]?|[+$^!#%*][A-Z0-9_]+(?:=?\?|="[-A-Z0-9_ /]+")?)', part):
            return False
        if part.endswith('?') or re.fullmatch(r'I[0-9]?', part):
            continue
        if '=' in part:
            if not re.fullmatch(r'\+(?:QENG|QNWPREFCFG|QCFG|QNWLOCK|QNETDEVSTATUS|QMBNCFG|QMAP|GTCCINFO)="[-A-Z0-9_ /]+"', part):
                return False
        elif part not in ('+CSQ', '+CESQ', '+CGMM', '+CGMI', '+CGMR', '+CGSN', '+GMI', '+GMM',
                           '+GMR', '+CIMI', '+CCID', '+ICCID', '+QCCID', '+QSPN', '+QNWINFO', '+QCAINFO', '+QTEMP',
                           '+QRSRP', '+QRSRQ', '+QSINR', '+QCSQ', '+GTCCINFO', '$QCSQ', '^VERINFO',
                           '!GSTATUS', '!LTEINFO', '^HCSQ', '^SYSINFOEX', '+GSN', '+TEMP', '+CPMUTEMP',
                           '+CCPUTEMP', '+CGCELLI', '+CGNWS', '^ICCID', '+QCIMI', '+ECSQ', '+ECELL',
                           '+LTEINFO', '+LCAINFO', '+BINFO', '+BMTCELLINFO', '+ZRSSI', '*READVER',
                           '#CQI', '#LAPS', '#SERVINFO', '#RFSTS', '#MONI', '^MONNC', '^MONSC',
                           '^MONSSC', '%BANDCAP', '%PCONI'):
            return False
    return True


def measurement(command):
    # MM owns the indication settings. Preserve the query and drop the
    # indication-mode change in these known compound profile requests.
    return {
        'AT+CEREG=2;+CEREG?': 'AT+CEREG?',
        'AT+XCCINFO=1;+XCCINFO?': 'AT+XCCINFO?',
        'AT+XLEC?;+XMCI=1;+XCCINFO=1;+XCCINFO?': 'AT+XLEC?;+XMCI=1;+XCCINFO?',
    }.get(command.upper(), command.removesuffix(';'))


def run_profile(key, query, *, model='', mode='4G', revision='', bands=False, resources=RES,
                context=None, trace=None, proto="", owner="", product=""):
    busybox = which('busybox')
    if not busybox or not valid(key):
        return {}
    policy = resolve(key, model, revision, proto=proto, owner=owner, product=product, directory=resources)
    profile = handler(key, policy, bands, resources)
    if not profile or not (resources / ('modemband' if bands else 'modem') / profile).is_file():
        return {}
    tree, fields = _prepare(resources, busybox)
    root = Path(tree.name)
    env = dict(PATH=str(root / 'bin'), LC_ALL='C', RES=str(root), VIDPID=key, MODEL=model,
               MODE_NUM={'2G': '0', '3G': '2', '4G': '7', '4G+': '7', '5G': '11', '5G | 4G': '13'}.get(mode, ''),
               MODE={'2G': 'GSM', '3G': 'UMTS', '4G': 'LTE', '4G+': 'LTE-A',
                     '5G': '5G NR', '5G | 4G': '5G NSA'}.get(mode, '-'),
               PROFILE_FAMILY=policy.get('family', ''), FIELDS=' '.join(fields))
    for name in ('MODE_NUM', 'MODE', 'CSQ', 'CSQ_PER', 'COPS_MCC', 'COPS_MNC'):
        value = (context or {}).get(name)
        if value is not None and re.fullmatch(r'[0-9A-Za-z +.-]{1,16}', str(value)):
            env[name] = str(value)
    if trace is not None:
        trace.update(commands=[], blocked=[], complete=False)
        env['AUDIT'] = '1'
    with TemporaryDirectory(dir=root) as work:
        path = Path(work)
        (path / 'tmp/5gmodem').mkdir(parents=True)
        (path / 'framework').symlink_to(root / 'framework')
        deadline = monotonic() + 10
        with Popen([busybox, 'ash', str(Path(__file__).with_name('profile-run.sh')),
                    'bands' if bands else 'metrics', profile], cwd=work, env=env, stdin=PIPE, stdout=PIPE,
                   stderr=DEVNULL, start_new_session=True, bufsize=0) as child:
            try:
                for _ in range(40):
                    left = deadline - monotonic()
                    if left <= 0 or not select([child.stdout], [], [], left)[0]:
                        return {}
                    raw = child.stdout.readline(514)
                    if not raw:
                        break
                    if not raw.endswith(b'\n'):
                        return {}
                    command = measurement(raw.decode('ascii').strip())
                    allowed = readable(command)
                    if trace is not None:
                        trace['commands' if allowed else 'blocked'].append(command)
                    reply = query(command) if allowed else None
                    if isinstance(reply, str) and 0 < len(reply) <= 65536:
                        (path / 'reply').write_text(reply.replace('\r', '').rstrip('\n') + '\n')
                        child.stdin.write(b'ok\n')
                    else:
                        child.stdin.write(b'error\n')
                else:
                    return {}
                if child.wait(timeout=1):
                    return {}
            except (TimeoutExpired, OSError, UnicodeError):
                return {}
            finally:
                if child.poll() is None:
                    with suppress(ProcessLookupError):
                        os.killpg(child.pid, SIGKILL)
        with (path / 'result').open('rb') as handle:
            pairs = handle.read(131072).decode(errors='replace').split('\0')
        data = dict(zip(pairs[::2], pairs[1::2]))
        if data.pop('_complete', None) != '1':
            return {}
        if trace is not None:
            trace.update(complete=True, fields=data.copy())
        if bands:
            return data
        for field in ('MODE', 'CSQ', 'CSQ_PER', 'COPS_MCC', 'COPS_MNC'):
            if field in env and data.get(field) == env[field]:
                data.pop(field, None)
        out = {fields[k]: v for k, v in data.items() if k in fields and k not in ('REG', 'MODEL', 'MODE_NUM') and v not in ('', '-', 'ERROR')}
        if 'neighbors' in out:
            raw = out.pop('neighbors')
            with suppress(ValueError):
                cells = json.loads('[' + raw + ']')
                if all(isinstance(cell, dict) for cell in cells):
                    out['neighbors'] = cells
        return out
