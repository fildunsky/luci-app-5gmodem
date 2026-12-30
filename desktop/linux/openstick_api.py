"""Optional OpenStick HTTP contract for the Linux modem providers."""
from base64 import b64encode
from hmac import compare_digest
from http.cookies import CookieError, SimpleCookie
import re
from secrets import token_urlsafe
from subprocess import SubprocessError
from time import monotonic

from features import GPS_NMEA, GPS_RAW, valid_fix
from luci_adapter import metrics, modem_path
from openstick import measurements
from mm_outbox import live_owner, snapshot_owner, submit
from modem import LOCATION, MESSAGING, MODEM
from profile_bands import band_call, read_radio
from radio_common import SENSOR_NAMES, lte_details
from sms_common import fingerprint, owner_key
from telemetry import number, reported_mode


COOKIE = "openstick_session"
COOKIE_ATTRS = "; Path=/api/; HttpOnly; SameSite=Strict"
READ = {"status", "gps", "sms", "sms/outgoing"}
WRITE = {"radio", "bands", "gps", "sms/send", "sms/delete", "ussd", "at", "sim/refresh", "network-mode"}
AT_QUERIES = {"AT", "ATI", "AT+CSQ", "AT+COPS?", "AT+CREG?", "AT+CEREG?", "AT+CGMR"}


def managed_at(modem):
    return bool(modem.get("reserved_at") and "at" in modem.get("capabilities", [])
                and "remoteproc" not in str(modem.get("bus_path")))


def mode_name(mode):
    allowed = mode.partition(":")[0]
    if allowed == "any" or "|" in allowed:
        return "auto"
    return allowed if allowed in ("2g", "3g", "4g") else ""


def modes(radio):
    # Auto must not silently narrow a modem to the first two-RAT combination.
    choices = {}
    for mode in radio["modes"]:
        name = mode_name(mode)
        if name:
            choices.setdefault(name, []).append(mode)

    def preference(mode):
        rats, _, pref = mode.partition(":")
        return (rats == "any", rats.count("|"), pref == "none", pref)

    return {name: max(options, key=preference) for name, options in choices.items()}


def status(modem, radio):
    """Project the same measurements as the Linux Network page. Do not expose raw objects."""
    row = metrics(modem, 0)
    connected = modem["state"] == "connected"
    mode = reported_mode(modem)
    technology = {"4G": "lte", "4G+": "lte", "3G": "umts", "2G": "gsm"}.get(mode)
    info = dict(present=True, connected=connected, state=modem["state"], model=row["modem"],
                at_supported=managed_at(modem), partial_bands=True, sms_read="sms_read" in modem.get("capabilities", []),
                sms_write="sms_write" in modem.get("capabilities", []),
                gps_supported="gps" in modem.get("capabilities", []),
                registration={"1": "home", "5": "roaming"}.get(row["registration"], "unknown"),
                technology=technology or mode or "", signal=number(row.get("signal")),
                operator=modem.get("operator"), operator_code=modem.get("operator_code"),
                home_operator=modem.get("home_operator"),
                home_code=modem.get("home_plmn"), mode=mode_name(radio["current"]),
                available=list(modes(radio)), supported_bands=radio["available"], current_bands=radio["selected"])
    for key in ("imei", "imsi", "iccid", "phone", "firmware", "sim_state"):
        if row.get(key) and row[key] != "-":
            info[key] = row[key]
    qmi = lte_details(modem.get("lte"))
    for key in ("csq", "rssi", "rsrp", "rsrq", "sinr", "rscp", "ecio", "earfcn", "pci", "cid",
                "enbid", "tac", "lac", "bs_distance", "maxdl", "maxul", "cqi", "ri"):
        value = number(row.get(key + "_dec" if key in ("cid", "tac", "lac") else key))
        if value is not None:
            qmi[key] = value
    if row.get('rxdiv') in ('off', '2rx', '4rx', 'noant'):
        qmi['rxdiv'] = row['rxdiv']
    if row.get("pband") and row["pband"] != "-":
        qmi["band"] = row["pband"]
    if row.get("neighbors"):
        qmi["neighbors"] = [{key: cell[key] for key in ("rat", "band", "pci", "earfcn", "rsrp", "rsrq", "rssi", "serving")
                             if key in cell} for cell in row["neighbors"] if isinstance(cell, dict)]
    connection = modem.get("connection", {}) if connected else {}
    bearer = dict(connected=connected)
    for key in ("seconds", "rx_bytes", "tx_bytes", "apn", "ip_type", "ipv4", "ipv6"):
        if connection.get(key) is not None:
            bearer["duration" if key == "seconds" else key] = connection[key]
    if "ip_type" not in bearer and connection:
        bearer["ip_type"] = {(True, False): "ipv4", (False, True): "ipv6", (True, True): "ipv4v6"}.get(
            (bool(connection.get("ipv4")), bool(connection.get("ipv6"))), "")
    readings = {}
    for pair in str(row.get("temps") or "").split():
        key, _, raw = pair.partition("=")
        if key in SENSOR_NAMES:
            try:
                value = float(raw)
            except ValueError:
                continue
            if -50 <= value <= 150:
                readings[key] = value
    temp = number(str(row.get("mtemp") or "").partition(" ")[0])
    if temp is not None and -50 <= temp <= 150:
        readings.setdefault("modem", temp)
    sensors = [dict(name=name, celsius=readings[key]) for key, name in SENSOR_NAMES.items()
               if key in readings]
    return dict(modem=info, qmi=qmi, bearer=bearer, temperatures=sensors, measurements=measurements(row))


def gps_status(features, modem, manager, path, item):
    props = item.get(LOCATION, {})
    sources = [name for flag, name in ((GPS_NMEA, "gps-nmea"), (GPS_RAW, "gps-raw"))
               if props.get("Capabilities", 0) & flag]
    enabled = props.get("Enabled", 0) & (GPS_NMEA | GPS_RAW)
    result = dict(supported=bool(sources), enabled=bool(enabled), sources=sources, location={})
    if not sources or not enabled:
        return result
    locations = features.mm_locations(manager, path, modem)
    nmea = (locations.get(GPS_NMEA) or "") if enabled & GPS_NMEA else ""
    gps = {"nmea": nmea.splitlines()}
    fix = valid_fix(locations.get(GPS_RAW) or {}) if enabled & GPS_RAW else {}
    for key, name in (("lat", "latitude"), ("lon", "longitude"), ("alt", "altitude")):
        if key in fix:
            gps[name] = f"{fix[key]:.6f}"
    result["location"] = {"modem": {"location": {"gps": gps}}}
    return result


def sms_id(modem, row):
    # Revalidate against live message content before deletion. MM can reuse object paths.
    return fingerprint(owner_key(modem), row["id"], row["number"], row["time"], row["outgoing"], row["text"])


class OpenStickAPI:
    """The USB client has no device selector. Never follow a browser's active tab."""
    def __init__(self, host, pairing=None, *, netmode=False):
        self.pairing = pairing
        self.host = host
        self.netmode = bool(netmode and pairing is None)
        self.sessions = {}

    def sim_target(self):
        import openstick_sim
        adapter = self.host.desktop.adapter
        with adapter.device_lock:
            devices, stamp = adapter.snapshots
            modems = [m for m in devices if m["transport"] == "mm"]
            if monotonic() - stamp > 30 or len(modems) != 1:
                return None
            modem = modems[0]
            if modem.get("control") != "qmi":
                return None
            return openstick_sim.target_from_modem(modem)

    def allowed_origins(self):
        if not self.netmode:
            return set()
        try:
            import net_mode
            gw = net_mode.active_bridge_gateway()
            return {"http://" + gw} if gw else set()
        except Exception:
            return set()

    def allowed_clients(self):
        if not self.netmode:
            return set()
        try:
            import net_mode
            peer = net_mode.active_bridge_peer()
            return {peer} if peer else set()
        except Exception:
            return set()

    def request(self, endpoint, data, headers):
        write = data is not None
        with self.host.lock:
            # Only the legacy HTTP bridge uses the Web password. The USB
            # listener verifies its own per-device key even on an open Web UI.
            if self.pairing is None and self.host.access.state() != "password":
                return 403, {"error": "Set a Web password first"}, None
            if self.pairing:
                if not write and endpoint == 'certificate':
                    return 200, dict(cert=b64encode(self.pairing.der).decode()), None
                if write and endpoint == 'pair':
                    pair = self.pairing.consume(data)
                    return (200, pair, None) if pair else (403, {}, None)
            now = monotonic()
            self.sessions = {key: s for key, s in self.sessions.items() if now - s["last"] < 1800
                             and (not self.pairing or s["peer"] in self.pairing.peers)}
            if write and endpoint == "login":
                if len(self.sessions) >= 24 or not self.host.allow_attempt():
                    return 429, {}, None
                valid = (self.pairing.verify(data.get('id'), data.get('password')) if self.pairing
                         else self.host.access.verify(data.get("password")))
                if data.get("login", data.get("username")) != "root" or not valid:
                    return 401, {"authenticated": False}, None
                self.host.attempts.clear()
                token, csrf = token_urlsafe(32), token_urlsafe(24)
                self.sessions[token] = dict(csrf=csrf, last=now, peer=data.get("id"))
                return (200, dict(authenticated=True, username="root", csrf=csrf),
                        f"{COOKIE}={token}{COOKIE_ATTRS}")
            try:
                entry = SimpleCookie(headers.get("Cookie", "")).get(COOKIE)
            except CookieError:
                entry = None
            session = self.sessions.get(entry.value) if entry else None
            if not write and endpoint == "session":
                result = dict(authenticated=False)
                if session:
                    result.update(authenticated=True, username="root", csrf=session["csrf"])
                return 200, result, None
            if not session:
                return 401, {"authenticated": False}, None
            if write and not compare_digest(session["csrf"], headers.get("X-CSRF-Token", "")):
                return 403, {}, None
            if write and endpoint == "logout":
                del self.sessions[entry.value]
                return 200, {"ok": True}, f"{COOKIE}=; Max-Age=0{COOKIE_ATTRS}"
            if self.pairing and write and endpoint not in ("bands", "radio", "at", "native-bands"):
                return 404, {}, None
            if endpoint == "network-mode" and not self.netmode:
                return 404, {}, None
            allowed = WRITE if write else READ | ({"network-mode"} if self.netmode else set())
            if self.pairing and not write:
                allowed = allowed | {"history"}
            if not (self.pairing and write and endpoint == "native-bands") and endpoint not in allowed:
                return 404, {}, None
            self.host.activity = session["last"] = now

        if not write and endpoint == "network-mode":
            import net_mode
            cfg = net_mode.load_config()
            return 200, {**net_mode.get_job_status(), "mode": cfg.get("mode", "nat"), "usb_profile": cfg.get("usb_profile", "openstick")}, None

        adapter = self.host.desktop.adapter
        with adapter.device_lock:
            devices, stamp = adapter.snapshots
            transports = ("mm", "direct", "hilink", "adb") if self.pairing else ("mm",)
            modems = [m for m in devices if m["transport"] in transports]
            if monotonic() - stamp > 30:
                return 503, {}, None
            if not modems and endpoint == "status":
                return 200, {"modem": {"present": False}}, None
            if len(modems) != 1:
                return 409, {"error": "One local modem required"}, None
            modem = modems[0]
            key = (modem["id"], owner_key(modem))
            if session.get("device", key) != key:
                if write:
                    return 409, {"error": "Refresh the modem status"}, None
                if endpoint != "status":
                    return 401, {}, None
            session["device"] = key
            if endpoint == "history":
                return 200, {"rows": adapter.signal_history.read(modem)}, None
            if endpoint in ("bands", "radio", "network-mode", "sim/refresh") and adapter.trial_active(modem):
                return 409, {}, None
            if endpoint == "native-bands" and data.get("action") == "celltrial":
                if not self.pairing or not adapter.trial_key(modem):
                    return 409, {}, None
                args = data.get("args")
                if (set(data) != {"action", "args"} or not isinstance(args, list)
                        or not all(isinstance(arg, str) for arg in args)):
                    return 409, {}, None
                if args == ["info"] and adapter.trial_active(modem):
                    value = "active"
                elif args == ["info"]:
                    lock = adapter.profile_cell(modem, "get")
                    kind = {1: "arfcn", 0: "both"}.get(lock.get("earfcn_only"), "cell")
                    value = kind if lock else "unsupported"
                    if lock and modem["transport"] == "mm":
                        try:
                            bands = band_call(modem, "json", [])
                            if bands.get("enabled") and not bands.get("readonly"):
                                value += " mask"
                        except (OSError, SubprocessError, ValueError):
                            pass
                else:
                    value = adapter.trial(modem, args)
                result = {"value": value}
            elif modem["transport"] != "mm":
                result = native_request(adapter, modem, endpoint, data)
            elif endpoint == "native-bands":
                return 409, {}, None
            else:
                result = self.dispatch(adapter, modem, endpoint, data, paired=self.pairing is not None, netmode=self.netmode)
            if endpoint == "status" and self.pairing and adapter.trial_key(modem):
                result["modem"]["cell_trials"] = True
        if endpoint in ("sms/send", "sms/delete"):
            adapter.invalidate_sms(modem["id"])
        return 200, result, None

    @staticmethod
    def dispatch(adapter, modem, endpoint, data, *, paired=False, netmode=False):
        features = adapter.features
        path = modem["id"].removeprefix("mm:")
        if endpoint == "status":
            try:
                radio = read_radio(path)
            except (OSError, SubprocessError):
                radio = dict(current="", modes=[], available=[], selected=[])
            res = status(modem, radio)
            if netmode:
                try:
                    import net_mode
                    if net_mode.CONF_PATH.is_file():
                        cfg = net_mode.load_config()
                        res["network_mode"] = cfg.get("mode", "nat")
                        res["usb_profile"] = cfg.get("usb_profile", "openstick")
                        res["usb0_stats"] = net_mode.usb0_stats(str(cfg.get("usb_iface") or "usb0"))
                except Exception:
                    pass
            return res
        if endpoint == "network-mode":
            import net_mode
            target = {"modem_id": modem["id"]}
            if data.get("reconnect"):
                bearer = net_mode.get_bearer_info(modem_id=modem["id"])
                wwan = str(bearer.get("interface") or "")
                conn = net_mode._resolve_wwan_connection(net_mode.load_config(), wwan) if wwan else ""
                if not conn:
                    return {"ok": False, "error": "Active cellular connection not found"}
                rc, out, err = net_mode.run(["nmcli", "connection", "up", conn], timeout=20.0)
                if rc == 0:
                    return net_mode.apply_current(bounce=False, target=target)
                return {"ok": rc == 0, "error": (err or out).strip()}
            if "mode" in data:
                mode = str(data["mode"])
                if mode not in ("nat", "bridge"):
                    raise ValueError("Unsupported mode")
                adapter.start_network_job(net_mode.start_mode_job, mode, target=target)
                return {"ok": True, "state": "running", "mode": mode}
            if "usb_profile" in data:
                prof = str(data["usb_profile"])
                if prof not in ("openstick", "gadget"):
                    raise ValueError("Unsupported usb_profile")
                adapter.start_network_job(net_mode.start_usb_profile_job, prof)
                return {"ok": True, "state": "running", "usb_profile": prof}
            raise ValueError("Unsupported parameters")
        if endpoint == "sim/refresh":
            import openstick_sim
            target = openstick_sim.target_from_modem(modem)
            if not target:
                raise ValueError("Selected modem has no QMI control port")
            ok, result = openstick_sim.refresh_sim(target)
            if not ok:
                raise ValueError(result.get("error") or "SIM refresh failed")
            return result

        manager, path, item, objects = features.managed(modem["id"])
        device = item[MODEM].get("DeviceIdentifier")
        if device and modem["statistics_id"] != "mm:" + device:
            raise ValueError("Modem changed")
        owner = snapshot_owner(modem)
        if owner and live_owner(manager, objects, item[MODEM]) != owner:
            raise ValueError("SIM changed")
        if endpoint == "at":
            if (not managed_at(modem) or set(data) != {"command"} or not isinstance(data["command"], str)
                    or not re.fullmatch(r"AT[ -~]{0,510}", data["command"], re.IGNORECASE)
                    or (not paired and data["command"] not in AT_QUERIES)):
                raise ValueError("AT query unavailable")
            return {"reply": features.dispatch("at.send", data, modem)["text"]}
        if endpoint == "gps":
            if data is None:
                return gps_status(features, modem, manager, path, item)
            action = data.get("action")
            if action not in ("on", "off"):
                raise ValueError("Invalid GPS action")
            features.mm_gps_setup(manager, path, item, action)
            return dict(ok=True, enabled=action == "on")
        if endpoint == "bands":
            if not data or data.keys() - {"lte", "3g"} or any(not isinstance(v, str) for v in data.values()):
                raise ValueError("Invalid band selection")
            band_call(modem, "setall", [k + "=" + v for k, v in data.items()])
            return {"ok": True}
        if endpoint == "radio":
            target = modes(read_radio(path)).get(data.get("mode"))
            if not target:
                raise ValueError("Unsupported mode")
            band_call(modem, "setmode", [target])
            return {"ok": True}
        if endpoint == "ussd":
            action = {"initiate": "ussd.start", "respond": "ussd.reply", "cancel": "ussd.cancel"}[data["action"]]
            code = data.get("code", "")
            if action != "ussd.cancel" and not re.fullmatch(r"[0-9*#+]{1,64}", code):
                raise ValueError("Invalid USSD code")
            args = dict(code=code, via_3g=adapter.ussd_3g(modem))
            response = features.dispatch(action, args, modem)
            return dict(reply=response["text"], actionRequired=response["reply"])
        if endpoint == "sms/send":
            # The USB client treats any 2xx as sent. Never queue a retry behind its back.
            if ("sms_write" not in modem["capabilities"] or
                    not all(isinstance(data.get(k), str) for k in ("number", "text"))):
                raise ValueError("Invalid SMS")
            row = {"to": data["number"], "text": data["text"]}
            if not submit(manager, path, row, item[MESSAGING].get("Messages", [])):
                raise ValueError("SMS not sent")
            return {"success": True}
        rows = features.dispatch("sms.list", {}, modem)
        if endpoint == "sms/delete":
            matches = [r for r in rows if sms_id(modem, r) == data.get("id")]
            if len(matches) != 1:
                raise ValueError("SMS no longer present")
            features.dispatch("sms.delete", {"id": matches[0]["id"]}, modem)
            return {"success": True}
        return [dict(id=sms_id(modem, r), number=r["number"], text=r["text"], time=r["time"])
                for r in rows if r["outgoing"] == (endpoint == "sms/outgoing")]


def native_request(adapter, modem, endpoint, data):
    """Reuse the local adapter, without accepting a device or command from the peer."""
    controls = modem["transport"] == "hilink" or bool(modem.get("direct_bands"))
    if endpoint == "status":
        result = status(modem, dict(current="", modes=[], available=[], selected=[]))
        result["modem"].update(native_controls=controls, native_sms=True, sms_write=False, at_supported=False)
        return result
    if endpoint == "native-bands" and controls:
        action, args = data.get("action"), data.get("args")
        if not isinstance(args, list) or set(data) != {"action", "args"}:
            raise ValueError("Invalid band request")
        if action == "setall":
            if not (0 < len(args) <= 5 and all(isinstance(a, str) and re.fullmatch(
                    r"(lte|3g|2g|sa|nsa)=(default|[1-9][0-9]{0,3}( [1-9][0-9]{0,3})*)", a) for a in args)
                    and len({a.partition("=")[0] for a in args}) == len(args)):
                raise ValueError("Invalid bands")
        elif action == "setmode":
            if len(args) != 1 or not isinstance(args[0], str) or not re.fullmatch("[0-9]{1,6}", args[0]):
                raise ValueError("Invalid mode")
        elif args or action not in ("mgmtjson", "json", "jsonrefresh", "applyresult", "getmode"):
            raise ValueError("Invalid operation")
        return {"value": adapter.exec("/usr/share/5gmodem/bands.sh", [action, *args, "for=" + modem_path(modem)])}
    if endpoint in ("sms", "sms/outgoing") and "sms_read" in modem["capabilities"]:
        box = adapter.sms_call("recv" if endpoint == "sms" else "sent", [], modem)
        if "msg" not in box:
            raise ValueError("SMS unavailable")
        return [dict(id=str(i), number=m["sender"], time=m["timestamp"], text=m["content"],
                     reference=m.get("reference"), part=m.get("part"), total=m.get("total"))
                for i, m in enumerate(box["msg"])]
    raise ValueError("Unavailable on this modem")
