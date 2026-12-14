from pathlib import Path
import runpy
import unittest
from unittest.mock import Mock, patch


MODULE = runpy.run_path(str(Path(__file__).with_name("almond-watchdog.py")))
HEALTH = MODULE["UplinkHealth"]
GLOBALS = HEALTH.tick.__globals__


class UplinkHealthTest(unittest.TestCase):
    def setUp(self):
        patcher = patch.dict(GLOBALS, {"load_json": lambda *_: {}, "write_json": lambda *_: None})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.health = HEALTH()
        self.modem = {"connection_owner": "lcd", "connection": {"interface": "wwan0"}}
        self.routes = {4: [{"dev": "wan", "metric": 100}, {"dev": "wwan0", "metric": 700}]}

    def step(self):
        self.health.next_probe = 0
        self.health.tick(self.modem, self.routes)

    def test_detects_wan_failure_and_restores_its_saved_priority(self):
        answers = {"wan": True, "wwan0": True}
        with patch.dict(GLOBALS, {"reachable": answers.get}), patch.dict(GLOBALS, {"nmcli": lambda *args: traces.append(args)}):
            traces = []
            self.step()
            answers["wan"] = False
            for _ in range(2):
                self.step()
            self.assertEqual(traces, [])
            self.step()
            self.assertEqual(traces, [("device", "modify", "wan", "ipv4.route-metric", "1700")])
            self.routes[4][0]["metric"] = 1700
            answers["wan"] = True
            self.step()
            self.step()
            self.assertEqual(traces[-1], ("device", "modify", "wan", "ipv4.route-metric", "100"))

    def test_no_route_change_when_both_uplinks_fail(self):
        with patch.dict(GLOBALS, {"reachable": lambda _: False,
                                  "nmcli": lambda *_: self.fail("common outage changed WAN route")}):
            for _ in range(4):
                self.step()

    def test_promotes_wan_when_preferred_mobile_has_confirmed_failure(self):
        self.routes[4][1]["metric"] = 50
        traces = []
        with patch.dict(GLOBALS, {"reachable": lambda device: device == "wan",
                                  "nmcli": lambda *args: traces.append(args)}):
            for _ in range(3):
                self.step()
        self.assertEqual(traces, [("device", "modify", "wan", "ipv4.route-metric", "0")])

    def test_waits_for_preferred_link_to_recover_after_a_shared_outage(self):
        reachable = {"wan": True, "wwan0": False}
        self.routes[4][1]["metric"] = 50
        traces = []
        with patch.dict(GLOBALS, {"reachable": reachable.get,
                                  "nmcli": lambda *args: traces.append(args)}):
            for _ in range(3):
                self.step()
            self.routes[4][0]["metric"] = 0
            reachable["wan"] = False
            for _ in range(3):
                self.step()
            self.assertEqual(traces, [("device", "modify", "wan", "ipv4.route-metric", "0")])
            reachable["wwan0"] = True
            self.step()
            self.assertEqual(len(traces), 1)
            self.step()
            self.assertEqual(traces[-1], ("device", "modify", "wan", "ipv4.route-metric", "100"))


class RedialTest(unittest.TestCase):
    def setUp(self):
        patcher = patch.dict(GLOBALS, {"load_json": lambda *_: {}, "write_json": Mock(), "SmsInbox": Mock(),
                                      "default_routes": lambda: {4: [], 6: []}})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.watchdog = MODULE["Watchdog"]()
        self.watchdog.backend = Mock()
        self.watchdog.request = Mock(return_value=False)
        self.watchdog.health = Mock()

    def test_waits_for_sim_and_registration(self):
        modem = {"id": "test", "state": "searching", "sim_state": "absent"}
        self.watchdog.backend.read.return_value = modem
        self.watchdog.tick()
        self.watchdog.backend.change_connection.assert_not_called()
        modem.update(state="registered", sim_state="ready")
        self.watchdog.tick()
        self.watchdog.backend.change_connection.assert_called_once_with("test", True, "", 700)

    def test_network_choices_follow_watchdog_redial_and_reject_invalid_requests(self):
        from connection import apply_request, NetworkError
        from time import monotonic
        modem = dict(id="test", primary_port="cdc-wdm9", state="registered", sim_state="ready", roaming=True)
        watch = self.watchdog
        watch.backend.read.return_value = modem
        request = dict(id="test", port="cdc-wdm9", enabled=True, apn="example", metric=900, at=monotonic())
        for options in (["ipv4v6", "0", "0"], ["unknown", "0", "1"], ["ipv4", "0", True], None):
            with self.assertRaises(NetworkError):
                apply_request(modem, dict(request, network=options), watch.config)
        watch.tick()
        watch.backend.change_connection.assert_not_called()
        request["network"] = ["ipv4v6", "0", "1"]
        watch.config = apply_request(modem, request, watch.config)
        watch.tick()
        watch.backend.change_connection.assert_called_once_with(
            "test", True, "example", 900, options=dict(ip_type="ipv4v6", use_dns=False, allow_roaming=True))
        stopped = apply_request(modem, dict(request, enabled=False), watch.config)
        self.assertEqual(stopped["network"], watch.config["network"])

    def test_phone_failure_resets_once_and_waits_for_usb_to_settle(self):
        self.watchdog.backend.read.return_value = {"id": "test", "state": "registered", "sim_state": "ready"}
        failure = GLOBALS["DialError"](GLOBALS["PHONE_FAILURE"], "MBIM failure")
        self.watchdog.backend.change_connection.side_effect = failure
        self.watchdog.backend.reset_failed_mbim.return_value = True
        with patch.dict(GLOBALS, {"monotonic": Mock(side_effect=[10, 71, 72, 90, 163])}):
            with self.assertRaises(GLOBALS["DialError"]):
                self.watchdog.tick()
            self.watchdog.backend.reset_failed_mbim.assert_not_called()
            self.watchdog.tick()
            self.assertEqual(self.watchdog.next_try, 162)
            self.watchdog.tick()
            self.assertEqual(self.watchdog.backend.change_connection.call_count, 2)
            with self.assertRaises(GLOBALS["DialError"]):
                self.watchdog.tick()
        self.watchdog.backend.reset_failed_mbim.assert_called_once()

    def test_radio_snapshot_is_private_and_reset_without_a_modem(self):
        self.watchdog.publish(None, {4: [], 6: []})
        GLOBALS["write_json"].assert_any_call(GLOBALS["RUN"] / "radio.json", {}, mode=0o600)

    def test_redials_only_after_a_connected_profile_loses_its_route_long_enough(self):
        self.watchdog.backend.read.return_value = {"id": "test", "state": "connected",
                                                    "connection_owner": "lcd", "sim_state": "ready"}
        with patch.dict(GLOBALS, {"monotonic": Mock(side_effect=[10, 70, 105])}):
            self.watchdog.tick()
            self.watchdog.tick()
            self.watchdog.backend.change_connection.assert_not_called()
            self.watchdog.tick()
        self.assertEqual([call.args for call in self.watchdog.backend.change_connection.call_args_list],
                         [("test", False, "", 700), ("test", True, "", 700)])


class InternetPriorityTest(unittest.TestCase):
    def setUp(self):
        patcher = patch.dict(GLOBALS, {"load_json": lambda *_: {}, "write_json": Mock(), "SmsInbox": Mock()})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.watchdog = MODULE["Watchdog"]()
        self.routes = {4: [{"dev": "wan", "metric": 100}, {"dev": "wwan0", "metric": 700}], 6: []}
        self.cards = [{"device": "wan", "editable": True}, {"device": "wwan0", "editable": True}]

    def test_selecting_a_card_changes_live_routes_and_remembers_it_without_redial(self):
        self.watchdog.backend = Mock()
        with patch.dict(GLOBALS, {"set_route_priority": Mock(), "uplink_cards": lambda _modem: self.cards}):
            modem = {"connection": {"interface": "wwan0"}}
            self.watchdog.prioritize(modem, "wwan0", self.routes, remember=True)
            GLOBALS["set_route_priority"].assert_called_once_with("wwan0", minimum=10, pinned=("wwan0",))
            self.assertEqual(self.watchdog.config["preferred_uplink"], "wwan0")
            self.assertFalse(self.watchdog.restore_priority(None, self.routes))
            self.watchdog.backend.change_connection.assert_not_called()

    def test_dhcp_metric_drift_skips_active_failover(self):
        w = self.watchdog
        w.config["uplink_order"] = ["wwan0", "wan"]
        w.priority_devices = GLOBALS["route_devices"](self.routes)
        w.health.change = {"base": 710, "applied": 100}
        with patch.object(w, "prioritize") as apply:
            self.assertFalse(w.restore_priority(None, self.routes))
            apply.assert_not_called()
            w.health.change = {}
            self.assertTrue(w.restore_priority(None, self.routes))
            apply.assert_called_once_with(None, "wwan0", self.routes, order=["wwan0", "wan"])
            self.assertFalse(w.restore_priority(None, self.routes))

    def test_unmanaged_and_missing_routes_are_rejected(self):
        self.cards[0]["editable"] = False
        with patch.dict(GLOBALS, {"set_route_priority": Mock(), "uplink_cards": lambda _modem: self.cards}):
            for name in ("lan1", "wan"):
                with self.assertRaises(GLOBALS["NetworkError"]):
                    self.watchdog.prioritize(None, name, self.routes, remember=True)
            GLOBALS["set_route_priority"].assert_not_called()

    def test_restores_preference_on_return_without_overwriting_live_failover_every_tick(self):
        self.watchdog.config["preferred_uplink"] = "wwan0"
        with patch.dict(GLOBALS, {"set_route_priority": Mock(), "uplink_cards": lambda _modem: self.cards}):
            self.assertTrue(self.watchdog.restore_priority(None, self.routes))
            self.assertFalse(self.watchdog.restore_priority(None, {4: [{"dev": "wan", "metric": 0}], 6: []}))
            self.assertTrue(self.watchdog.restore_priority(None, self.routes))
            self.assertFalse(self.watchdog.restore_priority(None, self.routes))
            self.assertEqual(GLOBALS["set_route_priority"].call_count, 2)


if __name__ == "__main__":
    unittest.main()
