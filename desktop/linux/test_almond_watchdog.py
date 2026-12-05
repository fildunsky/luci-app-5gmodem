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


class RedialTest(unittest.TestCase):
    def setUp(self):
        patcher = patch.dict(GLOBALS, {"load_json": lambda *_: {}, "write_json": lambda *_: None,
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


if __name__ == "__main__":
    unittest.main()
