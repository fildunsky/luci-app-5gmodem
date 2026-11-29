"""Translate the 5gmodem LuCI contracts to native Linux operations."""

from concurrent.futures import ThreadPoolExecutor
from base64 import b64encode
from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path
from subprocess import SubprocessError
import re
from threading import Event, Lock
from time import monotonic, time
from uuid import uuid4

from features import DOWNLOAD_DEFAULT, UPLOAD_DEFAULT, network_inventory, speed_url
from android_details import RES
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


def modem_path(modem):
    return modem["id"].replace(":", "_").replace("/", "_")


def port_for(modem):
    return "/dev/5gmodem/" + modem_path(modem)


def metrics(modem, at):
    path = modem_path(modem)
    conn = modem.get("connection", {})
    details = modem.get("details", {})
    android = modem.get("transport") == "adb"
    row = dict(modem.get("luci", {}))
    row.update({k: str(v) for k, v in modem["metrics"]["values"].items()})
    row.update(path=path, modem=modem["name"], backend="android" if android else "modemmanager",
               protocol="dhcp" if android else "modemmanager", iface_proto="ADB" if android else "modemmanager",
               onbus="1", age=str(round(at)),
               signal=str(modem["signal"]) if modem["signal"] is not None else "-",
               operator_name=modem.get("operator") or "-", mode=row.get("mode") or modem.get("mode") or "-",
               vidpid=details.get("usb_id") or "", ipaddr=conn.get("ipv4") or "-",
               ipaddr6=conn.get("ipv6") or "-", connt="connected" if conn else "-",
               conn_time="connected" if "seconds" in conn else "-", conn_time_sec=str(conn.get("seconds", 0)),
               no_at="1" if android else "0", android_sim_switch="0",
               registration=row.get("registration") or
               ("1" if modem.get("state") in ("connected", "registered") else "2"))
    for key in ("rx", "tx"):
        count = conn.get(key + "_bytes")
        if count is not None:
            row[key] = f"{count} B"
    row["neighbors"] = details.get("neighbors", [])
    row["ts"] = int(time() - at)
    row["conn_time"] = str(conn["seconds"]) if "seconds" in conn else "-"
    row["phone"] = details.get("phone") or row.get("phone") or ""
    row.update({key: value for key, value in details.get("identity", {}).items() if value})
    return row


def ping_result(result):
    return {"ok": int(result["ms"] is not None), "ms": result["ms"], "via": result.get("via")}


class LuCIAdapter:
    def __init__(self, features):
        self.features = features
        self.device_lock = Lock()
        self.config_lock = Lock()
        self.config_dirty = False
        self.snapshots = ([], monotonic())
        self.snapshot_seen = False
        self.active = None
        self.gps = {}
        self.gps_lock = Lock()
        self.speed = None
        self.speed_stopped = False
        self.sms_cache = {}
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
        features.settings["collect"] = self.config["main"].get("show_stats") != "0"

    def update(self, snapshot):
        self.snapshots = (snapshot.get("modems", []), monotonic())
        self.snapshot_seen = True

    def modem(self, path=None):
        devices, _ = self.snapshots
        if path:
            return next((device for device in devices if path in (modem_path(device), port_for(device))), None)
        return next((device for device in devices if modem_path(device) == self.active),
                    devices[0] if devices else None)

    def modems(self):
        return [{
            "path": modem_path(modem), "model": modem["name"], "vidpid": modem.get("details", {}).get("usb_id"),
            "backend": "android" if modem["transport"] == "adb" else "modemmanager",
            "proto": "dhcp" if modem["transport"] == "adb" else "modemmanager",
            "operator": modem.get("operator"), "comm_port": port_for(modem),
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
            values["sms"]["ussd_via_mm"] = "1" if device and "ussd" in device["capabilities"] else "0"
            for modem in self.modems():
                name = "m_" + re.sub(r"[^A-Za-z0-9]", "_", modem["path"])
                values[name] = {".name": name, ".type": "modem", ".index": len(values),
                                "path": modem["path"], "model": modem["model"],
                                "backend": modem["backend"], "proto": modem["proto"],
                                "kind": "tether" if modem["backend"] == "android" else "serial",
                                "tether": "android" if modem["backend"] == "android" else ""}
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

    def call_device(self, operation, data, modem):
        # The phone probe owns its own ADB shell session. It does not hold the
        # ModemManager operation lock or delay USB/telephony telemetry.
        if operation.startswith("gps.") and modem and modem["transport"] == "adb":
            return self.features.dispatch(operation, data, modem)
        with self.device_lock:
            return self.features.dispatch(operation, data, modem)

    def gps_call(self, action, modem):
        with self.gps_lock:
            return self._gps_call(action, modem)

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

    def route_list(self):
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
            kind = "modem" if modem or row["kind"] in ("gsm", "cdma") else (
                "wifi" if row["kind"] == "wifi" else "wan")
            has_route = bool(row["metrics"])
            default_visible = has_route or row["physical"] or modem is not None
            output.append(dict(iface=name, sub=name, metric=row["metrics"].get("4", row["metrics"].get("6")),
                               metrics=row["metrics"], route_editable=row["editable"], has_route=has_route,
                               type=kind, label=(modem.get("operator") if modem else None) or name,
                               ip=row["address"], live=name == primary,
                               visible=name in shown or (default_visible and name not in hidden)))
        for modem in devices:
            if modem["id"] not in matched:
                path = modem_path(modem)
                name = "modem_" + path
                output.append(dict(iface=name, sub=modem["name"], label=modem.get("operator") or modem["name"],
                                   type="modem", visible=name not in hidden, route_editable=False,
                                   metrics={}, has_route=False))
        return output

    def netpri_call(self, action, args):
        if action == "ping":
            return ping_result(self.features.dispatch("service.ping", {"host": args[0]}, None))
        if action == "order":
            clicked = "--select" in args
            order = [arg for arg in args if arg != "--select"]
            self.features.dispatch("routes.prefer", {"name": order[0], "order": None if clicked else order}, None)
            return ""
        if action == "worder":
            self.config["main"]["widget_order"] = " ".join(args)
            self.save()
            return ""
        if action == "setvisibility":
            shown = [row["iface"] for row in self.route_list() if row["iface"] not in args]
            self.native_settings(desktop_hidden=args, desktop_shown=shown)
            return ""
        if action == "setmetric":
            name, family, value = args
            if not any(row["iface"] == name and row["route_editable"] for row in self.route_list()):
                raise ValueError("Для изменения метрики нужен активный маршрут NetworkManager.")
            self.features.dispatch("routes.prefer", {"name": name, "metrics": {family: int(value)}}, None)
            return ""
        if action == "visibility":
            return [{**row, "proto": "dhcp"} for row in self.route_list()]
        if action == "list":
            rows = self.route_list()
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
        series, traffic = {}, {}
        names = {m["statistics_id"]: m["name"] for m in self.snapshots[0]}
        for index, (key, rows) in enumerate(history.items()):
            name = f"modem_{index + 1}"
            listing["labels"]["signal." + name] = names.get(key) or name
            listing["signal"].append(name)
            series["signal." + name] = [[row["at"], row["signal"]] for row in rows if row.get("signal") is not None]
            for previous, row in zip(rows, rows[1:]):
                month = datetime.fromtimestamp(row["at"]).strftime("%Y-%m")
                totals = traffic.setdefault(name + "|" + month, {"rx": 0, "tx": 0})
                for field in totals:
                    if row.get(field) is not None and previous.get(field) is not None:
                        totals[field] += max(0, row[field] - previous[field])
        return {"list": listing, "traffic": traffic, "series": series} if action == "bundle" else listing

    def sms_call(self, action, args, modem):
        if not modem or "sms_read" not in modem.get("capabilities", []):
            return "used: 0, total: 0, read-only: 1" if action == "status" else {"msg": []}
        key = modem["id"]
        readonly = "sms_write" not in modem["capabilities"]
        if action == "send":
            result = self.call_device("sms.send", {"number": args[0], "text": args[1]}, modem)
            self.sms_cache.pop(key, None)
            return result
        if action == "delete-start":
            indexes = [int(index) for index in args[0].split(",")]
            if readonly or len(indexes) > 500:
                raise ValueError("SMS deletion is unavailable")
            job = self.sms_jobs.get(key)
            if job and not job.done():
                return {"state": "busy"}
            self.sms_jobs[key] = self.executor.submit(self.delete_sms, modem, indexes)
            return {"state": "running"}
        if action == "delete-status":
            job = self.sms_jobs.get(key)
            if job and job.done():
                return job.result()
            return {"state": "running"} if job else {"state": "none"}
        if action not in ("status", "recv", "sent", "unseen"):
            return {"queue": []} if action == "queue-list" else {}
        stamp, rows = self.sms_cache.get(key, (0, []))
        if monotonic() - stamp > 4:
            rows = self.call_device("sms.list", {}, modem)
            self.sms_cache[key] = monotonic(), rows
        if action == "status":
            return f"Storage type: ME, used: {len(rows)}, total: {len(rows)}, read-only: {int(readonly)}"
        if action == "unseen":
            return {"unseen": sum(row.get("unseen", False) for row in rows)}
        return {"read_only": readonly, "msg": [{
            "index": int(row["id"].rsplit("/", 1)[-1]), "sender": row["number"],
            "timestamp": row["time"], "content": row["text"],
            "reference": 0, "part": 1, "total": 1, "read": int(not row.get("unseen", False)),
        } for row in rows if row["outgoing"] == (action == "sent")]}

    def delete_sms(self, modem, indexes):
        rows = self.call_device("sms.list", {}, modem)
        messages = {int(row["id"].rsplit("/", 1)[-1]): row["id"] for row in rows}
        ok, fail = [], []
        for index in indexes:
            try:
                self.call_device("sms.delete", {"id": messages[index]}, modem)
                ok.append(index)
            except (KeyError, ValueError, OSError, GLib.Error):
                fail.append({"index": index})
        self.sms_cache.pop(modem["id"], None)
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
                return {"status": "done", "out": b64encode(result["text"].encode()).decode(), "err": ""}
            except (ValueError, OSError, GLib.Error) as error:
                return {"status": "done", "out": "", "err": b64encode(str(error).encode()).decode()}
        if job and not job.done():
            return {"error": "A USSD request is already running"}
        mode, code = (args[2], args[3]) if action == "mm" else (action, args[1])
        operation = "ussd." + {"send": "start", "initiate": "start", "reply": "reply", "respond": "reply"}[mode]
        self.ussd_jobs[key] = self.executor.submit(self.call_device, operation, {"code": code}, modem)
        return {}

    def exec(self, command, args, overrides=None):
        args = args or []
        path = next((arg[4:] for arg in args if arg.startswith("for=")), None)
        modem = self.modem(path or (overrides or {}).get("SMS_MODEM") or
                           next((arg for arg in args if arg.startswith("/dev/5gmodem/")), None))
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
        if command == "listmodems.sh":
            return self.modems()
        if command == "5gmodem.sh" and action in ("peek", "cached"):
            if action == "peek" and len(args) > 1:
                modem = self.modem(args[1])
            return metrics(modem, monotonic() - self.snapshots[1]) if modem else {}
        if command == "modemswitch.sh":
            if action == "active":
                return modem_path(modem) if modem else ""
            if action == "switch" and self.modem(args[1]):
                self.active = args[1]
                return ""
            if action == "ussdsupport":
                return {"supported": int(bool(modem and "ussd" in modem["capabilities"])),
                        "model": modem["name"] if modem else "", "rat": modem.get("mode") if modem else ""}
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
        if command == "atcmd.sh" and len(args) == 3 and modem and args[0] == port_for(modem):
            return self.call_device("at.send", {"command": args[1]}, modem)["text"]
        if command == "bands.sh" and action == "mtk-package-needed":
            return "0"
        if command == "setopt.sh" and action == "applyset":
            return ""
        if command == "health.sh" and action == "getconf":
            return {}
        if command == "update.sh" and action == "version":
            return {"current": "Linux"}
        if command in ("notmodem.sh", "buttons.sh", "extip.sh", "apn-update.sh", "telemetry.sh",
                       "esim.sh", "reboot_modem.sh", "setopt.sh", "bands.sh", "simslot.sh", "stapark.sh"):
            return {}
        raise ValueError("This command is unavailable on Linux")

    def mmcli(self, args, modem):
        # Only translate operations requested by supported views. Never run an executable
        # with caller-supplied flags over the local web interface.
        if "-L" in args:
            return "\n".join(m["id"].removeprefix("mm:") for m in self.snapshots[0] if m["transport"] == "mm")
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
        for state in self.gps.values():
            if state.get("cancel"):
                state["cancel"].set()
        self.executor.shutdown(wait=True, cancel_futures=True)
