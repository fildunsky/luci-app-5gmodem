"""Synthetic MM objects and NM profiles. No real modem, messages or uplinks."""
from base64 import b64decode
from contextlib import contextmanager
from pathlib import Path
from subprocess import CalledProcessError
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from uuid import NAMESPACE_URL, uuid5

from gi.repository import Gio, GLib

from connection import NetworkError, radio_guard
from features import Features
from luci_adapter import LuCIAdapter, modem_path
from mm_outbox import INTERVAL, MAX_AGE, MAX_TRIES, Outbox
from modem import BUS_NAME, LTE, UMTS, MODEM, MESSAGING, ROOT, SMS, USSD, ModemManager
from profile_bands import band_call
from profile_catalog import physical_profile, profile_key, resolve
from web_peer import Combined, PATH as STICK


PATH = ROOT + "/Modem/3"
SIM = ROOT + "/SIM/3"
DRAFT = ROOT + "/SMS/7"
ACTIVE = "/org/freedesktop/NetworkManager/ActiveConnection/8"
PORT = "wwan0qmi0"
PROFILE = str(uuid5(NAMESPACE_URL, "5gmodem:almond-lcd:" + PORT))
BRIDGE = "/usr/share/5gmodem/smsbridge.sh"
SWITCH = "/usr/share/5gmodem/modemswitch.sh"
USSD_SCRIPT = "/usr/share/5gmodem/ussd.sh"
CURRENT = (12, 8)
THIRD = (4, 0)
DEVICE = "/sys/devices/platform/soc@0/4080000.remoteproc/4080000.remoteproc:bam-dmux"
RADIO = """modem.generic.current-modes : allowed: 4g; preferred: none
modem.generic.supported-modes.value[1] : allowed: 3g, 4g; preferred: 4g
modem.generic.supported-modes.value[2] : allowed: 4g; preferred: none"""


class Discovery(unittest.TestCase):
    def test_device_tree_without_soc0_machine_and_without_tty(self):
        manager = ModemManager()
        props = dict(Physdev=DEVICE, Device="qcom-soc", PrimaryPort=PORT,
                     Ports=[(PORT, 6)], State=8, AccessTechnologies=LTE, Model="Test")
        manager.objects = Mock(return_value={PATH: {MODEM: props, MESSAGING: {}, USSD: {}}})
        with patch.object(Path, "read_bytes", return_value=b"test,board\0qcom,msm8916\0"), \
                patch.object(Path, "read_text", side_effect=FileNotFoundError):
            modem, = manager.read()
        self.assertEqual(modem["bus_path"], "4080000.remoteproc")
        self.assertEqual(modem["details"]["profile"], "soc/05c68916")
        self.assertEqual(resolve(modem["details"]["profile"])["band_via"], "mmcli")
        self.assertEqual(modem["control"], "qmi")
        self.assertCountEqual(modem["capabilities"], ["sms_read", "sms_write", "ussd"])

    def test_alternate_machine_and_unknown_soc(self):
        def machine(path):
            if str(path) == "/sys/bus/soc/devices/soc0/machine":
                return "Board 2 MSM8916"
            raise FileNotFoundError
        with patch.object(Path, "read_bytes", side_effect=OSError), patch.object(Path, "read_text", machine):
            self.assertEqual(physical_profile({"Device": DEVICE})[0], "soc/05c68916")
            self.assertIsNone(profile_key("/sys/devices/virtual/net/test0"))
        with patch.object(Path, "read_bytes", return_value=b"qcom,msm89160\0"), \
                patch.object(Path, "read_text", side_effect=OSError):
            self.assertIsNone(profile_key(DEVICE))

    def test_usb_on_platform_controller_keeps_its_own_profile(self):
        with TemporaryDirectory() as tmp:
            usb = Path(tmp) / "platform" / "usb0"
            usb.mkdir(parents=True)
            (usb / "subsystem").symlink_to("/sys/bus/usb")
            (usb / "idVendor").write_text("0000")
            (usb / "idProduct").write_text("0001")
            with patch.object(Path, "read_bytes", return_value=b"qcom,msm8916\0"):
                self.assertEqual(profile_key(usb / "port"), "usb/00000001")


class Operations(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.manager = ModemManager()
        self.ussd_events = []

        @contextmanager
        def watch_properties(path, interface):
            events = []
            self.ussd_events.append(events)
            yield events, lambda: None

        self.manager.watch_properties = watch_properties
        self.props = dict(PrimaryPort=PORT, DeviceIdentifier="synthetic", Sim=SIM, State=11,
                          CurrentModes=CURRENT, SupportedModes=[CURRENT, THIRD], AccessTechnologies=LTE)
        self.sim = dict(SimIdentifier="0" * 20, Imsi="0" * 15)
        self.objects = {PATH: {MODEM: self.props, MESSAGING: {"Messages": []}, USSD: {}},
                        SIM: {BUS_NAME + ".Sim": self.sim}}
        self.manager.objects = Mock(return_value=self.objects)
        self.manager.properties = Mock(side_effect=lambda path, kind: self.objects[path][kind].copy())
        self.manager.call = Mock(side_effect=self.call)
        self.features = Features(SimpleNamespace(modemmanager=self.manager), self.root)
        self.adapter = LuCIAdapter(self.features)
        self.addCleanup(self.adapter.close)
        self.modem = dict(id="mm:" + PATH, transport="mm", primary_port=PORT, name="Test",
                          statistics_id="mm:synthetic", state="connected",
                          details=dict(profile="soc/05c68916", identity=dict(iccid="0" * 20)),
                          capabilities=["sms_read", "sms_write", "ussd"])
        self.adapter.update({"modems": [self.modem]})
        self.trace = []
        self.owner = PROFILE
        self.udi = PATH
        self.active = ACTIVE
        self.state = "100 (connected)"
        self.nm = self.mock("connection.nmcli", side_effect=self.nmcli)
        self.mock("features.sleep")
        self.register = True
        self.reply = 1
        self.error = None

    def mock(self, name, **kwargs):
        mock = patch(name, **kwargs)
        self.addCleanup(mock.stop)
        return mock.start()

    def nmcli(self, *args, **kwargs):
        if args[-3:] == ("device", "show", PORT):
            return "\n".join(("gsm", self.udi, self.active, self.state if self.active == ACTIVE else "30"))
        if args[-2:] == ("apath", ACTIVE) and args[0] == "-g":
            return self.owner
        if args == ("connection", "down", "apath", ACTIVE):
            self.trace.append("down")
            self.active = "--"
            self.props["State"] = 8
        elif args == ("connection", "up", "uuid", PROFILE, "ifname", PORT):
            self.trace.append("up")
            self.active = ACTIVE
            self.props["State"] = 11
        else:
            self.fail(args)

    def call(self, path, interface, method, args=None, **kwargs):
        self.assertEqual(path, DRAFT if method == "Send" else PATH)
        if method == "SetCurrentModes":
            self.assertEqual(interface, MODEM)
            modes, = args.unpack()
            self.trace.append(modes)
            self.props.update(CurrentModes=modes, AccessTechnologies=UMTS if modes == THIRD and self.register else LTE)
            return ()
        self.trace.append(method)
        if self.error and self.error[0] == method:
            raise self.error[1]
        if method in ("Initiate", "Respond"):
            return ("example",)
        if method == "Get":
            return (self.reply,)
        if method == "Create":
            self.assertEqual(args.unpack()[0], {"number": "0000", "text": "test"})
            self.objects[PATH][MESSAGING]["Messages"] = [DRAFT]
            self.objects[DRAFT] = {SMS: dict(Number="0000", Text="test", State=0)}
            return (DRAFT,)
        return ()


class Modes(Operations):
    def change(self, errors):
        def run(path, *args):
            self.assertEqual(path, PATH)
            if args == ("-K",):
                return RADIO
            self.assertEqual(args, ("--set-allowed-modes=3g|4g", "--set-preferred-mode=4g"))
            self.trace.append("set")
            if errors:
                raise CalledProcessError(1, ["mmcli"], stderr=errors.pop(0))
        with patch("profile_bands.mmcli", side_effect=run):
            return band_call(self.modem, "setmode", ["3g|4g:4g"])

    def test_busy_retries_once_and_reuses_uuid_even_if_second_attempt_fails(self):
        self.assertEqual(self.change(["QMI: DeviceInUse"]), "ok")
        self.assertEqual(self.trace, ["set", "down", "set", "up"])
        self.trace.clear()
        with self.assertRaises(CalledProcessError):
            self.change(["device in use", "DeviceInUse"])
        self.assertEqual(self.trace, ["set", "down", "set", "up"])

    def test_success_and_timeout_never_cycle_the_link(self):
        self.change([])
        with self.assertRaises(CalledProcessError):
            self.change(["timeout"])
        self.assertEqual(self.trace, ["set", "set"])
        self.nm.assert_not_called()

    def test_never_disconnect_foreign_inactive_or_replaced_modem(self):
        for self.owner, self.active, self.udi in [("other", ACTIVE, PATH), (PROFILE, "--", PATH),
                                                 (PROFILE, ACTIVE, PATH + "1"), (PROFILE, ACTIVE, "?")]:
            with self.assertRaises(ValueError):
                self.change(["DeviceInUse"])
        self.assertEqual(self.trace, ["set"] * 4)

    def test_connecting_is_not_a_live_connection_to_bounce(self):
        self.state = "70 (connecting)"
        with self.assertRaises(ValueError):
            self.change(["Device in use"])
        self.assertEqual(self.trace, ["set"])

    def test_no_reconnect_on_reused_port(self):
        from connection import paused_link
        with self.assertRaises(NetworkError):
            with paused_link(self.modem):
                self.udi = PATH + "1"
        self.assertEqual(self.trace, ["down"])

    def test_lcd_radio_lock(self):
        self.modem["dial"] = {"busy": False}
        with patch("connection.ENDPOINT", self.root / "modems.sock"), radio_guard(self.root) as held, \
                patch("connection.monotonic", side_effect=[10, 16]):
            self.assertTrue(held)
            with self.assertRaises(ValueError):
                self.change(["DeviceInUse"])
        self.assertEqual(self.trace, ["set"])

    def test_short_lcd_poll_does_not_reject_an_interactive_change(self):
        self.modem["dial"] = {"busy": False}
        with patch("connection.ENDPOINT", self.root / "modems.sock"), \
                patch("connection.fcntl.flock", side_effect=[BlockingIOError(), None]), \
                patch("connection.sleep") as wait:
            self.assertEqual(self.change(["DeviceInUse"]), "ok")
        wait.assert_called_once()
        self.assertEqual(self.trace, ["set", "down", "set", "up"])


class Ussd(Operations):
    def send(self):
        return self.adapter.call_device("ussd.start", {"code": "*000#"}, self.modem)

    def test_profile_default_and_per_modem_override_survive_renumbering(self):
        self.modem["details"]["profile"] = "usb/1bc71040"
        self.assertTrue(self.adapter.exec(SWITCH, ["ussdsupport"])["via_3g"])
        self.assertEqual(self.send()["text"], "example")
        self.assertEqual(self.trace, ["down", THIRD, "Initiate", "Get", CURRENT, "up"])
        self.adapter.exec(SWITCH, ["smsopt", "ussd_3g=0", "for=" + modem_path(self.modem)])
        reopened = LuCIAdapter(self.features)
        self.addCleanup(reopened.close)
        self.assertFalse(reopened.ussd_3g(dict(self.modem, id="mm:" + PATH + "9")))
        self.assertTrue(reopened.ussd_3g(dict(self.modem, statistics_id="mm:second")))

    def test_enabled_on_soc_web_restores_without_bringing_up_idle_modem(self):
        self.props["State"] = 8
        self.adapter.exec(SWITCH, ["smsopt", "ussd_3g=1", "for=" + modem_path(self.modem)])
        self.adapter.exec(USSD_SCRIPT, ["mm", "3", "initiate", "*000#"])
        self.adapter.ussd_jobs[self.modem["id"]].result(2)
        self.assertEqual(b64decode(self.adapter.exec(USSD_SCRIPT, ["status"])["out"]), b"example")
        self.assertEqual(self.trace, [THIRD, "Initiate", "Get", CURRENT])
        self.nm.assert_not_called()

    def test_normal_ussd_can_continue_without_switching(self):
        self.reply = 3
        self.assertTrue(self.send()["reply"])
        self.adapter.call_device("ussd.reply", {"code": "1"}, self.modem)
        self.adapter.call_device("ussd.cancel", {}, self.modem)
        self.assertEqual(self.trace, ["Initiate", "Get", "Respond", "Get", "Cancel", "Get"])

    def test_missing_original_unsupported_mode_or_already_3g(self):
        self.adapter.set_ussd_3g(self.modem, True)
        for modes, allowed, access in [((), [THIRD], LTE), (CURRENT, [], LTE), (CURRENT, [THIRD], UMTS)]:
            self.props.update(CurrentModes=modes, SupportedModes=allowed, AccessTechnologies=access)
            self.send()
        self.assertEqual(self.trace, ["Initiate", "Get"] * 3)
        self.nm.assert_not_called()

    def test_restore_after_network_error_and_no_registration(self):
        self.adapter.set_ussd_3g(self.modem, True)
        self.error = ("Initiate", GLib.Error("test"))
        with self.assertRaises(GLib.Error):
            self.send()
        self.assertEqual(self.trace, ["down", THIRD, "Initiate", CURRENT, "up"])
        self.register = False
        self.trace.clear()
        with self.assertRaisesRegex(ValueError, "3G"):
            self.send()
        self.assertEqual(self.trace, ["down", THIRD, CURRENT, "up"])

    def test_slow_3g_registration_still_sends_once_and_restores(self):
        self.adapter.set_ussd_3g(self.modem, True)
        self.register = False
        elapsed = 0

        def wait(seconds):
            nonlocal elapsed
            elapsed += seconds
            if elapsed >= 28:
                self.props.update(State=8, AccessTechnologies=UMTS)

        with patch("features.sleep", side_effect=wait):
            self.send()
        self.assertEqual(elapsed, 28)
        self.assertEqual(self.trace, ["down", THIRD, "Initiate", "Get", CURRENT, "up"])

    def test_restore_retries_transient_error_without_repeating_the_request(self):
        self.adapter.set_ussd_3g(self.modem, True)
        def temporary(path, interface, method, args=None, **kwargs):
            if method == "SetCurrentModes" and args.unpack()[0] == CURRENT:
                self.manager.call.side_effect = self.call
                raise GLib.Error("busy")
            return self.call(path, interface, method, args, **kwargs)
        self.manager.call.side_effect = temporary
        self.send()
        self.assertEqual(self.trace, ["down", THIRD, "Initiate", "Get", CURRENT, "up"])

    def test_stale_mm_index_cannot_send(self):
        self.assertIn("error", self.adapter.exec(USSD_SCRIPT, ["mm", "8", "initiate", "*000#"]))
        with self.assertRaises(ValueError):
            self.adapter.exec("/usr/bin/mmcli", ["-m", "8", "--3gpp-ussd-cancel"])
        self.assertEqual(self.trace, [])

    def test_external_link_is_not_stopped_by_temporary_mode(self):
        self.adapter.set_ussd_3g(self.modem, True)
        self.owner = "external"
        with self.assertRaises(ValueError):
            self.send()
        self.assertEqual(self.trace, [])

    def test_aborted_ussd_ignores_stale_network_notification(self):
        def call(path, interface, method, args=None, **kwargs):
            if method == "Initiate":
                raise GLib.Error("Aborted: USSD terminated by network")
            if method == "Get" and args and args.unpack() == (USSD, "NetworkNotification"):
                return ("Old balance: 50",)
            return (1,)

        with patch.object(self.manager, "call", side_effect=call):
            with self.assertRaisesRegex(GLib.Error, "Aborted"):
                self.send()

    def test_aborted_ussd_returns_repeated_fresh_network_notification(self):
        calls = []

        def call(path, interface, method, args=None, **kwargs):
            calls.append(method)
            if method == "Initiate":
                self.ussd_events[-1].append({"NetworkNotification": "Balance: 100"})
                raise GLib.Error("Aborted: USSD terminated by network")
            return (1,)

        with patch.object(self.manager, "call", side_effect=call):
            self.assertEqual(self.send(), {"text": "Balance: 100", "reply": False})
            self.assertEqual(self.send(), {"text": "Balance: 100", "reply": False})
        self.assertEqual(calls, ["Initiate", "Initiate"])

    def test_wrong_state_cancels_stale_session_and_retries_once(self):
        calls = []

        def call(path, interface, method, args=None, **kwargs):
            calls.append(method)
            if method == "Initiate" and calls.count("Initiate") == 1:
                raise GLib.Error("WrongState")
            if method == "Initiate":
                return ("Recovered",)
            if method == "Get":
                return (1,)
            return ()

        with patch.object(self.manager, "call", side_effect=call):
            self.assertEqual(self.send(), {"text": "Recovered", "reply": False})
        self.assertEqual(calls, ["Initiate", "Cancel", "Initiate", "Get"])

    def test_state_read_failure_never_repeats_accepted_ussd(self):
        with patch.object(self.manager, "call", side_effect=[("ok",), GLib.Error("WrongState")]) as call:
            with self.assertRaisesRegex(GLib.Error, "WrongState"):
                self.send()
        self.assertEqual([c.args[2] for c in call.call_args_list], ["Initiate", "Get"])

    def test_failed_watch_restores_thread_context(self):
        before = GLib.MainContext.get_thread_default()
        manager = ModemManager()
        manager.bus = Mock()
        manager.bus.signal_subscribe.side_effect = GLib.Error("Unavailable")
        with self.assertRaises(GLib.Error), manager.watch_properties("/test", USSD):
            self.fail("unexpected subscription")
        self.assertEqual(GLib.MainContext.get_thread_default(), before)

    def test_cancel_error_propagates(self):
        def call(path, interface, method, args=None, **kwargs):
            if method == "Cancel":
                raise GLib.Error("Failed")
            return ()

        with patch.object(self.manager, "call", side_effect=call):
            with self.assertRaisesRegex(GLib.Error, "Failed"):
                self.adapter.call_device("ussd.cancel", {}, self.modem)


class Messages(Operations):
    def setUp(self):
        super().setUp()
        self.clock = self.mock("mm_outbox.time", return_value=2000000000)
        self.box = self.features.outbox
        self.busy = Gio.DBusError.new_for_dbus_error(BUS_NAME + ".Error.Core.Retry", "later")

    def send(self):
        return self.adapter.exec(BRIDGE, ["send", "0000", "test", ""])

    def listing(self):
        return self.adapter.exec(BRIDGE, ["queue-list"])["queued"]

    def retry(self):
        self.clock.return_value += INTERVAL
        self.box.retry(self.manager, [self.modem])

    def test_success_matches_sms_page(self):
        self.assertEqual(self.send(), "sms sent sucessfully")
        self.assertEqual(self.listing(), [])
        self.assertEqual(self.trace, ["Create", "Send"])

    def test_sms_text_cannot_select_another_modem(self):
        other = dict(self.modem, id="mm:" + PATH + "5")
        self.adapter.update({"modems": [self.modem, other]})
        with patch.object(self.adapter, "call_device", return_value={}) as send:
            for body in ["for=" + modem_path(other), "/dev/5gmodem/" + modem_path(other)]:
                self.adapter.exec(BRIDGE, ["send", "0000", body, ""])
                send.assert_called_with("sms.send", dict(number="0000", text=body), self.modem)
            combined = Combined(Mock(), self.adapter)
            combined.active = modem_path(other)
            combined.exec(BRIDGE, ["send", "0000", "for=" + STICK])
            combined.stick.exec.assert_not_called()
            self.assertEqual(send.call_args.args[-1], other)

    def test_background_worker_uses_live_owner_after_switch_and_renumbering(self):
        self.error = ("Create", self.busy)
        self.send()
        self.error = None
        other = dict(self.modem, statistics_id="mm:other")
        new = dict(self.modem, id="mm:" + PATH + "5")
        self.objects[PATH + "5"] = self.objects.pop(PATH)
        self.objects[PATH] = {MODEM: dict(self.props, DeviceIdentifier="other"), MESSAGING: {}}
        self.manager.call = Mock(side_effect=[(DRAFT,), ()])
        self.clock.return_value += INTERVAL
        self.adapter.active = modem_path(other)
        with patch.object(self.adapter.executor, "submit", side_effect=lambda fn, *args: fn(*args)):
            self.adapter.update({"modems": [other, new]})
        self.assertEqual([x.args[0] for x in self.manager.call.call_args_list], [PATH + "5", DRAFT])
        self.assertEqual(self.box.listing(new), [])

    def test_multipart_send_never_replays_potentially_submitted_parts(self):
        self.manager.call = Mock(side_effect=[(DRAFT,), self.busy])
        with self.assertRaisesRegex(ValueError, "unknown"):
            self.adapter.exec(BRIDGE, ["send", "0000", "a" * 161, ""])
        self.retry()
        self.assertEqual(self.manager.call.call_count, 2)

    def test_queue_survives_restart_and_tab_change(self):
        self.error = ("Send", self.busy)
        self.assertEqual(self.send(), "sms queued")
        self.assertEqual(self.listing(), [dict(to="0000", state="queued", tries=0)])
        file, = self.box.directory.glob("*.sms")
        self.assertEqual(file.stat().st_mode & 0o777, 0o600)
        self.assertNotIn(self.sim["SimIdentifier"], file.read_text())
        self.box = Outbox(self.box.directory)
        self.adapter.active = "other"
        self.error = None
        self.box.retry(self.manager, [self.modem])
        self.assertEqual(self.trace, ["Create", "Send"])
        self.retry()
        self.retry()
        self.assertEqual(self.trace, ["Create", "Send", "Send"])
        self.assertEqual(self.listing(), [])

    def test_wait_for_original_sim_and_device(self):
        self.error = ("Create", self.busy)
        self.send()
        self.error = None
        self.sim["SimIdentifier"] = "1" * 20
        self.retry()
        self.sim["SimIdentifier"] = "0" * 20
        self.props["DeviceIdentifier"] = "other"
        self.retry()
        self.props.update(DeviceIdentifier="synthetic", State=7)
        self.retry()
        self.assertEqual(self.trace, ["Create"])
        self.props.update(State=8)
        self.retry()
        self.assertEqual(self.trace, ["Create", "Create", "Send"])

    def test_timeout_before_or_during_retry_is_never_replayed(self):
        self.error = ("Send", GLib.Error("timeout"))
        with self.assertRaisesRegex(ValueError, "unknown"):
            self.send()
        self.assertEqual(self.listing(), [])
        self.error = ("Create", self.busy)
        self.send()
        self.error = ("Send", GLib.Error("timeout"))
        self.retry()
        self.error = None
        self.retry()
        self.assertEqual(self.listing()[0]["state"], "unknown")
        self.assertEqual(self.trace.count("Send"), 2)

    def test_attempts_and_expiry_are_bounded(self):
        self.error = ("Create", self.busy)
        self.send()
        for _ in range(MAX_TRIES + 1):
            self.retry()
        self.assertEqual(len(self.trace), MAX_TRIES + 1)
        self.assertEqual(self.listing(), [])
        self.send()
        self.clock.return_value += MAX_AGE
        self.retry()
        self.assertEqual(self.listing(), [])
        self.assertEqual(len(self.trace), MAX_TRIES + 2)

    def test_no_automatic_send_without_stable_identity(self):
        self.modem["details"]["identity"] = {}
        self.error = ("Create", self.busy)
        with self.assertRaises(ValueError):
            self.send()
        self.retry()
        self.assertEqual(self.trace, ["Create"])
