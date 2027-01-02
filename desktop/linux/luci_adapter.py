"""Translate the 5gmodem LuCI contracts to native Linux operations."""

from collections import deque
from concurrent.futures import ThreadPoolExecutor
from base64 import b64encode
from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path
from subprocess import SubprocessError
import re
from threading import Event, Lock, RLock
from time import monotonic, time
from uuid import uuid4

from features import (DOWNLOAD_DEFAULT, UPLOAD_DEFAULT, network_inventory, speed_url,
                      uplink_label, uplink_visible, ussd_3g_default)
from radio_common import RES, lte_fields, sim_fields, attach_position, position_sample, SUMMARY_FIELDS
from profile_bands import band_call, cell_call, cell_transport, shared_view
from profile_catalog import capabilities as profile_capabilities, key_for, usb_layout
from diagnostics import connection_info, diagnostic
from linux_esim import Esim
from luci_host import target_options
from usb_sms import Inbox as USBInbox
from sms_common import decorate_inbox, shared_inbox, request_seen, owner_key, fingerprint
from service_cards import DEFAULT_CARD_BACKGROUND, service_status
from connection import NetworkError, automatic_apn, link_control, owner_priority
from direct_client import control as direct_control
from uplink_health import LinkHistory, uplinks
from gi.repository import GLib

CONFIG = RES.parents[2] / "etc/config/5gmodem"
TEMPLATES = CONFIG.parent.parent / "5gmodem/modem"


def config_defaults():
    sections = {}
    for line in CONFIG.read_text().splitlines():
        row = re.fullmatch(r"config (\w+)(?: '(\w+)')?", line)
        if row:
            kind, name = row.groups()
            name = name or "main"
            section = sections[name] = {".name": name, ".type": kind, ".index": len(sections)}
        option = re.fullmatch(r"\s+option (\w+) '(.*)'", line)
        if option:
            key, value = option.groups()
            section[key] = value
    sections["main"].update(show_stats="0", widget_services="0", gps_map_auto="0",
                            speedtest_url=DOWNLOAD_DEFAULT, speedtest_up_url=UPLOAD_DEFAULT)
    for index, host in enumerate(("github.com", "google.com", "yandex.ru")):
        name = f"desktop_ping_{index}"
        sections[name] = {".name": name, ".type": "pingwidget", ".index": len(sections),
                          "host": host, "mode": "click"}
    return sections


def sim_label(modem):
    if modem.get("roaming") and modem.get("home_operator"):
        return modem["home_operator"]
    return modem.get("operator")


def modem_path(modem):
    return modem["id"].replace(":", "_").replace("/", "_")


def port_for(modem):
    return "/dev/5gmodem/" + modem_path(modem)


def at_console(modem):
    transport = modem["transport"]
    if "at" in modem["capabilities"]:
        return "manager" if transport == "mm" and not modem.get("reserved_at") else "usb"
    if modem.get("control") == "mbim":
        layout = usb_layout(key_for(modem))
        return f"mbim-qmi-{layout.qmi}" if layout and layout.qmi else "mbim"
    if transport == "direct" and modem["control"] == "qmi":
        return "qmi"
    return "none"


def protocol(modem):
    if modem["transport"] == "direct":
        return modem["control"]
    return "dhcp" if modem["transport"] in ("adb", "hilink", "router") else "modemmanager"


def apply_serving_cell(modem, row):
    cell = modem.get("serving_cell") or {}
    for key in ("earfcn", "pci"):
        if cell.get(key) is not None:
            row[key] = str(cell[key])
    # Keep frequency and width when the profile already has the same band.
    if modem.get("band") and str(row.get("pband") or "-").partition(" ")[0] != modem["band"]:
        row["pband"] = modem["band"]


def signal_record(modem):
    """Same compact, numeric-only history contract as OpenWrt's hist command."""
    source = modem.get("luci") or {}
    if source.get("error") or str(source.get("onbus")) == "0":
        return None
    if re.fullmatch(r"[0-9]+", str(source.get("age", ""))) and float(source["age"]) >= 30:
        return None
    row = dict(source)
    if modem.get("transport") not in ("hilink", "router"):
        row.update({k: v for k, v in ((modem.get("metrics") or {}).get("values") or {}).items() if v is not None})
        if modem.get("transport") != "adb":
            apply_serving_cell(modem, row)

    def number(key):
        value = str(row.get(key, ""))
        return value if re.fullmatch(r"-?[0-9]{1,9}(\.[0-9]{1,8})?", value) else "-"

    primary, secondary = [], []
    for slot in range(5):
        p = f"s{slot}" if slot else ""
        band = re.match(r"([Bn][0-9]+|GSM [0-9]+)\b", str(row.get((p or "p") + "band", "")))
        fields = [number(p + k) for k in ("rsrp", "rsrq", "sinr", "rssi", "pci", "earfcn")]
        fields.append(band[1] if band else "-")
        if not slot:
            primary = fields
        elif (fields[:4] != ["-"] * 4 and (band or fields[5] != "-")
              and not re.search("deactiv|inactiv", str(row.get(p + "state")), re.I)):
            secondary.append([slot, *fields])
    connection = {} if modem.get("transport") in ("hilink", "router") else (modem.get("connection") or {})

    def counter(key):
        raw = connection.get(key + "_bytes", row.get(key + "_bytes"))
        if re.fullmatch(r"[0-9]{1,20}", str(raw)):
            return str(raw) + "B"
        value = str(row.get(key, "")).replace(" ", "")
        return value if re.fullmatch(r"[0-9]{1,20}(\.[0-9]{1,3})?[KMGT]?i?B", value) else "-"

    temp = modem.get("temp") if modem.get("temp") is not None else row.get("mtemp")
    match = re.match(r"(-?[0-9]{1,3}(\.[0-9]{1,4})?)( |°|&deg;|$)", str(temp))
    device = [match[1] if match else "-", counter("rx"), counter("tx")]
    if device != ["-"] * 3:
        seconds = str(connection.get("seconds", row.get("conn_time_sec", "")))
        device.append(seconds if re.fullmatch(r"[0-9]{1,10}", seconds) else "-")
        return [*primary, secondary, device]
    if secondary:
        primary.append(secondary)
    return primary if secondary or primary[:4] != ["-"] * 4 else None


class SignalHistory:
    """Bounded RAM only. Do not mix reconnects, SIM swaps or parallel modems."""
    def __init__(self):
        self.lock = Lock()
        self.rows = {}

    @staticmethod
    def key(modem):
        identity = (modem.get("details") or {}).get("identity") or {}
        row = modem.get("luci") or {}
        return fingerprint(modem["id"], modem.get("transport"), modem.get("statistics_id"),
                           identity.get("imei") or row.get("imei"),
                           identity.get("iccid") or identity.get("imsi") or row.get("iccid") or row.get("imsi"))

    def update(self, modems, now, panels=None):
        with self.lock:
            current = {}
            for modem in modems:
                key = self.key(modem)
                series = self.rows.get(key)
                if series is None:
                    series = deque(maxlen=240)
                current[key] = series
                while series and now - series[0][0] > 600:
                    series.popleft()
                # A web panel can return its last sample during a failed refresh.
                # Reuse the acquisition time rather than repeating stale values.
                panel = panels.get(modem["id"]) if panels else None
                stamp = panel.stamp if panel and panel.sample is modem else now
                if stamp < now - 30 or (series and stamp - series[-1][0] < 3):
                    continue
                sample = signal_record(modem)
                if sample:
                    series.append((stamp, sample))
            self.rows = current

    def read(self, modem):
        if not modem:
            return []
        with self.lock:
            now = monotonic()
            return [[round(now - stamp, 1), *sample] for stamp, sample in self.rows.get(self.key(modem), ())
                    if 0 <= now - stamp <= 600]


def metrics(modem, at):
    path = modem_path(modem)
    details = modem.get("details", {})
    if modem["transport"] in ("hilink", "router"):
        row = dict(modem["luci"], path=path, age=str(round(at)), ts=int(time() - at))
        return sim_fields(row, details, modem.get("sim_state"))
    conn = modem.get("connection", {})
    android = modem.get("transport") == "adb"
    row = dict(modem.get("luci", {}))
    row.update(lte_fields(modem.get("lte")))
    row.update({k: str(v) for k, v in modem["metrics"]["values"].items() if v is not None})
    row.update(path=path, modem=modem["name"], backend="android" if android else protocol(modem),
               protocol=protocol(modem), iface_proto="ADB" if android else protocol(modem),
               onbus="1", age=str(round(at)),
               signal=str(modem["signal"]) if modem["signal"] is not None else row.get("signal", "-"),
               operator_name=modem.get("operator") or row.get("operator_name") or "-", mode=row.get("mode") or modem.get("mode") or "-",
               vidpid=details.get("usb_id") or "", ipaddr=conn.get("ipv4") or "-", iface=conn.get("interface") or "",
               ipaddr6=conn.get("ipv6") or "-", connt="connected" if conn else "-",
               conn_time="connected" if "seconds" in conn else "-", conn_time_sec=str(conn.get("seconds", 0)),
               no_at="1" if android or "at" not in modem.get("capabilities", []) else "0", android_sim_switch="0",
               registration=row.get("registration") or
               (("5" if modem.get("roaming") else "1")
                if modem.get("state") in ("connected", "registered", "connecting") else "2"))
    for key in ("rx", "tx"):
        count = conn.get(key + "_bytes")
        if count is not None:
            row[key] = f"{count} B"
    row["neighbors"] = details.get("neighbors", modem.get("neighbors", row.get("neighbors", [])))
    if not android:
        cell = modem.get("serving_cell", {})
        # Match the serving anchor before merging asynchronous AT and NAS readings.
        if (row["registration"] not in ("1", "5") or modem.get("mode") not in ("4G", "4G+", "5G | 4G")
                or any(str(cell[k]) != str(row[name]) for k, name in
                       (("earfcn", "earfcn"), ("pci", "pci"), ("id", "cid_dec"))
                       if k in cell and row.get(name) not in (None, "", "-"))):
            row.pop("bs_distance", None)
        elif cell.get("bs_distance"):
            row.setdefault("bs_distance", str(cell["bs_distance"]))
        # The tower belongs to the visited network, even on an MVNO or while roaming.
        network = modem.get("operator_code") or ""
        if re.fullmatch(r"[0-9]{5,6}", network):
            row.update(operator_mcc=network[:3], operator_mnc=network[3:])
        if modem.get("roaming") and modem.get("home_operator"):
            row["home_operator"] = modem["home_operator"]
        if modem.get("sim_operator_code"):
            row["sim_operator_code"] = modem["sim_operator_code"]
        if modem.get("home_plmn") and re.fullmatch(r"[0-9]{5,6}", modem["home_plmn"]):
            row.update(home_mcc=modem["home_plmn"][:3], home_mnc=modem["home_plmn"][3:])
        if modem.get("sim_state"):
            row.update(sim_state=modem["sim_state"], waiting_sim=modem["sim_state"] == "absent")
            if row["waiting_sim"] and modem["transport"] in ("mm", "direct") and not conn:
                # The shared Network page uses the registration string for the SIM warning.
                row.update(registration="SIM not inserted", operator_name="-")
        if modem.get("sim_slot"):
            row["simslot"] = str(modem["sim_slot"])
        if details.get("firmware"):
            row["firmware"] = details["firmware"]
        if modem.get("primary_port"):
            row["cport"] = modem["primary_port"]
        row["bus_path"] = modem.get("bus_path", "")
        for key, field in (("id", "cid"), ("tac", "tac"), ("lac", "lac")):
            if key == "lac" and cell.get("tac"):
                continue
            if cell.get(key) is not None:
                row[field + "_dec"] = str(cell[key])
                row[field + "_hex"] = format(cell[key], "X")
        apply_serving_cell(modem, row)
        if modem.get("mode") in ("4G", "4G+", "5G | 4G") and cell.get("id") and cell["id"] < 2**28:
            row.setdefault("enbid", str(cell["id"] >> 8))
        if modem.get("temp") is not None:
            row["mtemp"] = str(modem["temp"]) + " &deg;C"
    row["ts"] = int(time() - at)
    row["conn_time"] = str(conn["seconds"]) if "seconds" in conn else "-"
    return sim_fields(row, details, modem.get("sim_state"))


def ping_result(result):
    return {"ok": int(result["ms"] is not None), "ms": result["ms"], "via": result.get("via")}


class LuCIAdapter:
    def __init__(self, features):
        self.features = features
        self.links = LinkHistory()
        self.device_lock = Lock()
        self.trial_gate = Lock()
        self.network_jobs = None
        self.trials = {}
        self.config_lock = RLock()
        self.config_dirty = False
        self.signal_history = SignalHistory()
        self.panel_stamps = {}
        self.snapshots = ([], monotonic())
        self.snapshot_seen = False
        self.active = None
        self.local_dialer = False
        self.handoff = None
        self.esim = Esim()
        self.gps = {}
        self.positions = {}
        self.gps_lock = Lock()
        self.speed = None
        self.speed_stopped = False
        self.sms_lock = Lock()
        self.sms_cache = {}
        self.sms_shown = {}
        self.sms_jobs = {}
        self.ussd_jobs = {}
        self.executor = ThreadPoolExecutor(max_workers=4)
        self.config = config_defaults()
        if (features.directory / "settings.json").is_file():
            self.config["main"]["show_stats"] = "1" if features.settings["collect"] else "0"
            self.config = {name: section for name, section in self.config.items()
                           if section[".type"] != "pingwidget"}
            for host in features.settings["services"]:
                name = f"desktop_ping_{len(self.config)}"
                self.config[name] = {".name": name, ".type": "pingwidget", ".index": len(self.config),
                                     "host": host, "mode": "click"}
        try:
            previous = json.loads((features.directory / "luci.json").read_text())
            if isinstance(previous, dict):
                self.config.update(previous)
        except (ValueError, OSError):
            pass
        self.config["main"].setdefault("netpri_rank", DEFAULT_CARD_BACKGROUND)
        features.settings["collect"] = self.config["main"].get("show_stats") != "0"

    def update(self, snapshot, panels=None):
        self.panel_stamps = {key: (panel.sample, panel.stamp) for key, panel in (panels or {}).items()}
        self.snapshots = (snapshot.get("modems", []), monotonic())
        if self.positions:
            present = {SignalHistory.key(m) for m in self.snapshots[0]}
            for key, sample in self.positions.copy().items():
                if key not in present or self.snapshots[1] - sample[0] >= 600:
                    self.positions.pop(key, None)
        self.signal_history.update(*self.snapshots, panels=panels)
        self.snapshot_seen = True
        self.check_outbox(self.snapshots[0])

    def check_outbox(self, modems):
        if self.features.outbox.due():
            self.executor.submit(self.retry_sms, modems)

    def retry_sms(self, modems):
        try:
            with self.device_lock:
                self.features.outbox.retry(self.features.provider.modemmanager, modems)
        except (OSError, GLib.Error, ValueError):
            return  # Keep pending entries when MM or the storage is unavailable.
        for modem in modems:
            if modem.get("transport") == "mm":
                self.invalidate_sms(modem["id"])

    def modem(self, path=None):
        devices, _ = self.snapshots
        if path:
            return next((device for device in devices if path in (modem_path(device), port_for(device))), None)
        return next((device for device in devices if modem_path(device) == self.active),
                    devices[0] if devices else None)

    def remember_position(self, modem, response):
        """Cache an already completed native or paired GPS read, never start one."""
        if not isinstance(response, dict) or response.get("busy"):
            return
        key = SignalHistory.key(modem)
        sample = position_sample(response, monotonic(), time())
        if sample:
            self.positions[key] = sample
        else:
            self.positions.pop(key, None)

    def overview(self, selected=None, detail=None, extra=None):
        """One passive snapshot for the Network widgets, without selecting a modem."""
        devices, stamp = self.snapshots
        now = monotonic()
        history = self.links.snapshot(self.config["main"].get("desktop_hidden", []))
        rows = []
        for modem in devices:
            path = modem_path(modem)
            panel, acquired = self.panel_stamps.get(modem["id"], (None, stamp))
            age = now - (acquired if panel is modem else stamp)
            source = modem.get("luci") or {}
            if source.get("error") or str(source.get("onbus")) == "0" or not 0 <= age < 30:
                rows.append(dict(path=path, modem=modem.get("name")))
                continue
            data = metrics(modem, age)
            row = {key: data[key] for key in (
                "path", "modem", "operator_name", "mode", "rsrp", "sinr", "registration",
                "sim_state", "usb_generation", "iface", "data_connected", "age") if key in data}
            fields = SUMMARY_FIELDS if extra == "second" and selected != path else ("rsrq", "pband")
            row.update({k: data[k] for k in fields if k in data})
            if selected == path and detail in ("map", "status"):
                attach_position(row, self.positions.get(SignalHistory.key(modem)), now, detail)
            info = connection_info(data, modem)
            row.setdefault("data_connected", info["snapshot_ipv4"] or info["snapshot_ipv6"])
            samples = self.signal_history.read(modem)[-2:]
            if len(samples) == 2 and samples[-1][0] <= age + 3 and all(
                    len(point) == 10 and len(point[9]) == 4 for point in samples):
                row["samples"] = [[point[0], *point[9][1:]] for point in samples]
            iface = row.get("iface")
            watch = row["watch"] = self.links.overview(history, iface, now)
            owner = modem.get("direct") or modem.get("dial") or {}
            if info.get("recovery") and iface and owner["recovery"].startswith(f"recovery {iface} "):
                watch.update(reason=info["recovery"], retry=max(0, info["retry_seconds"] - round(age)))
            last = owner.get("last_dial")
            if isinstance(last, (float, int)) and 0 <= now - last < 86400:
                watch.update(action="redial", ago=round(now - last))
                retry = owner.get("next_dial")
                if isinstance(retry, (float, int)) and 0 < retry - now < 86400:
                    watch.update(reason="failed", retry=round(retry - now))
            if owner.get("dialing") or modem.get("state") == "connecting":
                watch["dialing"] = True
            rows.append(row)
        return rows

    def modems(self):
        return [{
            "path": modem_path(modem), "model": modem["name"], "vidpid": modem.get("details", {}).get("usb_id"),
            "backend": {"adb":"android","hilink":"hilink","router":"router"}.get(modem["transport"], protocol(modem)),
            "proto": protocol(modem),
            "operator": sim_label(modem), "operator_plmn": modem.get("sim_operator_code") or modem.get("operator_code"),
            "comm_port": port_for(modem),
            "at_console": at_console(modem),
            "tty": [port_for(modem)] if "at" in modem["capabilities"] else [],
        } for modem in self.snapshots[0]]

    def uci(self, method, args):
        with self.config_lock:
            return self._uci(method, args)

    def _uci(self, method, args):
        config = args.get("config")
        if method == "get":
            if config != "5gmodem":
                return {"values": {}}
            values = deepcopy(self.config)
            device = self.modem()
            values["main"]["active_modem"] = modem_path(device) if device else ""
            values["sms"]["sms_via_mm"] = "1" if device and device["transport"] == "mm" else "0"
            if device and device['transport'] in ('direct', 'hilink') and 'sms_read' in device['capabilities']:
                values['sms']['readport'] = port_for(device)
            values["sms"]["ussd_via_mm"] = "1" if device and "ussd" in device["capabilities"] else "0"
            if device and device["transport"] == "mm":
                values["sms"]["ussd_3g"] = str(int(self.ussd_3g(device)))
            for modem in self.modems():
                name = "m_" + re.sub(r"[^A-Za-z0-9]", "_", modem["path"])
                values[name] = {".name": name, ".type": "modem", ".index": len(values),
                                "path": modem["path"], "model": modem["model"],
                                "backend": modem["backend"], "proto": modem["proto"],
                                "kind": {"android": "tether", "router": "tether", "hilink": "hilink"}.get(modem["backend"], "serial"),
                                "tether": modem["backend"] if modem["backend"] in ("android", "router") else ""}
            return {"values": values}
        if method == "changes":
            return {"changes": {"5gmodem": [["set", "main"]]} if self.config_dirty else {}}
        if config not in ("5gmodem", None):
            raise ValueError("This configuration belongs to OpenWrt")
        section = args.get("section")
        if method == "set" and section in self.config:
            values = {key: value for key, value in args["values"].items() if not key.startswith(".")}
            for key in ("speedtest_url", "speedtest_up_url"):
                if key in values:
                    speed_url(values[key])
            self.config[section].update(values)
        elif method == "add" and args.get("type") in ("pingwidget", "svcwidget", "tele", "stats"):
            name = args.get("name") or "cfg" + uuid4().hex[:12]
            self.config[name] = {**(args.get("values") or {}), ".name": name,
                                 ".type": args["type"], ".index": len(self.config)}
            self.config_dirty = True
            return {"section": name}
        elif method == "delete" and section in self.config:
            if args.get("options"):
                for key in args["options"]:
                    if not key.startswith("."):
                        self.config[section].pop(key, None)
            elif section not in ("main", "sms"):
                del self.config[section]
        elif method == "order":
            for i, name in enumerate(args["sections"]):
                if name in self.config:
                    self.config[name][".index"] = i
        elif method in ("commit", "apply", "confirm"):
            if self.config_dirty:
                self.save()
            return {}
        else:
            raise ValueError("Unsupported desktop configuration operation")
        self.config_dirty = True
        return {}

    def native_settings(self, **values):
        with self.config_lock:
            saved = self.config["main"].copy()
            options = {"config": "5gmodem", "section": "main", "values": values}
            try:
                self._uci("set", options)
                self.save()
            except (ValueError, OSError):
                self.config["main"] = saved
                self.config_dirty = False
                raise

    def set_ping_hosts(self, hosts):
        if len(hosts) > 8 or any(not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9.-]{0,252}", host)
                                 for host in hosts):
            raise ValueError("Укажите до восьми доменов или IPv4-адресов.")
        with self.config_lock:
            original = self.config
            self.config = {name: item for name, item in original.items() if item[".type"] != "pingwidget"}
            for host in dict.fromkeys(hosts):
                name = "desktop_ping_" + uuid4().hex[:12]
                self.config[name] = {".name": name, ".type": "pingwidget", ".index": len(self.config),
                                     "host": host, "mode": "click"}
            try:
                self.save()
            except OSError:
                self.config = original
                raise

    def save(self):
        self.features.save("luci.json", self.config)
        self.config_dirty = False
        self.features.settings["collect"] = self.config["main"].get("show_stats") != "0"

    @staticmethod
    def ussd_key(modem):
        # MM object numbers can be reused after a reboot or USB reconnection.
        ident = modem.get("statistics_id")
        if not ident or ident == modem["id"]:
            ident = (modem.get("bus_path"), modem.get("primary_port"), key_for(modem))
        return "ussd_3g_" + fingerprint(ident)

    def ussd_3g(self, modem):
        with self.config_lock:
            saved = self.config["sms"].get(self.ussd_key(modem))
        return saved == "1" if saved is not None else ussd_3g_default(modem)

    def set_ussd_3g(self, modem, enabled):
        if not modem or modem["transport"] != "mm" or "ussd" not in modem["capabilities"]:
            raise ValueError("USSD недоступен.")
        with self.config_lock:
            original = self.config["sms"]
            self.config["sms"] = {**original, self.ussd_key(modem): str(int(enabled))}
            try:
                self.save()
            except OSError:
                self.config["sms"] = original
                raise

    def call_device(self, operation, data, modem):
        if operation == "ussd.start" and modem and modem["transport"] == "mm":
            data = dict(data, via_3g=self.ussd_3g(modem))
        if modem and modem["transport"] == "direct" and operation.startswith("ussd."):
            from direct_client import request
            if "ussd" not in modem["capabilities"]:
                raise ValueError("USSD недоступен.")
            return request(modem["primary_port"], operation, modem["id"], [owner_key(modem), data.get("code", "")])
        if modem and modem["transport"] == "direct" and operation.startswith("sms."):
            if operation != 'sms.list':
                raise ValueError('SMS storage is read-only')
            from direct_client import request
            try:
                return request(modem['primary_port'], 'inbox', modem['id'], [owner_key(modem)])['messages']
            except NetworkError as exc:
                raise ValueError('SMS unavailable') from exc
        if modem and modem["transport"] == "hilink":
            return self.features.provider.web.device(modem).dispatch(operation, data)
        # The phone probe owns its own ADB shell session. It does not hold the
        # ModemManager operation lock or delay USB/telephony telemetry.
        if operation.startswith("gps.") and modem and modem["transport"] == "adb":
            return self.features.dispatch(operation, data, modem)
        with self.device_lock:
            return self.features.dispatch(operation, data, modem)

    def gps_call(self, action, modem):
        with self.gps_lock:
            result = self._gps_call(action, modem)
            if modem and action in ("status", "off"):
                self.remember_position(modem, result)
            return result

    def _gps_call(self, action, modem):
        supported = bool(modem and "gps" in modem.get("capabilities", []))
        if action == "clock":
            now = datetime.now().astimezone()
            return {"zone": now.tzname(), "offset": int(now.utcoffset().total_seconds()), "now": int(time())}
        if action == "status" and not self.snapshot_seen:
            return {"busy": 1}
        if action == "caps" or not supported:
            return {"supported": int(supported)}
        key = modem["id"]
        state = self.gps.setdefault(key, {"enabled": False, "fix": {}, "at": 0, "future": None})
        if action == "on":
            state["enabled"] = True
        elif action == "off":
            state["enabled"] = False
            state["fix"] = {}
            state["discard"] = True
            state["at"] = 0
            if state.get("cancel"):
                state["cancel"].set()
            self.executor.submit(self.call_device, "gps.stop", {}, modem)
        elif action != "status":
            raise ValueError("This receiver operation is unavailable on Linux")
        if state["enabled"]:
            future = state["future"]
            if future and future.done():
                try:
                    result = future.result()
                    if not state.pop("discard", False):
                        state["fix"] = result
                except (OSError, ValueError, SubprocessError, GLib.Error):
                    state["fix"] = {}
                state["future"] = None
                state["at"] = monotonic()
            if state["future"] is None and monotonic() - state["at"] >= 4:
                state.pop("discard", None)
                state["cancel"] = Event()
                options = {"warm": "lat" in state["fix"], "cancel": state["cancel"]}
                state["future"] = self.executor.submit(self.call_device, "gps.get", options, modem)
        fix = state["fix"] if state["enabled"] and monotonic() - state["at"] <= 30 else {}
        fixed = "lat" in fix and "lon" in fix
        utc = None
        if fixed and fix.get("at") is not None:
            try:
                utc = datetime.fromtimestamp(fix["at"] / 1000, timezone.utc).isoformat()
            except (ValueError, OSError, OverflowError):
                pass
        return {"ok": int(action in ("on", "off")), "supported": 1, "source": "android" if modem["transport"] == "adb" else "mm",
                "state": "locked" if fix.get("location_off") else ("on" if state["enabled"] else "off"),
                "fix": (3 if "alt" in fix else 2) if fixed else 0,
                "sats": fix.get("used"), "acc": fix.get("accuracy"), "utcms": fix.get("at"), "utc": utc,
                "age": 0, "ts": int(time()), **fix}

    def route_list(self, peer=None):
        prefs = self.config["main"]
        hidden = set(prefs.get("desktop_hidden", []))
        shown = set(prefs.get("desktop_shown", []))
        devices = self.snapshots[0]
        selected = {entry.get("connection", {}).get("interface"): entry for entry in devices}
        output = []
        inventory = network_inventory()
        primary = next((row["name"] for row in inventory if "4" in row["preferred"]), None)
        primary = primary or next((row["name"] for row in inventory if "6" in row["preferred"]), None)
        matched = set()
        for row in inventory:
            name = row["name"]
            modem = selected.get(name)
            if modem:
                matched.add(modem["id"])
            kind = "modem" if modem or name == peer or row["kind"] in ("gsm", "cdma") else (
                "wifi" if row["kind"] == "wifi" else "wan")
            has_route = bool(row["metrics"])
            default_visible = uplink_visible(row, kind == "modem")
            managed = modem is not None and modem.get("transport") in ("mm", "direct") and modem.get("state") == "connected"
            output.append(dict(iface=name, sub=name, metric=row["metrics"].get("4", row["metrics"].get("6")),
                               proto=protocol(modem) if modem and modem.get("transport") else row["kind"],
                               metrics=row["metrics"], route_editable=row["editable"] or (managed and has_route), has_route=has_route,
                               operator_plmn=(modem.get("sim_operator_code") or modem.get("operator_code")) if modem else None,
                               type=kind, label=(sim_label(modem) or modem.get("name") or name) if modem else uplink_label(row),
                               ip=row["address"], live=name == primary,
                               default_visible=default_visible,
                               visible=(name in shown or default_visible) and name not in hidden))
        for modem in devices:
            if modem["id"] not in matched:
                path = modem_path(modem)
                name = "modem_" + path
                output.append(dict(iface=name, sub=modem["name"], label=sim_label(modem) or modem["name"],
                                   operator_plmn=modem.get("sim_operator_code") or modem.get("operator_code"),
                                   type="modem", live=False, default_visible=True,
                                   visible=name not in hidden, route_editable=False,
                                   metrics={}, has_route=False))
        return output

    def netpri_call(self, action, args, peer=None):
        if action == "svcall":
            enabled = self.config["main"].get("widget_services") == "1"
            selected = [s.get("service") for s in self.config.values() if s.get(".type") == "svcwidget"]
            return service_status(args[0], selected if enabled else [])
        if action == "ping":
            return ping_result(self.features.dispatch("service.ping", {"host": args[0]}, None))
        if action == "order":
            order = [arg for arg in args if arg != "--select"]
            editable = {r["iface"] for r in self.route_list(peer) if r["visible"] and r["route_editable"]}
            if not order or len(order) != len(set(order)) or not set(order) <= editable:
                raise ValueError("Проверьте список доступных интерфейсов.")
            owner = next((m for m in self.snapshots[0] if "dial" in m), None)
            if owner:
                owner_priority(owner, order)
            else:
                pinned = [m["connection"]["interface"] for m in self.snapshots[0]
                          if m.get("transport") in ("mm", "direct") and m.get("connection", {}).get("interface")]
                self.features.dispatch("routes.prefer", {"name": order[0], "order": order,
                                                         "pinned": pinned}, None)
            self.links.selected(order[0])
            return ""
        if action == "worder":
            self.config["main"]["widget_order"] = " ".join(args)
            self.save()
            return ""
        if action in ("setvisibility", "setvisible"):
            # The modal posts the entire list. An instant checkbox change only
            # affects its own card, even if a new device appeared in between.
            rows = {r["iface"]: r["default_visible"] for r in self.route_list(peer)}
            if action == "setvisible":
                if len(args) != 2 or args[0] not in rows or args[1] not in ("0", "1"):
                    raise ValueError("Проверьте выбранный интерфейс.")
                updates = {args[0]: args[1] == "1"}
            else:
                updates = {name: name not in args for name in rows}
            with self.config_lock:
                hidden = set(self.config["main"].get("desktop_hidden", []))
                shown = set(self.config["main"].get("desktop_shown", []))
                for name, visible in updates.items():
                    if visible == ((name in shown or rows[name]) and name not in hidden):
                        continue
                    hidden.discard(name)
                    shown.discard(name)
                    if visible != rows[name]:
                        (shown if visible else hidden).add(name)
                self.native_settings(desktop_hidden=sorted(hidden), desktop_shown=sorted(shown))
            return ""
        if action == "setmetric":
            name, family, value = args
            if not any(row["iface"] == name and row["visible"] and row["route_editable"]
                       for row in self.route_list(peer)):
                raise ValueError("Для изменения метрики нужен активный маршрут NetworkManager.")
            self.features.dispatch("routes.prefer", {"name": name, "metrics": {family: int(value)}}, None)
            return ""
        if action == "visibility":
            return self.route_list(peer)
        if action == "list":
            owners = {(m.get('connection') or {}).get('interface'): (m.get('id'), m.get('bus_path'))
                      for m in self.snapshots[0]}
            rows = uplinks.decorate(self.route_list(peer), owners)
            self.links.observe(rows)
            hidden = next((row["iface"] for row in rows if row["live"] and not row["visible"]), "")
            return [row for row in rows if row["visible"]] + [{"visibility": True, "hidden_active": hidden}]
        return {}

    def speed_call(self, action):
        if action == "start":
            if self.speed is None or self.speed.done():
                self.speed_stopped = False
                main = self.config["main"]
                config = {"download": main.get("speedtest_url", DOWNLOAD_DEFAULT),
                          "upload": main.get("speedtest_up_url", UPLOAD_DEFAULT)}
                self.speed_service = ("Internetometer" if config["download"] == "internetometer"
                                      else config["download"].split("/")[2])
                self.speed = self.executor.submit(self.features.dispatch, "service.speed", config, None)
            return ""
        if action == "stop":
            if self.speed:
                self.speed.cancel()
            self.speed_stopped = True
            return ""
        if not self.speed:
            return {"running": 0, "ok": 0}
        if self.speed_stopped:
            return {"running": 0, "cancelled": 1}
        if not self.speed.done():
            return {"running": 1, "secs": 30, "service": self.speed_service}
        try:
            result = self.speed.result()
        except (OSError, ValueError):
            return {"running": 0, "ok": 0, "error": "unavailable"}
        return {"running": 0, "ok": int(result["down"] is not None or result["up"] is not None),
                "down_mbps": result["down"], "up_mbps": result["up"], "service": result["service"]}

    def stats_call(self, action, values):
        if action == "reset":
            self.features.save("stats.json", {})
            self.features.history.clear()
            self.links.clear()
            self.features.monthly = {}
            self.features.save("monthly.json", {})
            return ""
        if action == "setconf":
            values = dict(arg.split("=", 1) for arg in values if "=" in arg)
            if "enabled" in values:
                self.config["main"]["show_stats"] = values["enabled"]
                self.save()
            return {}
        history = deepcopy(self.features.history)
        listing = {"enabled": int(self.features.settings["collect"]), "persist": 1,
                   "path_now": str(self.features.directory), "bgpoll": 60, "signal": [], "labels": {}}
        if action == "forget" and len(values) == 2:
            self.features.monthly.pop("|".join(values), None)
            self.features.save("monthly.json", self.features.monthly)
            return {"result": "ok"}
        series, traffic = {}, deepcopy(getattr(self.features, "monthly", {}))
        listing["rsrp"] = []
        names = {m["statistics_id"]: m["name"] for m in self.snapshots[0]}
        for index, (key, rows) in enumerate(history.items()):
            name = f"modem_{index + 1}"
            listing["labels"]["signal." + name] = names.get(key) or name
            listing["signal"].append(name)
            series["signal." + name] = [[row["at"], row["signal"]] for row in rows if row.get("signal") is not None]
            for i, metric in enumerate(("rsrp", "s1rsrp", "s2rsrp", "s3rsrp", "s4rsrp")):
                points = [[r["at"], r[metric]] for r in rows if metric in r]
                if points:
                    label = name + (f"_s{i}" if i else "")
                    listing["rsrp"].append(label)
                    listing["labels"]["rsrp." + label] = (names.get(key) or name) + (f" SCC{i}" if i else "")
                    series["rsrp." + label] = points
            for row in rows:
                owner = row.get("sim") or name
                if row.get("sim"):
                    listing["labels"][owner] = (names.get(key) or name) + " · SIM " + owner[-4:]
                if "rate" in row:
                    series.setdefault("rate." + owner, []).append([row["at"], row["rate"]])
            for previous, row in zip(rows, rows[1:]):
                if previous.get("sim") or row.get("sim"):
                    continue
                month = datetime.fromtimestamp(row["at"]).strftime("%Y-%m")
                totals = traffic.setdefault(name + "|" + month, {"rx": 0, "tx": 0})
                for field in totals:
                    if row.get(field) is not None and previous.get(field) is not None:
                        totals[field] += max(0, row[field] - previous[field])
        if action == "traffic":
            return traffic
        if action == "bundle":
            return {"list": listing, "traffic": traffic, "series": series,
                    "links": self.links.snapshot(self.config["main"].get("desktop_hidden", []))}
        return listing

    def sms_call(self, action, args, modem):
        if not modem or "sms_read" not in modem.get("capabilities", []):
            if action == "newcount":
                return "0"
            return "used: 0, total: 0, read-only: 1" if action == "status" else {"msg": []}
        key = modem["id"]
        mm = modem["transport"] == "mm"
        direct = modem["transport"] == "direct"
        readonly = "sms_write" not in modem["capabilities"]
        if action == "status" and modem["transport"] == "hilink" and "sms_usage" in modem["capabilities"]:
            try:
                usage = self.call_device("sms.status", {}, modem)
            except (OSError, ValueError):
                usage = None
            if usage:
                used, capacity = usage
                total = f", total: {capacity}" if capacity else ""
                return f"Storage type: ME, used: {used}{total}, web: 1, read-only: {int(readonly)}"
        if action == "usb-import":
            if modem["transport"] != "hilink" or args != ["for=" + modem_path(modem)]:
                raise ValueError("Select the target USB modem")
            with self.sms_lock:
                stamp, rows = self.sms_cache.get((key, None), (0, []))
                if not isinstance(rows, USBInbox) or not rows.unread or monotonic() - stamp > 30:
                    raise ValueError("Refresh the SMS list first")
                data = self.call_device("sms.import", {}, modem)
                self.sms_cache[key, None] = monotonic(), data
                return {"imported": True}
        if action == "send":
            result = self.call_device("sms.send", {"number": args[0], "text": args[1]}, modem)
            self.invalidate_sms(key)
            if mm:
                return "sms queued" if result.get("queued") else "sms sent sucessfully"
            return result
        if action == "queue-list":
            return {"queued": self.features.outbox.listing(modem) if mm else []}
        if action == "delete-start":
            indexes = [int(index) for index in args[0].split(",")]
            if readonly or len(indexes) > 500:
                raise ValueError("SMS deletion is unavailable")
            with self.sms_lock:
                job = self.sms_jobs.get(key)
                if job and not job.done():
                    return {"state": "busy"}
                shown = self.sms_shown.get(key, [])
                if len(args) >= 4 and args[3] != fingerprint(key, shown):
                    return {"state": "changed"}
                self.sms_jobs[key] = self.executor.submit(self.delete_sms, modem, indexes, shown)
            return {"state": "running"}
        if action == "delete-status":
            job = self.sms_jobs.get(key)
            if job and job.done():
                return job.result()
            return {"state": "running"} if job else {"state": "none"}
        if action not in ("status", "recv", "sent", "unseen", "newcount", "seen", "seen-add", "markread"):
            return {}
        if action == "seen":
            # The list supplies per-message native_read for each supported transport.
            return {"keys": []}
        if action in ("seen-add", "markread") and not (mm or direct):
            return ""
        verify = action == "recv" and args[-1:] == ["verify"]
        shared = mm and "dial" in modem and action != "sent" and not verify
        with self.sms_lock:
            try:
                if shared:
                    rows = shared_inbox(modem)
                else:
                    cache_id = (key, owner_key(modem) if mm or direct else None)
                    stamp, rows = self.sms_cache.get(cache_id, (None, []))
                    if verify or stamp is None or monotonic() - stamp > 4:
                        rows = self.call_device("sms.list", {}, modem)
                        self.sms_cache[cache_id] = monotonic(), rows
                    if mm or direct:
                        decorate_inbox(self.features, modem, rows)
            except (ValueError, OSError, GLib.Error):
                # An incomplete snapshot is not an empty inbox.
                if action == "status":
                    return "Storage type: MT, web: 1"
                if action in ("recv", "sent"):
                    return {"error": "SMS unavailable"}
                return ""
            usb = isinstance(rows, USBInbox)
            if usb:
                readonly = True
                if action == "status":
                    return (f"Storage type: {rows.store}, used: {rows.used}, total: {rows.capacity}, "
                            f"web: 1, read-only: 1, usb-unread: {rows.unread}")
                if action in ("unseen", "newcount"):
                    return str(rows.unread) if action == "newcount" else {"unseen": rows.unread}
            incoming = [row for row in rows if not row["outgoing"]]
            if action in ("markread", "seen-add"):
                indices = {r["id"].rsplit("/", 1)[-1]: r.get("key") for r in self.sms_shown.get(key, [])}
                keys = {indices.get(i) for i in args} if action == "markread" else set(args)
                changed = [r for r in incoming if r.get("unseen") and r["key"] in keys]
                if shared:
                    for row in changed:
                        request_seen(row)
                elif changed:
                    decorate_inbox(self.features, modem, rows, keys)
                return ""
            if action == "status":
                return (f"Storage type: MT, used: {len(incoming)}, web: 1, read-only: {int(readonly)}"
                        + (", direct: 1" if direct else ""))
            if action in ("unseen", "newcount"):
                count = sum(bool(r.get("unseen")) for r in incoming)
                return str(count) if action == "newcount" else {"unseen": count}
            if action == "recv":
                self.sms_shown[key] = [] if usb else [{"id": r["id"], "key": r.get("key")} for r in incoming]
            snapshot = {"snapshot": fingerprint(key, self.sms_shown[key])} if verify else {}
            return {**snapshot, "read_only": readonly, "msg": [{
                "index": int(row["id"].rsplit("/", 1)[-1]), "sender": row["number"],
                "timestamp": row["time"], "content": row["text"], "key": row.get("key"),
                "reference": row.get("reference", 0), "part": row.get("part", 1), "total": row.get("total", 1),
                "native_read": int(not row.get("unseen", False)),
            } for row in rows if row["outgoing"] == (action == "sent")]}

    def invalidate_sms(self, key):
        with self.sms_lock:
            self.sms_cache = {k: v for k, v in self.sms_cache.items() if k[0] != key}

    def delete_sms(self, modem, indexes, shown):
        if modem["transport"] == "mm":
            latest = self.call_device("sms.list", {}, modem)
            # ModemManager may reuse object numbers after a restart.
            valid = {m["id"]: fingerprint(owner_key(modem), m["number"], m["time"], m["text"])
                     for m in latest if not m["outgoing"]}
            shown = [r for r in shown if r["id"] in valid and r.get("key") == valid[r["id"]]]
        messages = {int(row["id"].rsplit("/", 1)[-1]): row["id"] for row in shown}
        ok, fail = [], []
        for index in indexes:
            try:
                self.call_device("sms.delete", {"id": messages[index]}, modem)
                ok.append(index)
            except (KeyError, ValueError, OSError, GLib.Error):
                fail.append({"index": index})
        self.invalidate_sms(modem["id"])
        return {"state": "done", "done": len(indexes), "ok": ok, "fail": fail}

    def ussd_call(self, action, args, modem):
        if not modem or "ussd" not in modem.get("capabilities", []):
            return {"error": "USSD is unavailable"}
        key = modem["id"]
        job = self.ussd_jobs.get(key)
        if action == "cancel":
            self.ussd_jobs.pop(key, None)
            self.call_device("ussd.cancel", {}, modem)
            return {}
        if action == "status":
            if not job:
                return {"status": "idle"}
            if not job.done():
                return {"status": "running", "stage": "sending"}
            try:
                result = job.result()
                return {"status": "done", "out": b64encode(result["text"].encode()).decode(), "err": "",
                        "native": "linux", "continue": bool(result.get("reply"))}
            except (ValueError, OSError, GLib.Error, NetworkError) as error:
                return {"status": "done", "out": "", "native": "linux", "err": b64encode(str(error).encode()).decode()}
        if job and not job.done():
            return {"error": "A USSD request is already running"}
        if action == "mm" and (modem["transport"] != "mm" or args[1] != key.rsplit("/", 1)[-1]):
            return {"error": "Модем сменился. Обновите страницу."}
        mode, code = (args[2], args[3]) if action == "mm" else (action, args[1])
        operation = "ussd." + {"send": "start", "initiate": "start", "reply": "reply", "respond": "reply"}[mode]
        self.ussd_jobs[key] = self.executor.submit(self.call_device, operation, {"code": code}, modem)
        return {}

    def connection_call(self, path, action, args):
        # A handoff can temporarily remove the selected modem from both providers.
        # Keep polling by its old ID. Never fall back to another device for writes.
        if not path or args.count("for=" + path) != 1:
            return {}
        if action == "driver-status":
            task = self.handoff
            if not task or path != modem_path({"id": task.previous}):
                raise NetworkError("Нет ожидающей смены подключения.")
            try:
                replacement = task.poll(self.snapshots[0])
            except (OSError, NetworkError):
                self.handoff = None
                raise
            if not replacement:
                return {"pending": True, "authorized": task.future.done()}
            self.handoff = None
            if self.active in (None, path):
                self.active = modem_path(replacement)
            return {"pending": False}
        modem = self.modem(path)
        if not modem or path != modem_path(modem):
            return {}
        if self.handoff and action != "status":
            # A closed tab may have stopped polling after authorization.
            if not self.handoff.future.done() or (modem["id"] == self.handoff.previous
                    and not self.handoff.future.exception() and monotonic() - self.handoff.started < 125):
                raise NetworkError("Дождитесь смены подключения.")
            self.handoff = None
        extra = [v for v in args[1:] if v != "for=" + path]
        switch = action == "driver"
        if switch and (not self.local_dialer or modem is not self.modem() or len(extra) != 1):
            raise NetworkError("Проверьте выбранный модем.")
        op, params = ("status", []) if switch else (action, extra)
        if modem["transport"] == "direct":
            result = direct_control(modem, op, params)
        else:
            result = link_control(self.features.provider.modemmanager, modem, op, params)
        if result and op == "status":
            result["control"] = "at" if modem.get("control") == "fibocom" else modem.get("control", "")
            connection = modem.get("connection") or {}
            result.update(interface=connection.get("interface"),
                          active_ips=[label for label in ("IPv4", "IPv6") if connection.get(label.lower())])
            if self.local_dialer:
                import dialer
                if switch:
                    self.handoff = dialer.begin(self.executor, modem, result, extra)
                    return {"pending": True}
                if dialer.supported():
                    result.update(dialer.choices(modem, result))
        return result

    def profile_cell(self, device, operation, expected=''):
        if cell_transport(device) == 'owner':
            from direct_client import request
            return request(device['primary_port'], 'cell', device['id'], [operation, expected])
        return cell_call(device, operation, lambda cmd: self.features.dispatch(
            'at.send', {'command': cmd}, device)['text'], expected=expected)

    @staticmethod
    def trial_key(device):
        if not cell_transport(device):
            return ''
        info = device.get('details', {})
        value = (info.get('identity') or {}).get('imei') or info.get('imei') or ''
        return value if re.fullmatch('[0-9]{14,16}', str(value)) else ''

    def trial_rpc(self, key, request):
        with self.device_lock:
            devices, stamp = self.snapshots
            matches = [d for d in devices if self.trial_key(d) == key]
            if not key or len(matches) != 1 or not 0 <= monotonic() - stamp < 30:
                raise ValueError('Waiting for original device')
            device = matches[0]
            if request == 'identity':
                return 'selected'
            if request == 'sample':
                row = metrics(device, monotonic() - stamp)
                return ' '.join(str(row.get(k) or '-') if row.get(k) != 0 else '0'
                                for k in ('registration', 'earfcn', 'pci', 'rsrp', 'sinr', 'iface')) + ' ' + str(int(stamp))
            if request == 'lock' or request.startswith('apply '):
                op = 'get' if request == 'lock' else request[6:]
                op, _, expected = op.partition(' expected ')
                return self.profile_cell(device, op, expected)['celllock']
            if request.startswith(('read-', 'write-', 'support-')):
                from profile_bands import GROUPS
                verb, _, value = request.partition(' ')
                operation, group = verb.split('-', 1)
                if group not in (*GROUPS, 'mode', 'sa'):
                    raise ValueError('Unsupported group')
                if device.get('transport') == 'mm':
                    command = band_call
                elif device.get('transport') == 'direct' and device.get('direct_bands'):
                    from direct_client import bands as command
                else:
                    raise ValueError('Unsupported radio')
                view = command(device, 'jsonrefresh', [])
                if not view or view.get('readonly') or view.get('pending'):
                    raise ValueError('No fresh snapshot')
                if group == 'mode':
                    allowed = [str(x['id']) for x in view['modes']]
                    current = str(view['currentmode'])
                else:
                    suffix = '5gsa' if group == 'sa' else GROUPS[group]
                    allowed = [str(x['band']) for x in view['supported' + suffix]]
                    current = ' '.join(map(str, view['enabled' + suffix]))
                if operation == 'support':
                    return ' '.join(allowed)
                if operation == 'read':
                    return current
                if not value or not set(value.split()) <= set(allowed):
                    raise ValueError('Unsupported selection')
                if group == 'mode':
                    command(device, 'setmode', [value])
                else:
                    command(device, 'setall', [group + '=' + value])
                return 'ok'
            if device.get('transport') != 'mm':
                raise ValueError('No verified LTE mask transport')
            if request == 'bands':
                info = band_call(device, 'json', [])
                if not info.get('readonly'):
                    return ' '.join(map(str, info['enabled']))
            if request.startswith('mask '):
                band_call(device, 'setall', ['lte=' + request[5:]])
                return 'ok'
            raise ValueError('Unsupported trial operation')

    def trial_run(self, key, directory, args):
        from subprocess import Popen, PIPE, DEVNULL
        try:
            with Popen(['/bin/sh', str(RES / 'cell-trial.sh'), 'linux', *args], cwd=directory,
                       stdout=PIPE, stdin=PIPE, stderr=DEVNULL, text=True) as proc:
                for line in proc.stdout:
                    try:
                        value = self.trial_rpc(key, line.rstrip())
                        answer = 'ok:' + str(value) if not re.search(r'[\\r\\n]', str(value)) else 'error'
                    except (NetworkError, GLib.Error, OSError, SubprocessError, ValueError, KeyError, TypeError):
                        answer = 'error'
                    print(answer, file=proc.stdin, flush=True)
        finally:
            if not (directory / 'state').exists() or (directory / 'running').exists():
                (directory / 'state').write_text('interrupted')

    def start_network_job(self, start, *args, **kwargs):
        import net_mode
        # Reserve the job under the same gate as trial startup, in both directions.
        with self.trial_gate:
            self.network_jobs = net_mode
            if any(worker.is_alive() for _, worker in self.trials.values()):
                raise ValueError("Cell trial in progress")
            if net_mode.get_job_status()["state"] == "running":
                raise ValueError("Network operation in progress")
            start(*args, **kwargs)

    def trial_active(self, device):
        with self.trial_gate:
            job = self.trials.get(self.trial_key(device))
            return bool(job and job[1].is_alive())

    def trial(self, device, args):
        from tempfile import TemporaryDirectory
        from threading import Thread
        key = self.trial_key(device)
        with self.trial_gate:
            job = self.trials.get(key)
            if args == ['status']:
                if not job:
                    return 'idle'
                directory = Path(job[0].name)
                state, rows = directory / 'state', directory / 'rows'
                progress = directory / 'progress'
                return ((state.read_text().strip() if state.exists() else 'preparing') + '\n' +
                        (progress.read_text() if progress.exists() else '') + (rows.read_text() if rows.exists() else ''))
            if args == ['stop']:
                if job:
                    (Path(job[0].name) / 'cancel').touch()
                return 'ok'
            if self.network_jobs and self.network_jobs.get_job_status()["state"] == "running":
                raise ValueError("Network operation in progress")
            guard = (len(args) == 3 and args[0] == 'guard' and
                     args[1] in ('cell', 'lte', 'mode', 'nsa', 'sa', '2g', '3g') and
                     re.fullmatch(r'[0-9a-zA-Z :|+._-]{1,1024}', args[2]))
            if not key:
                raise ValueError('Missing modem identity')
            if not guard and (not 4 <= len(args) <= 9 or args[0] not in ('scan', 'soft', 'hard')
                    or args[1] not in ('ping', 'speed') or args[2] not in ('band', 'keep')
                    or (args[0] != 'scan' and len(args) != 4)
                    or not all(re.fullmatch(r'(?:0|[1-9][0-9]{0,4}):(?:-|0|[1-9][0-9]{0,2})', v)
                               and (v.endswith(':-') or int(v.split(':')[1]) <= 503) for v in args[3:])):
                raise ValueError('Invalid cell trial')
            if job and job[1].is_alive():
                raise ValueError('Cell trial in progress')
            if job:
                job[0].cleanup()
            folder = TemporaryDirectory(prefix='5gm-cell-')
            worker = Thread(target=self.trial_run, args=(key, Path(folder.name), args), daemon=True)
            self.trials[key] = (folder, worker)
            worker.start()
            return 'ok'

    def exec(self, command, args, overrides=None):
        args = args or []
        options = target_options(command, args)
        path = next((arg[4:] for arg in options if arg.startswith("for=")), None)
        modem = self.modem(path or (overrides or {}).get("SMS_MODEM") or
                           next((arg for arg in options if arg.startswith("/dev/5gmodem/")), None))
        action = args[0] if args else ""
        if command == "/usr/bin/mmcli":
            return self.mmcli(args, modem)
        if command == "/usr/bin/sms_tool":
            if "at" in args:
                result = self.call_device("at.send", {"command": args[args.index("at") + 1]}, modem)
                return result["text"]
            raise ValueError("Unsupported Linux serial operation")
        if not command.startswith("/usr/share/5gmodem/"):
            raise ValueError("Unsupported desktop command")
        command = command.removeprefix("/usr/share/5gmodem/")
        if command == "esim.sh":
            # The shared modem tab bar requests status without a per-page target.
            if action == "status" and modem:
                return self.esim.handle(None, modem, modem_path(modem), ["status-cached"])
            if not action or not path:
                return {"available": 0, "active": 0, "reason": "nomodem"}
            return self.esim.handle(self.features.provider.modemmanager, modem, path,
                                    [arg for arg in args if not arg.startswith("for=")])
        if command == "mkiface.sh":
            try:
                with self.device_lock:
                    return self.connection_call(path, action, args)
            except (NetworkError, OSError, GLib.Error) as error:
                return {"error": str(error), "error_device": True}
        if command == "reboot_modem.sh":
            if action in ("haspower", "hasusbpower"):
                return ""
            restart = {"soft": "radio.restart", "hard": "modem.restart"}.get(action)
            if not restart or not path or not modem or modem_path(modem) != path or modem["transport"] not in ("mm", "hilink"):
                return {"success": False}
            try:
                return self.call_device(restart, {}, modem)
            except (ValueError, OSError, GLib.Error):
                return {"success": False}
        if command == "listmodems.sh":
            return self.modems()
        if command == "collect.sh":
            row = metrics(modem, monotonic() - self.snapshots[1]) if modem else {"error": "no_modem"}
            context = dict((overrides or {}).get('report_settings', {}))
            if args[:2] == ['linux', 'report']:
                context.update(modems=len(self.snapshots[0]), collect_stats=self.features.settings['collect'],
                               handoff_pending=bool(self.handoff))
                if modem:
                    esim = self.esim.handle(None, modem, modem_path(modem), ['status-cached'])
                    profile = key_for(modem)
                    context.update(esim_available=bool(esim.get('available')), esim_reason=esim.get('reason'),
                                   esim_lease_active=self.esim.target == modem_path(modem), at_transport=at_console(modem),
                                   profile=profile, features=profile_capabilities(profile))
                    configured = (modem.get('direct') or modem.get('dial') or {}).get('apn')
                    suggested = automatic_apn(modem)
                    context['expected_apn'] = suggested
                    if suggested and configured:
                        context['apn_matches_operator'] = configured == suggested
            return diagnostic(args, row, modem, context=context)
        if command == "5gmodem.sh" and action == "hist":
            if not path and len(args) > 1:
                modem = self.modem(args[1])
            return self.signal_history.read(modem)
        if command == "5gmodem.sh" and action in ("peek", "cached"):
            if action == "peek" and len(args) > 1:
                modem = self.modem(args[1])
            if action == "cached" and path and not modem:
                # USB re-enumeration and a handoff from MM both change the
                # device id. Only suggest a fresh selection to the Network page.
                active = self.modem()
                if active:
                    return {"error": "not_active", "replacement_path": modem_path(active)}
            return metrics(modem, monotonic() - self.snapshots[1]) if modem else {}
        if command == "modemswitch.sh":
            if action == "active":
                return modem_path(modem) if modem else ""
            if action == "switch" and self.modem(args[1]):
                self.active = args[1]
                return ""
            if action == "ussdsupport":
                supported = bool(modem and "ussd" in modem["capabilities"])
                reason = ""
                if modem and not supported and modem["transport"] == "direct" and modem.get("control") == "mbim":
                    if modem.get("sim_state") != "ready":
                        reason = "SIM ещё не готова для USSD."
                    elif "mbim_ussd" not in modem:
                        reason = "Для USSD через MBIM обновите службу 5gmodem-direct."
                    elif modem["mbim_ussd"] is False:
                        reason = "Модем не объявляет службу USSD через MBIM."
                    else:
                        reason = "Не удалось получить список служб MBIM. Обновите страницу."
                return {"supported": int(supported), "hint": reason,
                        "linux_native": bool(modem and modem["transport"] != "mm"),
                        "via_3g": self.ussd_3g(modem) if supported and modem["transport"] == "mm" else None,
                        "model": modem["name"] if modem else "", "rat": modem.get("mode") if modem else ""}
            if action == "smsopt" and len(args) == 3 and args[1] in ("ussd_3g=0", "ussd_3g=1"):
                if not modem or args[2] != "for=" + modem_path(modem):
                    raise ValueError("Модем сменился.")
                self.set_ussd_3g(modem, args[1].endswith("1"))
                return "ok"
            if action == "mmindex":
                return modem["id"].rsplit("/", 1)[-1] if modem and modem["transport"] == "mm" else ""
            if action in ("smsopt", "hidenumberhint"):
                return ""
        if command == "gps.sh":
            return self.gps_call(action, modem)
        if command == "netpri.sh":
            return self.netpri_call(action, args[1:])
        if command == "speedtest.sh":
            return self.speed_call(action)
        if command == "stats.sh":
            return self.stats_call(action, args[1:])
        if command == "smsbridge.sh":
            return self.sms_call(action, args[1:], modem)
        if command == "ussd.sh":
            return self.ussd_call(action, args, modem)
        if (command == "atcmd.sh" and len(args) == 3 and modem and args[0] == port_for(modem)
                and "at" in modem["capabilities"]):
            return self.call_device("at.send", {"command": args[1]}, modem)["text"]
        if command == "bands.sh" and action == "celltrial":
            if not modem or not path or path != modem_path(modem):
                raise ValueError('Select the modem first')
            return self.trial(modem, [a for a in args[1:] if not a.startswith('for=')])
        if command == "bands.sh" and action in ("setmode", "setall", "setcelllock"):
            if self.trial_active(modem):
                raise ValueError('Cell trial in progress')
        if command == "bands.sh" and action in ("getcelllock", "setcelllock"):
            if not modem or not path or path != modem_path(modem):
                raise ValueError('Select the modem first')
            operation = 'get' if action == 'getcelllock' else ' '.join(v for v in args[1:] if not v.startswith('for='))
            if operation == 'get' and action != 'getcelllock':
                raise ValueError('Invalid cell command')
            with self.device_lock:
                result = self.profile_cell(modem, operation)
            if not result:
                raise ValueError('No verified cell control')
            return result['celllock']
        if command == "bands.sh" and action in ("json", "jsonrefresh", "mgmtjson", "getmode", "setmode", "setall", "applyresult"):
            extra = [v for v in args[1:] if not v.startswith("for=")]
            if modem and modem['transport'] == 'hilink':
                return self.features.provider.web.device(modem).bands(action, extra)
            if action == 'applyresult':
                return {'state': 'none'}
            if modem and modem['transport'] == 'direct' and modem.get('direct_bands'):
                from direct_client import bands
                if action in ('setall', 'setmode') and path != modem_path(modem):
                    raise ValueError('Select the modem before applying changes')
                try:
                    return bands(modem, action, extra)
                except NetworkError as error:
                    raise ValueError(str(error)) from error
            if action in ('setall', 'setmode') and not modem:
                raise ValueError('Модем сменился. Обновите страницу.')
            if modem and modem['transport'] == 'direct' and (modem.get('profile_bands') or cell_transport(modem)):
                data = shared_view(modem.get('profile_bands') or {})
                if action == 'mgmtjson' and cell_transport(modem):
                    try:
                        data.update(self.profile_cell(modem, 'get'))
                    except (NetworkError, OSError, ValueError):
                        pass
                if action in ('json', 'jsonrefresh'):
                    return data
                if action == 'mgmtjson':
                    return dict(source='vendor', bands=data)
            if not modem or modem["transport"] != "mm":
                return {}
            with self.device_lock:
                result = band_call(modem, action, extra)
                if action == 'mgmtjson' and 'at' in modem.get('capabilities', []):
                    try:
                        lock = self.profile_cell(modem, 'get')
                        result['bands'].update(lock)
                    except (NetworkError, OSError, ValueError, SubprocessError, GLib.Error):
                        pass
                return result
        if command == "bands.sh" and action == "mtk-package-needed":
            return "0"
        if command == "setopt.sh" and action == "applyset":
            return ""
        if command == "health.sh" and action == "getconf":
            return {}
        if command == "update.sh" and action == "version":
            return {"current": "Linux"}
        if command in ("notmodem.sh", "buttons.sh", "extip.sh", "apn-update.sh", "telemetry.sh",
                       "setopt.sh", "bands.sh", "simslot.sh", "stapark.sh"):
            return {}
        raise ValueError("This command is unavailable on Linux")

    def mmcli(self, args, modem):
        # Only translate operations requested by supported views. Never run an executable
        # with caller-supplied flags over the local web interface.
        if "-L" in args:
            return "\n".join(m["id"].removeprefix("mm:") for m in self.snapshots[0] if m["transport"] == "mm")
        if "-m" in args and any(arg.startswith("--3gpp-ussd-") for arg in args):
            if not modem or modem["transport"] != "mm" or args[args.index("-m") + 1] != modem["id"].rsplit("/", 1)[-1]:
                raise ValueError("Модем сменился. Обновите страницу.")
        if "--3gpp-ussd-cancel" in args:
            return self.ussd_call("cancel", [], modem)
        if "--3gpp-ussd-status" in args and modem:
            job = self.ussd_jobs.get(modem["id"])
            if job and job.done() and job.exception() is None and job.result()["reply"]:
                return "status: user-response"
            return "status: idle"
        if "-K" in args and modem:
            return "modem.generic.state : registered\nmodem.generic.ports.value[1] : " + port_for(modem) + " (at)"
        if "--command" in args:
            command = args[args.index("--command") + 1]
        else:
            command = next((arg.split("=", 1)[1] for arg in args if arg.startswith("--command=")), None)
        if command:
            return self.call_device("at.send", {"command": command}, modem)["text"]
        raise ValueError("Unsupported ModemManager request")

    def close(self):
        self.esim.close()
        for state in self.gps.values():
            if state.get("cancel"):
                state["cancel"].set()
        self.executor.shutdown(wait=True, cancel_futures=True)
