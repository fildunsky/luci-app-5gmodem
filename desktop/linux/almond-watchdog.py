#!/usr/bin/python3
"""NetworkManager watchdog and widget state for the native Debian LCD."""

import fcntl
import json
import os
from pathlib import Path
import signal
import socket
from subprocess import check_output, SubprocessError
from time import monotonic, sleep

from gi.repository import GLib

from almond_backend import AlmondBackend, DialError, NetworkError, PHONE_FAILURE, automatic_apn, nmcli, write_json
from almond_sms import SmsInbox
from connection import apply_request, nm_options, radio_guard, route_recovery
from uplink_health import probe, SilentRecovery
from features import network_inventory, set_route_priority, uplink_label, uplink_visible
from profile_bands import mmcli, read_radio
from profile_probes import radio_snapshot
from modem_snapshot import SnapshotPublisher


RUN = Path("/run/5gmodem-lcd")
CONFIG = Path("/var/lib/5gmodem-lcd/settings.json")
DEFAULTS = {"apn": "", "metric": 700, "enabled": True}
IDLE_REFRESH = 60


def route_monitor():
    """Watch link, address and route changes without spawning ip monitor."""
    # rtnetlink.h: RTMGRP_LINK, IPv4/IPv6 IFADDR and ROUTE.
    groups = 0x1 | 0x10 | 0x100 | 0x40 | 0x400
    try:
        sock = socket.socket(socket.AF_NETLINK, socket.SOCK_RAW, socket.NETLINK_ROUTE)
    except (AttributeError, OSError):
        return None
    try:
        sock.setblocking(False)
        sock.bind((0, groups))
        return sock
    except OSError:
        sock.close()
        return None


def routes_changed(sock):
    """Coalesce a burst into one refresh. Bound work even during route churn."""
    for count in range(32):
        try:
            sock.recv(1)  # Only the notification matters, not the datagram.
        except BlockingIOError:
            return count > 0
        except OSError:
            break  # Includes netlink queue overflow. Resync from the kernel.
    return True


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
        name = row["name"]
        cellular = name == link.get("interface")
        if not row["metrics"] or not uplink_visible(row, cellular):
            continue
        cards.append({
            "device": name,
            "name": (mobile.get("operator") or name) if cellular else uplink_label(row),
            "kind": "mobile" if cellular else row["kind"],
            "sim": (mobile.get("sim_operator_code") or mobile.get("operator_code")) if cellular else None,
            "address": row["address"],
            "metrics": row["metrics"],
            "primary": row["preferred"],
            "editable": row["editable"] or (cellular and mobile.get("state") == "connected"),
        })
    return cards


def route_devices(routes):
    return frozenset((family, route["dev"]) for family, rows in routes.items() for route in rows if route.get("dev"))



def reachable(device, family=4):
    status, _ = probe(device, (family,))
    return {"up": True, "limited": True, "down": False}.get(status)


class UplinkHealth:
    """Keep the saved WAN and GSM settings intact during live failover."""

    def __init__(self):
        self.samples = {}
        self.pair = None
        self.next_probe = 0
        self.change = load_json(RUN / "wan-metric.json", {})

    def judge(self, device, family):
        ok = reachable(device, family)
        verdict, count = self.samples.get(device, (None, 0))
        if ok is None:
            self.samples[device] = (verdict, 0)
            return None
        count = (max(0, count) + 1) if ok else (min(0, count) - 1)
        if count >= 2 or (ok and verdict is None):
            verdict = True
        elif count <= -3:
            verdict = False
        self.samples[device] = (verdict, count)
        return verdict

    def backup_up(self):
        return self.samples.get("wan", (None,))[0] is True

    def tick(self, modem, routes):
        mobile = (modem or {}).get("connection", {}).get("interface")
        # Never compare metrics from different routing families. Restore any
        # temporary change in its original family before changing pairs.
        pairs = {}
        for family in (4, 6):
            rows = routes.get(family, ())
            wan = next((r for r in rows if r.get("dev") == "wan"), None)
            data = next((r for r in rows if mobile and r.get("dev") == mobile), None)
            if wan:
                pairs[family] = wan, data
        preferred = next((f for f, (_, data) in pairs.items() if data), None)
        family = self.change.get("family", 4) if self.change else preferred
        if self.change and family not in pairs and preferred is not None:
            # The previous WAN route is gone. Never transfer its penalty to
            # the other family or block checks of a newly available pair.
            self.change = {}
            write_json(RUN / "wan-metric.json", {})
            family = preferred
        if family not in pairs:
            self.samples.clear()
            return
        wan, data = pairs[family]
        if family != preferred:
            data = None
        if self.pair != (family, mobile):
            self.samples.clear()
            self.pair = family, mobile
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
            wired_ok, mobile_ok = self.judge("wan", family), self.judge(mobile, family)
            mobile_metric = data.get("metric", 0)
            wan_preferred = base <= mobile_metric
            if wired_ok is False and mobile_ok is True and wan_preferred:
                target = mobile_metric + 1000
            elif mobile_ok is False and wired_ok is True and not wan_preferred:
                target = 1 if family == 6 else 0
            elif self.change and (wired_ok if wan_preferred else mobile_ok) is not True:
                # Keep the failover in place during a shared outage. The
                # original route needs a confirmed recovery before taking over.
                target = current
        else:
            self.samples.clear()
        if target != current:
            nmcli("device", "modify", "wan", f"ipv{family}.route-metric", str(target))
            self.change = {"family": family, "base": base, "applied": target} if target != base else {}
            write_json(RUN / "wan-metric.json", self.change)


class Watchdog:
    def __init__(self):
        self.radio_busy = False
        self.backend = AlmondBackend("/tmp/5gmodem/tele.json")
        self.publisher = None
        self.config = {**DEFAULTS, **load_json(CONFIG, {})}
        self.next_try = 0
        self.missing_since = None
        self.phone_failures = 0
        self.reset_attempted = False
        self.error = ""
        self.link_start = None
        self.bands = {"available": [], "selected": []}
        self.health = UplinkHealth()
        self.recovery = SilentRecovery()
        self.recovery_owner = None
        self.last_dial = None
        self.inbox = SmsInbox(self.backend.mm, RUN, CONFIG.with_name("sms-seen.json"))
        self.priority_devices = None
        self.priority_retry = 0
        self.priority_error = ""
        self.route_events = None
        self.idle_network = None

    def network(self, modem, requested):
        # Always read live routes for redial, failover and explicit requests.
        # With no modem the LCD still needs current wired and Wi-Fi cards.
        changed = self.route_events is None or routes_changed(self.route_events)
        if not modem and not requested and not changed and self.idle_network:
            until, routes, cards = self.idle_network
            if monotonic() < until:
                return routes, cards
        self.idle_network = None
        routes = default_routes()
        if self.restore_priority(modem, routes):
            routes = default_routes()
        cards = uplink_cards(modem) if any(routes.values()) else []
        restoring_wan = self.health.change and any(row.get("dev") == "wan" for row in routes.get(self.health.change.get("family", 4), ()))
        if not modem and self.route_events is not None and not restoring_wan:
            now = monotonic()
            until = now + IDLE_REFRESH
            if self.priority_retry > now:
                until = min(until, self.priority_retry)
            self.idle_network = (until, routes, cards)
        return routes, cards

    def publish(self, modem, routes, busy=False, *, cards=None):
        if cards is None:
            cards = uplink_cards(modem) if any(routes.values()) else []
        radio = modem or self.backend.panel or {}
        link = radio.get("connection", {})
        if radio.get("connection_owner") == "web":
            # Label a copy: idle_network caches the original ethernet cards.
            cards = [dict(card, kind="mobile", name=radio.get("operator") or radio.get("name"),
                          sim=radio.get("sim_operator_code") or radio.get("operator_code")) if card["device"] == link.get("interface")
                     else card for card in cards]
            if radio.get("state") != "connected":
                link = {}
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
        if self.publisher:
            devices = list(self.backend.modems)
            if devices and modem:
                dial = dict(enabled=self.config["enabled"], apn=self.config["apn"],
                            metric=self.config["metric"], busy=busy or (RUN / "connection.json").exists(),
                            external=radio.get("connection_owner") == "other",
                            error_device=bool(radio.get("dial_error")), error=self.error or radio.get("dial_error", ""))
                dial.update(nm_options(radio, self.config.get("network")), cdma=radio.get("nm_type") == "cdma")
                dial["recovery"] = self.recovery.snapshot()
                if self.recovery_owner == modem.get("id") and self.last_dial is not None:
                    dial.update(last_dial=self.last_dial, dialing=busy and not self.radio_busy)
                devices[0] = dict(devices[0], dial=dial)
            self.publisher.publish(devices, seconds)
        write_json(RUN / "radio.json", radio_snapshot(modem, seconds), mode=0o600)
        wanted = ("name", "state", "operator", "operator_code", "sim_operator_code", "home_operator", "roaming", "mode", "signal", "sim_state", "connection_owner")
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
            "uplinks": cards,
            "bands": self.bands,
            "routes": [{"device": r.get("dev"), "metric": r.get("metric", 0), "family": family}
                       for family, family_routes in routes.items() for r in family_routes if r.get("dev")],
        })

    def request(self, modem):
        delivery = RUN / "priority.json"
        order = load_json(delivery, None)
        if order is not None:
            delivery.unlink(missing_ok=True)
            try:
                if not 0 <= monotonic() - order["at"] < 10 or order["id"] != (modem or {}).get("id"):
                    raise NetworkError("Состав подключений изменился.")
                self.prioritize(modem, order["order"][0], default_routes(), remember=True, order=order["order"])
            except (NetworkError, GLib.Error, OSError, SubprocessError, ValueError) as error:
                self.priority_error = str(error)
            write_json(RUN / "priority-result.json", {"ticket": order["ticket"], "error": self.priority_error}, mode=0o600)
            return True
        path = RUN / "request.json"
        request = load_json(path, None)
        if request is None:
            path = RUN / "connection.json"
            request = load_json(path, None)
            if request is None:
                return False
            path.unlink(missing_ok=True)
            new = apply_request(modem, request, self.config)
            if not new["enabled"] and modem.get("connection_owner") == "lcd":
                self.backend.change_connection(modem["id"], False, "", new["metric"])
            write_json(CONFIG, new)
            self.config = new
            self.error = ""
            self.next_try = 0
            return True
        path.unlink(missing_ok=True)
        action, value = request.get("action"), request.get("value")
        if action == "priority":
            try:
                self.prioritize(modem, value, default_routes(), remember=True)
            except (NetworkError, GLib.Error, OSError, SubprocessError, ValueError) as error:
                self.priority_error = str(error)
            return True
        if not modem and self.backend.panel and action in ("toggle", "apn", "metric", "bands", "bands.set"):
            # These commands target an MM bearer, not a USB Ethernet panel.
            return False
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

    def prioritize(self, modem, device, routes, *, remember=False, order=None):
        targets = {card["device"] for card in uplink_cards(modem) if card["editable"]}
        if not isinstance(device, str) or device not in targets or (order and not set(order) <= targets):
            raise NetworkError("Этот маршрут сейчас недоступен для переключения.")
        if self.health.change:
            self.health.tick(None, routes)
        # Reapply on GSM can remove its bearer route. Change only the competing
        # routes and leave metric 0 free for temporary WAN failover.
        mobile = (modem or {}).get("connection", {}).get("interface")
        kwargs = {"order": order} if order else {}
        set_route_priority(device, minimum=10, pinned=(mobile,) if mobile else (), **kwargs)
        if remember:
            self.config["preferred_uplink"] = device
            self.config["uplink_order"] = order or [device]
            write_json(CONFIG, self.config)
            self.health.samples.clear()
        self.priority_devices = route_devices(routes)
        self.priority_retry = monotonic() + 30
        self.priority_error = ""
        self.health.next_probe = 0

    def restore_priority(self, modem, routes):
        devices = route_devices(routes)
        changed = devices != self.priority_devices
        if not changed and (self.health.change or monotonic() < self.priority_retry):
            return False
        self.priority_devices = devices
        present = {iface for _, iface in devices}
        order = [name for name in self.config.get("uplink_order", []) if name in present]
        device = order[0] if order else self.config.get("preferred_uplink")
        if device not in present:
            return False
        # A DHCP renewal can revert a metric without changing the interface
        # list. Never fight an intentional failover or touch a healthy order.
        if not changed:
            if len(order) < 2:
                return False
            def drifted(rows):
                ranks = {row.get("dev"): row.get("metric", 0) for row in rows}
                active = [ranks[name] for name in order if name in ranks]
                return any(a >= b for a, b in zip(active, active[1:]))
            if not any(drifted(rows) for rows in routes.values()):
                return False
        self.priority_retry = monotonic() + 30
        try:
            self.prioritize(modem, device, routes, order=order if len(order) > 1 else None)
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
            mmcli(path, "--set-current-bands=" + "|".join(value))
        radio = read_radio(path)
        self.bands = {key: radio[key] for key in ("available", "selected")}
        self.error = ""

    def tick(self):
        modem = self.backend.read()
        self.radio_busy = False
        if modem and RUN.is_dir():
            with radio_guard(RUN) as acquired:
                if not acquired:
                    # The Web UI is temporarily using this radio, e.g. for USSD.
                    # Keep publishing data, but do not compete for the bearer.
                    self.radio_busy = True
                    self.publish(modem, default_routes(), busy=True)
                    return
                return self.manage(modem)
        return self.manage(modem)

    def manage(self, modem):
        requested = self.request(modem)
        identity = (modem or {}).get("id")
        if requested or identity != self.recovery_owner or not self.config["enabled"]:
            self.recovery.suspend()
            self.recovery = SilentRecovery()
            self.recovery_owner = identity
            self.last_dial = None
        if requested:
            modem = self.backend.read()
        if not modem:
            self.bands = {"available": [], "selected": []}
        routes, cards = self.network(modem, requested)
        self.inbox.tick(modem)
        self.publish(modem, routes, cards=cards)
        self.health.tick(modem if self.config["enabled"] else None, routes)
        options = self.config.get("network", {})
        if (not modem or not self.config["enabled"] or modem.get("dial_error")
                or (modem.get("roaming") and not options.get("allow_roaming"))):
            self.missing_since = None
            self.phone_failures = 0
            return
        owner = modem.get("connection_owner")
        ready = modem.get("sim_state") == "ready" and modem["state"] == "registered" and not owner
        link = modem.get("connection", {})
        routable = any(r.get("dev") == link.get("interface") for rows in routes.values() for r in rows)
        if owner == "lcd" and modem["state"] == "connected" and routable:
            # A second mode change can drop a newly established bearer. The
            # previous attempt's backoff only applies until its route is up.
            self.next_try = 0
            self.phone_failures = 0
            self.reset_attempted = False
        missing = owner == "lcd" and modem["state"] == "connected" and not routable
        now = monotonic()
        self.missing_since, recover = route_recovery(self.missing_since, missing, now)
        silent = False
        if owner == "lcd" and modem["state"] == "connected" and routable and not requested:
            nic = link["interface"]
            families = tuple(f for f in (4, 6) if any(r.get("dev") == nic for r in routes.get(f, ())))
            backup = self.health.backup_up() is True
            silent = self.recovery.check(nic, families, backup)
        else:
            self.recovery.suspend()
        if now < self.next_try or not (ready or recover or silent):
            return
        self.next_try = now + 60
        self.error = ""
        self.last_dial = now
        self.publish(modem, routes, busy=True, cards=cards)
        if recover or silent:
            self.backend.change_connection(modem["id"], False, "", self.config["metric"])
        try:
            self.backend.change_connection(modem["id"], True, self.config["apn"], self.config["metric"],
                                           **({"options": options} if options else {}))
        except NetworkError as error:
            if not isinstance(error, DialError) or error.code != PHONE_FAILURE:
                self.phone_failures = 0
                raise
            self.phone_failures += 1
            if (self.phone_failures < 2 or self.reset_attempted or silent or self.recovery.attempts
                    or self.health.backup_up() is True
                    or any(r.get("dev") == "wan" for group in routes.values() for r in group)):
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
        # Either init or the LCD launcher can win the boot race. Record the
        # lock owner so a later service restart stops the actual watchdog.
        write_json(RUN.parent / "5gmodem-lcd-watchdog.pid", os.getpid(), mode=0o600)
        watchdog = Watchdog()
        watchdog.route_events = route_monitor()
        try:
            watchdog.publisher = SnapshotPublisher()
        except OSError:
            pass  # Keep the existing radio.json hand-off on older installations.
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
                for _ in range(20):
                    if not running or (not watchdog.radio_busy and any(
                            (RUN / name).is_file() for name in ("priority.json", "connection.json", "request.json"))):
                        break
                    sleep(0.25)
        finally:
            if watchdog.route_events is not None:
                watchdog.route_events.close()
            if watchdog.publisher:
                watchdog.publisher.close()
            try:
                watchdog.health.tick(None, default_routes())
            except (NetworkError, OSError, SubprocessError):
                pass
            watchdog.backend.close()
            watchdog.backend.mm.close()


if __name__ == "__main__":
    main()
