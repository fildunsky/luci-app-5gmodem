"""Linux modem owner. Publish all devices and manage the primary mobile connection."""

from pathlib import Path
from time import monotonic

from gi.repository import GLib

from telemetry import Telemetry, write_json
from profile_probes import ProfileProbes
from profile_catalog import capabilities, key_for
from modem import BEARER, MODEM, ModemManager
from modem_snapshot import display_panel
from connection import (NetworkError, DialError, automatic_apn, nmcli,
                        cellular_device as resolve_device, change_link)


PHONE_FAILURE = "org.freedesktop.ModemManager1.Error.MobileEquipment.PhoneFailure"


def cellular_device(modem):
    return resolve_device(modem, nmcli)


class AlmondBackend(ProfileProbes):
    def __init__(self, telemetry):
        self.mm = ModemManager()
        self.modems = []
        self.panel = None
        self.extra_probes = {}
        self.telemetry = Telemetry(telemetry)
        self.telemetry_error = ""
        self.radio_attempted = set()
        self.managed_profiles = set()
        self.last_signal = {}
        super().__init__()

    def read(self):
        modems = self.mm.read(configure_signal=True, include_sms=True, include_location=True)
        self.modems = modems
        for removed in self.extra_probes.keys() - {m["id"] for m in modems[1:]}:
            self.extra_probes.pop(removed).close()
        for item in modems[1:]:
            if item["id"] not in self.extra_probes:
                self.extra_probes[item["id"]] = ProfileProbes()
            self.extra_probes[item["id"]].collect(item, self.mm)
        self.radio_attempted.intersection_update(item["id"] for item in modems)
        modem = modems[0] if modems else None
        self.last_signal = {item["id"]: self.last_signal[item["id"]]
                            for item in modems if item["id"] in self.last_signal}
        if modem and modem["state"] in ("registered", "connecting", "connected"):
            self.fill_signal(modem)
        self.collect(modem, self.mm)
        # A USB network modem is managed by Web. Show its measurements without
        # adding it to the ModemManager snapshot or running any dial commands.
        self.panel = None if modem else display_panel()
        try:
            self.telemetry.publish(modem or self.panel)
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

    def close(self):
        for probes in self.extra_probes.values():
            probes.close()
        super().close()

    def fill_signal(self, modem):
        now = monotonic()
        ident = modem["id"]
        if modem.get("signal") is not None:
            self.last_signal[ident] = (now, modem["signal"])
        elif ident in self.last_signal and now - self.last_signal[ident][0] <= 25:
            modem["signal"] = self.last_signal[ident][1]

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
        if capabilities(key_for(modem)).get("PROFILE_IDLE_MBIM_RESET") != "1":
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

    def change_connection(self, modem_id, connect, apn, metric, *, options=None):
        modem = next((item for item in self.mm.read() if item["id"] == modem_id), None)
        if not modem:
            raise NetworkError("USB-модем отключён.")
        device = cellular_device(modem)
        try:
            change_link(modem, device, connect, apn, metric, runner=nmcli, label="5gmodem LCD", options=options)
        except NetworkError as error:
            if connect and not device[3]:
                failure = self.bearer_error(modem_id, apn.strip() or automatic_apn(modem))
                if failure is not None:
                    raise failure from error
            raise
        self.managed_profiles.add(device[2])
