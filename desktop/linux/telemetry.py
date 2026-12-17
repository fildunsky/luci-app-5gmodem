"""Flat modem telemetry shared by Linux Web and the LCD service."""
import json
from math import isfinite
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from time import monotonic

HTTP_PATH = '/cgi-bin/5gmodem-tele'


def router_fields(data):
    """Translate the public, flat 5gmodem snapshot to the read-only router card."""
    if not isinstance(data, dict):
        return None

    def label(key):
        value = data.get(key)
        if (isinstance(value, str) and 0 < len(value) <= 96 and value.isprintable()
                and value.strip() != '-' and not re.search(r'[<>&]', value)):
            return value.strip()
        return ''

    def measurement(key, low, high):
        value = data.get(key)
        if type(value) in (float, int) and low <= value <= high:
            return str(value)
        return ''

    model, operator = label('model'), label('oper')
    sim = data.get('sim_state')
    waiting = sim in ('absent', 'locked') or data.get('waiting_sim') is True
    signal = measurement('sig', 0, 100)
    if signal:
        signal = str(number(signal))
    rsrp = measurement('rsrp', -160, -1)
    # A Linux USB gadget can also be an ordinary Ethernet adapter. Neither
    # its USB ID nor a successful HTTP response alone identifies a modem.
    if not ((operator or model) and (rsrp or signal or (waiting and model) or (operator and label('mode')))):
        return None
    row = dict(backend='router', tether='router', tether_state='ready', modem=model or 'USB',
               registration='1', operator_name=operator, signal=signal, rsrp=rsrp,
               rsrq=measurement('rsrq', -50, 20), sinr=measurement('sinr', -50, 100),
               csq=measurement('csq', 0, 31), rssi=measurement('rssi', -160, -1))
    if sim in ('absent', 'locked', 'ready', 'unknown'):
        row['sim_state'] = sim
    if waiting:
        return dict(backend='router', tether='router', tether_state='ready', modem=row['modem'],
                    sim_state=row.get('sim_state', 'unknown'), waiting_sim=True,
                    registration='SIM PIN' if sim == 'locked' else 'SIM not inserted')
    row['radio_metrics'] = bool(rsrp or row['rssi'] or row['rsrq'] or row['sinr'])
    mode = row['network_mode'] = label('mode')
    mode = {'4G': 'LTE', '4G+': 'LTE-A', '3G': 'WCDMA', '2G': 'GSM'}.get(mode, mode)
    band, ca = label('band'), label('ca')
    if re.fullmatch(r'[Bn][0-9]{1,4}', band):
        row['pband'] = band
        bands = [band]
        if ca.startswith(band + '+') and re.fullmatch(r'[Bn][0-9]{1,4}(?:\+[Bn][0-9]{1,4}){1,4}', ca):
            bands = ca.split('+')
            for n, other in enumerate(bands[1:], 1):
                row[f's{n}band'] = other
                row[f's{n}state'] = 'activated'
        mode = ' | '.join(filter(None, (mode, '+'.join(bands))))
    row['mode'] = mode
    temp = measurement('temp', -100, 200)
    if temp:
        row['mtemp'] = temp + ' &deg;C'
    if isinstance(data.get('temps'), str):
        pairs = [p for p in data['temps'].split() if re.fullmatch(r'[A-Za-z0-9_.-]{1,24}=-?\d{1,3}(?:\.\d)?', p)]
        row['temps'] = ' '.join(pairs[:8])
    if re.fullmatch(r'\+?[0-9]{3,24}', label('phone')):
        row['phone'] = data['phone'].strip()
    return row


def number(value):
    try:
        value = float(value)
        # Match telemetry.sh even at negative half steps.
        return int(value + (0.5 if value >= 0 else -0.5)) if isfinite(value) else None
    except (ValueError, TypeError, OverflowError):
        return None


def carrier(value):
    match = re.match(r'[Bn][0-9]+', str(value))
    return match[0] if match else None


def reported_mode(modem):
    """Use confirmed EN-DC for display without changing the owner's registration state."""
    mode = modem.get("mode")
    row = modem.get("luci") or {}
    if mode in ("4G", "4G+") and str(row.get("mode")).startswith("5G NSA"):
        for i in range(1, 5):
            if row.get(f"s{i}state") == "activated" and (carrier(row.get(f"s{i}band")) or "").startswith("n"):
                return "5G | 4G"
    return mode


def write_json(path, data, mode=0o644):
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.parent.is_symlink() or (os.name != 'nt' and path.parent.stat().st_uid != os.geteuid()):
        raise PermissionError(f"Unexpected owner or symlink: {path.parent}")
    tmp = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as pending:
            tmp = Path(pending.name)
            json.dump(data, pending, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
            pending.write("\n")
        tmp.chmod(mode)
        tmp.replace(path)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


class Telemetry:
    def __init__(self, path):
        self.path = Path(path)
        self.previous = None

    def publish(self, modem):
        write_json(self.path, self.sample(modem))

    def sample(self, modem):
        values = {}
        sample = None
        if modem:
            row = modem.get("luci") or {}
            mode = reported_mode(modem)
            values = {
                "model": modem.get("name"),
                "oper": modem.get("operator"),
                "sig": modem.get("signal"),
                "mode": {"5G | 4G": "5G NSA", "5G": None}.get(mode, mode),
                "sim_state": modem.get("sim_state"),
                "band": carrier(modem.get("band")) or carrier(row.get("pband")),
                "temp": modem.get("temp"),
            }
            radio = modem.get("metrics", {}).get("values", {})
            if values['band']:
                bands = [values['band']]
                for slot in range(1, 5):
                    other = carrier(row.get(f's{slot}band'))
                    if other and row.get(f's{slot}state') in ('activated', None, '', '-'):
                        bands.append(other)
                if len(bands) > 1:
                    values['ca'] = '+'.join(bands)
            if re.fullmatch(r'[Bn][0-9]+(?:\+[Bn][0-9]+)+', str(row.get('ulcc'))):
                values['ul_ca'] = row['ulcc']
            for key, source in [('bat', 'battery'), ('chg', 'battery_charging'),
                                ('therm', 'mtherm'), ('dist', 'bs_distance')]:
                values[key] = number(row.get(source))
            temps = row.get('temps')
            if isinstance(temps, str) and re.fullmatch(r'(?:[A-Za-z0-9_.-]+=-?[0-9.]+ *)+', temps):
                values['temps'] = temps
            if values["temp"] is None:
                values["temp"] = str(row.get("mtemp") or "").split(" ")[0]
            for field in ("sig", "temp"):
                values[field] = number(values[field])
            for key in ("csq", "rssi", "rsrp", "rsrq", "sinr"):
                if key in radio:
                    values[key] = number(radio[key])
            link = modem.get("connection", {})
            if (modem.get("state") == "connected" and link.get("interface")
                    and all(type(link.get(k)) is int and link[k] >= 0 for k in ("rx_bytes", "tx_bytes"))):
                sample = (modem["id"], link["interface"], monotonic(), link["rx_bytes"], link["tx_bytes"])
                if self.previous and self.previous[:2] == sample[:2]:
                    elapsed = sample[2] - self.previous[2]
                    if elapsed > 0 and all(new >= old for new, old in zip(sample[3:], self.previous[3:])):
                        values.update(zip(("rx", "tx"), (round((new - old) / elapsed)
                                                        for new, old in zip(sample[3:], self.previous[3:]))))
        self.previous = sample
        return {key: value for key, value in values.items() if value is not None and value not in ("", "-")}
