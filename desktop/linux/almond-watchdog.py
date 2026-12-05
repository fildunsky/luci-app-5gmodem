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

from almond_backend import AlmondBackend, DialError, NetworkError, PHONE_FAILURE, automatic_apn, nmcli, write_json
from almond_sms import SmsInbox
from features import network_inventory, set_route_priority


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


def uplink_cards(modem):
    mobile = modem or {}
    link = mobile.get("connection", {})
    cards = []
    for row in network_inventory():
        if not row["metrics"]:
            continue
        name = row["name"]
        cellular = name == link.get("interface")
        cards.append({
            "device": name,
            "name": (mobile.get("operator") if cellular else None) or ("WAN" if name == "wan" else name),
            "kind": "mobile" if cellular else row["kind"],
            "sim": mobile.get("operator_code") if cellular else None,
            "address": row["address"],
            "metrics": row["metrics"],
            "primary": row["preferred"],
            "editable": row["editable"] or (cellular and mobile.get("state") == "connected"),
        })
    return cards


def route_devices(routes):
    return frozenset((family, route["dev"]) for family, rows in routes.items() for route in rows if route.get("dev"))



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
            wan_preferred = base <= mobile_metric
            if wired_ok is False and mobile_ok is True and wan_preferred:
                target = mobile_metric + 1000
            elif mobile_ok is False and wired_ok is True and not wan_preferred:
                target = 0
            elif self.change and (wired_ok if wan_preferred else mobile_ok) is not True:
                # Keep the failover in place during a shared outage. The
                # original route needs a confirmed recovery before taking over.
                target = current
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
        self.phone_failures = 0
        self.reset_attempted = False
        self.error = ""
        self.link_start = None
        self.bands = {"available": [], "selected": []}
        self.health = UplinkHealth()
        self.inbox = SmsInbox(self.backend.mm, RUN, CONFIG.with_name("sms-seen.json"))
        self.priority_devices = None
        self.priority_error = ""

    def publish(self, modem, routes, busy=False):
        radio = modem or {}
        link = radio.get("connection", {})
        fingerprint = (radio.get("id"), link.get("bearer"), link.get("interface"))
        seconds = link.get("seconds")
        sampled_ms = None
        if not link:
            self.link_start = None
        else:
            sampled_ms = int(monotonic() * 1000)
            observed_start = sampled_ms - max(seconds or 0, 0) * 1000
            if (not self.link_start or self.link_start[0] != fingerprint
                    or observed_start < self.link_start[1]):
                self.link_start = (fingerprint, observed_start)
            seconds = (sampled_ms - self.link_start[1]) // 1000
        wanted = ("name", "state", "operator", "operator_code", "mode", "signal", "sim_state", "connection_owner")
        write_json(RUN / "state.json", {
            "modem": {key: radio.get(key) for key in wanted},
            "metrics": radio.get("metrics", {}).get("values", {}),
            "serving_cell": radio.get("serving_cell", {}),
            "neighbors": radio.get("neighbors", []),
            "link": {
                **{key: link.get(key) for key in ("interface", "ipv4", "ipv6")},
                "seconds": seconds,
                "started_ms": self.link_start[1] if self.link_start else None,
                "sampled_ms": sampled_ms,
            },
            "apn": self.config["apn"] or automatic_apn(radio),
            "metric": self.config["metric"],
            "enabled": self.config["enabled"],
            "busy": busy,
            "error": self.error or radio.get("dial_error", ""),
            "priority_error": self.priority_error,
            "uplinks": uplink_cards(modem) if any(routes.values()) else [],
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
        if action == "priority":
            try:
                self.prioritize(modem, value, default_routes(), remember=True)
            except (NetworkError, GLib.Error, OSError, SubprocessError, ValueError) as error:
                self.priority_error = str(error)
            return True
        if action in ("bands", "bands.set"):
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

    def prioritize(self, modem, device, routes, *, remember=False):
        if not isinstance(device, str) or not any(card["device"] == device and card["editable"]
                                                 for card in uplink_cards(modem)):
            raise NetworkError("Этот маршрут сейчас недоступен для переключения.")
        if self.health.change:
            self.health.tick(None, routes)
        # Reapply on GSM can remove its bearer route. Change only the competing
        # routes and leave metric 0 free for temporary WAN failover.
        mobile = (modem or {}).get("connection", {}).get("interface")
        set_route_priority(device, minimum=10, pinned=(mobile,) if mobile else ())
        if remember:
            self.config["preferred_uplink"] = device
            write_json(CONFIG, self.config)
            self.health.samples.clear()
        self.priority_devices = route_devices(routes)
        self.priority_error = ""
        self.health.next_probe = 0

    def restore_priority(self, modem, routes):
        devices = route_devices(routes)
        if devices == self.priority_devices:
            return False
        self.priority_devices = devices
        device = self.config.get("preferred_uplink")
        if not any(iface == device for _, iface in devices):
            return False
        try:
            self.prioritize(modem, device, routes)
        except (NetworkError, GLib.Error, OSError, SubprocessError, ValueError) as error:
            self.priority_error = str(error)
        return True

    def modem_request(self, modem, action, value):
        if not modem:
            raise NetworkError("USB-модем не обнаружен.")
        path = modem["id"].removeprefix("mm:")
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
            self.bands = {"available": [], "selected": []}
        routes = default_routes()
        if self.request(modem):
            modem = self.backend.read()
            routes = default_routes()
        if self.restore_priority(modem, routes):
            routes = default_routes()
        self.inbox.tick(modem)
        self.publish(modem, routes)
        self.health.tick(modem if self.config["enabled"] else None, routes)
        if not modem or not self.config["enabled"] or modem.get("dial_error") or modem.get("roaming"):
            self.missing_since = None
            self.phone_failures = 0
            return
        owner = modem.get("connection_owner")
        ready = modem.get("sim_state") == "ready" and modem["state"] == "registered" and not owner
        link = modem.get("connection", {})
        routable = any(r.get("dev") == link.get("interface") for rows in routes.values() for r in rows)
        if owner == "lcd" and modem["state"] == "connected" and routable:
            self.phone_failures = 0
            self.reset_attempted = False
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
        try:
            self.backend.change_connection(modem["id"], True, self.config["apn"], self.config["metric"])
        except NetworkError as error:
            if not isinstance(error, DialError) or error.code != PHONE_FAILURE:
                self.phone_failures = 0
                raise
            self.phone_failures += 1
            if self.phone_failures < 2 or self.reset_attempted:
                raise
            # A device reset can trigger several USB enumerations. Do it once
            # per outage and leave time for ModemManager to register the modem.
            self.reset_attempted = True
            if not self.backend.reset_failed_mbim(modem):
                raise
            self.next_try = monotonic() + 90
            self.error = "Модем перезапущен после ошибки MBIM. Ждём LTE."
            self.publish(None, routes)
        else:
            self.phone_failures = 0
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
