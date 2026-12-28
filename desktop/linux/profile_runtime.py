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

from profile_catalog import model_text, handler, resolve, valid, shell_functions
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
    (root / 'bin/sleep').symlink_to(busybox)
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


def cell_command(command, operation):
    """Bound the installed driver's AT transport, independent of USB IDs and model names."""
    if command == 'AT+CGMR' or re.fullmatch(
            r'AT[+^*](?:LTE_LOCK|WCDMA_LOCK|NR5G_LOCK|EMMCHLCK|CELLLOCK|CELL)\?'
            r'|AT\+QNWLOCK="common/(?:4g|lte)"', command, re.I):
        return True
    efs = r'AT\^EFS="/nv/item_files/modem/lte/rrc/csp/(?:earfcn|pci)_lock"'
    if re.fullmatch(efs, command):
        return True
    if operation == 'get':
        return False
    if re.fullmatch(efs + r',(?:0|2,"[a-f0-9]{2},[a-f0-9]{2}"|4,"(?:[a-f0-9]{2},){3}[a-f0-9]{2}")', command):
        return True
    if command in ('AT+CFUN=0', 'AT+CFUN=4', 'AT+CFUN=1', 'AT+CFUN=1,1'):
        return True
    # In particular, never clear a 3G/NR lock or change save_ctrl.
    if operation == 'off':
        return bool(re.fullmatch(r'AT[+^]LTE_LOCK|AT\+QNWLOCK="common/(?:4g|lte)",0'
                                 r'|AT\+EMMCHLCK=0|AT\^CELLLOCK=0|AT\*CELL=0', command, re.I))
    if command == 'AT+EMMCHLCK=0':
        return True
    parts = operation.split()
    ear = parts[1]
    if parts[0] == 'arfcn':
        return bool(re.fullmatch(
            rf'AT\+QNWLOCK="common/lte",1,{ear},0|AT\+EMMCHLCK=1,7,0,{ear},,3'
            rf'|AT\^CELLLOCK=1,"03",0,{ear}|AT\*CELL=1,3,[0-9]{{1,3}},{ear},0', command, re.I))
    pci = parts[2]
    return bool(re.fullmatch(
        rf'AT[+^]LTE_LOCK={pci},{ear}|AT\+QNWLOCK=(?:"common/lte",2|"common/4g",1),{ear},{pci}'
        rf'|AT\+EMMCHLCK=1,7,0,{ear},{pci},3|AT\^CELLLOCK=1,"03",1,{ear},{pci}'
        rf'|AT\*CELL=2,3,0,{ear},{pci}', command, re.I))


def run_profile(key, query, *, model='', mode='4G', revision='', bands=False, resources=RES,
                context=None, trace=None, proto="", owner="", product="", cell=None, expected="", temperature=None):
    busybox = which('busybox')
    if not busybox or not valid(key):
        return {}
    model = model_text(model) or ''
    policy = resolve(key, model, revision, proto=proto, owner=owner, product=product, directory=resources)
    profile = handler(key, policy, bands, resources)
    if not profile or not (resources / ('modemband' if bands else 'modem') / profile).is_file():
        return {}
    if cell is not None:
        if not bands or trace is not None or not re.fullmatch(
                r'get|off|arfcn [0-9]{1,5}|cell [0-9]{1,5} [0-9]{1,3}', cell):
            raise ValueError('Invalid cell operation')
        if cell.startswith('cell ') and int(cell.split()[2]) > 503:
            return {}
    tree, fields = _prepare(resources, busybox)
    root = Path(tree.name)
    env = dict(PATH=str(root / 'bin'), LC_ALL='C', RES=str(root), VIDPID=key, MODEL=model,
               MODE_NUM={'2G': '0', '3G': '2', '4G': '7', '4G+': '7', '5G': '11', '5G | 4G': '13'}.get(mode, ''),
               MODE={'2G': 'GSM', '3G': 'UMTS', '4G': 'LTE', '4G+': 'LTE-A',
                     '5G': '5G NR', '5G | 4G': '5G NSA'}.get(mode, '-'),
               PROFILE_FAMILY=policy.get('family', ''), FIELDS=' '.join(fields))
    if cell is not None:
        if expected and not re.fullmatch(r'off|arfcn [0-9]{1,5}|cell [0-9]{1,5} [0-9]{1,3}', expected):
            raise ValueError('Invalid expected lock')
        env['CELL_EXPECTED'] = expected
        env['CELL_REQUEST'] = cell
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
        # Pass only this owner's small FM350 filter state across isolated
        # profile runs. /dev/null is the runner's synthetic transport.
        sensor = path / 'tmp/5gmodem/temp_null'
        if not bands and temperature and temperature.get('previous'):
            sensor.write_text(temperature['previous'])
        (path / 'framework').symlink_to(root / 'framework')
        deadline = monotonic() + (40 if cell is not None else 10)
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
                    if cell is not None:
                        command = raw.decode('ascii').strip()
                        allowed = cell_command(command, cell)
                    if trace is not None:
                        trace['commands' if allowed else 'blocked'].append(command)
                    reply = query(command) if allowed else None
                    if (command.upper() in ('ATI', 'AT+CGMM', 'AT+GMM', 'AT+CGMI', 'AT+GMI')
                            and isinstance(reply, str) and (len(reply) > 1024 or
                                not re.fullmatch(r'[\t\r\n -~]*', reply))):
                        reply = None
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
        if not bands and temperature is not None and sensor.is_file():
            temperature['previous'] = sensor.read_text()[:128]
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
