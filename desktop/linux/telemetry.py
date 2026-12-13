"""Flat modem telemetry shared by Linux Web and the LCD service."""
import json
from math import isfinite
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from time import monotonic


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


def write_json(path, data, mode=0o644):
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.parent.is_symlink() or path.parent.stat().st_uid != os.geteuid():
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
            values = {
                "model": modem.get("name"),
                "oper": modem.get("operator"),
                "sig": modem.get("signal"),
                "mode": {"5G | 4G": "5G NSA", "5G": None}.get(modem.get("mode"), modem.get("mode")),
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
