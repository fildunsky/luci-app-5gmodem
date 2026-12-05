import json
from pathlib import Path
import tempfile
import unittest
from subprocess import CompletedProcess
from unittest.mock import patch

from almond_backend import AlmondBackend, DialError, NetworkError, PHONE_FAILURE, Telemetry, automatic_apn, lt4120_band
from modem import BEARER, MODEM, ModemManager


MODEM_PATH = "/org/freedesktop/ModemManager1/Modem/1"
ACTIVE_PATH = "/org/freedesktop/NetworkManager/ActiveConnection/1"
MODEM_ID = "mm:" + MODEM_PATH
MODEM_ROW = {"id": MODEM_ID, "primary_port": "cdc-wdm0", "sim_state": "ready", "state": "registered"}


class AlmondBackendTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "tele.json"
        self.backend = AlmondBackend(self.path)

    def test_only_a_usb_modem_becomes_a_candidate_and_can_reappear(self):
        manager = ModemManager()
        unrelated = {"org.freedesktop.UDisks2.Block": {}}
        cellular = {MODEM: {"Model": "Test modem", "Device": "/sys/usb", "PrimaryPort": "cdc-wdm0", "State": 8}}
        states = [{}, {"/storage": unrelated}, {MODEM_PATH: cellular}, {}, {MODEM_PATH: cellular}]
        with patch.object(manager, "objects", side_effect=states), patch("modem.usb_device", return_value=True):
            self.assertEqual(manager.read(), [])
            self.assertEqual(manager.read(), [])
            self.assertEqual(manager.read()[0]["primary_port"], "cdc-wdm0")
            self.assertEqual(manager.read(), [])
            self.assertEqual(manager.read()[0]["id"], MODEM_ID)

    def test_bearer_details_can_live_outside_the_modem_object_snapshot(self):
        manager = ModemManager()
        bearer = "/org/freedesktop/ModemManager1/Bearer/1"
        objects = {MODEM_PATH: {MODEM: {"Device": "/sys/usb", "State": 11, "Bearers": [bearer]}}}
        bearer_data = {"Connected": True, "Interface": "wwan0", "Stats": {"duration": 120}}
        with (
            patch.object(manager, "objects", return_value=objects),
            patch.object(manager, "call", return_value=(bearer_data,)),
            patch("modem.usb_device", return_value=True),
            patch("modem.interface_network", return_value={"interface": "wwan0", "ipv4": "192.0.2.1"}),
        ):
            connection = manager.read()[0]["connection"]
        self.assertEqual(connection["ipv4"], "192.0.2.1")
        self.assertEqual(connection["seconds"], 120)

    def test_telemetry_removes_stale_values_and_keeps_counters_in_bytes_per_second(self):
        tele = Telemetry(self.path)
        model = {**MODEM_ROW, "name": "Test modem", "mode": "5G | 4G", "signal": 0, "state": "connected",
                 "phone": "000000000000000", "metrics": {"values": {"rsrp": -92.4, "sinr": 11.1}},
                 "connection": {"interface": "wwan0", "rx_bytes": 100, "tx_bytes": 200}}
        with patch("almond_backend.monotonic", side_effect=[10, 15, 20]):
            tele.publish(model)
            self.assertEqual(json.loads(self.path.read_text()),
                             {"model": "Test modem", "sig": 0, "mode": "5G NSA", "sim_state": "ready",
                              "rsrp": -92, "sinr": 11})
            model["connection"].update(rx_bytes=200, tx_bytes=200)
            tele.publish(model)
            current = json.loads(self.path.read_text())
            self.assertEqual((current["rx"], current["tx"]), (20, 0))
            tele.publish(None)
            self.assertEqual(json.loads(self.path.read_text()), {})
            tele.publish(model)
            self.assertNotIn("rx", json.loads(self.path.read_text()))

    def test_connect_applies_metric_only_to_the_mobile_profile(self):
        with patch.object(self.backend.mm, "read", return_value=[MODEM_ROW]), \
                patch("almond_backend.nmcli", side_effect=[f"gsm\n{MODEM_PATH}\n", "", "", ""]) as nm:
            self.backend.change_connection(MODEM_ID, True, "internet", 850)
        create = nm.call_args_list[2].args
        self.assertEqual(create[:8], ("connection", "add", "save", "yes", "type", "gsm", "ifname", "cdc-wdm0"))
        self.assertEqual(create[-8:], ("gsm.apn", "internet", "gsm.auto-config", "no",
                                       "ipv4.route-metric", "850", "ipv6.route-metric", "850"))
        self.assertEqual(nm.call_args_list[3].args[-2:], ("ifname", "cdc-wdm0"))
        self.assertIn(("connection.autoconnect", "no"), list(zip(create, create[1:])))
        self.assertEqual(nm.call_count, 4)

    def test_lt4120_band_requires_shared_mbim_proxy_and_unambiguous_lte_band(self):
        socket = "00000000: 00000002 00000000 00010000 0001 01 123 @mbim-proxy\n"
        result = CompletedProcess([], 0, "Active Band Class: 'eutran-7'\n", "")
        with (patch("almond_backend.which", return_value="/usr/bin/qmicli"),
              patch("almond_backend.Path.resolve", return_value=Path("/fake/cdc_mbim")),
              patch("almond_backend.Path.read_text", return_value=socket) as sockets,
              patch("almond_backend.run", return_value=result) as command):
            self.assertEqual(lt4120_band("cdc-wdm0"), "B7")
            self.assertEqual(command.call_args.args[0],
                             ["/usr/bin/qmicli", "-p", "--device-open-mbim", "-d", "/dev/cdc-wdm0",
                              "--nas-get-rf-band-info"])
            result.stdout += "Active Band Class: 'eutran-3'\n"
            self.assertIsNone(lt4120_band("cdc-wdm0"))
            command.reset_mock()
            sockets.return_value = socket.replace("00010000", "00000000")
            self.assertIsNone(lt4120_band("cdc-wdm0"))
            command.assert_not_called()

    def test_publishes_only_fresh_reported_band_for_the_matching_modem(self):
        modem = {**MODEM_ROW, "state": "connected", "mode": "4G", "details": {"usb_id": "03f0:9d1d"}}
        with patch("almond_backend.lt4120_band", side_effect=["B7", None]) as query, \
                patch("almond_backend.monotonic", side_effect=[10, 15, 26]):
            for expected in ("B7", "B7", None):
                sample = dict(modem)
                self.backend.fill_band(sample)
                self.backend.telemetry.publish(sample)
                payload = json.loads(self.path.read_text())
                self.assertEqual(payload.get("band"), expected)
                self.assertNotIn("ca", payload)
                self.assertNotIn("temp", payload)
            self.backend.fill_band(None)
            self.backend.fill_band({**modem, "details": {"usb_id": "ffff:ffff"}})
            self.assertEqual(query.call_count, 2)

    def test_migrates_only_the_managed_profile_away_from_nm_autoconnect(self):
        with patch("almond_backend.nmcli", side_effect=["ours\nother", "yes", ""]) as nm:
            self.backend.claim_profile("ours")
            self.backend.claim_profile("ours")
        self.assertEqual(nm.call_count, 3)
        self.assertEqual(nm.call_args.args, ("connection", "modify", "uuid", "ours", "connection.autoconnect", "no"))

    def test_reads_mbim_error_only_for_the_requested_apn(self):
        other = {"Properties": {"apn": "other"}, "ConnectionError": ("wrong", "wrong error")}
        failure = {"Properties": {"apn": "internet"}, "ConnectionError": (PHONE_FAILURE, "MBIM failure")}
        with patch.object(self.backend.mm, "properties", side_effect=[{"State": 8, "Bearers": ["/first", "/second"]},
                                                                      other, failure]) as properties:
            error = self.backend.bearer_error(MODEM_ID, "internet")
        self.assertIsInstance(error, DialError)
        self.assertEqual(error.code, PHONE_FAILURE)
        self.assertEqual(properties.call_args.args, ("/second", BEARER))

    def test_resets_only_idle_hp_mbim_with_wwan_enabled(self):
        hp = {**MODEM_ROW, "details": {"usb_id": "03f0:9d1d"}}
        with (patch("almond_backend.cellular_device", return_value=("cdc-wdm0", "", "ours", None)),
              patch("almond_backend.Path.resolve", return_value=Path("/fake/cdc_mbim")),
              patch("almond_backend.nmcli", return_value="enabled"),
              patch.object(self.backend.mm, "properties", side_effect=[{"State": 8}, {"State": 10}]),
              patch.object(self.backend.mm, "call") as call):
            self.assertTrue(self.backend.reset_failed_mbim(hp))
            self.assertFalse(self.backend.reset_failed_mbim(hp))
            self.assertFalse(self.backend.reset_failed_mbim(MODEM_ROW))
        call.assert_called_once_with(MODEM_PATH, MODEM, "Reset", timeout=20000)

    def test_disconnect_targets_only_the_lcd_active_connection(self):
        active = f"gsm\n{MODEM_PATH}\n{ACTIVE_PATH}"
        with patch.object(self.backend.mm, "read", return_value=[MODEM_ROW]), \
                patch("almond_backend.nmcli", side_effect=[active, "other-uuid"]) as nm:
            with self.assertRaises(NetworkError):
                self.backend.change_connection(MODEM_ID, False, "", 700)
            self.assertEqual(nm.call_count, 2)
        with patch.object(self.backend.mm, "read", return_value=[MODEM_ROW]), \
                patch("almond_backend.cellular_device", return_value=("cdc-wdm0", ACTIVE_PATH, "ours", "ours")), \
                patch("almond_backend.nmcli") as nm:
            self.backend.change_connection(MODEM_ID, False, "", 700)
            self.assertEqual(nm.call_args_list[0].args, ("connection", "modify", "uuid", "ours",
                                                          "connection.autoconnect", "no"))
            self.assertEqual(nm.call_args.args, ("connection", "down", "apath", ACTIVE_PATH))

    def test_auto_apn_prefers_home_plmn_and_uses_project_override(self):
        self.assertEqual(automatic_apn({"home_plmn": "25002", "operator_code": "25099", "roaming": True}), "internet")
        self.assertEqual(automatic_apn({"operator_code": "25002", "roaming": True}), "")

    def test_idle_modem_enables_radio_without_dialing_and_respects_wwan_switch(self):
        state = {**MODEM_ROW, "state": "disabled"}
        with patch("almond_backend.nmcli", side_effect=["disabled", "enabled"]) as nm, \
                patch.object(self.backend.mm, "call") as call:
            blocked = dict(state)
            self.backend.prepare_radio(blocked)
            self.assertTrue(blocked["radio_blocked"])
            call.assert_not_called()
            self.backend.prepare_radio(state)
            self.assertEqual(state["state"], "enabling")
            self.assertEqual(call.call_args.args[:3], (MODEM_PATH, MODEM, "Enable"))
            self.assertEqual(call.call_args.args[3].unpack(), (True,))
            self.backend.prepare_radio(state)
            call.assert_called_once()
            self.assertEqual([entry.args for entry in nm.call_args_list], [("radio", "wwan")] * 2)


if __name__ == "__main__":
    unittest.main()
