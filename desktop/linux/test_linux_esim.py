"""Simulated eUICC, no system bus and no access to a physical SIM."""
import unittest
from unittest.mock import patch, Mock

from linux_esim import Esim, failure, transport


class EsimTest(unittest.TestCase):
    def setUp(self):
        self.api = Esim()
        self.addCleanup(self.api.close)
        self.modem = {"transport": "mm", "control": "mbim"}
        self.binary = patch("linux_esim.binary", return_value="/test/lpac").start()
        self.lease = patch("linux_esim.Lease").start()
        self.lease.return_value.nic = {"mobile"}
        self.addCleanup(patch.stopall)
        self.manager = Mock()

    def begin(self):
        result = self.api.handle(self.manager, self.modem, "one", ["begin"])
        self.token = "lease=" + result["lease"]

    def call(self, *args, target="one"):
        # The MM device is no longer exported after a successful inhibition.
        return self.api.handle(self.manager, None, target, [*args, self.token])

    def test_only_explicit_read_takes_the_modem(self):
        for verb in ("status-cached", "status-probe"):
            self.assertEqual(self.api.handle(self.manager, self.modem, "one", [verb])["takeover"], 1)
        self.assertEqual(self.api.handle(self.manager, None, "one", ["dump"]), failure("expired"))
        self.lease.assert_not_called()
        self.begin()
        self.assertEqual(self.call("dump", target="two"), failure("expired"))
        self.lease.return_value.run.assert_not_called()
        self.call("reapply")
        self.lease.return_value.close.assert_called_once()
        self.assertEqual(self.call("dump"), failure("expired"))

    def test_driver_preflight(self):
        self.binary.return_value = None
        self.assertEqual(self.api.handle(None, self.modem, "one", ["status-probe"])["reason"], "nolpac")
        self.assertEqual(self.api.handle(None, None, "one", ["status-probe"])["reason"], "nomodem")
        self.assertEqual(self.api.handle(None, {"transport": "adb"}, "one", ["status-probe"])["reason"],
                         "unsupported")
        self.lease.assert_not_called()

    def test_active_slot_only(self):
        for kind, name in [(6, "QMI"), (7, "MBIM")]:
            props = {"PrimaryPort": "cdc-wdm0", "Ports": [("cdc-wdm0", kind)], "SimSlots": ["a", "b"]}
            with self.assertRaises(ValueError):
                transport(props)
            _, env = transport(dict(props, PrimarySimSlot=2))
            self.assertEqual(env["LPAC_APDU_" + name + "_UIM_SLOT"], "2")
            self.assertEqual(env["LPAC_APDU"], name.lower())
        with self.assertRaises(ValueError):
            transport({"PrimaryPort": "ttyS0", "Ports": [("ttyS0", 3)]})

    def test_only_current_profile_can_be_changed_once(self):
        self.begin()
        card = "0" * 20
        good = {"type": "lpa", "payload": {"code": 0, "data": [{"iccid": card}]}}
        run = self.lease.return_value.run
        run.return_value = good
        self.call("dump")
        self.assertEqual(self.call("delete", "1" * 20), failure("invalid operation"))
        self.assertEqual(self.call("enable", card), good)
        self.assertEqual(self.call("delete", card), failure("invalid operation"))
        self.assertEqual([x.args[0] for x in run.call_args_list],
                         [["chip", "info"], ["profile", "list"], ["profile", "enable", card]])

    def test_timed_release(self):
        self.begin()
        timer = self.api.timer
        self.call("dump-cached")
        timer.function()
        self.lease.return_value.close.assert_not_called()
        self.api.timer.function()
        self.lease.return_value.close.assert_called_once()
        self.assertEqual(self.call("dump"), failure("expired"))

    def test_disconnected_device_is_not_followed(self):
        self.begin()
        self.lease.return_value.run.side_effect = ValueError("unplugged")
        self.assertEqual(self.call("dump"), failure("modem unavailable"))
        self.lease.return_value.close.assert_called_once()
        self.assertEqual(self.call("dump"), failure("expired"))

    @patch("linux_esim.routes", return_value=[{"name": "mobile"}])
    def test_download_needs_another_route(self, routes):
        self.begin()
        self.assertEqual(self.call("netcheck")["sole"], 1)
        code = "LPA:1$example.invalid$test"
        self.call("download-bg", code)
        self.assertLess(self.call("download-status")["payload"]["code"], 0)
        self.lease.return_value.run.assert_not_called()
        routes.return_value.append({"name": "wan"})
        self.lease.return_value.run.return_value = {"type": "lpa", "payload": {"code": 0}}
        self.call("download-bg", code)
        with self.api.lock:
            self.assertEqual(self.call("download-status")["payload"]["code"], 0)
        self.lease.return_value.run.assert_called_once()
