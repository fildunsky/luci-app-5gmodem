"""Shared radio measurements and SIM identity for Linux modem adapters."""
from functools import lru_cache
from subprocess import DEVNULL, SubprocessError, run
from pathlib import Path

RES = Path(__file__).resolve().parents[2] / "luci-app-5gmodem/root/usr/share/5gmodem"
BANDS = [tuple(map(int, row.split())) for row in (RES / "lte-earfcn.tsv").read_text().splitlines()]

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


def sim_brand(imsi, home=None):
    """Keep the visited network code for cell info. Never infer an MVNO from it."""
    prefix = str(imsi or "")[:6]
    for code in (prefix, prefix[:5], home):
        if code and code in brands():
            return code, brands()[code]
    return None, None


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
    return row
