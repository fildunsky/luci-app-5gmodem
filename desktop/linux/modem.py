"""Linux modem provider. The desktop UI consumes snapshots, without D-Bus names."""

from functools import lru_cache
import json
from math import isfinite
from pathlib import Path
import re
from shutil import which
from subprocess import DEVNULL, PIPE, run, SubprocessError
from time import monotonic

from gi.repository import Gio, GLib

from android_details import activation_time, cell_info, connection_path, device_details, interface_network, usb_network

BUS_NAME = "org.freedesktop.ModemManager1"
ROOT = "/org/freedesktop/ModemManager1"
MODEM = BUS_NAME + ".Modem"
THREE_GPP = MODEM + ".Modem3gpp"
SIGNAL = MODEM + ".Signal"
SIGNAL_RATE = 5
MESSAGING = MODEM + ".Messaging"
USSD = THREE_GPP + ".Ussd"
LOCATION = MODEM + ".Location"
LOCATION_3GPP = 1  # MM_MODEM_LOCATION_SOURCE_3GPP_LAC_CI
SMS = BUS_NAME + ".Sms"
BEARER = BUS_NAME + ".Bearer"
SIM_MISSING = 2  # MM_MODEM_STATE_FAILED_REASON_SIM_MISSING
SMS_RECEIVED = 3  # MM_SMS_STATE_RECEIVED
ANDROID = Path(__file__).resolve().parents[2] / "luci-app-5gmodem/root/usr/share/5gmodem"

LTE = (1 << 14) | (1 << 16) | (1 << 17)
NR = 1 << 15
UMTS = sum(1 << bit for bit in range(5, 10))
GSM = sum(1 << bit for bit in range(1, 5))

STATES = {
    -1: "failed", 1: "initializing", 2: "locked", 3: "disabled",
    4: "disabling", 5: "enabling", 6: "enabled", 7: "searching",
    8: "registered", 9: "disconnecting", 10: "connecting", 11: "connected",
}


def usb_device(modem):
    physical = modem.get("Physdev") or modem.get("Device", "")
    path = Path(physical)
    if not physical.startswith("/sys/"):
        return False
    device = path.resolve()
    return any((parent / "subsystem").resolve() == Path("/sys/bus/usb")
               for parent in (device, *device.parents) if parent != Path("/sys"))


def radio_mode(access):
    if access & NR:
        return "5G | 4G" if access & LTE else "5G"
    if access & LTE:
        return "4G"
    if access & UMTS:
        return "3G"
    if access & GSM:
        return "2G"
    return None


def measurements(access, report):
    # Match measurements to the active RAT. Never combine LTE and NR values in one row.
    for mask, key, rat in ((NR, "Nr5g", "nr"), (LTE, "Lte", "lte"),
                           (UMTS, "Umts", "umts"), (GSM, "Gsm", "gsm")):
        raw = report.get(key) or {}
        if not access & mask:
            continue
        values = {}
        for target, source in (("rssi", "rssi"), ("rsrp", "rsrp"), ("rsrq", "rsrq"),
                               ("sinr", "snr"), ("rscp", "rscp"), ("ecio", "ecio")):
            value = raw.get(source)
            if isinstance(value, (int, float)) and isfinite(value):
                values[target] = value
        rssi = values.get("rssi")
        if rssi is not None and rssi < 0:
            # Use the same RSSI fallback as 5gmodem.sh.
            values["csq"] = max(0, min(31, (int(rssi) + 113) // 2))
        if values:
            return {"rat": rat, "values": values}
    return {"rat": None, "values": {}}


@lru_cache(maxsize=128)
def radio_signal_percent(mode, rsrp=None, rsrq=None, sinr=None, rscp=None, ecio=None, rssi=None):
    readings = {"rsrp": rsrp, "rsrq": rsrq, "sinr": sinr, "rscp": rscp, "ecio": ecio, "rssi": rssi}
    if not any(value is not None for value in readings.values()):
        return None
    command = ["awk", "-v", f"mode={mode or ''}"]
    for key, value in readings.items():
        if value is not None:
            command.extend(("-v", f"{key}={value}"))
    command.extend(("-f", str(ANDROID / "signal-percent.awk")))
    try:
        result = run(command, stdin=DEVNULL, capture_output=True, text=True, timeout=1)
        if result.returncode == 0 and result.stdout.isdecimal():
            return int(result.stdout)
    except (OSError, SubprocessError):
        pass
    return None


def network_modem(interfaces):
    modem = interfaces[MODEM]
    network = interfaces.get(THREE_GPP, {})
    access = modem.get("AccessTechnologies", 0)
    percent, recent = modem.get("SignalQuality", (0, False))
    state = STATES.get(modem.get("State"), "unknown")
    mode = radio_mode(access)
    report = interfaces.get(SIGNAL, {})
    metrics = measurements(access, report)
    signal = percent if recent else None
    if state in ("registered", "connecting", "connected"):
        # OpenWrt scores NSA on the LTE anchor while the detailed row can show NR.
        radio = measurements(LTE, report) if mode == "5G | 4G" else metrics
        values = radio["values"]
        common = radio_signal_percent(radio["rat"], **{key: value for key, value in values.items() if key != "csq"})
        if common is not None:
            signal = common
        elif "csq" in values:
            signal = values["csq"] * 100 // 31
    return {
        "name": modem.get("Model") or modem.get("Manufacturer") or None,
        "manufacturer": modem.get("Manufacturer") or None,
        "state": state,
        "operator": network.get("OperatorName") or network.get("OperatorCode") or None,
        "mode": mode,
        "signal": signal,
        "metrics": metrics,
    }


def snapshot(modem=None, status="no-modem"):
    return {"schema": 1, "status": status if modem is None else "ready", "modem": modem}


def parse_serving_cell(raw):
    if not isinstance(raw, str):
        return {}
    fields = raw.split(",")
    cell = {}
    # ModemManager serializes MCC, MNC, LAC, cell ID and TAC in that order.
    for key, value in zip(("id", "tac"), fields[3:5]):
        if re.fullmatch(r"[0-9a-fA-F]{1,8}", value):
            number = int(value, 16)
            if number:
                cell[key] = number
    return cell


class ModemManager:
    def __init__(self):
        self.bus = None
        self.polling_paths = set()
        self.setup_attempted = set()

    def call(self, path, interface, method, args=None, timeout=3000):
        if self.bus is None:
            self.bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        result = self.bus.call_sync(BUS_NAME, path, interface, method, args, None,
                                    Gio.DBusCallFlags.NONE, timeout, None)
        return result.unpack()

    def objects(self):
        objects, = self.call(ROOT, "org.freedesktop.DBus.ObjectManager", "GetManagedObjects")
        return objects

    def properties(self, path, interface):
        props, = self.call(path, "org.freedesktop.DBus.Properties", "GetAll", GLib.Variant("(s)", (interface,)))
        return props

    def read(self, *, configure_signal=False, signal_only=False, include_sms=False, include_location=False):
        objects = self.objects()
        self.polling_paths.intersection_update(objects)
        self.setup_attempted.intersection_update(objects)
        result = []
        for path, interfaces in sorted(objects.items()):
            if MODEM not in interfaces or not usb_device(interfaces[MODEM]):
                continue
            modem = interfaces[MODEM]
            report = interfaces.get(SIGNAL, {})
            if (configure_signal and report.get("Rate") == 0 and modem.get("State", 0) >= 6
                    and path not in self.setup_attempted):
                self.setup_attempted.add(path)
                try:
                    self.call(path, SIGNAL, "Setup", GLib.Variant("(u)", (SIGNAL_RATE,)))
                except GLib.Error:
                    pass  # Standard signal stays available when extended polling is denied.
                else:
                    self.polling_paths.add(path)
            item = network_modem(interfaces)
            item.update(id="mm:" + path, transport="mm",
                        statistics_id="mm:" + str(modem.get("DeviceIdentifier") or path))
            if not signal_only:
                item["primary_port"] = modem.get("PrimaryPort")
                item["sim_state"] = (
                    "absent" if modem.get("StateFailedReason") == SIM_MISSING else
                    "locked" if modem.get("State") == 2 else
                    "ready" if modem.get("Sim") not in (None, "/") and modem.get("State", 0) >= 3 else
                    "unknown"
                )
                port = Path(modem.get("Physdev") or modem["Device"]).resolve()
                try:
                    usb_id = ":".join((port / key).read_text().strip()
                                      for key in ("idVendor", "idProduct"))
                except OSError:
                    usb_id = None
                sim = objects.get(modem.get("Sim"), {}).get(BUS_NAME + ".Sim", {})
                item["home_plmn"] = sim.get("OperatorIdentifier")
                item["operator_code"] = interfaces.get(THREE_GPP, {}).get("OperatorCode")
                item["roaming"] = interfaces.get(THREE_GPP, {}).get("RegistrationState") == 5
                if (include_location and item["state"] in ("registered", "connecting", "connected")
                        and interfaces.get(LOCATION, {}).get("Enabled", 0) & LOCATION_3GPP):
                    try:
                        locations, = self.call(path, LOCATION, "GetLocation", timeout=1000)
                    except GLib.Error:
                        pass
                    else:
                        item["serving_cell"] = parse_serving_cell(locations.get(LOCATION_3GPP))
                checks = {
                    "gps": interfaces.get(LOCATION, {}).get("Capabilities", 0) & 6,
                    "sms_read": MESSAGING in interfaces, "sms_write": MESSAGING in interfaces,
                    "ussd": USSD in interfaces, "at": any(kind == 3 for _, kind in modem.get("Ports", [])),
                }
                item["capabilities"] = [name for name, supported in checks.items() if supported]
                if include_sms and MESSAGING in interfaces:
                    inbox = []
                    for message in interfaces[MESSAGING].get("Messages", []):
                        sms = objects.get(message, {}).get(SMS)
                        if sms is None:
                            try:
                                sms = self.properties(message, SMS)
                            except GLib.Error:
                                item["inbox_error"] = True
                                break
                        if sms.get("State") == SMS_RECEIVED and sms.get("Text") is not None:
                            inbox.append({"id": message, "sender": sms.get("Number") or "?",
                                          "text": sms["Text"], "timestamp": sms.get("Timestamp") or ""})
                    item["inbox"] = inbox
                item["details"] = {
                    "usb_id": usb_id, "firmware": modem.get("Revision"),
                    "phone": next(iter(modem.get("OwnNumbers", [])), None),
                    "identity": {"imei": modem.get("EquipmentIdentifier"), "imsi": sim.get("Imsi"),
                                 "iccid": sim.get("SimIdentifier")},
                    "active_slot": modem.get("PrimarySimSlot"),
                    "slots": [slot for slot, value in enumerate(modem.get("SimSlots", []), 1) if value != "/"],
                }
                for path_bearer in modem.get("Bearers", []):
                    bearer = objects.get(path_bearer, {}).get(BEARER)
                    if bearer is None:
                        try:
                            bearer = self.properties(path_bearer, BEARER)
                        except GLib.Error:
                            continue
                    if bearer.get("Connected") and bearer.get("Interface"):
                        try:
                            network = interface_network(bearer["Interface"])
                        except (OSError, SubprocessError, ValueError):
                            continue
                        if network:
                            network["bearer"] = path_bearer
                            stats = bearer.get("Stats", {})
                            if "duration" in stats:
                                network["seconds"] = stats["duration"]
                            item["connection"] = network
                            break
            result.append(item)
        return result

    def close(self):
        for path in self.polling_paths:
            try:
                rate, = self.call(path, "org.freedesktop.DBus.Properties", "Get",
                                  GLib.Variant("(ss)", (SIGNAL, "Rate")))
                if rate == SIGNAL_RATE:
                    self.call(path, SIGNAL, "Setup", GLib.Variant("(u)", (0,)))
            except GLib.Error:
                pass


def android_modem(data):
    mode = data.get("mode", "")
    radio = {
        "NR": ("5G", "nr"), "LTE": ("4G", "lte"), "LTE_CA": ("4G+", "lte"),
        "UMTS": ("3G", "umts"), "HSPA": ("H", "umts"), "HSPAP": ("H+", "umts"),
        "HSDPA": ("3G", "umts"), "HSUPA": ("3G", "umts"),
        "EDGE": ("2G", "gsm"), "GSM": ("2G", "gsm"), "GPRS": ("2G", "gsm"),
    }
    label, rat = radio.get(mode, (mode or None, None))
    if mode == "LTE" and data.get("android_ca") == "1":
        label = "4G+"
    values = {}
    for key in ("csq", "rssi", "rsrp", "rsrq", "sinr", "rscp", "ecio"):
        if key in data:
            values[key] = float(data[key])
    return {
        "name": data.get("modem") or None,
        "manufacturer": None,
        "state": {"1": "connecting", "2": "connected", "4": "disconnecting"}.get(
            data.get("data_state"),
            "registered" if data.get("registration") in ("1", "5") else "unknown"),
        "operator": data.get("operator_name") or None,
        "mode": label,
        "signal": int(data["signal"]) if "signal" in data else None,
        "metrics": {"rat": rat, "values": values},
    }


class AndroidDevice:
    def __init__(self, port, transport):
        self.port = port
        self.transport = transport
        self.adb = ["adb", "-t", transport]
        self.cell_key = None
        self.cell_at = 0
        self.cell_data = {}
        self.link_key = None
        self.link_since = None
        self.link_observed = False

    def read(self, signal_only):
        mode = "signal" if signal_only else "network"
        with (ANDROID / "android-probe.sh").open("rb") as probe:
            dump = run([*self.adb, "shell", "-T", "sh", "-s", "--", mode],
                       stdin=probe, stdout=PIPE, stderr=PIPE, timeout=8, check=True)
        parsed = run(["awk", "-f", ANDROID / "android-metrics.awk"],
                     input=dump.stdout.replace(b"\r", b""), capture_output=True, timeout=3, check=True)
        data = json.loads(parsed.stdout)
        if not data.get("modem"):
            return None
        modem = android_modem(data)
        modem.update(id="adb:" + self.port + ":" + self.transport, transport="adb",
                     capabilities=["gps", "sms_read"], statistics_id="adb:" + self.port)
        if not signal_only:
            self.add_android_details(modem, self.adb, data, self.port, self.transport)
            modem["luci"] = data | self.cell_data
        return modem

    def add_android_details(self, modem, adb, data, port, transport):
        now = monotonic()
        key = (transport, data.get("android_data_subscription"), data.get("pci"), data.get("earfcn"))
        if key != self.cell_key or now - self.cell_at >= 10:
            self.cell_data = {}
            try:
                self.cell_data = cell_info(adb, data)
            except (OSError, SubprocessError, ValueError):
                pass
            self.cell_key = key
            self.cell_at = monotonic()
        elapsed = monotonic() - self.cell_at
        # Include time spent in the desktop cache when the shared view checks freshness.
        extra = dict(self.cell_data)
        extra["neighbors"] = [cell | {"age": round(float(cell["age"]) + elapsed, 1)}
                              for cell in extra.get("neighbors", [])]
        details = device_details(data | extra)
        if details["cell"].get("rat") == "nr":
            nr = {key: details["cell"][key] for key in ("rsrp", "rsrq", "sinr")
                  if details["cell"].get(key) is not None}
            if nr:
                modem["metrics"] = {"rat": "nr", "values": nr}
        try:
            device = Path("/sys/bus/usb/devices") / port
            details["usb_id"] = ":".join((device / field).read_text().strip()
                                         for field in ("idVendor", "idProduct"))
        except OSError:
            pass
        network = {}
        try:
            network = usb_network(port)
        except (OSError, SubprocessError, ValueError):
            pass
        if network:
            name = network["interface"]
            try:
                path = connection_path(name)
            except (OSError, SubprocessError, ValueError):
                path = None
            link = (transport, name, path, network["ipv4"], network["ipv6"])
            if link != self.link_key:
                try:
                    self.link_since = activation_time(name) if path else None
                except (OSError, SubprocessError, ValueError):
                    self.link_since = None
                self.link_observed = self.link_since is None
                self.link_since = self.link_since or monotonic()
                self.link_key = link
            network["seconds"] = max(0, int(monotonic() - self.link_since))
            network["observed"] = self.link_observed
        else:
            self.link_key = None
        modem["details"] = details
        modem["connection"] = network


class LinuxProvider:
    def __init__(self):
        self.modemmanager = ModemManager()
        self.android = {}

    def read(self, *, configure_signal=False, signal_only=False):
        status = "no-modem"
        try:
            modems = self.modemmanager.read(configure_signal=configure_signal, signal_only=signal_only)
        except GLib.Error:
            modems, status = [], "unavailable"
        candidates = {}
        if which("adb"):
            try:
                devices = run(["adb", "devices", "-l"], capture_output=True, text=True, timeout=3, check=True)
                usb = re.findall(r"^\S+\s+(\S+)\s+usb:([\d.-]+).*\btransport_id:(\d+)",
                                 devices.stdout, re.MULTILINE)
                for state, port, transport in usb:
                    if state == "unauthorized":
                        status = "adb-unauthorized"
                    if state != "device":
                        continue
                    key = (port, transport)
                    device = self.android.get(key) or AndroidDevice(*key)
                    candidates[key] = device
                    try:
                        modem = device.read(signal_only)
                    except (OSError, SubprocessError, ValueError):
                        status = "adb-no-metrics"
                        continue
                    if modem:
                        modems.append(modem)
                    else:
                        status = "adb-no-metrics"
            except (OSError, SubprocessError):
                pass
        self.android = candidates
        return snapshot(modems[0] if modems else None, status) | {"modems": modems}

    def close(self):
        self.modemmanager.close()
