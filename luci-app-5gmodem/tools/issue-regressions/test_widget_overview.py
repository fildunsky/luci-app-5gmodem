"""Passive snapshots for New view. No network, ports or real settings."""
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import unittest

from test_runtime_audit import SHARE


@unittest.skipUnless(shutil.which("ucode"), "ucode is required")
class Overview(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.script = self.root / "overview.uc"
        self.script.write_text((SHARE / "widget-overview.uc").read_text()
                               .replace("/tmp/5gmodem/", tmp.name + "/")
                               .replace("/proc/uptime", tmp.name + "/uptime")
                               .replace("/sys/bus/usb/devices/", tmp.name + "/usb/"))
        self.write("uptime", "1000.20 400.30")
        self.write("listmodems.cache", [{"path": "1-1", "model": "First"}, {"path": "ccci", "model": "Second"},
                                         {"path": "2-1"}, {"path": "../bad"}, None])
        self.write("usb/1-1/devnum", "4")
        self.write("usb_event_1_1_", "7")
        self.write("metrics_1_1_.json.owner", "4-7")
        self.write("metrics_1_1_.stamp", "988")
        self.write("metrics_1_1_.json", dict(path="1-1", usb_generation="4-7", iface="wan", modem="First",
                                           rsrp="-97", sinr=0, ipaddr="192.0.2.1", imei="000000000000000"))
        self.write("hist_1_1_", "978 - -|d 40 100B 200B 88\n988 - -|d 41 2100B 500B 98")
        self.write("metrics_ccci_.stamp", "999")
        self.write("metrics_ccci_.json", dict(path="ccci", modem="Second", iface="wan2", rsrp="-77", mtemp=37,
                                               ipaddr6="fe80::1", phone="private"))
        self.write("health/.t", "998")
        self.write("health/wan", "down 1")
        self.write("health/wan2", "up 0")
        self.write("health/.access_wan2", "limited 1")
        self.write("health/.recovery_wan", "lost 1015")
        self.write("health/wan.heal", "2 980 2")
        self.write("stats/links", "500 1000 wan:down:idle wan2:up:active\n600 0 -\n900 1400 wan:up:idle")

    def write(self, name, value):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text((value if isinstance(value, str) else json.dumps(value)) + "\n")

    def test_second_header_uses_only_its_own_snapshot(self):
        self.assertNotIn("mtemp", self.read()[1])
        self.assertEqual(self.read("1-1", "none", "second")[1]["mtemp"], 37)
        self.assertNotIn("mtemp", self.read("ccci", "none", "second")[1])

    def test_selected_position_is_passive_and_generation_scoped(self):
        stamp = int(time.time())
        fix = dict(state="on", ts=stamp, fix=3, lat=0.1, lon=0.2, sats=9)
        self.write("gnss_last_m_1_1_4-7.json", fix)
        self.assertNotIn("gps", self.read()[0])
        self.assertNotIn("gps", self.read("ccci", "map")[0])
        info = self.read("1-1", "status")[0]["gps"]
        self.assertEqual(info["sats"], 9)
        self.assertNotIn("lat", info)
        self.assertEqual(self.read("1-1", "map")[0]["gps"]["lon"], 0.2)
        for override in (dict(ts=stamp-601), dict(state="off"), dict(ts=stamp+60)):
            self.write("gnss_last_m_1_1_4-7.json", dict(fix, **override))
            self.assertIsNone(self.read("1-1", "map")[0]["gps"])
        self.write("gnss_last_m_1_1_4-7.json", fix)
        self.write("usb_event_1_1_", "8")
        self.assertNotIn("gps", self.read("1-1", "map")[0])

    def read(self, *args):
        r = subprocess.run(["ucode", self.script, *args], capture_output=True, text=True, timeout=5)
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        self.assertNotRegex(r.stdout, "private|000000000000000|192.0.2.1|fe80")
        return json.loads(r.stdout)["modems"]

    def test_device_isolation_and_link_history(self):
        a, b = self.read()
        self.assertEqual((a["age"], a["sinr"], a["data_connected"]), (12, 0, True))
        self.assertEqual(a["samples"], [[22, "100B", "200B", "88"], [12, "2100B", "500B", "98"]])
        self.assertEqual(a["watch"], dict(health="down", reason="lost", retry=15, action="restart", ago=20,
                                          events=[[500, "down"], [400, ""], [100, "up"]]))
        self.assertEqual((b["rsrp"], b["data_connected"], b["watch"]["health"]), ("-77", False, "limited"))
        self.assertNotIn("action", b["watch"])
        self.write("sw_last_wan", "991")
        self.assertEqual(self.read()[0]["watch"]["action"], "redial")
        self.write("health/.t", "700")
        self.assertEqual(set(self.read()[0]["watch"]), {"events"})

    def test_invalid_stale_and_replaced_devices(self):
        for file, value in [("metrics_1_1_.stamp", "910"), ("metrics_1_1_.stamp", "1001"),
                            ("metrics_1_1_.json", "{"), ("metrics_1_1_.json.owner", "4-6"),
                            ("usb/1-1/devnum", "5"), ("usb_event_1_1_", "8")]:
            with self.subTest(file=file, value=value):
                original = (self.root / file).read_text()
                self.write(file, value)
                a, b = self.read()
                self.assertNotIn("watch", a)
                self.assertNotIn("rsrp", a)
                self.assertEqual(b["rsrp"], "-77")
                (self.root / file).write_text(original)
        self.write("listmodems.cache", "invalid")
        self.assertEqual(self.read(), [])

    def test_dialing_uses_existing_status_for_its_own_interface(self):
        source = (SHARE / "5gmodem.sh").read_text()
        snippet = source[source.index("_SN_PENDING=false"):source.index("_SN_CONNST=$(conn_status_line")]
        for owner, state, expected in (("wan", True, "true"), ("wan", False, "false"), ("wan2", True, "false")):
            result = subprocess.check_output(
                ["busybox", "ash", "-ec", 'SEC=wan; _SECST_FOR=$1; SECSTATUS=$2\n' +
                 snippet + 'echo "$_SN_PENDING"', "pending", owner, json.dumps(dict(pending=state))], text=True)
            self.assertEqual(result.strip(), expected)
        row = json.loads((self.root / "metrics_1_1_.json").read_text())
        self.write("metrics_1_1_.json", dict(row, dial_pending=True))
        self.assertTrue(self.read()[0]["watch"]["dialing"])
        self.write("metrics_1_1_.stamp", "975")
        self.assertNotIn("dialing", self.read()[0]["watch"])

    def test_manual_link_does_not_show_a_scheduled_retry(self):
        self.write("stats/links", "900 1400 wan:manual:idle")
        self.write("stats/links.last", "999 wan:manual:idle")
        a = self.read()[0]
        self.assertEqual(a["watch"], dict(health="manual", events=[[100, "manual"]]))
