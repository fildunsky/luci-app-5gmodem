"""Single USB modem backend for the Almond+ Debian LCD."""

import json
import os
from pathlib import Path
import re
from shutil import which
from subprocess import DEVNULL, run, TimeoutExpired
from tempfile import NamedTemporaryFile
from time import monotonic
from uuid import NAMESPACE_URL, uuid5

from gi.repository import GLib

from modem import ANDROID, BEARER, MODEM, ModemManager


PHONE_FAILURE = "org.freedesktop.ModemManager1.Error.MobileEquipment.PhoneFailure"
HP_LT4120 = "03f0:9d1d"


class NetworkError(RuntimeError):
    pass


class DialError(NetworkError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def lt4120_band(port):
    """Read the serving LTE band through ModemManager's MBIM proxy."""
    if not re.fullmatch(r"cdc-wdm[0-9]+", port):
        return None
    driver = Path("/sys/class/usbmisc") / port / "device/driver"
    qmicli = which("qmicli")
    try:
        if not qmicli or driver.resolve().name != "cdc_mbim":
            return None
        listeners = (row.split() for row in Path("/proc/net/unix").read_text().splitlines())
        if not any(len(fields) == 8 and fields[3] == "00010000" and fields[7] == "@mbim-proxy"
                   for fields in listeners):
            return None
        response = run([qmicli, "-p", "--device-open-mbim", "-d", "/dev/" + port,
                        "--nas-get-rf-band-info"], capture_output=True, text=True,
                       env={**os.environ, "LC_ALL": "C"}, stdin=DEVNULL, timeout=3)
    except (OSError, TimeoutExpired):
        return None
    if response.returncode:
        return None
    bands = set(re.findall(r"^\s*Active Band Class:\s*'eutran-([1-9][0-9]{0,2})'\s*$",
                           response.stdout, re.MULTILINE))
    if len(bands) == 1:
        return "B" + bands.pop()
    return None


def automatic_apn(modem, directory=ANDROID):
    plmn = modem.get("home_plmn") or (None if modem.get("roaming") else modem.get("operator_code"))
    if not plmn or not re.fullmatch(r"[0-9]{5,6}", plmn):
        return ""
    try:
        for line in (directory / "apn.list").read_text().splitlines():
            fields = line.split(":")
            if len(fields) == 3 and fields[:2] == ["plmn", f"{plmn[:3]}-{plmn[3:]}"]:
                return fields[2]
        rows = (directory / "providers.tsv").read_text().splitlines()
    except OSError:
        return ""
    candidates = []
    for line in rows:
        fields = line.split("\t")
        if len(fields) >= 8 and fields[0] == plmn and all(value in ("", "-", "*") for value in fields[1:3]):
            priority = int(fields[7]) if fields[7].isdigit() else 100
            candidates.append((priority, fields[6]))
    return min(candidates, default=(0, ""))[1]


def nmcli(*args, wait=5):
    try:
        result = run(["nmcli", "--wait", str(wait), *args], text=True, capture_output=True,
                     env={**os.environ, "LC_ALL": "C"}, stdin=DEVNULL, timeout=wait + 3)
    except (OSError, TimeoutExpired) as error:
        raise NetworkError("NetworkManager недоступен.") from error
    if result.returncode:
        raise NetworkError(result.stderr.strip() or "Ошибка NetworkManager.")
    return result.stdout.removesuffix("\n")


def cellular_device(modem):
    port = modem.get("primary_port") or ""
    if not re.fullmatch(r"[a-zA-Z0-9_.-]{1,63}", port):
        raise NetworkError("ModemManager не сообщил основной порт.")
    info = nmcli("--escape", "no", "-g", "GENERAL.TYPE,GENERAL.UDI,GENERAL.CON-PATH",
                 "device", "show", port).split("\n")
    if len(info) != 3 or info[0] not in ("gsm", "cdma", "wwan"):
        raise NetworkError("NetworkManager не видит этот модем.")
    if info[1].startswith("/org/freedesktop/ModemManager1/") and info[1] != modem["id"].removeprefix("mm:"):
        raise NetworkError("Модем сменился. Повторите действие.")
    active = info[2]
    profile = str(uuid5(NAMESPACE_URL, "5gmodem:almond-lcd:" + port))
    owner = nmcli("-g", "connection.uuid", "connection", "show", "apath", active) if active.startswith(
        "/org/freedesktop/NetworkManager/ActiveConnection/") else None
    return port, active, profile, owner


def write_json(path, data, mode=0o644):
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.parent.is_symlink() or path.parent.stat().st_uid != os.geteuid():
        raise PermissionError(f"Unexpected owner or symlink: {path.parent}")
    tmp = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as pending:
            tmp = Path(pending.name)
            json.dump(data, pending, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
            pending.write("\n")
        tmp.chmod(mode)
        tmp.replace(path)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


class Telemetry:
    def __init__(self, path):
        self.path = Path(path)
        self.previous = None

    def publish(self, modem):
        values = {}
        sample = None
        if modem:
            values = {
                "model": modem.get("name"),
                "oper": modem.get("operator"),
                "sig": modem.get("signal"),
                "mode": {"5G | 4G": "5G NSA", "5G": None}.get(modem.get("mode"), modem.get("mode")),
                "sim_state": modem.get("sim_state"),
                "band": modem.get("band"),
            }
            radio = modem.get("metrics", {}).get("values", {})
            for key in ("rsrp", "rsrq", "sinr"):
                if key in radio:
                    values[key] = round(radio[key])
            link = modem.get("connection", {})
            if modem.get("state") == "connected" and {"rx_bytes", "tx_bytes"} <= link.keys():
                sample = (modem["id"], link["interface"], monotonic(), link["rx_bytes"], link["tx_bytes"])
                if self.previous and self.previous[:2] == sample[:2]:
                    elapsed = sample[2] - self.previous[2]
                    if elapsed > 0 and all(new >= old for new, old in zip(sample[3:], self.previous[3:])):
                        values.update(zip(("rx", "tx"), (round((new - old) / elapsed)
                                                        for new, old in zip(sample[3:], self.previous[3:]))))
        write_json(self.path, {key: value for key, value in values.items() if value is not None})
        self.previous = sample


class AlmondBackend:
    def __init__(self, telemetry):
        self.mm = ModemManager()
        self.telemetry = Telemetry(telemetry)
        self.telemetry_error = ""
        self.radio_attempted = set()
        self.managed_profiles = set()
        self.last_signal = {}
        self.band_sample = None

    def read(self):
        modems = self.mm.read(configure_signal=True, include_sms=True)
        self.radio_attempted.intersection_update(item["id"] for item in modems)
        modem = modems[0] if modems else None
        self.last_signal = {item["id"]: self.last_signal[item["id"]]
                            for item in modems if item["id"] in self.last_signal}
        if modem and modem["state"] in ("registered", "connecting", "connected"):
            self.fill_signal(modem)
        self.fill_band(modem)
        try:
            self.telemetry.publish(modem)
        except OSError as error:
            self.telemetry_error = f"Телеметрия: {error.strerror or error}"
        else:
            self.telemetry_error = ""
        if modem:
            try:
                _, _, profile, owner = cellular_device(modem)
                self.claim_profile(profile)
            except NetworkError as error:
                modem["dial_error"] = str(error)
            else:
                modem["connection_owner"] = "lcd" if owner == profile else "other" if owner else None
                if modem["state"] == "disabled" and modem["sim_state"] == "ready" and not owner:
                    self.prepare_radio(modem)
        return modem

    def fill_signal(self, modem):
        now = monotonic()
        ident = modem["id"]
        if modem.get("signal") is not None:
            self.last_signal[ident] = (now, modem["signal"])
            return
        rsrp = modem.get("metrics", {}).get("values", {}).get("rsrp")
        if rsrp is not None:
            modem["signal"] = min(100, max(0, round((rsrp + 120) * 2)))
            self.last_signal[ident] = (now, modem["signal"])
        elif ident in self.last_signal and now - self.last_signal[ident][0] <= 25:
            modem["signal"] = self.last_signal[ident][1]

    def fill_band(self, modem):
        if (not modem or modem.get("details", {}).get("usb_id") != HP_LT4120
                or modem.get("mode") != "4G" or modem.get("state") != "connected"):
            self.band_sample = None
            return
        port = modem.get("primary_port") or ""
        key = (modem["id"], port, modem["state"])
        now = monotonic()
        if not self.band_sample or self.band_sample[0] != key or now >= self.band_sample[1]:
            band = lt4120_band(port)
            self.band_sample = key, now + (15 if band else 60), band
        if self.band_sample[2]:
            modem["band"] = self.band_sample[2]

    def prepare_radio(self, modem):
        if modem["id"] in self.radio_attempted:
            return
        try:
            if nmcli("radio", "wwan") != "enabled":
                modem["radio_blocked"] = True
                return
            self.radio_attempted.add(modem["id"])
            self.mm.call(modem["id"].removeprefix("mm:"), MODEM, "Enable",
                         GLib.Variant("(b)", (True,)), timeout=5000)
        except (NetworkError, GLib.Error):
            # NetworkManager can still try to enable it when the user connects.
            return
        modem["state"] = "enabling"

    def claim_profile(self, profile):
        if profile in self.managed_profiles:
            return
        if profile not in nmcli("-g", "UUID", "connection", "show").splitlines():
            return
        # The LCD watchdog owns this profile's retries. Do not start a second
        # activation through NetworkManager's independent autoconnect policy.
        if nmcli("-g", "connection.autoconnect", "connection", "show", "uuid", profile) == "yes":
            nmcli("connection", "modify", "uuid", profile, "connection.autoconnect", "no")
        self.managed_profiles.add(profile)

    def bearer_error(self, modem_id, apn):
        try:
            modem = self.mm.properties(modem_id.removeprefix("mm:"), MODEM)
            if modem.get("State") != 8:
                return None
            for path in modem.get("Bearers", []):
                bearer = self.mm.properties(path, BEARER)
                configured_apn = bearer.get("Properties", {}).get("apn", "")
                if bearer.get("Connected") or (apn and configured_apn and configured_apn != apn):
                    continue
                code, message = bearer.get("ConnectionError", ("", ""))
                if code and message:
                    return DialError(code, message)
        except GLib.Error:
            # The USB modem can disappear while NetworkManager activates it.
            return None
        return None

    def reset_failed_mbim(self, modem):
        if modem.get("details", {}).get("usb_id") != HP_LT4120:
            return False
        port, _, _, owner = cellular_device(modem)
        driver = Path("/sys/class/usbmisc") / port / "device/driver"
        if owner or driver.resolve().name != "cdc_mbim" or nmcli("radio", "wwan") != "enabled":
            return False
        path = modem["id"].removeprefix("mm:")
        if self.mm.properties(path, MODEM).get("State") != 8:
            return False
        self.mm.call(path, MODEM, "Reset", timeout=20000)
        return True

    def change_connection(self, modem_id, connect, apn, metric):
        modem = next((item for item in self.mm.read() if item["id"] == modem_id), None)
        if not modem:
            raise NetworkError("USB-модем отключён.")
        port, active, profile, owner = cellular_device(modem)
        if not connect:
            if owner != profile:
                raise NetworkError("Активное подключение создано вне 5gmodem.")
            nmcli("connection", "modify", "uuid", profile, "connection.autoconnect", "no")
            nmcli("connection", "down", "apath", active, wait=15)
            return
        if owner or modem["state"] in ("connected", "connecting", "disconnecting"):
            raise NetworkError("На модеме уже используется подключение.")
        if modem["sim_state"] in ("absent", "locked"):
            raise NetworkError("Вставьте или разблокируйте SIM-карту.")
        apn = apn.strip() or automatic_apn(modem)
        if apn and not re.fullmatch(r"[a-zA-Z0-9_.-]{1,100}", apn):
            raise NetworkError("Некорректный APN.")
        if type(metric) is not int or not 1 <= metric <= 2_147_483_647:
            raise NetworkError("Некорректная метрика маршрута.")
        settings = ("gsm.apn", apn, "gsm.auto-config", "no" if apn else "yes",
                    "ipv4.route-metric", str(metric), "ipv6.route-metric", str(metric))
        profiles = nmcli("-g", "UUID", "connection", "show").splitlines()
        if profile in profiles:
            nmcli("connection", "modify", "uuid", profile, "connection.autoconnect", "no", *settings)
        else:
            nmcli("connection", "add", "save", "yes", "type", "gsm", "ifname", port,
                  "con-name", "5gmodem LCD", "connection.uuid", profile,
                  "connection.autoconnect", "no", *settings)
        self.managed_profiles.add(profile)
        try:
            nmcli("connection", "up", "uuid", profile, "ifname", port, wait=30)
        except NetworkError as error:
            failure = self.bearer_error(modem_id, apn)
            if failure is not None:
                raise failure from error
            raise
