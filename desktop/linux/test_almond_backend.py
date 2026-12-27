import json
from pathlib import Path
import tempfile
import unittest
from subprocess import CompletedProcess
from unittest.mock import patch

from almond_backend import AlmondBackend, DialError, NetworkError, PHONE_FAILURE, Telemetry, automatic_apn
from profile_probes import ts_temperature, parse_mbim_cells, proxy_band, proxy_cells, proxy_nas
from modem import BEARER, LTE, MODEM, NR, SIGNAL, ModemManager, measurements, network_modem
from modem_snapshot import publish_panel, display_panel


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

    @patch('modem_snapshot.monotonic', return_value=101)
    def test_web_panel_snapshot_private_short_lived_and_tied_to_usb(self, clock):
        usb = self.path.parent
        path = usb / 'panel.json'
        (usb / '1-2').mkdir()
        number = usb / '1-2' / 'devnum'
        number.write_text('7')
        panel = dict(id='web_1-2_7', name='Example', mode='LTE B3', state='connected', signal=78,
                     luci=dict(operator_mcc='001', operator_mnc='01', pci='0', pband='B3',
                               imei='000000000000000', phone='0000000000', imsi='000000000000000'),
                     metrics=dict(values=dict(rsrp='-85')), connection=dict(interface='usb0', ipv4='192.0.2.2'),
                     inbox=['Private'])
        publish_panel(panel, 100, path)
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertNotRegex(path.read_text(), '0000000000|Private|imei|imsi|phone')
        row = display_panel(path, usb)
        self.assertEqual((row['mode'], row['operator_code'], row['serving_cell']['pci']), ('LTE', '00101', '0'))
        with patch.object(self.backend.mm, 'read', return_value=[]), patch('almond_backend.display_panel', return_value=row):
            self.assertIsNone(self.backend.read())
            self.assertEqual(self.backend.modems, [])
            tele = json.loads(self.path.read_text())
            self.assertEqual((tele['model'], tele['mode'], tele['band'], tele['rsrp']), ('Example','LTE','B3',-85))
        clock.return_value = 125
        self.assertIsNone(display_panel(path, usb))
        clock.return_value = 102
        number.write_text('8')
        self.assertIsNone(display_panel(path, usb))
        publish_panel(None, 0, path)
        self.assertFalse(path.exists())

    def test_one_name_for_tab_network_card_and_telemetry(self):
        from features import Features
        from luci_adapter import LuCIAdapter, metrics
        modem = network_modem({MODEM: {"Model": "HP lt4120 Snapdragon X5 LTE"}}, "usb/03f09d1d")
        modem.update(id="mm:test", transport="mm", capabilities=[])
        adapter = LuCIAdapter(Features(None, self.path.parent))
        self.addCleanup(adapter.close)
        adapter.snapshots = ([modem], 0)
        self.backend.telemetry.publish(modem)
        self.assertEqual(adapter.modems()[0]["model"], "HP lt4120")
        self.assertEqual(metrics(modem, 0)["modem"], "HP lt4120")
        self.assertEqual(json.loads(self.path.read_text())["model"], "HP lt4120")

    def test_signal_uses_openwrt_scale_instead_of_modemmanager_percentage(self):
        interfaces = {
            MODEM: {"AccessTechnologies": LTE, "State": 11, "SignalQuality": (18, True)},
            SIGNAL: {"Lte": {"rsrp": -105, "rsrq": -12, "snr": 9}},
        }
        modem = network_modem(interfaces)
        self.assertEqual(modem["signal"], 66)
        self.backend.telemetry.publish(modem)
        self.assertEqual(json.loads(self.path.read_text())["sig"], 66)
        del interfaces[SIGNAL]
        self.assertEqual(network_modem(interfaces)["signal"], 18)
        interfaces[MODEM]["SignalQuality"] = (18, False)
        self.assertIsNone(network_modem(interfaces)["signal"])

    def test_signal_scores_nsa_on_the_lte_anchor(self):
        modem = network_modem({
            MODEM: {"AccessTechnologies": LTE | NR, "State": 11, "SignalQuality": (18, True)},
            SIGNAL: {"Lte": {"rsrp": -105, "rsrq": -12}, "Nr5g": {"rsrp": -85, "rsrq": -31}},
        })
        self.assertEqual(modem["signal"], 66)
        self.assertEqual(modem["metrics"]["rat"], "nr")

    def test_lt4120_neighbors_are_keyed_by_channel_and_pci(self):
        report = """Intrafrequency LTE Info:
    Tracking Area Code: '123'
    Global Cell ID: '456'
    EUTRA Absolute RF Channel Number: '1300'
    Serving Cell ID: '12'
    Cell [0]:
        Physical Cell ID: '12'
        RSRP: '-81.0' dBm
    Cell [1]:
        Physical Cell ID: '0'
        RSRP: '-103.5' dBm
        RSRQ: '-14.5' dB
Interfrequency LTE Info:
    Frequency [0]:
        EUTRA Absolute RF Channel Number: '1650'
        Cell [0]:
            Physical Cell ID: '12'
            RSSI: '-85.2' dBm
    Frequency [1]:
        Cell [0]:
            Physical Cell ID: '15'
            RSSI: '-95.2' dBm
LTE Info Neighboring GERAN:
    Cell [0]:
        RSSI: '-70.0' dBm
"""
        self.assertEqual(parse_mbim_cells(report), (
            {"earfcn": 1300, "pci": 12, "tac": 123, "id": 456, "rsrp": -81.0},
            [{"earfcn": 1300, "pci": 0, "band": "B3", "rsrp": -103.5, "rsrq": -14.5},
             {"earfcn": 1650, "pci": 12, "band": "B3", "rssi": -85.2}],
        ))
        self.assertEqual(parse_mbim_cells(report.replace("Serving Cell ID: '12'", "")), ({}, []))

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

    def test_active_bearer_bytes_only_when_both_driver_counters_are_empty(self):
        manager = ModemManager()
        active = "/org/freedesktop/ModemManager1/Bearer/1"
        stale = "/org/freedesktop/ModemManager1/Bearer/0"
        objects = {
            MODEM_PATH: {MODEM: {"State": 11, "Bearers": [stale, active]}},
            stale: {BEARER: {"Connected": False, "Interface": "wwan0",
                             "Stats": {"rx-bytes": 999, "tx-bytes": 999}}},
            active: {BEARER: {"Connected": True, "Interface": "wwan0"}},
        }
        cases = [
            ((0, 0), (120, 45), (120, 45)),
            ((10, 0), (120, 45), (10, 0)),
            ((0, 9), (120, 45), (0, 9)),
            ((0, 0), (120, None), (0, 0)),
            ((0, 0), (-1, 45), (0, 0)),
        ]
        for driver, stats, expected in cases:
            objects[active][BEARER]["Stats"] = {"rx-bytes": stats[0], "tx-bytes": stats[1],
                                                "total-rx-bytes": 9999, "total-tx-bytes": 9999}
            network = dict(interface="wwan0", rx_bytes=driver[0], tx_bytes=driver[1])
            with self.subTest(driver=driver, stats=stats), patch.object(manager, "objects", return_value=objects), \
                    patch("modem.usb_device", return_value=True), patch("modem.interface_network", return_value=network):
                link = manager.read()[0]["connection"]
                self.assertEqual((link["rx_bytes"], link["tx_bytes"]), expected)

    @patch('modem.time', return_value=1000)
    def test_mm_time_between_samples_and_after_reconnect(self, now):
        from modem import bearer_seconds
        for duration, start, expected in [(0, 991, 9), (29, 961, 39), (29, 1002, 29),
                                          (29, 90, 29), (0, 999, 1), (12, 0, 12)]:
            self.assertEqual(bearer_seconds({'duration': duration, 'start-date': start}), expected)
        self.assertEqual(bearer_seconds({'duration': 33}), 33)
        self.assertIsNone(bearer_seconds({}))

    def test_telemetry_removes_stale_values_and_keeps_counters_in_bytes_per_second(self):
        tele = Telemetry(self.path)
        model = {**MODEM_ROW, "name": "Test modem", "mode": "5G | 4G", "signal": 0, "state": "connected",
                 "phone": "000000000000000",
                 "metrics": measurements(LTE, {"Lte": {"rssi": -69.0, "rsrp": -92.4, "snr": 11.1}}),
                 "connection": {"interface": "wwan0", "rx_bytes": 100, "tx_bytes": 200}}
        with patch("telemetry.monotonic", side_effect=[10, 15, 20]):
            tele.publish(model)
            self.assertEqual(json.loads(self.path.read_text()),
                             {"model": "Test modem", "sig": 0, "mode": "5G NSA", "sim_state": "ready",
                              "csq": 22, "rssi": -69, "rsrp": -92, "sinr": 11})
            model["connection"].update(rx_bytes=200, tx_bytes=200)
            tele.publish(model)
            current = json.loads(self.path.read_text())
            self.assertEqual((current["rx"], current["tx"]), (20, 0))
            tele.publish(None)
            self.assertEqual(json.loads(self.path.read_text()), {})
            tele.publish(model)
            self.assertNotIn("rx", json.loads(self.path.read_text()))

    def test_csq_follows_openwrt_rssi_limits(self):
        for rssi, expected in ((-125, 0), (-113, 0), (-70.2, 21), (-51, 31), (-40, 31),
                               (None, None), (float("nan"), None), (0, None)):
            with self.subTest(rssi=rssi):
                result = measurements(LTE, {"Lte": {"rssi": rssi, "rsrp": -90}})
                self.assertEqual(result["values"].get("csq"), expected)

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
        with (patch("profile_probes.which", return_value="/usr/bin/qmicli"),
              patch("profile_probes.Path.resolve", return_value=Path("/fake/cdc_mbim")),
              patch("profile_probes.Path.read_text", return_value=socket) as sockets,
              patch("profile_probes.run", return_value=result) as command):
            self.assertEqual(proxy_band("cdc-wdm0"), "B7")
            self.assertEqual(command.call_args.args[0],
                             ["/usr/bin/qmicli", "-p", "--device-open-mbim", "-d", "/dev/cdc-wdm0",
                              "--nas-get-rf-band-info"])
            result.stdout += "Active Band Class: 'eutran-3'\n"
            self.assertIsNone(proxy_band("cdc-wdm0"))
            command.reset_mock()
            sockets.return_value = socket.replace("00010000", "00000000")
            self.assertIsNone(proxy_band("cdc-wdm0"))
            command.assert_not_called()

    def test_stale_mbim_listener_invalidates_measurements(self):
        from profile_probes import mbim_base_cells
        socket = "00: 00000002 00000000 00010000 0001 01 123 @mbim-proxy\n"
        with (patch("profile_probes.which", return_value="/usr/bin/mbimcli"),
              patch("profile_probes.Path.resolve", return_value=Path("/fake/cdc_mbim")),
              patch("profile_probes.Path.read_text") as sockets,
              patch("profile_probes.run", return_value=CompletedProcess([], 0, "data", "")) as cmd,
              patch("profile_probes.parse_mbim_cells") as parse):
            sockets.return_value = ""
            self.assertEqual(mbim_base_cells("cdc-wdm0"), ({}, []))
            cmd.assert_not_called()
            sockets.side_effect = [socket, socket.replace("123", "124"), socket, ""]
            self.assertEqual(mbim_base_cells("cdc-wdm0"), ({}, []))
            parse.assert_not_called()
            self.assertIsNone(proxy_nas("cdc-wdm0", "--nas-get-signal-info"))
            self.assertEqual(cmd.call_count, 2)

    def test_native_qmi_uses_only_the_matching_proxy_for_nas_and_temperature(self):
        listener = "00000000: 00000002 00000000 00010000 0001 01 123 @qmi-proxy\n"
        result = CompletedProcess([], 0, "Active Band Class: 'eutran-3'\n", "")
        with (patch("profile_probes.which", return_value="/usr/bin/qmicli"),
              patch("profile_probes.Path.resolve", return_value=Path("/fake/qmi_wwan")) as driver,
              patch("profile_probes.Path.read_text", return_value=listener) as sockets,
              patch("profile_probes.run", return_value=result) as command):
            self.assertIsNone(proxy_nas("cdc-wdm0", "--nas-get-signal-info", require="mbim"))
            command.assert_not_called()
            self.assertEqual(proxy_band("cdc-wdm0"), "B3")
            self.assertEqual(command.call_args.args[0],
                             ["/usr/bin/qmicli", "-p", "--device-open-qmi", "-d", "/dev/cdc-wdm0",
                              "--nas-get-rf-band-info"])
            with patch("profile_probes.parse_mbim_cells"):
                proxy_cells("cdc-wdm0")
            self.assertEqual(command.call_args.args[0][-1], "--nas-get-cell-location-info")
            result.stdout = "31.0\n"
            self.assertEqual(ts_temperature("cdc-wdm0", ["pa"]), 31)
            self.assertEqual(command.call_args.args[0][-3:], ["--qmi", "/dev/cdc-wdm0", "pa"])
            command.reset_mock()
            sockets.return_value = listener.replace("@qmi-proxy", "@mbim-proxy")
            self.assertIsNone(proxy_band("cdc-wdm0"))
            self.assertIsNone(ts_temperature("cdc-wdm0", ["pa"]))
            driver.return_value = Path("/fake/other")
            self.assertIsNone(proxy_band("cdc-wdm0"))
            command.assert_not_called()

    def test_publishes_only_fresh_reported_band_for_the_matching_modem(self):
        modem = {**MODEM_ROW, "state": "connected", "mode": "4G", "details": {"usb_id": "03f0:9d1d"}}
        with patch("profile_probes.proxy_band", side_effect=["B7", None]) as query, \
                patch("profile_probes.monotonic", side_effect=[10, 15, 26]):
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

    def test_temperature_requires_the_active_mbim_proxy_and_rejects_fault_readings(self):
        result = CompletedProcess([], 0, "28.0\n", "")
        with patch("profile_probes.proxy_transport", return_value=None) as proxy, \
                patch("profile_probes.run", return_value=result) as command:
            self.assertIsNone(ts_temperature("cdc-wdm0", ["pa", "pa_1"]))
            command.assert_not_called()
            proxy.return_value = "mbim"
            self.assertEqual(ts_temperature("cdc-wdm0", ["pa", "pa_1"]), 28)
            self.assertEqual(command.call_args.args[0][-4:], ["--mbim", "/dev/cdc-wdm0", "pa", "pa_1"])
            result.stdout = "-273.0\n"
            self.assertIsNone(ts_temperature("cdc-wdm0", ["pa", "pa_1"]))

    def test_hp_qmi_owner_publishes_ts_without_mbim_nas_probes(self):
        modem = dict(MODEM_ROW, state="connected", mode="4G", transport="mm",
                     control="qmi", details={"usb_id": "03f0:9d1d"})
        with patch("profile_probes.ts_temperature", side_effect=[29, 32]) as query, \
                patch("profile_probes.proxy_band") as band, patch("profile_probes.proxy_cells") as cells:
            self.backend.collect_proxy(modem)
            self.backend.telemetry.publish(modem)
            self.assertEqual(json.loads(self.path.read_text()).get("temp"), 29)
            query.assert_called_once_with("cdc-wdm0", ["pa", "pa_1"])
            band.assert_not_called()
            cells.assert_not_called()
            # A change of transport must invalidate even an unexpired sample.
            self.backend.fill_temperature(dict(modem, control="mbim"))
            self.assertEqual(query.call_count, 2)
            self.backend.fill_temperature(dict(modem, control="at"))
            self.assertIsNone(self.backend.temperature_sample)
            self.assertEqual(query.call_count, 2)

    def test_hp_temperature_is_cached_then_removed_on_probe_failure(self):
        modem = {**MODEM_ROW, "state": "connected", "details": {"usb_id": "03f0:9d1d"}}
        with patch("profile_probes.ts_temperature", side_effect=[28, None]) as query, \
                patch("profile_probes.monotonic", side_effect=[10, 15, 41, 50]):
            for expected in (28, 28, None, None):
                sample = dict(modem)
                self.backend.fill_temperature(sample)
                self.backend.telemetry.publish(sample)
                self.assertEqual(json.loads(self.path.read_text()).get("temp"), expected)
            self.backend.fill_temperature({**modem, "details": {"usb_id": "ffff:ffff"}})
            self.assertEqual(query.call_count, 2)
            self.assertIsNone(self.backend.temperature_sample)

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
