"""One authenticated AI OpenStick peer, optionally with a local radio service."""

from base64 import b64encode
from diagnostics import diagnostic
from collections import Counter, deque
from datetime import datetime, timezone
from hashlib import sha256
from http.client import HTTPConnection, HTTPException
from http.cookies import SimpleCookie
from ipaddress import ip_address
import json
from pathlib import Path
import re
import ssl
import sys
from threading import RLock
from time import monotonic, sleep, time

from web_net import ipv4, usb_socket, PRODUCT, USB_ID
from radio_common import SENSOR_NAMES, csq_from_rssi, lte_fields, sim_fields, attach_position, position_sample, SUMMARY_FIELDS
from uplink_health import LinkHistory, uplinks
import openstick_radio

MODES = {"auto": ("1", "Auto"), "2g": ("8", "2G"), "3g": ("2", "3G"), "4g": ("4", "4G")}
TECH = {"gsm": "GSM", "gprs": "GPRS", "edge": "EDGE", "umts": "WCDMA", "hspa": "HSPA",
        "lte": "LTE", "2g": "GSM", "3g": "WCDMA", "4g": "LTE",
        "5g": "5G", "5g | 4g": "5G NSA", "5g nsa": "5G NSA", "5g sa": "5G SA"}
NAME = "AI OpenStick"
PATH = "openstick"
PEER_AT = "/dev/5gmodem/" + PATH
MODEM = dict(path=PATH, model=NAME, backend="router", proto="dhcp", kind="tether",
             tether="router", product=PRODUCT, vidpid=USB_ID)
CONFIG = {
    "main": {".type": "5gmodem", "active_modem": PATH, "show_ttl": "0", "show_history": "1",
             "show_stats": "1", "widget_status": "0", "widget_netpri": "1", "widget_services": "0",
             "widget_speedtest": "0"},
    "sms": {".type": "sms", "storage": "ME", "mergesms": "1", "archive": "0"},
    "m_" + PATH: {".type": "modem", **MODEM},
}
for index, (key, section) in enumerate(CONFIG.items()):
    section.update({".name": key, ".index": index})


class Expired(Exception):
    """The panel requires a new interactive login."""


DISPLAY_FIELDS = frozenset("""
signal csq rssi rsrp rsrq sinr rscp ecio pci earfcn pband pmimo pmod pulbw pulmimo pulmod bandwidth ulcc rxdiv
antports mtherm mtemp temps battery battery_charging txpower pathloss bs_distance cqi ri uecat
maxdl maxul ambrdl ambrul qci volte enbid cid_dec cid_hex tac_dec tac_hex tac_h tac_d lac_dec
lac_hex conn_time conn_time_sec registration registration_cs state simslot roaming mode
operator_mcc operator_mnc home_mcc home_mnc firmware conn_time_since tx_idle gps_radio_limit
sim_state waiting_sim
""".split())


def measurements(row):
    return {k: v for k, v in row.items() if isinstance(v, (str, int, float))
            and (k in DISPLAY_FIELDS or re.fullmatch(r"s[1-8](band|pci|earfcn|mimo|mod|ulbw|ulmimo|ulmod|antports|state|rsrp|rsrq|sinr|rssi|bw)", k))}


class Panel:
    def __init__(self, address, interface=None, *, certificate=None, lan=False):
        self.lan = lan
        self.address, self.interface = address, interface
        self.tls = None
        if certificate:
            if not interface:
                raise ValueError('USB interface required')
            self.tls = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            if isinstance(certificate, str) and certificate.startswith('-----BEGIN CERTIFICATE-----'):
                self.tls.load_verify_locations(cadata=certificate)
            else:
                self.tls.load_verify_locations(cafile=str(certificate))
        self.cookie = self.csrf = ""
        self.device = self.peer_id()

    def peer_id(self):
        if self.lan:
            from web_net import lan_interface
            name, number = lan_interface(self.address)
            if not self.tls or self.interface != name:
                raise Expired()
            return number
        if self.interface and sys.platform == "win32":
            from windows_backend import link
            return link(self.interface)["device"]
        if self.interface:
            return (Path("/sys/class/net") / self.interface / "device/../devnum").read_text().strip()
        return None

    def request(self, endpoint, data=None):
        # The target is fixed at startup. Never use an HTTP proxy or follow redirects.
        if self.device != self.peer_id():
            raise Expired()
        peer = self.address
        if not self.interface and str(ipv4("usb0").ip) != peer:
            raise OSError("USB address changed")
        client = HTTPConnection(peer, timeout=52 if endpoint == "ussd" else 26,
                                source_address=None if self.interface else (peer, 0))
        origin = "http://" + self.address
        headers = {"Host": self.address, "Accept": "application/json"}
        if self.tls:
            headers["Host"] += ":9443"
            origin = "https://" + headers["Host"]
        if self.cookie:
            headers.update({"Cookie": self.cookie, "X-CSRF-Token": self.csrf})
            if self.tls and data is not None:
                # uhttpd does not forward custom headers to CGI.
                data = dict(data, _csrf=self.csrf)
        if data is not None:
            headers.update({"Origin": origin, "Referer": origin + "/", "Content-Type": "application/json"})
        try:
            if self.tls:
                # Connect only on the selected USB link, then authenticate the
                # peer with the provisioned certificate before sending a login.
                client.auto_open = False
                raw = usb_socket(self.interface, peer, client.timeout, 9443)
                try:
                    client.sock = self.tls.wrap_socket(raw, server_hostname=peer)
                except Exception:
                    raw.close()
                    raise
            elif self.interface:
                client.sock = usb_socket(self.interface, peer, client.timeout)
            client.request("GET" if data is None else "POST", "/api/" + endpoint,
                           None if data is None else json.dumps(data).encode(), headers)
            reply = client.getresponse()
            if reply.status == 401:
                raise Expired()
            if not 200 <= reply.status < 300:
                raise ValueError("AI OpenStick отклонил запрос (HTTP %d)" % reply.status)
            body = reply.read(524289)
            if len(body) > 524288:
                raise ValueError("Слишком большой ответ AI OpenStick")
            value = json.loads(body) if body else {}
            if endpoint == "login":
                cookie = SimpleCookie(reply.getheader("Set-Cookie", "")).get("openstick_session")
                if not cookie or not isinstance(value, dict) or not value.get("csrf"):
                    raise Expired()
                self.cookie = "openstick_session=" + cookie.coded_value
                self.csrf = value["csrf"]
            return value
        except HTTPException as error:
            raise OSError("Нет ответа AI OpenStick") from error
        finally:
            client.close()


def thermal(rows):
    sensors = {}
    names = {name: key for key, name in SENSOR_NAMES.items()}
    names.update({"Модем": "modem", "Графика": "gpu"})
    for item in rows:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name"))
        key = names.get(name)
        if not key and re.fullmatch(r"(Ядра|CPU cores) (0[-–]1|2[-–]3)", name):
            key = "cpu"
        t = item.get("celsius")
        if key and type(t) in (float, int) and -50 <= t <= 150:
            sensors[key] = max(t, sensors.get(key, -50))
    return sensors


def link_info(interface):
    """Only read the LTE service's published counters and the data interface."""
    try:
        if interface:
            return {}  # The host USB subnet is not the mobile bearer.
        state = json.loads(Path("/run/openstick-lte/status.json").read_bytes())
        if not state.get("connected") or abs(time() - state["sampledAt"] / 1000) > 60:
            return {}
        link = {key: state[key] for key in ("rx", "tx") if type(state.get(key)) is int}
        try:
            link["ipaddr"] = str(ipv4("wwan0").ip)
        except OSError:
            pass
        return link
    except (OSError, KeyError, TypeError, ValueError):
        return {}


def mobile_route():
    try:
        for line in Path('/proc/net/route').read_text().splitlines()[1:]:
            fields = line.split()
            if fields[:2] == ['wwan0', '00000000'] and int(fields[3], 16) & 1:
                return int(fields[6])
    except (OSError, ValueError, IndexError):
        pass
    return None


def peer_radio(data):
    """Translate only fields advertised by the extended USB API."""
    m = data["modem"]
    q = data.get("qmi")
    row = {}
    if isinstance(q, dict) and q:
        row.update(lte_fields(q))
        row["radio_metrics"] = True
        for key in ("rssi", "rsrp", "rsrq", "sinr", "rscp", "ecio", "pci", "earfcn", "enbid", "bs_distance"):
            if type(q.get(key)) in (int, float) and -10000 <= q[key] <= 2**36:
                row[key] = str(q[key])
        if type(q.get("csq")) is int and 0 <= q["csq"] <= 31:
            row["csq"] = str(q["csq"])
        elif "rssi" in row and -150 <= q["rssi"] < 0:
            row["csq"] = str(csq_from_rssi(q["rssi"]))
        if q.get("rxdiv") in ("off", "2rx", "4rx", "noant"):
            row["rxdiv"] = q["rxdiv"]
        for key in ("maxdl", "maxul", "cqi", "ri"):
            if type(q.get(key)) in (int, float) and 0 <= q[key] < 100000:
                row[key] = str(q[key])
        for key in ("cid", "tac", "lac"):
            if type(q.get(key)) is int and 0 <= q[key] < 2**36:
                row[key + "_dec"] = str(q[key])
                row[key + "_hex"] = format(q[key], "X")
        if isinstance(q.get("band"), str) and q["band"] not in ("", "-"):
            row["pband"] = q["band"]
        if isinstance(q.get("neighbors"), list):
            row["neighbors"] = [
                {**{k: str(c[k]) for k in ("rat", "band", "pci", "earfcn", "rsrp", "rsrq", "rssi")
                    if type(c.get(k)) in (str, int, float)}, "serving": int(c.get("serving") in (True, 1, "1"))}
                for c in q["neighbors"] if isinstance(c, dict)]
    for source, key in (("operator_code", "operator"), ("home_code", "home")):
        code = m.get(source)
        if isinstance(code, str) and re.fullmatch("[0-9]{5,6}", code):
            row.update({key + "_mcc": code[:3], key + "_mnc": code[3:]})
    for source, key in (("model", "modem"), ("home_operator", "home_operator"),
                        ("sim_state", "sim_state"), ("firmware", "firmware")):
        if isinstance(m.get(source), str) and m[source]:
            row[key] = m[source]
    if row.get("sim_state") == "absent":
        row.update(waiting_sim=True, registration="SIM not inserted", operator_name="-")
    radio = dict(metrics=row, gps=m.get("gps_supported") is True)
    available, selected = m.get("supported_bands"), m.get("current_bands")
    if not all(isinstance(group, list) and group and all(isinstance(x, str) and x
               and x != "unknown" for x in group) for group in (available, selected)):
        return radio
    if ("any" in available or (selected != ["any"] and not set(selected) <= set(available))
            or any(b.startswith(("utran-", "eutran-")) and not re.fullmatch("e?utran-[1-9][0-9]{0,2}", b)
                   for b in available)):
        return radio
    # profile_bands is included in the desktop build only. A stock panel
    # without these fields still works on the smaller on-stick image.
    from profile_bands import band_view
    state = dict(available=available, selected=selected, current="", modes=[])
    view = band_view(state)
    bands = {}
    for suffix in ("", "3g"):
        if view.get("supported" + suffix):
            if not view.get("enabled" + suffix):
                return radio
            for key in ("supported" + suffix, "enabled" + suffix):
                bands[key] = view[key]
    if bands:
        radio.update(bands=bands, state=state)
    return radio


def peer_link(bearer):
    if not isinstance(bearer, dict) or bearer.get("connected") is not True:
        return {}
    link = {}
    for key, name in (("rx_bytes", "rx"), ("tx_bytes", "tx"), ("duration", "seconds")):
        if type(bearer.get(key)) is int and bearer[key] >= 0:
            link[name] = bearer[key]
    for key, version in (("ipv4", 4), ("ipv6", 6)):
        if isinstance(bearer.get(key), str):
            try:
                address = ip_address(bearer[key].split("/")[0])
            except ValueError:
                continue
            if address.version == version and not (address.is_loopback or address.is_link_local or address.is_unspecified):
                link["ipaddr" if version == 4 else "ipaddr6"] = str(address)
    for key, name in (("apn", "iface_apn"), ("ip_type", "iface_pdptype")):
        if isinstance(bearer.get(key), str) and bearer[key]:
            link[name] = bearer[key]
    return link


class OpenStick:
    def __init__(self, panel, local_radio=False):
        self.panel = panel
        self.data = {}
        self.local_radio = local_radio
        self.lock = RLock()
        self.status_at = self.messages_at = None
        self.position = None
        self.connected_at = self.last_ip = None
        self.history = deque(maxlen=1440)
        self.links = LinkHistory()
        self.radio = {}
        self.seen = set()
        self.ids = {}
        self.first_list = True
        self.delete_job = {"state": "none"}
        self.ussd = {"status": "idle"}

    def status(self, force=False):
        if force or self.status_at is None or monotonic() - self.status_at >= 3:
            data = self.panel.request("status")
            modem = data["modem"]
            if type(modem.get("present")) is not bool:
                raise ValueError("Не удалось прочитать состояние модема")
            if not modem["present"]:
                self.position = None
            self.data = data
            self.sensors = thermal(data.get("temperatures", []))
            self.radio = {}
            if modem["present"] and self.local_radio:
                try:
                    self.radio = openstick_radio.request()
                except (ValueError, OSError):
                    pass
            elif modem["present"] and self.panel.interface:
                self.radio = peer_radio(data)
            self.status_at = monotonic()
            self.link = {}
            if modem["present"] and modem.get("connected"):
                self.link = (peer_link(data.get("bearer")) if self.panel.interface else link_info(None))
                if self.connected_at is None or self.last_ip != self.link.get("ipaddr"):
                    self.last_ip = self.link.get("ipaddr")
                    self.connected_at = self.status_at
            else:
                self.connected_at = None
            if not self.panel.interface:
                self.links.sample([{'connection': {'interface': 'wwan0'}}])
            if not self.history or time() - self.history[-1][0] >= 10:
                percent = self.radio.get('metrics', {}).get('signal')
                self.history.append((int(time()), int(percent) if percent else modem.get("signal"),
                                     self.sensors.get("modem"), self.link))
        return self.data["modem"]

    def snapshot(self):
        try:
            m = self.status()
        except (ValueError, KeyError, OSError):
            self.connected_at = self.status_at = None
            return {"path": PATH, "onbus": "0", "error": "unavailable"}
        return self._reading(m)

    def overview(self, selected=None, detail=None, extra=None):
        """Use only the last status published in this session."""
        with self.lock:
            now = monotonic()
            modem = self.data.get("modem", {})
            if not modem.get("present"):
                return []
            if self.status_at is None or not 0 <= now - self.status_at < 30:
                return [dict(path=PATH, modem=NAME)]
            data = self._reading(modem)
            row = {key: data[key] for key in ("path", "modem", "operator_name", "mode", "rsrp",
                                               "sinr", "registration", "iface") if key in data}
            row.update(age=round(now - self.status_at), data_connected=bool(modem.get("connected")))
            fields = SUMMARY_FIELDS if extra == "second" and selected != PATH else ("rsrq", "pband")
            row.update({k: data[k] for k in fields if k in data})
            if selected == PATH and detail in ("map", "status"):
                attach_position(row, self.position, now, detail)
            row["watch"] = self.links.overview(self.links.snapshot(), row.get("iface"), now)
            return [row]

    def _reading(self, m):
        if not m["present"]:
            return {"path": PATH, "onbus": "0", "error": "no_modem"}
        tech = str(m.get("technology", "")).lower()
        registered = (m.get("connected") or m.get("registration") in ("home", "roaming")
                      or m.get("state") in ("connected", "registered"))
        signal = m.get("signal")
        result = dict(backend="router", openstick=True, tether="router", tether_state="ready",
                      modem=NAME, vidpid=USB_ID, protocol="rndis", iface_proto="dhcp", onbus="1",
                      path=PATH, gateway=self.panel.address, operator_name=m.get("operator") or "-",
                      signal=str(int(signal)) if type(signal) in (float, int) and 0 <= signal <= 100 else "-",
                      mode=TECH.get(tech, "-"), hl_modes="1" if m.get("available") else "0",
                      registration="5" if m.get("registration") == "roaming" else "1" if registered else "0",
                      ipaddr=self.link.get("ipaddr", "-"), conn_time="-", internet=m.get("internet"),
                      ts=int(time() - (monotonic() - self.status_at)))
        if self.connected_at is not None:
            seconds = self.link.get("seconds", int(self.status_at - self.connected_at))
            result.update(conn_time=str(seconds), conn_time_sec=seconds)
            for key in ("ipaddr6", "iface_apn", "iface_pdptype"):
                if key in self.link:
                    result[key] = self.link[key]
            for key in ("rx", "tx"):
                result[key] = f"{self.link[key]} B" if key in self.link else "-"
        if "modem" in self.sensors:
            result["mtemp"] = f"{self.sensors['modem']:g} &deg;C"
            result["temps"] = " ".join(f"{key}={value:g}" for key, value in self.sensors.items())
        if not self.panel.interface:
            result.update(protocol="qmi", iface_proto="qmi", iface="wwan0")
        metrics = self.radio.get('metrics', {})
        result.update(metrics)
        result['radio_restart'] = bool(self.local_radio and self.radio.get('at'))
        if self.radio.get("bands"):
            result["hl_modes"] = "1"
        if self.panel.interface and result["mode"] != "-" and metrics.get("pband"):
            result["mode"] += " | " + metrics["pband"]
        elif metrics.get('mode'):
            result['radio_metrics'] = True
            if metrics.get('pband') not in (None, '-'):
                result['mode'] += ' ' + metrics['pband']
        return sim_fields(result, m, m.get("sim_state"))

    def set_peer_bands(self, changes):
        from profile_bands import selection
        if changes.keys() - {"lte", "3g"} or not self.radio.get("state"):
            raise ValueError("Управление диапазонами недоступно")
        before = self.radio["state"]
        desired = selection(before, [key + "=" + value for key, value in changes.items()])

        def actual(state):
            return set(state["available"] if state["selected"] == ["any"] else state["selected"])

        if actual(before) == set(desired):
            return
        # Send both supported groups, preserving the other technology.
        # A lost acknowledgement must never cause a second write.
        mask = {}
        for key, prefix in (("lte", "eutran-"), ("3g", "utran-")):
            numbers = sorted(int(b[len(prefix):]) for b in desired if re.fullmatch(prefix + "[1-9][0-9]{0,2}", b))
            if numbers:
                mask[key] = " ".join(map(str, numbers))
        self.status_at = None
        # A paired 5gmodem server preserves the untouched RAT on the
        # device under its own lock. Legacy panels require the full mask.
        self.panel.request("bands", changes if self.data["modem"].get("partial_bands") is True else mask)
        for retry in (False, True):
            if retry:
                sleep(1)
            self.status(True)
            if self.radio.get("state") and actual(self.radio["state"]) == set(desired):
                return
        raise ValueError("Модем не подтвердил диапазоны")

    def peer_gps(self, action):
        from features import mm_fix
        self.status()
        if not self.radio.get("gps"):
            return {"supported": 0}
        if action == "caps":
            return {"supported": 1}
        if action in ("on", "off"):
            reply = self.panel.request("gps", {"action": action})
            if reply.get("enabled") is not (action == "on"):
                raise ValueError("Модем не подтвердил состояние GPS")
            return dict(ok=1, supported=1, state=action, fix=0)
        if action != "status":
            raise ValueError("Недоступная операция GPS")
        data = self.panel.request("gps")
        if not data.get("supported"):
            return {"supported": 0}
        active = data.get("enabled") is True
        row = dict(supported=1, state="on" if active else "off", source="mm", ts=int(time()), age=0, fix=0)
        if active:
            gps = data.get("location", {}).get("modem", {}).get("location", {}).get("gps", {})
            lines = gps.get("nmea", [])
            nmea = "\n".join(s for s in lines if isinstance(s, str)) if isinstance(lines, list) else ""
            fix = mm_fix(gps, nmea)
            row.update(fix, sats=fix.get("used"))
            if "lat" in fix:
                row["fix"] = 3 if "alt" in fix else 2
                if "at" in fix:
                    row.update(utcms=fix["at"], utc=datetime.fromtimestamp(fix["at"] / 1000, timezone.utc).isoformat())
        return row

    def bands(self, action, args):
        if action == "mgmtjson":
            return {"source": "vendor", "bands": self.bands("json", [])}
        if action == "mtk-package-needed":
            return "0"
        if action == "setall":
            changes = {}
            for item in args:
                key, sep, values = item.partition('=')
                if key == 'for' and values == PATH:
                    continue
                if not sep or key not in ('lte', '3g', '2g') or key in changes:
                    raise ValueError("Неверный список диапазонов")
                changes[key] = values
            if not self.local_radio and self.panel.interface:
                self.status(True)
            if not changes or not self.radio.get('bands'):
                raise ValueError("Управление диапазонами недоступно")
            self.status_at = None
            try:
                if self.local_radio:
                    self.radio = openstick_radio.request(changes)
                else:
                    self.set_peer_bands(changes)
                failed = []
            except (OSError, ValueError):
                failed = [dict(what=key, why='rejected') for key in changes]
            return dict(id=str(monotonic()), state='done', failed=failed)
        if action not in ("json", "jsonrefresh", "getmode", "setmode"):
            return {}
        m = self.status(action != "json")
        available = [k for k in m.get("available", []) if k in MODES]
        current = MODES.get(m.get("mode"), ("",))[0]
        if action == "getmode":
            return current
        if action == "setmode":
            target = next((mode for mode in available if MODES[mode][0] == args[0]), None)
            if not target:
                raise ValueError("Режим недоступен")
            if target == m.get("mode"):
                return "ok"
            self.status_at = None
            self.panel.request("radio", {"mode": target})
            return "ok"
        bands = self.radio.get('bands') or {}
        return dict(modem=self.radio.get('metrics', {}).get('modem', NAME), currentmode=current,
                    modes=[dict(id=MODES[k][0], label=MODES[k][1]) for k in available],
                    **(bands if any(bands.get(k) for k in ('supported', 'supported3g', 'supported2g'))
                       else dict(supported=[], enabled=[], nobandctl=1)))

    def messages(self, force=False, *, outgoing=False):
        if not outgoing and not force and self.messages_at is not None and monotonic() - self.messages_at < 4:
            return self.rows
        rows, ids, seen_ids = [], {}, set()
        data = self.panel.request("sms/outgoing" if outgoing else "sms")
        if not isinstance(data, list):
            raise ValueError("Не удалось загрузить SMS")
        stores, occurrences = set(), Counter()
        for msg in data:
            if not isinstance(msg.get("id"), str) or not msg["id"]:
                continue
            # The panel issues a different opaque ID on each listing. Only use it
            # for the actual deletion, after matching the fresh list by content.
            stores.add(msg.get('storage'))
            fields = [msg.get(k) for k in ("storage", "number", "time", "text")]
            if self.data.get("modem", {}).get("native_sms"):
                fields.extend(msg.get(k) for k in ("reference", "part", "total"))
            if outgoing:
                fields.append("out")
            fingerprint = sha256(json.dumps(fields).encode()).hexdigest()
            occurrences[fingerprint] += 1
            key = sha256((fingerprint + ':' + str(occurrences[fingerprint])).encode()).hexdigest()
            index = int(key[:12], 16) + 1
            if index in ids or msg["id"] in seen_ids:
                raise ValueError("Повторяющийся идентификатор SMS")
            seen_ids.add(msg["id"])
            ids[index] = (msg["id"], key, fingerprint)
            stamp = msg.get("time") or ""
            tz = ""
            try:
                dt = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
                stamp = dt.strftime("%Y-%m-%d %H:%M:%S")
                if dt.utcoffset() is not None:
                    tz = "%+d" % (dt.utcoffset().total_seconds() // 60)
            except ValueError:
                pass
            rows.append(dict(index=index, key=key, sender=msg.get("number") or "", timestamp=stamp, tz=tz,
                             content=msg.get("text") or "", reference=0, part=1, total=1))
            if self.data.get("modem", {}).get("native_sms"):
                rows[-1].update(reference=msg.get("reference") or 0, part=msg.get("part") or 1,
                                total=msg.get("total") or 1, tz=msg.get("tz") or tz)
        if outgoing:
            # A sent-folder refresh must not replace the inbox deletion map.
            return rows
        self.ambiguous = {i for i, (_, _, f) in ids.items() if occurrences[f] > 1}
        self.storage = 'SM' if stores == {'sim'} else 'ME' if stores in ({'modem'}, {'me'}) else 'MT'
        if self.first_list:
            self.first_list = False
            self.seen.update(key for _, key, _ in ids.values())
        self.rows, self.ids, self.messages_at = rows, ids, monotonic()
        return rows

    def sms(self, action, args):
        if action == "sent":
            return {"msg": self.messages(outgoing=True)}
        if action == "status":
            count = len(self.messages())
            return "Storage type: %s, used: %d, web: 1" % (self.storage, count)
        if action == "recv":
            return {"msg": [dict(m, native_read=int(m["key"] in self.seen)) for m in self.messages(force=args[-1:] == ["verify"])]}
        if action == "seen":
            self.messages()
            return {"keys": sorted(self.seen)}
        if action == "seen-add":
            self.seen.update(set(args) & {key for _, key, _ in self.ids.values()})
            return ""
        if action == "markread":
            self.seen.update(self.ids[int(i)][1] for i in args if i.isdecimal() and int(i) in self.ids)
            return ""
        if action == "newcount":
            return str(sum(row["key"] not in self.seen for row in self.messages()))
        if action == "send":
            number, text = args[:2]
            if not re.fullmatch(r"\+?[0-9]{3,24}", number) or not 1 <= len(text.encode()) <= 8192:
                raise ValueError("Проверьте номер и текст")
            self.panel.request("sms/send", {"number": number, "text": text})
            self.messages_at = None
            return "sms sent sucessfully"
        if action == "delete-start":
            self.delete_job = {"state": "none"}
            indexes = set(map(int, args[0].split(",")))
            previous = self.ids
            if not indexes or len(indexes) > 100 or not indexes.issubset(previous) or indexes & self.ambiguous:
                raise ValueError("Обновите список SMS")
            self.messages(force=True)
            if indexes & self.ambiguous or any(i not in self.ids or previous[i][1] != self.ids[i][1] for i in indexes):
                raise ValueError("Список SMS изменился")
            ok, fail = [], []
            for index in indexes:
                try:
                    self.panel.request("sms/delete", {"id": self.ids[index][0]})
                    ok.append(index)
                except (ValueError, OSError):
                    fail.append({"index": index})
            self.messages_at = None
            self.delete_job = dict(state="done", done=len(indexes), ok=ok, fail=fail)
            return self.delete_job
        if action == "delete-status":
            return self.delete_job
        return {"queue": []} if action == "queue-list" else {}

    def send_ussd(self, action, args):
        if action == "status":
            return self.ussd
        op = {"send": "initiate", "reply": "respond", "cancel": "cancel"}[action]
        code = "" if action == "cancel" else args[0]
        if op != "cancel" and not re.fullmatch(r"[0-9*#+]{1,64}", code):
            raise ValueError("Проверьте USSD-код")
        self.ussd = {"status": "idle"}
        try:
            result = self.panel.request("ussd", {"action": op, "code": code})
        except (ValueError, OSError):
            return {"error": "Нет ответа от модема"}
        self.ussd = {"status": "done", "native": "openstick", "err": "",
                     "out": b64encode(result.get("reply", "").encode()).decode(),
                     "continue": result.get("actionRequired") is True}
        return {}

    def stats(self):
        self.status()
        listing = dict(enabled=1, persist=0, bgpoll=0, signal=[PATH], temp=[PATH],
                       labels={"signal." + PATH: NAME, "temp." + PATH: NAME})
        series = {kind + "." + PATH: [[item[0], item[i]] for item in self.history if item[i] is not None]
                  for i, kind in enumerate(("signal", "temp"), 1)}
        traffic = {}
        for prev, row in zip(self.history, list(self.history)[1:]):
            if prev[3] and row[3]:
                month = datetime.fromtimestamp(row[0]).strftime("%Y-%m")
                totals = traffic.setdefault(PATH + "|" + month, {"rx": 0, "tx": 0})
                for k in totals:
                    if k in prev[3] and k in row[3]:
                        totals[k] += max(0, row[3][k] - prev[3][k])
        return {"list": listing, "series": series, "traffic": traffic, "links": self.links.snapshot()}

    def modems(self):
        with self.lock:
            m = self.status()
            metrics = self.radio.get("metrics", {})
            ports = [openstick_radio.AT_PORT] if self.radio.get('at') else []
            remote_at = self.panel.interface and m.get('at_supported') is True
            return [{**MODEM, "model": metrics.get('modem', NAME), "tty": [PEER_AT] if remote_at else ports,
                     **({'at_console': 'api'} if remote_at else {}),
                     "operator": metrics.get('operator_name') or m.get("operator")}] if m["present"] else []

    def logout(self):
        self.panel.request("logout", {})

    def uci(self, method, params):
        if method == "get":
            values = {**CONFIG, "m_" + PATH: {**CONFIG["m_" + PATH],
                      "model": self.radio.get('metrics', {}).get('modem', NAME)}}
            return {"values": values if params.get("config") == "5gmodem" else {}}
        if method == "changes":
            return {"changes": {}}
        raise ValueError("Настройки OpenWrt недоступны")

    def exec(self, command, args, overrides=None):
        if command == "/usr/share/5gmodem/collect.sh":
            with self.lock:
                reading = self.snapshot()
            link = dict(interface=self.panel.interface or reading.get("iface"))
            return diagnostic(args, reading, dict(transport="openstick", control=reading.get("protocol"), connection=link),
                              context=(overrides or {}).get('report_settings'))
        with self.lock:
            args = args or []
            if not command.startswith("/usr/share/5gmodem/") or not isinstance(args, list):
                raise ValueError("Недоступная операция")
            name = command.removeprefix("/usr/share/5gmodem/")
            verb = args[0] if args else ""
            if name == 'reboot_modem.sh':
                if verb in ('haspower','hasusbpower'):
                    return ''
                if args != ['soft','for='+PATH] or not self.local_radio or not self.radio.get('at'):
                    return {'success': False}
                try:
                    response = openstick_radio.request(restart=True)
                    self.status_at = None
                    return {'success': response.get('success') is True}
                except (ValueError, OSError):
                    return {'success': False}
            if name == "5gmodem.sh" and verb == "hist":
                # Reuse the standalone statistics samples. Signal percentages
                # cannot stand in for RSRP, so leave the radio fields blank.
                now = time()
                rows = []
                for stamp, _, temp, link in list(self.history)[-60:]:
                    if not 0 <= now - stamp <= 600:
                        continue
                    counters = [f"{link[k]}B" if type(link.get(k)) is int and link[k] >= 0 else "-"
                                for k in ("rx", "tx")]
                    if temp is not None or counters != ["-", "-"]:
                        device = [str(temp) if temp is not None else "-", *counters, str(link.get("seconds", "-"))]
                        rows.append([round(now - stamp, 1), *(["-"] * 7), [], device])
                return rows
            if name == "5gmodem.sh" and verb in ("peek", "cached"):
                return self.snapshot()
            if name == "listmodems.sh":
                return self.modems()
            if name == "modemswitch.sh":
                if verb == "ussdsupport":
                    return dict(supported=1, model=NAME)
                return PATH if verb == "active" else ""
            if name == "bands.sh":
                return self.bands(verb, args[1:])
            if name == "smsbridge.sh":
                return self.sms(verb, args[1:])
            if name == "ussd.sh":
                return self.send_ussd(verb, args[1:])
            if name == "stats.sh" and verb in ("list", "bundle"):
                output = self.stats()
                return output if verb == "bundle" else output["list"]
            if name == "gps.sh":
                if verb == 'clock':
                    now = datetime.now().astimezone()
                    return dict(offset=int(now.utcoffset().total_seconds()), zone=now.tzname(), now=int(time()))
                if self.panel.interface and not self.local_radio:
                    result = self.peer_gps(verb)
                elif self.local_radio and self.radio.get('gps'):
                    result = openstick_radio.request(gps=verb)
                else:
                    return {"supported": 0}
                if verb in ("status", "off") and isinstance(result, dict) and not result.get("busy"):
                    self.position = position_sample(result, monotonic(), time())
                return result
            if name == "atcmd.sh" and self.local_radio and self.radio.get('at') and verb == openstick_radio.AT_PORT:
                return openstick_radio.request(at=args[1])['reply']
            if (name == "atcmd.sh" and len(args) == 3 and verb == PEER_AT and self.panel.interface
                    and self.status().get('at_supported') is True):
                return self.panel.request('at', {'command': args[1]})['reply']
            if name == "netpri.sh" and verb in ("list", "visibility"):
                sample = self.snapshot()
                metric = None if self.panel.interface else mobile_route()
                row = dict(iface='wwan0', sub=sample.get('modem', NAME), label=sample.get('operator_name'),
                           metric=metric, metrics={} if metric is None else {'4': metric}, route_editable=False,
                           has_route=metric is not None, live=metric is not None, type='modem', visible=True,
                           ip=sample.get('ipaddr'), proto='qmi')
                if verb == 'list' and not self.panel.interface:
                    uplinks.decorate([row])
                    self.links.observe([row])
                return [row] if verb == 'visibility' else [row, {"visibility": True, "hidden_active": ""}]
            if name in ("esim.sh", "simslot.sh", "health.sh", "buttons.sh",
                        "netpri.sh", "extip.sh", "notmodem.sh", "stapark.sh"):
                return {}
            raise ValueError("Недоступная операция")
