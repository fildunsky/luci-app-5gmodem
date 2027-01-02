from pathlib import Path
import runpy
from tempfile import TemporaryDirectory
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

    def test_v6_pair_uses_shared_probe_and_restores_only_ipv6(self):
        self.routes = {6: self.routes[4], 4: [{"dev": "wan", "metric": 30}]}
        change = Mock()
        probe = Mock(side_effect=lambda dev, families: ("down" if dev == "wan" else "up", 0))
        with patch.dict(GLOBALS, {"probe": probe, "nmcli": change}):
            for _ in range(3):
                self.step()
            change.assert_called_once_with("device", "modify", "wan", "ipv6.route-metric", "1700")
            self.assertTrue(all(call.args[1] == (6,) for call in probe.call_args_list))
            self.routes[6][0]["metric"] = 1700
            self.health.tick(None, self.routes)
            change.assert_called_with("device", "modify", "wan", "ipv6.route-metric", "100")

    def test_vanished_ipv4_pair_does_not_block_ipv6_or_copy_its_penalty(self):
        self.health.change = {"base": 100, "applied": 1700}
        self.routes = {6: self.routes[4]}
        with patch.dict(GLOBALS, {"reachable": Mock(return_value=True),
                                  "nmcli": lambda *_: self.fail("unexpected metric change")}):
            self.step()
            self.assertEqual(self.health.change, {})
            self.assertEqual(self.health.pair, (6, "wwan0"))

    def test_unknown_interrupts_failure_streak(self):
        with patch.dict(GLOBALS, {"reachable": Mock(side_effect=[False, False, None, False])}):
            for _ in range(4):
                self.assertIsNone(self.health.judge("wan", 4))

    def test_unknown_does_not_remove_recovery_threshold(self):
        with patch.dict(GLOBALS, {"reachable": Mock(side_effect=[False, False, False, None, True, True])}):
            self.assertEqual([self.health.judge("wan", 4) for _ in range(6)],
                             [None, None, False, None, False, True])

    def test_shared_missing_route_grace(self):
        check = MODULE["route_recovery"]
        self.assertEqual(check(None, True, 0), (0, False))
        self.assertEqual(check(0, True, 89), (0, False))
        self.assertEqual(check(0, True, 90), (0, True))
        self.assertEqual(check(0, False, 91), (None, False))

    def test_detects_wan_failure_and_restores_its_saved_priority(self):
        answers = {"wan": True, "wwan0": True}
        with patch.dict(GLOBALS, {"reachable": lambda dev, family: answers[dev]}), patch.dict(GLOBALS, {"nmcli": lambda *args: traces.append(args)}):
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
        with patch.dict(GLOBALS, {"reachable": lambda *_: False,
                                  "nmcli": lambda *_: self.fail("common outage changed WAN route")}):
            for _ in range(4):
                self.step()

    def test_promotes_wan_when_preferred_mobile_has_confirmed_failure(self):
        self.routes[4][1]["metric"] = 50
        traces = []
        with patch.dict(GLOBALS, {"reachable": lambda device, family: device == "wan",
                                  "nmcli": lambda *args: traces.append(args)}):
            for _ in range(3):
                self.step()
        self.assertEqual(traces, [("device", "modify", "wan", "ipv4.route-metric", "0")])

    def test_waits_for_preferred_link_to_recover_after_a_shared_outage(self):
        reachable = {"wan": True, "wwan0": False}
        self.routes[4][1]["metric"] = 50
        traces = []
        with patch.dict(GLOBALS, {"reachable": lambda dev, family: reachable[dev],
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
        self.watchdog.backend = Mock(panel=None)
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

    def test_temporary_radio_operation_pauses_redial_only_while_locked(self):
        modem = dict(id="test", state="registered", sim_state="ready")
        self.watchdog.backend.read.return_value = modem
        self.watchdog.publish = Mock()
        with TemporaryDirectory() as tmp, patch.dict(GLOBALS, {"RUN": Path(tmp)}):
            with MODULE["radio_guard"](Path(tmp)):
                self.watchdog.tick()
                self.watchdog.publish.assert_called_once_with(modem, {4: [], 6: []}, busy=True)
                self.watchdog.backend.change_connection.assert_not_called()
                self.watchdog.request.assert_not_called()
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

    def test_backoff_ends_only_after_own_connection_has_a_route(self):
        modem = dict(id="test", state="registered", sim_state="ready")
        self.watchdog.backend.read.return_value = modem
        self.watchdog.publish = Mock()
        routes = {4: [], 6: []}
        self.watchdog.network = Mock(return_value=(routes, []))
        with patch.dict(GLOBALS, {"monotonic": Mock(return_value=10)}):
            self.watchdog.tick()
            self.watchdog.tick()
            self.assertEqual(self.watchdog.backend.change_connection.call_count, 1)
            modem.update(state="connected", connection_owner="lcd", connection={"interface":"wwan0"})
            routes[4] = [{"dev":"wan"}]
            self.watchdog.tick()
            self.assertEqual(self.watchdog.next_try, 70)
            routes[4].append({"dev":"wwan0"})
            self.watchdog.tick()
            modem.update(state="registered", connection_owner=None, connection={})
            routes[4].pop()
            self.watchdog.tick()
            self.assertEqual(self.watchdog.backend.change_connection.call_count, 2)

    def test_silent_recovery_only_owns_lcd_connection(self):
        modem = {"id": "test", "state": "connected", "sim_state": "ready",
                 "connection_owner": "other", "connection": {"interface": "wwan9"}}
        self.watchdog.backend.read.return_value = modem
        self.watchdog.publish = Mock()
        self.watchdog.network = Mock(return_value=({4: [{"dev": "wwan9"}], 6: []}, []))
        self.watchdog.health.backup_up.return_value = True
        self.watchdog.recovery_owner = modem["id"]
        self.watchdog.recovery.check = Mock(return_value=True)
        self.watchdog.tick()
        self.watchdog.recovery.check.assert_not_called()
        self.watchdog.backend.change_connection.assert_not_called()
        self.assertIsNone(self.watchdog.last_dial)
        modem["connection_owner"] = "lcd"
        self.watchdog.tick()
        self.assertIsNotNone(self.watchdog.last_dial)
        self.watchdog.recovery.check.assert_called_once_with("wwan9", (4,), True)
        self.assertEqual([c.args[1] for c in self.watchdog.backend.change_connection.call_args_list], [False, True])
        self.watchdog.backend.reset_failed_mbim.assert_not_called()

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


class IdleWatchdogTest(unittest.TestCase):
    def setUp(self):
        self.clock = Mock(return_value=100)
        self.routes = Mock(return_value={4: [{"dev": "wan", "metric": 100}], 6: []})
        self.cards = Mock(return_value=[{"device": "wan", "editable": True}])
        patcher = patch.dict(GLOBALS, {
            "AlmondBackend": Mock(), "SmsInbox": Mock(), "monotonic": self.clock,
            "load_json": lambda path, fallback: fallback, "write_json": Mock(),
            "default_routes": self.routes, "uplink_cards": self.cards, "nmcli": Mock(),
        })
        patcher.start()
        self.addCleanup(patcher.stop)
        self.watch = MODULE["Watchdog"]()
        self.watch.route_events = Mock()
        self.watch.route_events.recv.side_effect = BlockingIOError
        self.watch.backend.read.return_value = None
        self.watch.backend.modems = []
        self.watch.backend.panel = None
        self.watch.publisher = Mock()

    def test_web_panel_is_display_only_and_never_appears_in_mm_snapshot(self):
        self.watch.backend.panel = dict(id='web_1-2_9', name='Example USB', connection_owner='web',
            signal=73, state='connected', operator='Example', operator_code='00101',
            connection=dict(interface='usb0', ipv4='192.0.2.2'),
            metrics=dict(values=dict(rsrp=-93)), serving_cell=dict(pci='5'))
        self.cards.return_value = [dict(device='usb0', kind='ethernet')]
        self.watch.tick()
        state = next(c.args[1] for c in GLOBALS['write_json'].call_args_list if c.args[0].name == 'state.json')
        self.assertEqual(state['modem']['name'], 'Example USB')
        self.assertEqual(state['metrics']['rsrp'], -93)
        self.assertEqual(state['serving_cell']['pci'], '5')
        self.assertEqual(state['uplinks'][0]['kind'], 'mobile')
        self.assertEqual(self.cards.return_value[0]['kind'], 'ethernet')
        self.assertEqual(self.watch.publisher.publish.call_args.args[0], [])
        self.watch.inbox.tick.assert_called_once_with(None)
        self.watch.backend.change_connection.assert_not_called()
        self.watch.backend.reset_failed_mbim.assert_not_called()

    def test_idle_only_refreshes_network_once_a_minute_but_keeps_snapshots_live(self):
        for now in range(100, 160, 5):
            self.clock.return_value = now
            self.watch.tick()
        self.routes.assert_called_once()
        self.cards.assert_called_once_with(None)
        self.assertEqual(self.watch.backend.read.call_count, 12)
        self.assertEqual(self.watch.inbox.tick.call_count, 12)
        self.assertEqual(self.watch.publisher.publish.call_count, 12)
        self.assertEqual(GLOBALS["write_json"].call_args.args[1]["uplinks"], self.cards.return_value)
        self.clock.return_value = 160
        self.watch.tick()
        self.assertEqual(self.routes.call_count, 2)

    def test_notifications_and_queue_overflow_refresh_before_timeout(self):
        self.watch.tick()
        self.watch.route_events.recv.side_effect = [b"a", b"b", BlockingIOError, BlockingIOError, OSError]
        self.routes.return_value = {4: [], 6: [{"dev": "wlan0", "metric": 200}]}
        self.watch.tick()
        self.assertEqual(GLOBALS["write_json"].call_args.args[1]["routes"],
                         [{"device": "wlan0", "metric": 200, "family": 6}])
        self.watch.tick()
        self.assertEqual(self.routes.call_count, 2)
        self.watch.tick()
        self.assertEqual(self.routes.call_count, 3)

    def test_priority_request_and_pending_retry_bypass_cache_without_modem(self):
        self.watch.tick()
        request = GLOBALS["RUN"] / "request.json"

        def read(path, fallback):
            return {"action": "priority", "value": "wan"} if path == request else fallback

        with patch.dict(GLOBALS, {"load_json": read, "set_route_priority": Mock()}), patch.object(Path, "unlink"):
            self.watch.tick()
            GLOBALS["set_route_priority"].assert_called_once()
        count = self.routes.call_count
        self.clock.return_value = 130
        self.watch.tick()
        self.assertEqual(self.routes.call_count, count + 1)

    def test_hotplug_dials_and_unplug_restores_wan_before_going_idle(self):
        self.watch.tick()
        modem = {"id": "test", "state": "registered", "sim_state": "ready"}
        self.watch.backend.read.return_value = modem
        self.watch.tick()
        self.watch.backend.change_connection.assert_called_once_with("test", True, "", 700)
        self.watch.tick()
        self.assertEqual(self.routes.call_count, 3)
        self.watch.health.change = {"base": 100, "applied": 1700}
        self.routes.return_value = {4: [{"dev": "wan", "metric": 1700}], 6: []}
        self.watch.backend.read.return_value = None
        self.watch.tick()
        GLOBALS["nmcli"].assert_called_once_with("device", "modify", "wan", "ipv4.route-metric", "100")
        self.routes.return_value = {4: [{"dev": "wan", "metric": 100}], 6: []}
        self.watch.tick()
        self.watch.tick()
        self.assertEqual(self.routes.call_count, 5)
        self.assertEqual(GLOBALS["write_json"].call_args.args[1]["routes"][0]["metric"], 100)

    def test_without_netlink_the_original_polling_still_works(self):
        with patch.object(GLOBALS["socket"], "socket") as create:
            sock = create.return_value
            sock.bind.side_effect = PermissionError
            self.watch.route_events = MODULE["route_monitor"]()
            sock.close.assert_called_once()
        self.watch.tick()
        self.watch.tick()
        self.assertEqual(self.routes.call_count, 2)

    def test_first_gateway_after_boot_invalidates_an_empty_route_list(self):
        self.routes.return_value = {4: [], 6: []}
        self.watch.tick()
        self.watch.tick()
        self.routes.assert_called_once()
        self.cards.assert_not_called()
        self.routes.return_value = {4: [{"dev": "wan", "metric": 100}], 6: []}
        self.watch.route_events.recv.side_effect = [b"a", BlockingIOError]
        self.watch.tick()
        self.cards.assert_called_once_with(None)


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
