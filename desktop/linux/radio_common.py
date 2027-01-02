"""Shared radio measurements and SIM identity for Linux modem adapters."""
from functools import lru_cache
from hashlib import sha256
from subprocess import DEVNULL, SubprocessError, run
from pathlib import Path
import re

RES = Path(__file__).resolve().parents[2] / "luci-app-5gmodem/root/usr/share/5gmodem"
BANDS = [tuple(map(int, row.split())) for row in (RES / "lte-earfcn.tsv").read_text().splitlines()]


SUMMARY_FIELDS = ("signal rsrq pband bandwidth s1band s2band s3band s4band s1state s2state s3state s4state "
                  "mtemp bs_distance conn_time_sec rx tx rx_bytes tx_bytes simslot backend protocol iface_proto "
                  "home_operator operator_mcc operator_mnc roaming mimo rank").split()


def position_sample(response, now, wall):
    """Project a completed GPS result without retaining the full modem response."""
    if not isinstance(response, dict) or response.get("state") != "on":
        return None
    try:
        age = max(0, int(response.get("age") or 0))
        for name, scale in (("utcms", 1000), ("ts", 1)):
            stamp = response.get(name)
            if isinstance(stamp, (int, float)) and stamp > 0:
                age = max(age, int(wall - stamp / scale))
    except (TypeError, ValueError, OverflowError):
        return None
    if age >= 600:
        return None
    return now - age, {k: response[k] for k in ("fix", "sats", "lat", "lon") if k in response}


def attach_position(row, sample, now, detail):
    if sample and 0 <= now - sample[0] < 600:
        gps = sample[1]
        row["gps"] = dict(age=int(now - sample[0]), fix=gps.get("fix"), sats=gps.get("sats"))
        if detail == "map" and gps.get("fix"):
            row["gps"].update(lat=gps.get("lat"), lon=gps.get("lon"))


SENSOR_NAMES = {
    'modem': 'Modem', 'cpu0_1': 'CPU cores 0-1', 'cpu2_3': 'CPU cores 2-3',
    'cpu': 'CPU', 'gpu': 'GPU', 'camera': 'Camera', 'pa': 'PA', 'pmic': 'PMIC',
    'bat': 'Battery', 'charger': 'Charger', 'board': 'Board',
}


@lru_cache(maxsize=1)
def recovery_ids():
    """Map bootloader USB IDs to normal IDs, never to a dialable profile."""
    result = {}
    catalog = RES / 'modem/catalog.tsv'
    if not catalog.is_file():
        return result
    for line in catalog.read_text().splitlines():
        if not line.startswith('usb/'):
            continue
        key, when, fields = line.split('\t')
        if when == '-':
            for field in fields.split():
                if re.fullmatch('fastboot=[0-9a-f]{8}', field):
                    value = field.split('=')[1]
                    result[value[:4] + ':' + value[4:]] = key[4:8] + ':' + key[8:]
    return result


def lte_details(source):
    """Only numeric optional LTE measurements may cross the USB bridge."""
    out = {}
    if not isinstance(source, dict):
        return out
    power = source.get('txpower')
    if type(power) in (float, int) and -60 <= power <= 40:
        out['txpower'] = power
    width = source.get('bandwidth')
    if type(width) in (float, int) and width in (1.4, 3, 5, 10, 15, 20):
        out['bandwidth'] = width
    ports = {}
    chains = source.get('rx_chains')
    for chain in chains[:4] if isinstance(chains, list) else ():
        if not isinstance(chain, dict):
            continue
        port, level = chain.get('port'), chain.get('rsrp')
        if (type(port) != int or not 1 <= port <= 4 or port in ports or
                type(level) not in (int, float) or not -156 <= level <= -20):
            continue
        ports[port] = dict(port=port, rsrp=level)
        quality = chain.get('rsrq')
        if type(quality) in (int, float) and -50 <= quality <= 20:
            ports[port]['rsrq'] = quality
        rssi = chain.get('rssi')
        if type(rssi) in (int, float) and -150 <= rssi < 0:
            ports[port]['rssi'] = rssi
    if ports:
        out['rx_chains'] = [ports[k] for k in sorted(ports)]
    return out


def lte_fields(source):
    """Convert per-receiver readings into the existing LuCI column format."""
    data = lte_details(source)
    row = {}
    if 'bandwidth' in data:
        row['bandwidth'] = f"{data['bandwidth']:g} MHz"
    if 'txpower' in data:
        row['txpower'] = f"{data['txpower']:g} dBm"
    if 'rx_chains' in data:
        row['antports'] = ' '.join(f"{r['port']}:{r['rsrp']:g}:" +
                                   (f"{r['rsrq']:g}" if 'rsrq' in r else '') + ':' +
                                   (f"{r['rssi']:g}" if 'rssi' in r else '') for r in data['rx_chains'])
    return row


def band(channel):
    return next((f"B{index}" for low, high, index in BANDS
                 if channel is not None and low <= channel <= high), None)


def csq_from_rssi(rssi):
    """Same fallback as 5gmodem.sh. Call only for a valid RSSI in dBm."""
    return max(0, min(31, (int(rssi) + 113) // 2))


@lru_cache(maxsize=128)
def radio_signal_percent(mode, rsrp=None, rsrq=None, sinr=None, rscp=None, ecio=None, rssi=None):
    readings = {"rsrp": rsrp, "rsrq": rsrq, "sinr": sinr, "rscp": rscp, "ecio": ecio, "rssi": rssi}
    if not any(value is not None for value in readings.values()):
        return None
    command = ["awk", "-v", f"mode={mode or ''}"]
    for key, value in readings.items():
        if value is not None:
            command.extend(("-v", f"{key}={value}"))
    command.extend(("-f", str(RES / "signal-percent.awk")))
    try:
        result = run(command, stdin=DEVNULL, capture_output=True, text=True, timeout=1)
        if result.returncode == 0 and result.stdout.isdecimal():
            return int(result.stdout)
    except (OSError, SubprocessError):
        pass
    return None


@lru_cache(maxsize=1)
def brands():
    """Use the same PLMN overrides as lib.sh/opname_brand on OpenWrt."""
    try:
        lines = (RES / "apn.list").read_text().splitlines()
    except OSError:
        return {}
    names = {}
    for line in lines:
        kind, _, pair = line.partition(":")
        code, _, name = pair.partition(":")
        if kind == "opname" and name:
            names.setdefault(code.replace("-", ""), name)
    return names


@lru_cache(maxsize=32)
def _sim_label(prefix, spn, gid, apn):
    # The same small resolver runs in the OpenWrt collector. No additional
    # modem queries, no full SIM identifiers in the cache or process arguments.
    try:
        result = run(['awk', '-f', str(RES / 'operator-brand.awk'), '-', str(RES / 'operator-brands.list')],
                     input='\t'.join((prefix, spn, gid, apn)) + '\n', text=True,
                     capture_output=True, timeout=1)
        if not result.returncode:
            return result.stdout.strip() or None
    except (OSError, SubprocessError):
        pass
    return None


def sim_brand(imsi, home=None, *, spn=None, gid=None, apn=None):
    """Keep the visited network code for cell info. Never infer an MVNO from it."""
    prefix = str(imsi or "")[:6]
    for code in (prefix, prefix[:5], home):
        if code and code in brands():
            return code, brands()[code]
    prefix = str(imsi or home or "")[:8]
    if len(prefix) >= 5 and prefix.isdecimal() and prefix.startswith(("302", "310", "311", "312", "313", "314", "315", "316", "404", "405", "505")):
        if isinstance(gid, (bytes, list, tuple, bytearray)):
            gid = bytes(gid).hex()
        brand = _sim_label(prefix, spn or "", gid or "", apn or "")
        if brand:
            # 405 has both two- and three-digit MNCs. Do not guess its length.
            code = home or (prefix[:5] if prefix.startswith(("404", "505")) else
                            None if prefix.startswith("405") else prefix[:6])
            return code, brand
    return None, None


def sim_traffic_key(value):
    """Match the local Web traffic store without exposing a SIM number as a layout key."""
    value = str(value or "")
    if re.fullmatch(r"[0-9]{15,22}", value):
        return "sim-" + sha256(value.encode()).hexdigest()[:20]
    return None


def sim_fields(row, details, state=None):
    """Unify provider details and native LuCI fields for the selected modem only."""
    identity = details.get("identity") or {}
    state = state or row.get("sim_state")
    for key in ("imei", "imsi", "iccid", "phone"):
        if key != "imei" and (state == "absent" or row.get("waiting_sim") in (True, "1")):
            row.pop(key, None)
            continue
        value = identity.get(key) or details.get(key)
        if isinstance(value, str) and value.strip() not in ("", "-"):
            row[key] = value.strip()
    row.pop("traffic_key", None)
    traffic_key = sim_traffic_key(row.get("iccid"))
    if traffic_key:
        row["traffic_key"] = traffic_key
    return row
