"""Desktop operations behind the view's platform-neutral action names."""

import json
from hashlib import sha256
import math
import os
from pathlib import Path
from datetime import datetime
import re
from tempfile import NamedTemporaryFile
from subprocess import PIPE, Popen, TimeoutExpired, run
from time import monotonic, sleep, time
from urllib.parse import urlsplit

from gi.repository import Gio, GLib

from android_details import DEX_COMMAND
from radio_common import RES
from modem import LOCATION, MESSAGING, MODEM, USSD, GSM, UMTS, LTE, NR
from connection import NetworkError, paused_link
from mm_outbox import Outbox
from profile_catalog import for_modem
from profile_probes import mm_wwan_qmi, proxy_nas
from serial_at import exchange, exclusive_port, reserved_port

PROPS = "org.freedesktop.DBus.Properties"
NM = "org.freedesktop.NetworkManager"
NM_ROOT = "/org/freedesktop/NetworkManager"
GPS_RAW = 2
GPS_NMEA = 4
DOWNLOAD_DEFAULT = "https://speed.cloudflare.com/__down?bytes=1000000000"
UPLOAD_DEFAULT = "https://speed.cloudflare.com/__up"
TRANSFER_CAP = 25_000_000
UPLOAD_SIZE = 4_000_000
INTERNETOMETER = "https://yandex.ru/internet/api/v0/get-probes"


def command(*args, timeout=5, **kwargs):
    return run(args, capture_output=True, timeout=timeout, env={**os.environ, "LC_ALL": "C"}, **kwargs)


def routes():
    result = {}
    for family in (4, 6):
        reply = command("ip", "-j", f"-{family}", "route", "show", "table", "main", "default")
        if reply.returncode:
            continue
        for route in json.loads(reply.stdout):
            name = route.get("dev")
            if not name:
                continue
            row = result.setdefault(name, {"name": name, "metrics": {}})
            metric = route.get("metric", 0)
            row["metrics"][str(family)] = min(metric, row["metrics"].get(str(family), metric))
    rows = sorted(result.values(), key=lambda row: (row["metrics"].get("4", math.inf),
                                                    row["metrics"].get("6", math.inf), row["name"]))
    for row in rows:
        row["preferred"] = [family for family, metric in row["metrics"].items()
                            if all(metric <= other["metrics"].get(family, math.inf) for other in rows)]
    return rows


def _wireless_links():
    """Get station mode and current SSID in one query, without a scan."""
    modes, names = {}, {}
    try:
        report = command("iw", "dev", text=True, errors="replace", timeout=2)
        name = None
        for line in report.stdout.splitlines():
            field, _, value = line.lstrip().partition(" ")
            if field == "Interface":
                name = value.strip()
            elif field.startswith("phy#") or field == "Unnamed/non-netdev":
                name = None
            elif field == "type" and name:
                modes[name] = value.strip()
            elif field == "ssid" and name:
                # iw escapes non-ASCII bytes, including UTF-8 network names.
                data = re.sub(rb'\\x([0-9a-fA-F]{2})', lambda m: bytes([int(m[1], 16)]), value.encode())
                names[name] = data.decode("utf-8", "replace")
    except (OSError, TimeoutExpired):
        pass
    return modes, names


def _nm_ssid(name):
    """Read the associated AP, never the editable connection profile name."""
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)

        def get(path, interface, method, args):
            return bus.call_sync(NM, path, interface, method, args, None,
                                 Gio.DBusCallFlags.NONE, 800, None).unpack()[0]

        path = get(NM_ROOT, NM, "GetDeviceByIpIface", GLib.Variant("(s)", (name,)))
        ap = get(path, PROPS, "Get", GLib.Variant("(ss)", (NM + ".Device.Wireless", "ActiveAccessPoint")))
        if ap and ap != "/":
            raw = get(ap, PROPS, "Get", GLib.Variant("(ss)", (NM + ".AccessPoint", "Ssid")))
            return bytes(raw).decode("utf-8", "replace")
    except (GLib.Error, TypeError, ValueError):
        pass
    return ""


def uplink_label(row):
    if row["kind"] == "wifi":
        return row.get("ssid") or "Wi-Fi"
    if row["name"] in ("wan", "wan6"):
        return "WAN"
    return {"ethernet": "Ethernet", "wireguard": "WireGuard", "tun": "TUN", "bridge": "Bridge",
            "ip-tunnel": "IP tunnel", "vpn": "VPN", "gsm": "GSM", "cdma": "CDMA"}.get(row["kind"], row["name"])


def uplink_visible(row, cellular=False):
    """WAN and modems stay available during recovery. Other LANs need a default route."""
    name = row["name"]
    kind = row.get("kind")
    if cellular or kind in ("gsm", "cdma"):
        return True
    if row.get("master") or kind in ("wireguard", "tun", "ip-tunnel", "vpn", "wifi-p2p"):
        return False
    if kind == "wifi":
        if row.get("wireless_mode") not in (None, "managed"):
            return False
        if row.get("wireless_mode") == "managed" and row.get("connected"):
            return True
    if re.fullmatch(r"wan[0-9]*", name, re.I):
        return True
    if name.startswith(("tun", "tap", "wg", "awg", "zt", "vti", "xfrm", "gre", "tailscale")):
        return False
    return bool(row["metrics"]) and row.get("link_up", True)


def network_inventory():
    """Include physical devices and NetworkManager profiles even without a gateway."""
    current = {row["name"]: row for row in routes()}
    try:
        result = command("ip", "-j", "address", "show", timeout=4, check=True)
        addresses = {entry["ifname"]: entry for entry in json.loads(result.stdout)}
    except (OSError, ValueError, TimeoutExpired):
        addresses = {}
    devices = {}
    try:
        result = command("nmcli", "-t", "--escape", "no", "-f", "DEVICE,TYPE,STATE", "device", "status",
                         timeout=4, text=True)
        for line in result.stdout.splitlines():
            fields = line.rsplit(":", 2)
            if len(fields) == 3:
                name, kind, state = fields
                if kind not in ("loopback", "wifi-p2p"):
                    devices[name] = (kind, state)
    except (OSError, TimeoutExpired):
        pass
    physical = {name for name in addresses if Path("/sys/class/net", name, "device").exists()}
    stations = {name for name, (kind, state) in devices.items()
                if kind == "wifi" and (state == "connected" or name in current)}
    wireless, ssids = _wireless_links() if stations else ({}, {})
    names = dict.fromkeys([*current, *devices, *sorted(physical)])
    rows = []
    for name in names:
        kind, state = devices.get(name, ("", ""))
        row = current.get(name, {"name": name, "metrics": {}, "preferred": []})
        link = addresses.get(name, {})
        # NM may expose the management port as a GSM device in addition to
        # the kernel data interface. Only the latter can have IP routes.
        if kind in ("gsm", "cdma") and not link and name not in current:
            continue
        ip = next((entry["local"] for entry in link.get("addr_info", [])
                   if entry.get("scope") == "global" and entry.get("family") == "inet"), "")
        if not ip:
            ip = next((entry["local"] for entry in link.get("addr_info", [])
                       if entry.get("scope") == "global" and entry.get("family") == "inet6"), "")
        ssid = ""
        if name in stations and wireless.get(name) in (None, "managed"):
            ssid = ssids.get(name) or _nm_ssid(name)
            if not ssid.isprintable() or not ssid.strip():
                ssid = ""
        rows.append({**row, "kind": kind, "address": ip, "ssid": ssid,
                     "connected": state == "connected", "master": link.get("master"),
                     "wireless_mode": wireless.get(name),
                     "link_up": link.get("operstate") not in ("DOWN", "LOWERLAYERDOWN")
                                and "NO-CARRIER" not in link.get("flags", []),
                     "editable": bool(row["metrics"] and state == "connected"),
                     "physical": name in physical or kind in ("gsm", "cdma", "ethernet", "wifi")})
    return rows


def set_route_priority(name, order=None, explicit=None, minimum=0, pinned=()):
    rows = routes()
    if not any(row["name"] == name for row in rows):
        raise ValueError("Интерфейс больше не имеет маршрута по умолчанию.")
    bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)

    def nm(path, interface, method, variant):
        return bus.call_sync(NM, path, interface, method, variant, None,
                             Gio.DBusCallFlags.NONE, 7000, None)

    def applied(path):
        reply = nm(path, NM + ".Device", "GetAppliedConnection", GLib.Variant("(u)", (0,)))
        return reply.get_child_value(0), reply.get_child_value(1)

    def entries(variant):
        for i in range(variant.n_children()):
            entry = variant.get_child_value(i)
            yield entry.get_child_value(0).unpack(), entry.get_child_value(1)

    def reapply(path, settings, version):
        nm(path, NM + ".Device", "Reapply",
           GLib.Variant.new_tuple(settings, version, GLib.Variant("u", 0)))

    selected = next(row for row in rows if row["name"] == name)
    minima = {family: max(value, minimum) for family, value in (("4", 0), ("6", 1))
              if family in selected["metrics"]}
    if pinned:
        for family in minima:
            peer_metrics = [row["metrics"][family] for row in rows if row != selected
                            and row["name"] in pinned and family in row["metrics"]]
            floor = 0 if family == "4" else 1
            if name in pinned:
                minima[family] = selected["metrics"][family]
            elif peer_metrics:
                minima[family] = min(minima[family], min(peer_metrics) - 1)
            if minima[family] < floor or any(minima[family] >= metric for metric in peer_metrics):
                raise ValueError(f"Нельзя сменить приоритет IPv{family} без переподключения модема.")
    preferred_order = {}
    if explicit is not None:
        if not explicit or any(family not in minima or type(metric) is not int or
                               not minima[family] <= metric <= 2_147_483_647 for family, metric in explicit.items()):
            raise ValueError("Недопустимая метрика или отсутствует маршрут для этого семейства IP.")
        minima = {}
    if order:
        order = list(dict.fromkeys(order))
        for family in ("4", "6"):
            preferred_order[family] = [
                iface for iface in order if any(row["name"] == iface and family in row["metrics"] for row in rows)
            ]
    # A GSM Reapply can lose the bearer. Place the other uplinks on either
    # side of its current metric, preserving their entire drag order.
    ranks = {}
    for family, ifaces in preferred_order.items():
        anchors = [key for key in ifaces if key in pinned]
        floor = max(minimum, 0 if family == "4" else 1)
        if len(anchors) > 1:
            raise ValueError("Нельзя менять порядок двух закреплённых маршрутов.")
        if anchors:
            anchor = anchors[0]
            idx = ifaces.index(anchor)
            metric = next(row["metrics"][family] for row in rows if row["name"] == anchor)
            if idx and metric < floor + idx:
                floor = 0 if family == "4" else 1
            if idx and metric < floor + idx:
                raise ValueError("Недостаточно свободных метрик перед модемом.")
            step = min(10, (metric - floor) // idx) if idx else 10
            ranks[family] = {key: floor + step * i if i < idx else metric + 10 * (i - idx)
                             for i, key in enumerate(ifaces)}
        else:
            ranks[family] = {key: floor + 10 * i for i, key in enumerate(ifaces)}
    changes = []
    for row in [selected, *(row for row in rows if row != selected)]:
        # A drag or click submits only visible, editable interfaces. Never
        # lower the priority of a hidden VPN or an unmanaged route.
        if order and row["name"] not in order:
            if any(row["metrics"].get(family, math.inf) <= ranks[family][name]
                   for family in minima if name in ranks.get(family, {})):
                raise ValueError("Скрытый или недоступный маршрут имеет больший или равный приоритет.")
            continue
        if row["name"] in pinned:
            continue
        metrics = {family: (value if row == selected else value + 10)
                   for family, value in minima.items() if family in row["metrics"] and
                   (row == selected or row["metrics"][family] <= value)}
        if explicit is not None and row == selected:
            metrics = explicit
        if order:
            for family, ifaces in preferred_order.items():
                if row["name"] in ifaces:
                    metrics[family] = ranks[family][row["name"]]
        metrics = {k: v for k, v in metrics.items() if row["metrics"].get(k) != v}
        if not metrics:
            continue
        if any(metric > 2_147_483_647 for metric in metrics.values()):
            raise ValueError(f"Недопустимая метрика для {row['name']}.")
        path, = nm(NM_ROOT, NM, "GetDeviceByIpIface", GLib.Variant("(s)", (row["name"],))).unpack()
        original, version = applied(path)
        settings = {key: {field: value.get_variant() for field, value in entries(section)}
                    for key, section in entries(original)}
        for family, metric in metrics.items():
            if f"ipv{family}" not in settings:
                raise ValueError(f"NetworkManager не может изменить маршрут IPv{family} для {row['name']}.")
            settings[f"ipv{family}"]["route-metric"] = GLib.Variant("x", metric)
        configuration = GLib.Variant("a{sa{sv}}", settings)
        changes.append((path, original, version, configuration))

    def priority_error(result):
        preferred = next((row for row in result if row["name"] == name), {})
        peers = [row for row in result if row["name"] != name]
        if not all(family in preferred.get("metrics", {}) and
                   all(preferred["metrics"][family] < peer["metrics"].get(family, math.inf)
                       for peer in peers) for family in minima):
            return "NetworkManager не смог сделать этот маршрут единственным приоритетным."
        applied_metrics = {row["name"]: row["metrics"] for row in result}
        if explicit is not None and any(applied_metrics.get(name, {}).get(family) != metric
                                        for family, metric in explicit.items()):
            return "NetworkManager не применил запрошенную метрику."
        for family, ifaces in preferred_order.items():
            if any(applied_metrics.get(left, {}).get(family, math.inf) >=
                   applied_metrics.get(right, {}).get(family, -math.inf)
                   for left, right in zip(ifaces, ifaces[1:])):
                return "NetworkManager не смог сохранить порядок маршрутов."
        return None

    done = []
    try:
        for path, original, version, configuration in changes:
            reapply(path, configuration, version)
            done.append((path, original, configuration))
        deadline = monotonic() + 2
        while True:
            result = routes()
            error = priority_error(result)
            if not error:
                break
            if monotonic() >= deadline:
                raise ValueError(error)
            sleep(0.1)
    except (GLib.Error, ValueError, OSError) as error:
        failed = False
        for path, original, configuration in reversed(done):
            try:
                current, current_version = applied(path)
                if current.unpack() == configuration.unpack():
                    reapply(path, original, current_version)
                else:
                    failed = True
            except GLib.Error:
                failed = True
        if failed:
            raise ValueError("Маршруты изменились во время операции. Проверьте таблицу маршрутов.") from error
        raise
    return result


def ping(host):
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9.-]{0,252}", host):
        raise ValueError("Введите доменное имя или IPv4-адрес.")
    data = command("ping", "-n", "-c", "1", "-W", "2", "--", host, timeout=5, text=True)
    match = re.search(r"time[=<]([0-9.]+)\s*ms", data.stdout)
    if match:
        return {"ms": float(match[1]), "via": "icmp"}
    result = command("curl", "-q", "--silent", "--head", "--output", "/dev/null",
                     "--proto", "=https", "--connect-timeout", "3", "--max-time", "4",
                     "--write-out", "%{http_code} %{time_starttransfer}", "https://" + host,
                     timeout=5, text=True)
    status, _, elapsed = result.stdout.partition(" ")
    if not result.returncode and status.isdigit() and int(status) >= 100 and elapsed:
        return {"ms": round(float(elapsed) * 1000), "via": "https", "status": int(status)}
    return {"ms": None}


def speed_url(value):
    if value == "internetometer":
        return value
    if not isinstance(value, str) or len(value) > 2048 or any(c.isspace() or ord(c) < 32 for c in value):
        raise ValueError("Укажите HTTP(S)-адрес сервера спидтеста.")
    url = urlsplit(value)
    if url.scheme not in ("http", "https") or not url.hostname or url.username or url.password:
        raise ValueError("Укажите HTTP(S)-адрес сервера спидтеста.")
    return value


def internetometer_probes():
    try:
        reply = command("curl", "-q", "--silent", "--fail", "--proto", "=https", "--connect-timeout", "4",
                        "--max-time", "8", "--max-filesize", "250000", INTERNETOMETER, timeout=9)
        if not reply.returncode:
            parser = command("awk", "-f", str(RES / "speedtest-probes.awk"), input=reply.stdout)
            first, second = parser.stdout.decode().splitlines()
            return first or None, second or None
    except (TimeoutExpired, ValueError):
        pass
    return None, None


def speedtest(download_source=DOWNLOAD_DEFAULT, upload_endpoint=UPLOAD_DEFAULT):
    source, endpoint = speed_url(download_source), speed_url(upload_endpoint)
    down_url, up_url = source, endpoint
    if "internetometer" in (source, endpoint):
        down_probe, up_probe = internetometer_probes()
        if source == "internetometer":
            down_url = down_probe
        if endpoint == "internetometer":
            up_url = up_probe
    down = None
    if down_url:
        url = urlsplit(down_url)
        cloudflare = url.hostname == "speed.cloudflare.com" and url.path == "/__down"
        cdn_probe = source == "internetometer"
        if cloudflare:
            down_url = f"https://speed.cloudflare.com/__down?bytes={TRANSFER_CAP}"
        cap = 52_428_800 if cdn_probe else TRANSFER_CAP
        args = [] if cloudflare or cdn_probe else ["--range", f"0-{cap - 1}"]
        try:
            result = command("curl", "-q", "--silent", "--globoff", "--output", "/dev/null",
                             "--proto", "=http,https", "--connect-timeout", "5", "--max-time", "12",
                             "--write-out", "%{http_code} %{size_download} %{time_total}",
                             "--max-filesize", str(cap), *args, "--url", down_url, timeout=14, text=True)
            status, size, elapsed = result.stdout.split()
            if status in ("200", "206") and result.returncode in (0, 28) and int(size) and float(elapsed) > 0:
                down = round(int(size) * 8 / float(elapsed) / 1_000_000, 1)
        except (TimeoutExpired, ValueError):
            pass
    try:
        up = upload_speed(up_url) if up_url else None
    except TimeoutExpired:
        up = None
    # Service labels in LuCI refer to the download source; upload remains independent.
    service = "Internetometer" if source == "internetometer" else urlsplit(source).hostname
    return {"down": down, "up": up, "service": service}


def upload_speed(url):
    result = command("curl", "-q", "--silent", "--globoff", "--output", "/dev/null",
                     "--proto", "=http,https", "--connect-timeout", "5", "--max-time", "12",
                     "--header", "Expect:", "--data-binary", "@-",
                     "--write-out", "%{http_code} %{size_upload} %{speed_upload}",
                     "--url", url, input=bytes(UPLOAD_SIZE), timeout=14)
    try:
        status, size, rate = result.stdout.split()
        if not result.returncode and status.startswith(b"2") and int(size) == UPLOAD_SIZE:
            return round(float(rate) * 8 / 1_000_000, 1)
    except ValueError:
        pass
    return None


def ussd_3g_default(modem):
    return modem.get("transport") == "mm" and for_modem(modem).get("ussd") == "raw3g"


def mm_ussd(manager, modem, props, action, data):
    path = modem["id"].removeprefix("mm:")
    method = {"ussd.start": "Initiate", "ussd.reply": "Respond", "ussd.cancel": "Cancel"}[action]
    args = None
    if method != "Cancel":
        code = data["code"].strip()
        if not code or len(code) > 182 or any(ord(char) < 32 for char in code):
            raise ValueError("Введите USSD-запрос или ответ до 182 символов.")
        args = GLib.Variant("(s)", (code,))

    def _fresh_notif(events, drain):
        for attempt in range(10):
            drain()
            for changed in reversed(events):
                text = str(changed.get("NetworkNotification") or "").strip()
                if text:
                    return text
            if attempt < 9:
                sleep(0.02)
        return ""

    def _run_watched(retry):
        with manager.watch_properties(path, USSD) as (events, drain):
            try:
                reply = manager.call(path, USSD, method, args, timeout=45000)
            except GLib.Error as exc:
                if retry and method == "Initiate" and "WrongState" in exc.message:
                    return None
                if "Aborted" in exc.message or "terminated by network" in exc.message:
                    notif = _fresh_notif(events, drain)
                    if notif:
                        return {"text": notif, "reply": False}
                raise
        state, = manager.call(path, PROPS, "Get", GLib.Variant("(ss)", (USSD, "State")))
        return {"text": reply[0] if reply else "", "reply": state == 3}

    def request():
        if method == "Cancel":
            manager.call(path, USSD, method, None, timeout=45000)
            state, = manager.call(path, PROPS, "Get", GLib.Variant("(ss)", (USSD, "State")))
            return {"text": "", "reply": state == 3}
        # Never resend an accepted request when a later State read fails.
        result = _run_watched(True)
        if result is None:
            manager.call(path, USSD, "Cancel", None, timeout=8000)
            return _run_watched(False)
        return result

    # MMModemMode is a different bitmask from MMModemAccessTechnology.
    third = (1 << 2, 0)
    access = props.get("AccessTechnologies", 0)
    previous = tuple(props.get("CurrentModes", ()))
    via_3g = data["via_3g"] if "via_3g" in data else ussd_3g_default(modem)
    if (method != "Initiate" or not via_3g
            or not access & (LTE | NR) or access & (GSM | UMTS)
            or len(previous) != 2 or not previous[0] or previous == third
            or third not in props.get("SupportedModes", ())):
        return request()

    def check_target():
        current = manager.properties(path, MODEM)
        if any(current.get(k) != props.get(k) for k in ("PrimaryPort", "DeviceIdentifier", "Sim")):
            raise ValueError("Модем или SIM-карта сменились.")
        return current

    def set_mode(mode):
        manager.call(path, MODEM, "SetCurrentModes", GLib.Variant("((uu))", (mode,)), timeout=15000)

    def restore_mode():
        # A failed USSD can leave MM temporarily busy. Recheck the device
        # before retrying and never repeat the USSD itself.
        for attempt in range(2):
            try:
                check_target()
                set_mode(previous)
                return
            except GLib.Error:
                if attempt:
                    raise
                sleep(1)

    if props.get("State") not in (8, 11) or props.get("PrimaryPort") != modem.get("primary_port"):
        raise ValueError("Дождитесь регистрации модема в сети.")
    try:
        with paused_link(modem, connected=props["State"] == 11):
            check_target()
            try:
                set_mode(third)
                # Cold registration can take longer than 20 seconds. Check once
                # immediately and once more after the final wait (40 s total).
                for attempt in range(21):
                    if attempt:
                        sleep(2)
                    current = check_target()
                    if current.get("State") == 8 and current.get("AccessTechnologies", 0) & (GSM | UMTS):
                        break
                else:
                    raise ValueError("Нет регистрации в 3G. Запрос USSD не отправлен.")
                result = request()
                # Do not keep a temporary radio mode across an abandoned chat.
                if result["reply"]:
                    manager.call(path, USSD, "Cancel", timeout=8000)
                    result["reply"] = False
                return result
            finally:
                restore_mode()
    except NetworkError as error:
        raise ValueError(str(error)) from error


class Features:
    def __init__(self, provider, directory):
        self.provider = provider
        self.directory = Path(directory)
        self.outbox = Outbox(self.directory / "smsq")
        self.settings = {"collect": False, "services": ["github.com", "google.com", "yandex.ru"]}
        self.history = {}
        self.monthly = {}
        try:
            saved = json.loads((self.directory / "monthly.json").read_text())
            if isinstance(saved, dict):
                self.monthly = saved
        except (OSError, ValueError):
            pass
        self.gps_sources = {}
        self.gsv_retry = {}
        try:
            saved = json.loads((self.directory / "settings.json").read_text())
            self.set_settings(saved, save=False)
        except (OSError, ValueError, TypeError):
            pass
        try:
            history = json.loads((self.directory / "stats.json").read_text())
            if isinstance(history, dict):
                self.history = history
        except (OSError, ValueError):
            pass

    def save(self, filename, contents):
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        target = self.directory / filename
        with NamedTemporaryFile(mode="w", dir=self.directory, delete=False) as file:
            temporary = Path(file.name)
            try:
                json.dump(contents, file, allow_nan=False)
                file.flush()
                temporary.replace(target)
            finally:
                temporary.unlink(missing_ok=True)

    def set_settings(self, data, save=True):
        services = data.get("services")
        if not isinstance(services, list) or len(services) > 8 or any(
                not isinstance(host, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9.-]{0,252}", host)
                for host in services):
            raise ValueError("Допустимо до восьми доменов или IPv4-адресов.")
        settings = {"collect": data.get("collect") is True,
                    "services": list(dict.fromkeys(host.lower() for host in services))}
        if save:
            self.save("settings.json", settings)
        self.settings = settings
        return settings

    def record(self, modems):
        if not self.settings["collect"]:
            return
        minute = int(time()) // 60 * 60
        changed = traffic_changed = False
        for modem in modems:
            key = modem["statistics_id"]
            rows = self.history.setdefault(key, [])
            if rows and rows[-1]["at"] >= minute:
                continue
            connection = modem.get("connection", {})
            row = {"at": minute, "signal": modem.get("signal"),
                   "rx": connection.get("rx_bytes"), "tx": connection.get("tx_bytes")}
            raw = dict(modem.get("luci") or {})
            raw.update({k:v for k,v in ((modem.get("metrics") or {}).get("values") or {}).items() if v is not None})
            identity = (modem.get("details") or {}).get("identity") or {}
            icc = str(identity.get("iccid") or raw.get("iccid") or "")
            if re.fullmatch(r"[0-9]{15,22}", icc):
                row["sim"] = "sim-" + sha256(icc.encode()).hexdigest()[:20]
            for metric in ("rsrp", "s1rsrp", "s2rsrp", "s3rsrp", "s4rsrp"):
                value = raw.get(metric)
                if value is None and metric == "rsrp":
                    value = ((modem.get("details") or {}).get("cell") or {}).get("rsrp")
                if re.fullmatch(r"-[0-9]+(?:[.][0-9]+)?", str(value)) and -140 <= float(value) <= -30:
                    row[metric] = float(value)
            if rows and rows[-1].get("sim") == row.get("sim") and 0 < minute - rows[-1]["at"] <= 600:
                previous = rows[-1]
                if all(isinstance(r.get(k), int) and r[k] >= 0 for r in (previous, row) for k in ("rx", "tx")):
                    rx, tx = (row[k] - previous[k] for k in ("rx", "tx"))
                    if min(rx, tx) >= 0:
                        row["rate"] = (rx + tx) // (minute - previous["at"])
                        if row.get("sim") and rx + tx:
                            date = datetime.fromtimestamp(minute)
                            name = row["sim"] + "|" + date.strftime("%Y-%m")
                            total = self.monthly.setdefault(name, {"rx": 0, "tx": 0, "days": {}})
                            traffic_changed = True
                            total["rx"] += rx
                            total["tx"] += tx
                            day = str(date.day)
                            total["days"][day] = total["days"].get(day, 0) + rx + tx
            rows.append(row)
            del rows[:-1440]
            changed = True
        if changed:
            if len(self.history) > 16:
                oldest = sorted(self.history, key=lambda key: self.history[key][-1]["at"], reverse=True)
                self.history = {key: self.history[key] for key in oldest[:16]}
            self.save("stats.json", self.history)
            if traffic_changed:
                self.save("monthly.json", self.monthly)

    def managed(self, modem_id):
        manager = self.provider.modemmanager
        path = modem_id.removeprefix("mm:")
        objects = manager.objects()
        item = objects.get(path, {})
        if MODEM not in item:
            raise ValueError("Модем отключён.")
        return manager, path, item, objects

    def dispatch(self, action, data, modem):
        if action == "settings.get":
            return self.settings
        if action == "settings.save":
            return self.set_settings(data)
        if action == "routes.list":
            return routes()
        if action == "routes.prefer":
            return set_route_priority(data["name"], data.get("order"), data.get("metrics"), pinned=data.get("pinned", ()))
        if action == "service.ping":
            return ping(data["host"])
        if action == "service.speed":
            return speedtest(data.get("download", DOWNLOAD_DEFAULT), data.get("upload", UPLOAD_DEFAULT))
        if not modem:
            raise ValueError("Выберите подключённый модем.")
        if action == "stats.get":
            return self.history.get(modem["statistics_id"], [])
        if action in ("radio.restart", "modem.restart") and modem["transport"] == "mm":
            return self.mm_action(modem, action, data)
        capability = {"gps.get": "gps", "gps.stop": "gps", "sms.list": "sms_read",
                      "sms.send": "sms_write", "sms.delete": "sms_write",
                      "ussd.start": "ussd", "ussd.reply": "ussd", "ussd.cancel": "ussd",
                      "at.send": "at"}.get(action)
        if capability not in modem.get("capabilities", []):
            raise ValueError("Операция недоступна на выбранном модеме.")
        modem_id = modem["id"]
        if modem["transport"] == "adb":
            _, port, transport = modem_id.split(":")
            device = self.provider.android.get((port, transport))
            if not device:
                raise ValueError("Телефон отключён.")
            return self.android_action(device, action, data)
        return self.mm_action(modem, action, data)

    def android_action(self, device, action, data):
        if action == "gps.stop":
            return {}
        if action == "gps.get":
            seconds = 10 if data.get("warm") else 45
            cancel = data.get("cancel")
            deadline = monotonic() + seconds + 10
            with (RES / "android-cells.dex").open("rb") as probe:
                with Popen([*device.adb, "shell", "-T", DEX_COMMAND + f"gnss {seconds}"],
                           stdin=probe, stdout=PIPE, stderr=PIPE) as process:
                    try:
                        while monotonic() < deadline and not (cancel and cancel.is_set()):
                            try:
                                stdout, _ = process.communicate(timeout=0.4)
                            except TimeoutExpired:
                                continue
                            if process.returncode:
                                raise ValueError("Не удалось получить ответ GPS через ADB.")
                            return android_fix(json.loads(stdout))
                    finally:
                        if process.poll() is None:
                            process.kill()
            return {}
        messages = []
        projection = "_id:sub_id:type:read:seen:date:hex(address) AS address_hex:hex(body) AS body_hex"
        for kind in (1, 2):
            result = command(*device.adb, "shell",
                             f"content query --uri content://sms --projection '{projection}' "
                             f"--where 'type={kind}'; printf '__5GM_SMS_END__\\n'", timeout=8)
            result.check_returncode()
            parsed = command("awk", "-f", str(RES / "android-sms.awk"), input=result.stdout)
            if parsed.returncode:
                raise ValueError("Android не разрешил чтение SMS.")
            messages.extend({"id": str(row["index"]), "number": row["sender"], "text": row["content"],
                             "time": row["timestamp"], "outgoing": kind == 2,
                             "unseen": not row["android_seen"] and not row["android_read"]}
                            for row in json.loads(parsed.stdout)["msg"])
        return sorted(messages, key=lambda row: row["time"], reverse=True)

    def mm_action(self, modem, action, data):
        manager, path, item, objects = self.managed(modem["id"])
        call = manager.call
        if action == "modem.restart":
            call(path, MODEM, "Reset", timeout=35000)
            return {"success": True}
        if action == "radio.restart":
            # Use the modem owner's D-Bus methods. Never toggle the host WWAN switch.
            if item[MODEM].get("State", 0) < 6:
                raise ValueError("Радиомодуль ещё не готов.")
            call(path, MODEM, "Enable", GLib.Variant("(b)", (False,)), timeout=35000)
            call(path, MODEM, "Enable", GLib.Variant("(b)", (True,)), timeout=35000)
            return {"success": True}
        if action == "at.send":
            cmd = data["command"].strip()
            if not re.fullmatch(r"AT[ -~]{0,510}", cmd, re.IGNORECASE):
                raise ValueError("Введите одну AT-команду.")
            port = reserved_port(item[MODEM])
            if port:
                try:
                    with exclusive_port(*port, wait=3.5) as fd:
                        return {"text": exchange(fd, cmd, 10, manual=True) or "OK"}
                except (OSError, NetworkError) as error:
                    raise ValueError(str(error)) from error
            try:
                result, = call(path, MODEM, "Command", GLib.Variant("(su)", (cmd, 10)), timeout=12000)
            except GLib.Error as error:
                if "debug" in error.message.lower():
                    raise ValueError("ModemManager разрешает AT-команды только в режиме отладки.") from error
                raise
            return {"text": result}
        if action.startswith("ussd."):
            return mm_ussd(manager, modem, item[MODEM], action, data)
        if action.startswith("gps."):
            return self.mm_gps(manager, path, item, action, modem)
        messages = item.get(MESSAGING, {}).get("Messages", [])
        if action == "sms.list":
            rows = [{"id": message, "number": sms.get("Number") or "?",
                     "text": sms["Text"], "time": sms.get("Timestamp") or "",
                     "outgoing": sms.get("State") in (4, 5) or sms.get("PduType") in (2, 33, 34)}
                    for message, sms in manager.messages(objects, item)]
            return sorted(rows, key=lambda row: row["time"], reverse=True)
        if action == "sms.delete":
            if data["id"] not in messages:
                raise ValueError("Сообщение отсутствует в списке этого модема.")
            call(path, MESSAGING, "Delete", GLib.Variant("(o)", (data["id"],)))
            return {}
        return self.outbox.send(manager, modem, objects, data["number"].strip(), data["text"])

    def mm_gps_setup(self, manager, path, item, action):
        """Preserve cell location and settings owned by other location clients."""
        props = item.get(LOCATION, {})
        enabled = props.get("Enabled", 0)
        signals = props.get("SignalsLocation", False)
        old = self.gps_sources.get(path)
        if action == "gps.stop":
            self.gsv_retry.pop(path, None)
            if old and enabled == old[1] and signals == old[2]:
                manager.call(path, LOCATION, "Setup", GLib.Variant("(ub)", (old[0], old[2])))
            self.gps_sources.pop(path, None)
            return
        source = props.get("Capabilities", 0) & (GPS_RAW | GPS_NMEA)
        if not source:
            raise ValueError("Модем не отдаёт спутниковые координаты.")
        if action in ("on", "off"):
            # An explicit receiver switch survives the Web session and process.
            target = enabled | source if action == "on" else enabled & ~(GPS_RAW | GPS_NMEA)
        elif action == "gps.get":
            if enabled & (GPS_RAW | GPS_NMEA):
                return
            target = enabled | (GPS_RAW if source & GPS_RAW else GPS_NMEA)
        else:
            raise ValueError("Unknown GNSS operation")
        if target != enabled:
            manager.call(path, LOCATION, "Setup", GLib.Variant("(ub)", (target, signals)))
        if action == "gps.get":
            self.gps_sources[path] = (enabled, target, signals)
        else:
            self.gps_sources.pop(path, None)
            self.gsv_retry.pop(path, None)
            if action == "on":
                try:
                    manager.call(path, LOCATION, "SetGpsRefreshRate", GLib.Variant("(u)", (2,)))
                except GLib.Error:
                    pass  # Optional on older ModemManager versions.

    def mm_locations(self, manager, path, modem):
        locations, = manager.call(path, LOCATION, "GetLocation")
        # Some LOC firmware reports valid NMEA but omits GSV by default.
        nmea = locations.get(GPS_NMEA) or ""
        if ("GSV," not in nmea and re.search(r"^\$G[A-Z]{4},", nmea, re.M)
                and modem and mm_wwan_qmi(modem, "mm_gsv")
                and monotonic() >= self.gsv_retry.get(path, 0)):
            result = proxy_nas(modem["primary_port"], "--loc-set-nmea-types=gga|rmc|gsa|gsv|vtg", require="qmi")
            self.gsv_retry[path] = monotonic() + 60 if result is None else math.inf
        return locations

    def mm_gps(self, manager, path, item, action, modem=None):
        self.mm_gps_setup(manager, path, item, action)
        if action == "gps.stop":
            return {}
        locations = self.mm_locations(manager, path, modem)
        return mm_fix(locations.get(GPS_RAW), locations.get(GPS_NMEA))

    def close(self):
        manager = self.provider.modemmanager
        for path in list(self.gps_sources):
            try:
                objects = manager.objects()
                self.mm_gps(manager, path, objects.get(path, {}), "gps.stop")
            except GLib.Error:
                pass


def mm_fix(raw, nmea):
    """Local MM and the USB peer use the same NMEA rules as the router."""
    fix = valid_fix(raw or {})
    if not nmea:
        return fix
    result = command("sh", str(RES / "gps.sh"), "parse-nmea", input=nmea, text=True)
    values = dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)
    if values.get("fix") == "0":
        # A fresh loss of fix overrides coordinates retained by ModemManager.
        fix = {}
    elif values.get("fix") in ("2", "3"):
        parsed = valid_fix(values)
        if parsed:
            fix = {**({"alt": fix["alt"]} if "alt" in fix else {}), **parsed}
    for key, name in (("sats", "used"), ("inview", "inview")):
        if values.get(key, "").isdecimal():
            fix[name] = int(values[key])
    if values.get("fix") == "0" and ("used" in fix or "inview" in fix):
        fix["used"] = 0
    if "lat" in fix and values.get("utc", "").endswith("Z"):
        try:
            fix["at"] = int(datetime.fromisoformat(values["utc"][:-1] + "+00:00").timestamp() * 1000)
        except (OverflowError, OSError, ValueError):
            pass
    return fix


def valid_fix(raw):
    try:
        lat = float(raw.get("latitude", raw.get("lat")))
        lon = float(raw.get("longitude", raw.get("lon")))
    except (ValueError, TypeError):
        return {}
    if not (-90 <= lat <= 90 and -180 <= lon <= 180) or (lat == lon == 0):
        return {}
    result = {"lat": lat, "lon": lon}
    for key, names in {"alt": ("msl_alt", "altitude", "alt"), "accuracy": ("accuracy_m",),
                       "used": ("used", "sats"), "inview": ("inview",), "at": ("time_ms",),
                       "course": ("course", "bearing"), "speed": ("speed",), "hdop": ("hdop",)}.items():
        for name in names:
            try:
                value = float(raw.get(name))
            except (ValueError, TypeError):
                continue
            if math.isfinite(value):
                result[key] = value
                break
    return result


def android_fix(data):
    if data.get("error"):
        raise ValueError("Android не разрешил запрос спутниковых координат.")
    fix = data.get("fix") or {}
    if not valid_fix(fix):
        last = data.get("last") or {}
        age = last.get("age_s")
        fix = last if isinstance(age, (int, float)) and 0 <= age <= 30 else {}
    result = valid_fix(fix)
    for key in ("used", "inview"):
        value = data.get(key)
        if isinstance(value, int) and value >= 0:
            result[key] = value
    if data.get("enabled") is False or data.get("gps_enabled") is False:
        result["location_off"] = True
    if "lat" in result:
        for source, target, scale in (("speed_ms", "speed", 3.6), ("bearing", "course", 1)):
            value = fix.get(source)
            if isinstance(value, (int, float)) and math.isfinite(value):
                result[target] = value * scale
    return result
