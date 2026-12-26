"""Linux modem provider. The desktop UI consumes snapshots, without D-Bus names."""

from contextlib import contextmanager
import json
from math import isfinite
from pathlib import Path
import re
from shutil import which
from subprocess import PIPE, run, SubprocessError
from time import monotonic, sleep, time

from gi.repository import Gio, GLib

from profile_catalog import model_alias, model_text, physical_profile, control_type
from serial_at import reserved_port
from modem_snapshot import owner_snapshot
from direct_client import devices as direct_devices, observer_measurements
from web_modems import WebModems, web_first
from profile_probes import ProfileProbes, lcd_measurements
from radio_common import RES, csq_from_rssi, radio_signal_percent, sim_brand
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
            values["csq"] = csq_from_rssi(rssi)
        if values:
            return {"rat": rat, "values": values}
    return {"rat": None, "values": {}}


def network_modem(interfaces, profile=None):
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
        "name": model_alias(model_text(modem.get("Model")) or modem.get("Manufacturer"), profile),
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
    for key, value in zip(("lac", "id", "tac"), fields[2:5]):
        if re.fullmatch(r"[0-9a-fA-F]{1,8}", value):
            number = int(value, 16)
            if number:
                cell[key] = number
    return cell


class ModemLease:
    """Keep one physical modem inhibited only while this D-Bus client exists."""
    def __init__(self, manager, path, device):
        self.bus = Gio.DBusConnection.new_for_address_sync(
            Gio.dbus_address_get_for_bus_sync(Gio.BusType.SYSTEM, None),
            Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,
            None, None)
        try:
            self.owner = self._owner()
            self.bus.call_sync(self.owner, ROOT, BUS_NAME, "InhibitDevice",
                               GLib.Variant("(sb)", (device, True)), None,
                               Gio.DBusCallFlags.NONE, 15000, None)
            for _ in range(20):
                if path not in manager.objects() and self.active():
                    return
                sleep(.1)
            raise ValueError("busy")
        except Exception:
            self.close()
            raise

    def _owner(self):
        return self.bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                                  "GetNameOwner", GLib.Variant("(s)", (BUS_NAME,)), None,
                                  Gio.DBusCallFlags.NONE, 2000, None).unpack()[0]

    def active(self):
        try:
            return not self.bus.is_closed() and self._owner() == self.owner
        except GLib.Error:
            return False

    def close(self):
        try:
            self.bus.close_sync(None)
        except GLib.Error:
            pass


def bearer_properties(manager, objects, path):
    """Some MM versions list a bearer path without exporting it in GetManagedObjects."""
    data = objects.get(path, {}).get(BEARER)
    if data is None or "Connected" not in data:
        return manager.properties(path, BEARER)
    return data


def bearer_seconds(stats):
    """Interpolate MM's periodic duration sample using this bearer's start time."""
    duration = stats.get("duration")
    start = stats.get("start-date")
    if isinstance(duration, int) and isinstance(start, int) and start > 0:
        elapsed = int(time()) - start
        # Ignore clock corrections larger than two normal MM stats intervals.
        if duration <= elapsed <= duration + 60:
            return elapsed
    return duration


class ModemManager:
    def __init__(self, *, passive_discovery=False):
        self.passive_discovery = passive_discovery
        self.bus = None
        self.polling_paths = set()
        self.setup_attempted = set()

    def call(self, path, interface, method, args=None, timeout=3000):
        if self.bus is None:
            self.bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        # Browsing the dashboard must not start a stopped system service.
        # Explicit modem operations and direct-owner leases retain normal activation.
        flags = (Gio.DBusCallFlags.NO_AUTO_START if self.passive_discovery and method == "GetManagedObjects"
                 else Gio.DBusCallFlags.NONE)
        result = self.bus.call_sync(BUS_NAME, path, interface, method, args, None, flags, timeout, None)
        return result.unpack()

    def objects(self):
        objects, = self.call(ROOT, "org.freedesktop.DBus.ObjectManager", "GetManagedObjects")
        return objects

    def properties(self, path, interface):
        props, = self.call(path, "org.freedesktop.DBus.Properties", "GetAll", GLib.Variant("(s)", (interface,)))
        return props

    @contextmanager
    def watch_properties(self, path, interface):
        if self.bus is None:
            self.bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        events = []
        context = GLib.MainContext.new()

        def on_signal(_conn, _sender, _obj, _iface, _sig, params):
            try:
                iface_name, changed, _invalidated = params.unpack()
            except (AttributeError, ValueError):
                return
            if iface_name == interface and isinstance(changed, dict):
                events.append(changed)

        def drain():
            while context.iteration(False):
                pass

        context.push_thread_default()
        try:
            sub_id = self.bus.signal_subscribe(
                BUS_NAME, "org.freedesktop.DBus.Properties", "PropertiesChanged",
                path, interface, Gio.DBusSignalFlags.NONE, on_signal,
            )
            try:
                yield events, drain
            finally:
                self.bus.signal_unsubscribe(sub_id)
        finally:
            context.pop_thread_default()

    def messages(self, objects, interfaces):
        # GetManagedObjects can expose just the paths in Messaging.Messages.
        # Read missing properties through the owner, never through an AT port.
        for path in interfaces.get(MESSAGING, {}).get("Messages", []):
            message = objects.get(path, {}).get(SMS)
            if message is None:
                message = self.properties(path, SMS)
            if message.get("Text") is None or message.get("State") == 2:
                continue
            yield path, message

    def read(self, *, configure_signal=False, signal_only=False, include_sms=False, include_location=False):
        objects = self.objects()
        self.polling_paths.intersection_update(objects)
        self.setup_attempted.intersection_update(objects)
        result = []
        for path, interfaces in sorted(objects.items()):
            if MODEM not in interfaces:
                continue
            modem = interfaces[MODEM]
            profile, physical = physical_profile(modem)
            if not profile and not usb_device(modem):
                continue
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
            item = network_modem(interfaces, profile)
            item.update(id="mm:" + path, transport="mm",
                        statistics_id="mm:" + str(modem.get("DeviceIdentifier") or path))
            if not signal_only:
                item["primary_port"] = modem.get("PrimaryPort")
                item["control"] = control_type(modem)
                item["sim_slot"] = modem.get("PrimarySimSlot") or 0
                item["sim_slots"] = len(modem.get("SimSlots") or [])
                item["ports"] = [name for name, _ in modem.get("Ports", [])]
                item["bus_path"] = Path(physical).name if physical else ""
                item["sim_state"] = (
                    "absent" if modem.get("StateFailedReason") == SIM_MISSING else
                    "locked" if modem.get("State") == 2 else
                    "ready" if modem.get("Sim") not in (None, "/") and modem.get("State", 0) >= 3 else
                    "unknown"
                )
                port = Path(physical).resolve()
                try:
                    usb_id = ":".join((port / key).read_text().strip()
                                      for key in ("idVendor", "idProduct"))
                except OSError:
                    usb_id = None
                try:
                    product = (port / "product").read_text().strip() if usb_id else None
                except (OSError, UnicodeError):
                    product = None
                sim_path = modem.get("Sim")
                sim = objects.get(sim_path, {}).get(BUS_NAME + ".Sim", {})
                # Some ModemManager builds expose SIMs outside GetManagedObjects.
                if sim_path and sim_path != "/" and not (sim.get("Imsi") and sim.get("SimIdentifier")):
                    try:
                        extra = self.properties(sim_path, BUS_NAME + ".Sim")
                        sim = {**sim, **{key: value for key, value in extra.items() if value}}
                    except GLib.Error:
                        pass
                item["euicc"] = sim.get("SimType") == 2 or bool(sim.get("Eid"))
                item["home_plmn"] = sim.get("OperatorIdentifier")
                if sim.get("OperatorName"):
                    item["home_operator"] = sim["OperatorName"]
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
                if reserved_port(modem):
                    item["reserved_at"] = True
                checks = {
                    "gps": interfaces.get(LOCATION, {}).get("Capabilities", 0) & 6,
                    "sms_read": MESSAGING in interfaces, "sms_write": MESSAGING in interfaces,
                    "ussd": USSD in interfaces,
                    "at": item.get("reserved_at") or any(kind == 3 for _, kind in modem.get("Ports", [])),
                }
                item["capabilities"] = [name for name, supported in checks.items() if supported]
                if include_sms and MESSAGING in interfaces:
                    try:
                        item["inbox"] = [
                            {"id": message, "sender": sms.get("Number") or "?",
                             "text": sms["Text"], "timestamp": sms.get("Timestamp") or ""}
                            for message, sms in self.messages(objects, interfaces)
                            if sms.get("State") == SMS_RECEIVED]
                    except GLib.Error:
                        item["inbox_error"] = True
                item["details"] = {
                    "reported_model": model_text(modem.get("Model")), "product": product,
                    "profile": profile, "usb_id": usb_id, "firmware": modem.get("Revision"),
                    "phone": next(iter(modem.get("OwnNumbers", [])), None),
                    "identity": {"imei": interfaces.get(THREE_GPP, {}).get("Imei") or modem.get("EquipmentIdentifier"),
                                 "imsi": sim.get("Imsi"),
                                 "iccid": sim.get("SimIdentifier")},
                    "active_slot": modem.get("PrimarySimSlot"),
                    "slots": [slot for slot, value in enumerate(modem.get("SimSlots", []), 1) if value != "/"],
                }
                for path_bearer in modem.get("Bearers", []):
                    try:
                        bearer = bearer_properties(self, objects, path_bearer)
                    except GLib.Error:
                        continue
                    if bearer.get("Connected") and bearer.get("Interface"):
                        try:
                            network = interface_network(bearer["Interface"])
                        except (OSError, SubprocessError, ValueError):
                            continue
                        if network:
                            network["bearer"] = path_bearer
                            apn = (bearer.get("Properties") or {}).get("apn")
                            if isinstance(apn, str) and apn:
                                network["apn"] = apn
                            stats = bearer.get("Stats", {})
                            # Some BAM-DMUX drivers keep both netdev counters at zero.
                            # Use only the active bearer and never mix accounting periods.
                            if not network.get("rx_bytes") and not network.get("tx_bytes"):
                                rx, tx = stats.get("rx-bytes"), stats.get("tx-bytes")
                                if type(rx) is int and type(tx) is int and min(rx, tx) >= 0:
                                    network.update(rx_bytes=rx, tx_bytes=tx)
                            seconds = bearer_seconds(stats)
                            if seconds is not None:
                                network["seconds"] = seconds
                            item["connection"] = network
                            break
                code, brand = sim_brand(sim.get("Imsi"), item["home_plmn"], spn=sim.get("OperatorName"),
                                        gid=sim.get("Gid1"), apn=(item.get("connection") or {}).get("apn"))
                if brand:
                    item["sim_operator_code"] = code
                    item["home_operator"] = brand
                    if not item["roaming"]:
                        item["operator"] = brand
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
        "name": model_alias(data.get("modem")),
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
        with (RES / "android-probe.sh").open("rb") as probe:
            dump = run([*self.adb, "shell", "-T", "sh", "-s", "--", mode],
                       stdin=probe, stdout=PIPE, stderr=PIPE, timeout=8, check=True)
        parsed = run(["awk", "-f", RES / "android-metrics.awk"],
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
    def __init__(self, *, passive_discovery=False):
        self.modemmanager = ModemManager(passive_discovery=passive_discovery)
        self.android = {}
        self.skip_usb = None
        self.web = WebModems()
        self.probes = {}

    def read(self, *, configure_signal=False, signal_only=False):
        status = "no-modem"
        modems = owner_snapshot()
        shared = modems is not None
        if shared:
            for probes in self.probes.values():
                probes.close()
            self.probes.clear()
        else:
            lcd_owner = Path("/run/5gmodem-lcd/state.json").is_file()
            try:
                modems = self.modemmanager.read(configure_signal=configure_signal and not lcd_owner,
                                                include_location=not signal_only and not lcd_owner,
                                                signal_only=signal_only)
            except GLib.Error:
                modems, status = [], "unavailable"
        if not shared and not signal_only:
            for removed in self.probes.keys() - {m["id"] for m in modems}:
                self.probes.pop(removed).close()
            for item in modems:
                if lcd_owner and lcd_measurements(item):
                    continue
                if item["id"] not in self.probes:
                    self.probes[item["id"]] = ProfileProbes()
                if not observer_measurements(item):
                    self.probes[item["id"]].collect(item, self.modemmanager)
        modems.extend(direct_devices({m.get('bus_path') for m in modems}))
        candidates = {}
        if which("adb"):
            try:
                devices = run(["adb", "devices", "-l"], capture_output=True, text=True, timeout=3, check=True)
                usb = re.findall(r"^\S+\s+(\S+)\s+usb:([\d.-]+).*\btransport_id:(\d+)",
                                 devices.stdout, re.MULTILINE)
                for state, port, transport in usb:
                    if port == self.skip_usb or web_first(port):
                        continue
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
        occupied = {m.get('bus_path') for m in modems} | {port for port, _ in candidates}
        modems.extend(self.web.read(occupied | {self.skip_usb}))
        return snapshot(modems[0] if modems else None, status) | {"modems": modems}

    def close(self):
        self.web.close()
        for probes in self.probes.values():
            probes.close()
        self.modemmanager.close()
