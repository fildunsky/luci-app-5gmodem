"""Optional kernel test: HOST_NETNS=$(readlink /proc/self/ns/net) unshare -Urn env TEST_NETNS=1 python3 -m unittest test_net_mode."""
import copy
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import net_mode as net


class NetworkMode(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.paths = patch.multiple(net, CONF_DIR=root, CONF_PATH=root / "config.json",
                                    RUN_DIR=root, LOCK_PATH=root / "lock",
                                    DNSMASQ_CONF=root / "dns.conf", DNSMASQ_PID=root / "pid",
                                    DNSMASQ_LEASES=root / "leases")
        self.paths.start()
        self.addCleanup(self.paths.stop)
        self.cfg = dict(net.DEFAULT_CONF, usb_iface="usbtest", ipv6_passthrough=False)
        net.save_config(self.cfg)
        self.bearer = dict(connected=True, interface="wwantest", ipv6={},
                           ipv4=dict(address="198.51.100.2", gateway="198.51.100.1", prefix=30))
        for name, value in (("get_bearer_info", self.bearer), ("_check_tools", "")):
            mock = patch.object(net, name, return_value=value)
            mock.start()
            self.addCleanup(mock.stop)

    def test_refuse_other_default_or_no_bearer(self):
        with patch.object(net, "_snapshot_state") as snapshot, patch.object(
                net, "checked", return_value="default dev other"):
            self.assertIn("Another uplink", net.set_network_mode("bridge")["error"])
            self.bearer["connected"] = False
            self.assertIn("not ready", net.set_network_mode("bridge")["error"])
            snapshot.assert_not_called()

    def test_failed_apply_does_not_commit(self):
        snap = dict(wwan_iface="wwantest", usb_iface="usbtest", links=[], sysctls={}, tables={})
        with patch.object(net, "_preflight", return_value=(self.bearer, "wwantest", "usbtest")), \
                patch.object(net, "_snapshot_state", return_value=snap), \
                patch.object(net, "addresses", return_value=["198.51.100.2/30"]), \
                patch.object(net, "_restore_state") as restore, \
                patch.object(net, "run", return_value=(1, "", "nft denied")):
            self.assertIn("nft denied", net.set_network_mode("bridge")["error"])
            restore.assert_called_once_with(snap)
            self.assertFalse((net.RUN_DIR / "before-bridge.json").exists())
            self.assertEqual(net.load_config(), self.cfg)

    @unittest.skipUnless(os.getenv("TEST_NETNS") == "1", "requires fresh network namespace")
    def test_kernel_rollback(self):
        self.assertNotEqual(os.environ["HOST_NETNS"], os.readlink("/proc/self/ns/net"))
        self.assertEqual(len(net.checked(["ip", "-o", "link"]).splitlines()), 1)
        for iface, ip in (("usbtest", "192.168.5.1/24"), ("wwantest", "198.51.100.2/30")):
            net.checked(["ip", "link", "add", iface, "type", "dummy"])
            net.checked(["ip", "link", "set", iface, "up"])
            net.checked(["ip", "addr", "add", ip, "dev", iface])
        net.checked("ip route add default via 198.51.100.1 dev wwantest metric 800".split())
        self.cfg["ipv6_passthrough"] = True
        net.save_config(self.cfg)
        self.bearer["ipv6"] = dict(address="2001:db8:1::2", prefix=64, gateway="2001:db8:1::1")
        net.checked("ip -6 addr add 2001:db8:1::2/64 dev wwantest nodad".split())
        net.checked("ip -6 route add default via 2001:db8:1::1 dev wwantest metric 860".split())
        nm = dict(uuid="test", values={})
        dns = []
        values = {}
        original = net.run
        fail = []

        def run(args, **kw):
            if args[0] == "sysctl":
                return 0, values.setdefault(args[-1], "0"), ""
            if fail and args[:len(fail)] == fail:
                fail.clear()
                return 1, "", "injected"
            return original(args, **kw)

        def state():
            return net._snapshot_state("wwantest", "usbtest", list(values))

        with patch.multiple(net, run=run, sysctl_set=values.__setitem__,
                            nm_state=lambda dev: copy.deepcopy(nm),
                            nm_set=lambda dev, uuid, v: nm.update(values=v),
                            start_dns=lambda: dns.append(True), stop_bridge_dnsmasq=dns.clear,
                            dns_pid=lambda: bool(dns)):
            self.assertEqual(net.set_network_mode("nat"), dict(ok=True, mode="nat"))
            initial = state()
            for step in ("nft -f", "ip -4 route replace 198.51.100.2/32",
                         "ip -6 route replace 2001:db8:1::/64"):
                fail.extend(step.split())
                self.assertEqual(net.set_network_mode("bridge"), dict(ok=False, error="injected"))
                self.assertEqual(state(), initial)
            with patch.object(net, "save_config", side_effect=OSError("disk full")):
                self.assertEqual(net.set_network_mode("bridge"), dict(ok=False, error="disk full"))
            self.assertEqual(state(), initial)
            self.assertEqual(net.load_config()["mode"], "nat")
            self.assertEqual(net.set_network_mode("bridge"), dict(ok=True, mode="bridge"))
            bridge = state()
            with patch.object(net, "save_config", side_effect=OSError("disk full")):
                self.assertEqual(net.set_network_mode("nat"), dict(ok=False, error="disk full"))
            self.assertEqual(state(), bridge)
            fail.extend(["nft", "-f"])
            self.assertFalse(net.set_network_mode("nat")["ok"])
            self.assertEqual(state(), bridge)
            self.assertEqual(net.load_config()["mode"], "bridge")
            self.assertEqual(net.set_network_mode("nat"), dict(ok=True, mode="nat"))
            self.assertEqual(state(), initial)

            def defaults(af, metric):
                rows = [r for r in net.routes("wwantest", af) if r.startswith("default ")]
                self.assertEqual(len(rows), 1, rows)
                self.assertIn(f"metric {metric}", rows[0])
                return rows[0]

            # Upgrade a running legacy installation, then fail after the nft transaction.
            net.apply_nft("".join("table " + name + " {}\n" for name in net.LEGACY_TABLES))
            legacy = state()
            fail.extend("ip -4 route replace default".split())
            self.assertFalse(net.set_network_mode("bridge")["ok"])
            self.assertEqual(state(), legacy)
            self.assertEqual(net.set_network_mode("bridge"), dict(ok=True, mode="bridge"))
            self.assertFalse(any(state()["tables"][k] for k in net.LEGACY_TABLES))
            defaults("-4", 800)
            defaults("-6", 860)
            self.assertEqual(values["net.ipv6.conf.all.forwarding"], "1")

            # The carrier rotated while bridge owned the address. No WWAN IPv4 remains.
            self.bearer["ipv4"].update(address="192.0.2.2", gateway="192.0.2.1")
            base = net.RUN_DIR / "before-bridge.json"
            original_base, before = base.read_bytes(), state()
            fail.extend("ip -4 route replace default".split())
            self.assertFalse(net.set_network_mode("nat")["ok"])
            self.assertEqual(base.read_bytes(), original_base)
            self.assertEqual(state(), before)
            self.assertEqual(net.set_network_mode("nat"), dict(ok=True, mode="nat"))
            self.assertIn("via 192.0.2.1", defaults("-4", 800))
            defaults("-6", 860)
            self.assertEqual(net.addresses("wwantest", "-4"), ["192.0.2.2/30"])
            self.assertFalse(any("198.51.100." in str(link) for link in state()["links"]))
            self.assertEqual(state()["tables"], initial["tables"])
            self.assertEqual(state()["sysctls"], initial["sysctls"])

            # A new connected bearer provides its own metric. Refresh bridge twice,
            # then return to NAT without restoring the previous carrier or DNS process.
            self.assertTrue(net.set_network_mode("bridge")["ok"])
            self.bearer["ipv4"].update(address="203.0.113.2", gateway="203.0.113.1")
            net.checked("ip addr add 203.0.113.2/30 dev wwantest".split())
            net.checked("ip route add default via 203.0.113.1 dev wwantest metric 920".split())
            original_base, before = base.read_bytes(), state()
            fail.extend("ip -6 route replace default".split())
            self.assertFalse(net.set_network_mode("bridge")["ok"])
            self.assertEqual(base.read_bytes(), original_base)
            self.assertEqual(state(), before)
            for mode in ("bridge", "bridge", "nat"):
                self.assertEqual(net.set_network_mode(mode), dict(ok=True, mode=mode))
                self.assertIn("via 203.0.113.1", defaults("-4", 920))
                defaults("-6", 860)
            self.assertEqual(state()["tables"], initial["tables"])
            self.assertEqual(state()["sysctls"], initial["sysctls"])
            self.assertFalse(state()["dns_running"])
            self.assertFalse(base.exists())

            self.assertTrue(net.set_network_mode("bridge")["ok"])
            self.bearer["ipv6"].update(address="2001:db8:2::2", gateway="2001:db8:2::1")
            self.assertEqual(net.set_network_mode("nat"), dict(ok=True, mode="nat"))
            self.assertEqual(net.addresses("wwantest", "-6"), ["2001:db8:2::2/64"])
            self.assertIn("via 2001:db8:2::1", defaults("-6", 860))
            defaults("-4", 920)
            self.assertFalse(any("2001:db8:1:" in str(link) for link in state()["links"]))

    def test_route_metric_and_usb_identity(self):
        self.assertEqual(net._metric(["default via 192.0.2.1 metric 900",
                                      "default via 192.0.2.2 metric 105"]), ["metric", "105"])
        self.assertEqual(net._metric(["default via 192.0.2.1", "default metric 90"]), [])
        base = net.RUN_DIR / "before-bridge.json"
        base.write_text('{"usb_iface":"usbtest","nm":{"uuid":"other"},"sysctls":{}}')
        with patch.object(net, "_preflight", return_value=(self.bearer, "wwantest", "usbtest")), \
                patch.object(net, "_snapshot_state", return_value={"nm": {"uuid": "test"}}), \
                patch.object(net, "_restore_state") as restore, patch.object(net, "_nat") as nat:
            self.assertIn("profile changed", net.set_network_mode("nat")["error"])
            restore.assert_not_called()
            nat.assert_not_called()

    def test_gadget_service_rollback(self):
        unit = net.RUN_DIR / "usb-gadget.service"
        original = "[Service]\nExecStart=/usr/bin/gt load dual.scheme dual\n"
        unit.write_text(original)
        (net.RUN_DIR / "dual.scheme").touch()
        net.save_config(dict(self.cfg, usb_iface="usb0"))
        with patch.multiple(net, GADGET_UNIT=unit, TEMPLATES=net.RUN_DIR), \
                patch.object(net, "_preflight"), patch.object(net, "nm_state", return_value={"uuid": "test"}), \
                patch.object(net, "checked") as command, patch.object(net.time, "sleep"), \
                patch.object(net, "_transition", side_effect=[RuntimeError("failed"), None]):
            self.assertEqual(net.apply_usb_profile("gadget"), {"ok": False, "error": "failed"})
            self.assertEqual(unit.read_text(), original)
            self.assertEqual(net.load_config()["usb_profile"], "openstick")
            self.assertFalse(list(net.RUN_DIR.rglob("*.conf")))
            self.assertEqual(sum(call.args[0][1] == "restart" for call in command.call_args_list), 2)
