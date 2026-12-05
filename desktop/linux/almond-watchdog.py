#!/usr/bin/python3
"""NetworkManager watchdog and widget state for the native Debian LCD."""

import fcntl
import json
from pathlib import Path
import signal
import socket
from subprocess import check_output, DEVNULL, run, SubprocessError
from time import monotonic, sleep

from gi.repository import GLib

from almond_backend import AlmondBackend, NetworkError, automatic_apn, nmcli, write_json


RUN = Path("/run/5gmodem-lcd")
CONFIG = Path("/var/lib/5gmodem-lcd/settings.json")
DEFAULTS = {"apn": "", "metric": 700, "enabled": True}


def load_json(path, fallback):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return fallback


def default_routes():
    return {family: json.loads(check_output(["ip", "-j", f"-{family}", "route", "show", "default"], timeout=3))
            for family in (4, 6)}


def reachable(device):
    targets = ("77.88.8.8", "1.1.1.1")
    for host in targets:
        try:
            result = run(["ping", "-n", "-c", "1", "-W", "1", "-I", device, host],
                         stdout=DEVNULL, stderr=DEVNULL, timeout=2)
            if result.returncode == 0:
                return True
        except (OSError, SubprocessError):
            pass
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as conn:
                conn.settimeout(1)
                conn.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, device.encode() + b"\0")
                conn.connect((host, 443))
                return True
        except OSError:
            pass
    return False


class UplinkHealth:
    """Keep the saved WAN and GSM settings intact during live failover."""

    def __init__(self):
        self.samples = {}
        self.next_probe = 0
        self.change = load_json(RUN / "wan-metric.json", {})

    def judge(self, device):
        ok = reachable(device)
        verdict, count = self.samples.get(device, (None, 0))
        count = (max(0, count) + 1) if ok else (min(0, count) - 1)
        if count >= 2 or (ok and verdict is None):
            verdict = True
        elif count <= -3:
            verdict = False
        self.samples[device] = (verdict, count)
        return verdict

    def tick(self, modem, routes):
        mobile = (modem or {}).get("connection", {}).get("interface")
        wan = next((route for route in routes[4] if route.get("dev") == "wan"), None)
        data = next((route for route in routes[4] if route.get("dev") == mobile), None)
        if not wan:
            return
        current = wan.get("metric", 0)
        if self.change and current != self.change["applied"]:
            self.change = {}
            write_json(RUN / "wan-metric.json", {})
        base = self.change.get("base", current)
        target = base
        if data and (modem or {}).get("connection_owner") == "lcd":
            now = monotonic()
            if now < self.next_probe:
                return
            self.next_probe = now + 15
            self.samples = {device: value for device, value in self.samples.items() if device in ("wan", mobile)}
            wired_ok, mobile_ok = self.judge("wan"), self.judge(mobile)
            mobile_metric = data.get("metric", 0)
            if wired_ok is False and mobile_ok is True and base <= mobile_metric:
                target = mobile_metric + 1000
            elif mobile_ok is False and wired_ok is True and mobile_metric <= base:
                target = 0
        else:
            self.samples.clear()
        if target != current:
            nmcli("device", "modify", "wan", "ipv4.route-metric", str(target))
            self.change = {"base": base, "applied": target} if target != base else {}
            write_json(RUN / "wan-metric.json", self.change)


class Watchdog:
    def __init__(self):
        self.backend = AlmondBackend("/tmp/5gmodem/tele.json")
        self.config = {**DEFAULTS, **load_json(CONFIG, {})}
        self.next_try = 0
        self.missing_since = None
        self.error = ""
        self.link_start = None
        self.bands = {"available": [], "selected": []}
        self.health = UplinkHealth()

    def publish(self, modem, routes, busy=False):
        radio = modem or {}
        link = radio.get("connection", {})
        fingerprint = (radio.get("id"), link.get("bearer"), link.get("interface"))
        if not link:
            self.link_start = None
        elif not self.link_start or self.link_start[0] != fingerprint:
            self.link_start = (fingerprint, monotonic())
        seconds = link.get("seconds")
        if self.link_start:
            seconds = max(seconds or 0, int(monotonic() - self.link_start[1]))
        wanted = ("name", "state", "operator", "operator_code", "mode", "signal", "sim_state", "connection_owner")
        write_json(RUN / "state.json", {
            "modem": {key: radio.get(key) for key in wanted},
            "metrics": radio.get("metrics", {}).get("values", {}),
            "link": {**{key: link.get(key) for key in ("interface", "ipv4", "ipv6")}, "seconds": seconds},
            "apn": self.config["apn"] or automatic_apn(radio),
            "metric": self.config["metric"],
            "enabled": self.config["enabled"],
            "busy": busy,
            "error": self.error or radio.get("dial_error", ""),
            "bands": self.bands,
            "routes": [{"device": r.get("dev"), "metric": r.get("metric", 0), "family": family}
                       for family, family_routes in routes.items() for r in family_routes if r.get("dev")],
        })

    def request(self, modem):
        path = RUN / "request.json"
        request = load_json(path, None)
        if request is None:
            return False
        path.unlink(missing_ok=True)
        action, value = request.get("action"), request.get("value")
        if action in ("sms", "bands", "bands.set"):
            self.modem_request(modem, action, value)
            return True
        if action == "metric":
            value = int(value)
            if not 1 <= value <= 32767:
                raise ValueError("Введи метрику от 1 до 32767")
            self.config["metric"] = value
        elif action == "apn":
            value = str(value).strip()
            if value and not all(char.isascii() and (char.isalnum() or char in "._-") for char in value):
                raise ValueError("Некорректный APN")
            if len(value) > 100:
                raise ValueError("Слишком длинный APN")
            self.config["apn"] = value
        elif action == "toggle":
            self.config["enabled"] = not self.config["enabled"]
        else:
            return False
        write_json(CONFIG, self.config)
        self.error = ""
        self.next_try = 0
        if modem and modem.get("connection_owner") == "lcd":
            # Reapply on an active GSM device can drop its bearer IP without
            # transitioning the NetworkManager profile out of "connected".
            if action in ("apn", "metric") or not self.config["enabled"]:
                self.backend.change_connection(modem["id"], False, "", self.config["metric"])
        return True

    def modem_request(self, modem, action, value):
        if not modem:
            raise NetworkError("USB-модем не обнаружен.")
        path = modem["id"].removeprefix("mm:")
        if action == "sms":
            (RUN / "sms.json").unlink(missing_ok=True)
            if "sms_read" not in modem.get("capabilities", []):
                raise NetworkError("Модем не сообщает хранилище SMS.")
            messages = self.backend.mm.read_sms(path)
            write_json(RUN / "sms.json", messages, mode=0o600)
        else:
            if action == "bands.set":
                if not isinstance(value, list) or not value or any(item not in self.bands["available"] for item in value):
                    raise ValueError("Выберите поддерживаемые диапазоны.")
                check_output(["mmcli", "--timeout=15", "-m", path, "--set-current-bands=" + "|".join(value)],
                             text=True, timeout=18)
            raw = check_output(["mmcli", "--timeout=5", "-m", path, "-K"], text=True, timeout=8)
            for tag, key in (("supported", "available"), ("current", "selected")):
                prefix = f"modem.generic.{tag}-bands.value["
                self.bands[key] = [line.partition(":")[2].strip() for line in raw.splitlines() if line.startswith(prefix)]
        self.error = ""

    def tick(self):
        modem = self.backend.read()
        if not modem:
            (RUN / "sms.json").unlink(missing_ok=True)
            self.bands = {"available": [], "selected": []}
        routes = default_routes()
        if self.request(modem):
            modem = self.backend.read()
            routes = default_routes()
        self.publish(modem, routes)
        self.health.tick(modem if self.config["enabled"] else None, routes)
        if not modem or not self.config["enabled"] or modem.get("dial_error") or modem.get("roaming"):
            self.missing_since = None
            return
        owner = modem.get("connection_owner")
        ready = modem.get("sim_state") == "ready" and modem["state"] == "registered" and not owner
        link = modem.get("connection", {})
        routable = any(r.get("dev") == link.get("interface") for rows in routes.values() for r in rows)
        missing = owner == "lcd" and modem["state"] == "connected" and not routable
        now = monotonic()
        self.missing_since = (self.missing_since or now) if missing else None
        recover = self.missing_since is not None and now - self.missing_since >= 90
        if now < self.next_try or not (ready or recover):
            return
        self.next_try = now + 60
        self.error = ""
        self.publish(modem, routes, busy=True)
        if recover:
            self.backend.change_connection(modem["id"], False, "", self.config["metric"])
        self.backend.change_connection(modem["id"], True, self.config["apn"], self.config["metric"])
        self.missing_since = None


def main():
    RUN.mkdir(mode=0o755, parents=True, exist_ok=True)
    with (RUN / "watchdog.lock").open("w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        watchdog = Watchdog()
        running = True

        def stop(*_):
            nonlocal running
            running = False

        signal.signal(signal.SIGTERM, stop)
        try:
            while running:
                try:
                    watchdog.tick()
                except (NetworkError, GLib.Error, OSError, SubprocessError, ValueError) as error:
                    watchdog.error = str(error)
                    state = load_json(RUN / "state.json", {})
                    if state:
                        state.update(error=str(error), busy=False)
                        write_json(RUN / "state.json", state)
                sleep(5)
        finally:
            try:
                watchdog.health.tick(None, default_routes())
            except (NetworkError, OSError, SubprocessError):
                pass
            watchdog.backend.mm.close()


if __name__ == "__main__":
    main()
