"""Optional measurements via the modem owner's QMI or MBIM proxy."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import re
from shutil import which
from subprocess import DEVNULL, run, TimeoutExpired, SubprocessError
import sys
from time import monotonic

from profile_catalog import for_modem, handler, key_for, reported_model
from profile_runtime import run_profile
from radio_common import RES, csq_from_rssi, lte_details, radio_signal_percent
from connection import NetworkError
from serial_at import exchange, exclusive_port, reserved_port


def proxy_endpoint(port):
    """Require the listener matching the USB driver or native WWAN port."""
    try:
        if re.fullmatch(r"wwan[0-9]+qmi[0-9]+", port):
            if not (Path("/sys/class/wwan") / port).exists():
                return None
            transport = "qmi"
        elif re.fullmatch(r"cdc-wdm[0-9]+", port):
            driver = Path("/sys/class/usbmisc") / port / "device/driver"
            transport = {"cdc_mbim": "mbim", "qmi_wwan": "qmi"}.get(driver.resolve().name)
        else:
            return None
        if not transport:
            return None
        listeners = (row.split() for row in Path("/proc/net/unix").read_text().splitlines())
        for fields in listeners:
            if len(fields) == 8 and fields[3] == "00010000" and fields[7] == f"@{transport}-proxy":
                return transport, fields[6]
    except OSError:
        return None


def proxy_transport(port):
    endpoint = proxy_endpoint(port)
    return endpoint[0] if endpoint else None


def proxy_nas(port, command, *, require=None):
    qmicli = which("qmicli")
    endpoint = proxy_endpoint(port)
    transport = endpoint[0] if endpoint else None
    if not qmicli or not transport or (require and require != transport):
        return None
    try:
        response = run([qmicli, "-p", "--device-open-" + transport, "-d", "/dev/" + port,
                        command], capture_output=True, text=True,
                       env={**os.environ, "LC_ALL": "C"}, stdin=DEVNULL, timeout=3)
    except (OSError, TimeoutExpired):
        return None
    return response.stdout if response.returncode == 0 and proxy_endpoint(port) == endpoint else None


def mm_wwan_qmi(modem, flag):
    port = modem.get("primary_port") or ""
    return (modem.get("transport") == "mm" and modem.get("control") == "qmi"
            and re.fullmatch(r"wwan[0-9]+qmi[0-9]+", port)
            and port in modem.get("ports", []) and for_modem(modem).get(flag) == "1")


def proxy_lte(modem):
    if not modem or modem.get("state") != "connected" or modem.get("mode") != "4G":
        return False
    if modem.get("control") in (None, "mbim"):
        return bool(for_modem(modem).get("PROFILE_MBIM_NAS"))
    return bool(mm_wwan_qmi(modem, "mm_wwan_nas"))


def proxy_band(port, details=None):
    report = proxy_nas(port, "--nas-get-rf-band-info") or ""
    band = parse_rf_band(report)
    if band and details is not None:
        # A multi-RAT report may contain another technology's bandwidth first.
        widths = re.findall(r"Radio Interface:\s*'lte'\s+Bandwidth:\s*'([0-9._-]+)'", report, re.I)
        if len(widths) == 1 and re.fullmatch(r'1[._-]4|3|5|10|15|20', widths[0]):
            details['bandwidth'] = 1.4 if widths[0].startswith(('1.', '1-', '1_')) else int(widths[0])
    return band


def proxy_receivers(port):
    report = proxy_nas(port, "--nas-get-tx-rx-info=lte") or ""
    fields = {'rx_chains': []}
    for block in re.split(r"(?m)(?=^(?:RX Chain [0-3]|TX):)", report):
        power = re.search(r"Power:\s*'(-?[0-9]+(?:\.[0-9]+)?) dBm'", block)
        if block.startswith('TX:'):
            if power and re.search(r"In traffic:\s*'yes'", block):
                fields['txpower'] = float(power[1])
            continue
        chain = re.match(r'^RX Chain ([0-3]):', block)
        level = re.search(r"RSRP:\s*'(-?[0-9]+(?:\.[0-9]+)?) dBm'", block)
        if chain and level and re.search(r"Radio tuned:\s*'yes'", block):
            # Some MSM8916 firmware reports the magnitude. ECIO is not LTE RSRQ.
            fields['rx_chains'].append(dict(port=int(chain[1]) + 1, rsrp=-abs(float(level[1])),
                                            rssi=float(power[1]) if power else None))
    return lte_details(fields)


def parse_rf_band(report):
    bands = set(re.findall(r"^\s*Active Band Class:\s*'eutran-([1-9][0-9]{0,2})'\s*$",
                           report, re.MULTILINE))
    if len(bands) == 1:
        return "B" + bands.pop()
    return None


def parse_mbim_cells(report):
    try:
        reply = run(['awk', '-f', str(RES / 'qmi-lte-cells.awk'), str(RES / 'lte-earfcn.tsv'), '-'],
                    input=report, capture_output=True, timeout=2, text=True, check=True)
        rows = json.loads('[' + reply.stdout + ']')
        if not rows or rows[0]['serving'] != 1:
            return {}, []
        serving = {key: int(rows[0][key]) for key in ('earfcn', 'pci', 'id', 'tac', 'bs_distance') if key in rows[0]}
        # Only the first row belongs to the serving EARFCN and PCI pair.
        serving.update({key: float(rows[0][key]) for key in ('rsrp', 'rsrq', 'rssi') if rows[0].get(key)})
        intra = report.partition('Intrafrequency LTE Info')[2]
        intra = re.split(r'^[^ \t\r\n]', intra.partition('\n')[2], maxsplit=1, flags=re.M)[0]
        for field, key, upper in [('Tracking Area Code', 'tac', 65535), ('Global Cell ID', 'id', 2**28)]:
            match = re.search(r"^[ \t]*" + field + r":[ \t]*'([0-9]{1,9})'", intra, re.M)
            if match and 0 < int(match[1]) < upper:
                serving[key] = int(match[1])
        neighbors = []
        for row in rows[1:]:
            cell = {key: int(row[key]) for key in ('earfcn', 'pci')}
            cell['band'] = 'B' + row['band'] if row.get('band') else None
            cell.update({key: float(row[key]) for key in ('rsrp', 'rsrq', 'rssi') if row.get(key)})
            neighbors.append(cell)
        return serving, sorted(neighbors, key=lambda x: (x['earfcn'], x['pci']))
    except (OSError, SubprocessError, KeyError, ValueError):
        return {}, []


def mbim_base_cells(port):
    endpoint = proxy_endpoint(port)
    if not which('mbimcli') or not endpoint or endpoint[0] != 'mbim':
        return {}, []
    try:
        reply = run(['mbimcli', '-p', '-d', '/dev/' + port, '--ms-query-base-stations-info'],
                    capture_output=True, text=True, timeout=4, check=True, stdin=DEVNULL,
                    env={**os.environ, 'LC_ALL': 'C'})
        if proxy_endpoint(port) == endpoint:
            return parse_mbim_cells(reply.stdout)
        return {}, []
    except (OSError, SubprocessError):
        return {}, []


def proxy_cells(port):
    return parse_mbim_cells(proxy_nas(port, "--nas-get-cell-location-info") or "")


def apply_lte_measurements(modem, serving):
    """Keep live radio fields ahead of the optional serving cell sample."""
    metrics = modem.get('metrics', {})
    if metrics.get('rat') != 'lte':
        return
    values = metrics['values']
    missing = {k: serving[k] for k in ('rsrp', 'rsrq', 'rssi') if k in serving and k not in values}
    if missing:
        values.update(missing)
        modem['signal'] = radio_signal_percent('lte', **{k: values.get(k) for k in ('rsrp','rsrq','sinr','rssi')})


def soc_temperatures(root=Path("/sys/class/thermal")):
    zones = {'modem': 'modem', 'cpu0-1': 'cpu0_1', 'cpu2-3': 'cpu2_3', 'gpu': 'gpu',
             'camera': 'camera', 'pa': 'pa', 'pm8916': 'pmic', 'xo': 'board',
             'battery': 'bat', 'charger': 'charger'}
    readings = {}
    for zone in root.glob("thermal_zone*"):
        try:
            name = (zone / "type").read_text().strip()
            if not name.endswith('-thermal'):
                continue
            name = name[:-8]
            key = zones.get(name) or ('cpu' if re.fullmatch(r'cpu[0-9-]*', name) else None)
            if not key:
                continue
            value = int((zone / "temp").read_text())
            if 0 < value <= 125000:
                readings[key] = max(readings.get(key, 0), round(value / 1000, 1))
        except (OSError, ValueError):
            continue
    return readings


def soc_modem_temperature(root=Path("/sys/class/thermal")):
    return soc_temperatures(root).get('modem')


def ts_temperature(port, sensors):
    transport = proxy_transport(port)
    if not transport:
        return None
    probe = Path(__file__).with_name("qmi_thermal.py")
    try:
        response = run([sys.executable, "-B", str(probe), "--" + transport, "/dev/" + port, *sensors],
                       capture_output=True, text=True, stdin=DEVNULL, timeout=9)
        if response.returncode == 0:
            value = float(response.stdout.strip())
            if -40 <= value <= 125:
                return round(value)
    except (OSError, TimeoutExpired, ValueError):
        pass
    return None


def native_cells(manager, path):
    from gi.repository import GLib
    from modem import MODEM
    try:
        cells, = manager.call(path, MODEM, 'GetCellInfo', timeout=4500)
        return cells
    except (GLib.Error, OSError, ValueError):
        return []


def apply_cells(modem, cells):
    """MM returns physical-ci, ci and tac as hex strings (including PCI zero)."""
    from radio_common import band
    row = modem.setdefault('luci', {})
    serving = modem.setdefault('serving_cell', {})
    neighbors = []
    secondary = []
    seen = set()
    for entry in cells:
        kind = entry.get('cell-type')
        if kind not in (5, 6):
            continue
        nr = kind == 6
        channel = entry.get('nrarfcn' if nr else 'earfcn')
        pci = entry.get('physical-ci')
        if not isinstance(pci, str) or not re.fullmatch('[a-fA-F0-9]{1,4}', pci):
            continue
        pci = int(pci, 16)
        if pci > (1007 if nr else 503) or type(channel) is not int or not 0 <= channel <= (3279165 if nr else 262143):
            continue
        cell = dict(earfcn=channel, pci=pci)
        if nr:
            cell['rat'] = 'nr'
        elif band(channel):
            cell['band'] = band(channel)
        for key, low, high in [('rsrp', -160, -20), ('rsrq', -50, 20), ('sinr', -40, 80)]:
            v = entry.get(key)
            if type(v) in (float, int) and low <= v <= high:
                cell[key] = v
        identity = (kind, channel, pci)
        if not entry.get('serving'):
            if identity not in seen:
                neighbors.append(cell)
                seen.add(identity)
            continue
        if entry.get('serving-cell-type') in (2, 3, 4):
            secondary.append(cell)
            continue
        if nr != (modem.get('mode') == '5G'):
            continue
        ci = entry.get('ci')
        if isinstance(ci, str) and re.fullmatch('[a-fA-F0-9]{1,9}', ci):
            if serving.get('id') and serving['id'] != int(ci, 16):
                continue
            serving.setdefault('id', int(ci, 16))
        tac = entry.get('tac')
        if isinstance(tac, str) and re.fullmatch('[a-fA-F0-9]{1,6}', tac):
            serving.setdefault('tac', int(tac, 16))
        if any(k in serving and serving[k] != cell[k] for k in ('pci', 'earfcn')):
            serving.pop('bs_distance', None)
        serving.update(pci=pci, earfcn=channel)
        # MM GetCellInfo forwards the transport's original LTE units.
        # Ignore NR, third-party protocols and unknown unsigned values.
        ta = entry.get('timing-advance')
        if not nr and type(ta) is int and modem.get('transport') == 'mm':
            if modem.get('control') == 'qmi' and 0 < ta <= 668:
                serving.setdefault('bs_distance', ta * 150)
            elif modem.get('control') == 'mbim' and 0 < ta <= 255:
                serving.setdefault('bs_distance', int(ta * 78.125 + 0.5))
        if cell.get('band'):
            modem.setdefault('band', cell['band'])
        if modem.get('metrics', {}).get('rat') == ('nr' if nr else 'lte'):
            for key in ('rsrp', 'rsrq', 'sinr'):
                if key in cell:
                    modem['metrics']['values'].setdefault(key, cell[key])
    if neighbors and not modem.get('neighbors'):
        modem['neighbors'] = neighbors
    if not any(row.get('s%dband' % n) for n in range(1, 5)):
        for n, cell in enumerate(secondary[:4], start=1):
            for field in ('band', 'earfcn', 'pci', 'rsrp', 'rsrq', 'sinr'):
                if field in cell:
                    row['s%d%s' % (n, field)] = str(cell[field])


def read_profile(query, modem, key, read_bands, temperature=None):
    network = modem.get('operator_code') or ''
    context = dict(CSQ=modem.get('metrics', {}).get('values', {}).get('csq'),
                   CSQ_PER=modem.get('signal'))
    if re.fullmatch('[0-9]{5,6}', network):
        context.update(COPS_MCC=network[:3], COPS_MNC=network[3:])
    kwargs = dict(context=context, model=reported_model(modem), mode=modem.get('mode'),
                  owner=modem.get('transport'), proto=modem.get('control'),
                  product=modem.get('details', {}).get('product'),
                  revision=modem.get('details', {}).get('firmware') or '')
    row = run_profile(key, query, temperature=temperature, **kwargs)
    bands = run_profile(key, query, bands=True, **kwargs) if read_bands else None
    return row, bands


def apply_profile(modem, row):
    modem.setdefault('luci', {}).update(row)
    values = modem['metrics']['values']
    for field in ('rssi', 'rsrp', 'rsrq', 'sinr', 'rscp', 'ecio', 'csq'):
        if re.fullmatch(r'-?[0-9]{1,3}(?:[.]\d+)?', row.get(field, '')):
            values.setdefault(field, float(row[field]))
    # Vendor measurements may arrive after MM has already built its signal snapshot.
    rssi = values.get('rssi')
    if 'rssi' in row and isinstance(rssi, (int, float)) and -160 <= rssi < 0:
        values.setdefault('csq', csq_from_rssi(rssi))
    if row.get('pband'):
        modem.setdefault('band', row['pband'].split()[0])
    if row.get('mtemp') and re.fullmatch(r'-?[0-9]{1,3}(?:[.]\d+)?(?: .*|°C)?', row['mtemp']):
        modem.setdefault('temp', float(re.match(r'-?[0-9.]+', row['mtemp'])[0]))
    if row.get('neighbors'):
        modem.setdefault('neighbors', [c for c in row['neighbors'] if c.get('serving') not in (True, '1')])
    for name in ('pci', 'earfcn'):
        if (row.get(name) or '').isdigit():
            modem.setdefault('serving_cell', {}).setdefault(name, int(row[name]))


def _vendor_read(manager, modem, key, read_bands, temperature=None):
    from gi.repository import GLib
    from modem import MODEM
    path = modem['id'].removeprefix('mm:')
    def query(command):
        try:
            reply, = manager.call(path, MODEM, 'Command', GLib.Variant('(su)', (command, 3)), timeout=4100)
            return reply
        except GLib.Error:
            if command == 'AT':
                raise
            return None
    try:
        if modem.get('reserved_at'):
            port = reserved_port(manager.properties(path, MODEM))
            if not port:
                return {}, None
            def serial_query(command):
                with exclusive_port(*port) as fd:
                    return exchange(fd, command, 3)
            return read_profile(serial_query, modem, key, read_bands, temperature)
        # ModemManager normally disallows raw commands. Do not change its
        # configuration, open a tty behind it, or repeat a denied request.
        query('AT')
        return read_profile(query, modem, key, read_bands, temperature)
    except GLib.Error as error:
        # A timeout while registering should not suppress the profile until USB replug.
        from gi.repository import Gio
        name = Gio.DBusError.get_remote_error(error) or ""
        if name.endswith((".Unauthorized", ".Unsupported", ".AccessDenied", ".UnknownMethod")):
            return None
        return {}, None
    except (OSError, NetworkError, ValueError):
        return {}, None


class ProfileProbes:
    def __init__(self):
        self.vendor_sensor = (None, {})
        self.vendor_job = self.vendor_sample = self.vendor_denied = None
        self.vendor_bands = None
        self.band_sample = None
        self.rx_job = self.rx_sample = None
        self.temperature_sample = None
        self.cell_sample = None
        self.native_job = self.native_sample = None
        self.cell_probe = None
        self.cell_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="profile-nas")

    def collect(self, modem, manager):
        """One measurement pipeline for the LCD owner and standalone Linux."""
        self.collect_proxy(modem)
        self.fill_profile(modem, manager)
        self.fill_native(modem, manager)

    def reset_proxy(self):
        """Drop queued work and samples before releasing a direct connection."""
        for task in (self.cell_probe, self.rx_job):
            if task:
                task[-1].cancel()
        self.rx_job = self.cell_probe = None
        self.cell_sample = self.rx_sample = self.band_sample = self.temperature_sample = None

    def collect_proxy(self, modem):
        """Only probes explicitly enabled by the shared hardware profile."""
        if modem:
            modem.pop('lte', None)
        self.fill_band(modem)
        self.fill_temperature(modem)
        self.fill_cells(modem)
        self.fill_receivers(modem)

    def fill_receivers(self, modem):
        # Reuse the owner's proxy and serial NAS worker. Never open a second port.
        if not proxy_lte(modem):
            self.rx_sample = None
            if self.rx_job:
                self.rx_job[2].cancel()
                self.rx_job = None
            return
        cell = modem.get('serving_cell') or {}
        key = (modem['id'], modem.get('primary_port'), modem.get('operator_code'),
               cell.get('id'), cell.get('earfcn'), modem.get('band'))
        now = monotonic()
        if self.rx_job and self.rx_job[0] != key:
            self.rx_job[2].cancel()
            self.rx_job = None
        if self.rx_job and self.rx_job[2].done():
            previous, started, job = self.rx_job
            self.rx_job = None
            if previous == key:
                result = job.result()
                self.rx_sample = key, started, result
        if self.rx_sample and self.rx_sample[0] == key:
            _, stamp, data = self.rx_sample
            if data and now - stamp < 12:
                modem.setdefault('lte', {}).update(data)
            if now - stamp < (6 if data else 60):
                return
        if self.rx_job is None:
            self.rx_job = key, now, self.cell_executor.submit(proxy_receivers, key[1])

    def fill_native(self, modem, manager):
        # No direct tty access, WDM opens or separate poller when MM owns the device.
        if (not modem or modem.get('state') not in ('connected', 'registered') or
                modem.get('mode') not in ('4G', '5G', '5G | 4G') or not modem.get('control') or
                (modem.get('control') == 'mbim' and for_modem(modem).get('PROFILE_MBIM_NAS'))):
            self.native_sample = None
            return
        now = monotonic()
        key = (modem['id'], modem.get('operator_code'), modem['mode'], modem.get('serving_cell', {}).get('id'),
               modem.get('control'), modem.get('primary_port'), modem.get('bus_path'))
        if self.native_job and self.native_job[1].done():
            previous, job = self.native_job
            self.native_job = None
            if previous == key:
                cells = job.result()
                self.native_sample = key, now, cells
        if self.native_sample and self.native_sample[0] == key:
            _, stamp, cells = self.native_sample
            if cells and now - stamp < 20:
                apply_cells(modem, cells)
            if now - stamp < (12 if cells else 120):
                return
        if self.native_job is None:
            self.native_job = key, self.cell_executor.submit(native_cells, manager, modem['id'].removeprefix('mm:'))

    def fill_band(self, modem):
        if not proxy_lte(modem):
            self.band_sample = None
            return
        port = modem.get("primary_port") or ""
        key = (modem["id"], port, modem["state"], (modem.get('serving_cell') or {}).get('id'))
        now = monotonic()
        if not self.band_sample or self.band_sample[0] != key or now >= self.band_sample[1]:
            details = {}
            band = proxy_band(port, details)
            self.band_sample = key, now + (15 if band else 60), band, details
        if self.band_sample[2]:
            modem["band"] = self.band_sample[2]
            if self.band_sample[3]:
                modem.setdefault('lte', {}).update(self.band_sample[3])

    def fill_temperature(self, modem):
        on_chip = (modem and modem.get("transport") == "mm" and
                   (key_for(modem) or "").startswith("soc/"))
        # The TS client uses the active driver's proxy on both QMI and MBIM.
        sensors = for_modem(modem).get("PROFILE_TS_SENSORS") if (
            modem and modem.get("state") == "connected" and
            modem.get("control") in (None, "mbim", "qmi")) else None
        if not sensors and not on_chip:
            self.temperature_sample = None
            return
        port = modem.get("primary_port") or ""
        key = (modem["id"], port, modem.get("control"), sensors)
        now = monotonic()
        if not self.temperature_sample or self.temperature_sample[0] != key or now >= self.temperature_sample[1]:
            zones = soc_temperatures() if on_chip else {}
            value = ts_temperature(port, sensors.split(",")) if sensors else zones.get('modem')
            self.temperature_sample = key, now + (30 if value is not None else 120), value, zones
        if self.temperature_sample[2] is not None:
            modem["temp"] = self.temperature_sample[2]
        if self.temperature_sample[3]:
            modem.setdefault('luci', {})['temps'] = ' '.join(
                f'{name}={value:g}' for name, value in self.temperature_sample[3].items())

    def fill_cells(self, modem):
        # Never retain an old TA on a reused snapshot after a proxy change.
        if modem and modem.get('transport') != 'direct' and modem.get('serving_cell'):
            modem['serving_cell'].pop('bs_distance', None)
        key = None
        native_mbim = bool(modem and modem.get('transport') == 'mm' and modem.get('control') == 'mbim' and modem.get('state') == 'connected'
                           and modem.get('mode') in ('4G', '5G | 4G') and not proxy_lte(modem)
                           and not modem.get('neighbors') and which('mbimcli'))
        if native_mbim or proxy_lte(modem):
            key = (modem["id"], modem.get("primary_port") or "", (modem.get("serving_cell") or {}).get("id"),
                   native_mbim, modem.get("operator_code"), modem.get("bus_path"))
        now = monotonic()
        if self.cell_probe and self.cell_probe[0] != key:
            self.cell_probe[1].cancel()
            self.cell_probe = None
        if self.cell_probe and self.cell_probe[1].done():
            probe_key, probe = self.cell_probe
            self.cell_probe = None
            if key is not None and probe_key == key:
                serving, neighbors = probe.result()
                self.cell_sample = key, now + (12 if serving else 60), serving, neighbors
        if key is None:
            self.cell_sample = None
            return
        if self.cell_sample and self.cell_sample[0] == key:
            _, refresh, serving, neighbors = self.cell_sample
            current = modem.setdefault("serving_cell", {})
            if now < refresh + 5 and not any(k in current and k in serving and current[k] != serving[k]
                                             for k in ('id', 'pci', 'earfcn')):
                for field, value in serving.items():
                    current.setdefault(field, value)
                apply_lte_measurements(modem, serving)
                if neighbors:
                    modem["neighbors"] = neighbors
                if serving and not modem.get('band'):
                    from radio_common import band
                    modem['band'] = band(serving.get('earfcn'))
                if now < refresh:
                    return
        if self.cell_probe is None:
            self.cell_probe = key, self.cell_executor.submit(mbim_base_cells if native_mbim else proxy_cells, key[1])

    def fill_profile(self, modem, manager):
        profile = key_for(modem)
        fields = for_modem(modem) if profile else {}
        eligible = (profile and 'at' in modem.get('capabilities', []) and
                    modem.get('state') in ('connected', 'registered') and
                    (fields.get('mm_at') != 'dedicated' or modem.get('reserved_at')) and
                    (handler(profile, fields, False) or handler(profile, fields, True)))
        # A re-enumerated MM object can keep its path while its AT ports change.
        # Discard both the old readings and negative cache on that transition.
        device = (modem['id'], modem.get('primary_port'), tuple(sorted(modem.get('ports') or [])),
                  profile, modem.get('control'), modem.get('transport'),
                  reported_model(modem), modem.get('details', {}).get('firmware'),
                  modem.get('details', {}).get('product'),
                  bool(modem.get('reserved_at'))) if eligible else None
        key = (device, modem.get('state'), modem.get('mode'), modem.get('serving_cell', {}).get('id')) if eligible else None
        now = monotonic()
        if self.vendor_sensor[0] != device:
            self.vendor_sensor = (device, {})
        if self.vendor_job and self.vendor_job[1].done():
            previous, job = self.vendor_job
            self.vendor_job = None
            if previous == key:
                result = job.result()
                if result is None:
                    self.vendor_denied = device
                else:
                    row, bands = result
                    self.vendor_sample = key, now, row
                    if bands is not None:
                        self.vendor_bands = device, now, bands
        if not eligible or self.vendor_denied == device:
            self.vendor_sample = self.vendor_bands = None
            return
        if self.vendor_bands and self.vendor_bands[0] == device and now - self.vendor_bands[1] < 60:
            modem['profile_bands'] = self.vendor_bands[2]
        if self.vendor_sample and self.vendor_sample[0] == key:
            _, stamp, row = self.vendor_sample
            if now - stamp <= 20:
                apply_profile(modem, row)
            if now - stamp < 10:
                return
        if self.vendor_job is None:
            self.vendor_job = key, self.cell_executor.submit(_vendor_read, manager, modem, profile,
                                                              'profile_bands' not in modem, self.vendor_sensor[1])

    def close(self):
        self.cell_executor.shutdown(wait=False, cancel_futures=True)


def _snapshot(path):
    from time import time
    try:
        info = path.lstat()
        if info.st_uid or path.is_symlink() or not path.is_file() or info.st_size > 262144:
            return {}
        if 0 <= time() - info.st_mtime <= 25:
            data = json.loads(path.read_bytes())
            if isinstance(data, dict):
                return data
    except (OSError, ValueError):
        pass
    return {}


_RADIO_FIELDS = ('signal', 'band', 'temp', 'serving_cell', 'neighbors', 'profile_bands', 'lte')


def radio_snapshot(modem, seconds):
    """Private hand-off between Linux services, independent of the public widget schema."""
    if not modem:
        return {}
    conn = modem.get('connection', {})
    data = {field: modem[field] for field in _RADIO_FIELDS if field in modem}
    # Keep SIM identity and messaging in the authenticated MM adapter only.
    data['luci'] = {k: v for k, v in modem.get('luci', {}).items()
                    if k not in ('imei', 'imsi', 'iccid', 'eid', 'phone', 'iface_apn', 'at_debug')}
    return dict(id=modem['id'], profile=key_for(modem), state=modem.get('state'), mode=modem.get('mode'),
                interface=conn.get('interface'), bearer=conn.get('bearer'), seconds=seconds,
                values=modem.get('metrics', {}).get('values', {}), data=data)


def merge_radio(item, sample):
    if not sample:
        return True  # Never start a competing probe while the owner refreshes.
    if (sample.get('id'), sample.get('profile')) != (item['id'], key_for(item)):
        return False
    conn = item.get('connection', {})
    if (sample.get('state') != item.get('state') or sample.get('mode') != item.get('mode')
            or sample.get('interface') != conn.get('interface') or sample.get('bearer') != conn.get('bearer')):
        return True
    data = sample.get('data')
    if not isinstance(data, dict) or not isinstance(sample.get('values'), dict):
        return True
    cell = item.get('serving_cell') or {}
    observed = data.get('serving_cell') or {}
    if any(cell[k] != observed[k] for k in ('id', 'pci', 'earfcn') if k in cell and k in observed):
        return True
    if conn and sample.get('seconds') is not None:
        conn['seconds'] = max(conn.get('seconds') or 0, sample['seconds'])
    item['metrics']['values'].update(sample['values'])
    for key in (*_RADIO_FIELDS, 'luci'):
        if key in data:
            item[key] = {**cell, **observed} if key == 'serving_cell' else data[key]
    return True


def lcd_measurements(item):
    """Reuse the LCD owner's measurements. Never combine two modems or two cells."""
    path = Path("/run/5gmodem-lcd/radio.json")
    if path.exists():
        return merge_radio(item, _snapshot(path))
    # Backwards compatibility with owners that publish only the widget fields.
    state = _snapshot(Path("/run/5gmodem-lcd/state.json"))
    if not state:
        return True  # During refresh do not compete for the same proxy.
    radio = state.get("modem") or {}
    link = state.get("link") or {}
    conn = item.get("connection", {})
    # Older LCD owners publish the original name. Do not identify another
    # device by applying this one's USB id to the snapshot.
    names = {item.get("name"), reported_model(item)} - {"", None}
    if radio.get("name") not in names:
        return False
    if item.get("state") != "connected" or radio.get("state") != "connected":
        return True
    if not link.get("interface") or link["interface"] != conn.get("interface"):
        return True
    if link.get("ipv4") and link["ipv4"] != conn.get("ipv4"):
        return True
    if link.get("seconds") is not None:
        conn["seconds"] = link["seconds"]
    item["serving_cell"] = state.get("serving_cell") or {}
    item["neighbors"] = state.get("neighbors") or []
    item["metrics"]["values"].update(state.get("metrics") or {})
    if radio.get("signal") is not None:
        item["signal"] = radio["signal"]
    tele = _snapshot(Path("/tmp/5gmodem/tele.json"))
    if tele.get("model") in names and tele.get("oper") == radio.get("operator"):
        for key in ("band", "temp"):
            if tele.get(key) is not None:
                item[key] = tele[key]
    return True
