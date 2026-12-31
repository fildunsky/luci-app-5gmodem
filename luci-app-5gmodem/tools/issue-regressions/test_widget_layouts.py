"""Exercise the actual Lite / Full widget store without touching host settings."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

from test_runtime_audit import ROOT, SHARE


class WidgetLayouts(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Path(tmp.name) / "widget-layouts"
        self.script = (SHARE / "widget-layout.sh").read_text().replace(
            "/etc/5gmodem", tmp.name).replace("/tmp/5gmodem-widget-layout.lock", tmp.name + "/lock")

    def call(self, *args, valid=True):
        result = subprocess.run(["busybox", "ash", "-c", self.script, "layout", *args],
                                text=True, capture_output=True, timeout=5)
        if not valid:
            self.assertNotEqual(result.returncode, 0)
            return
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_explicit_reset_blocks_stale_browser_import(self):
        self.assertEqual(self.call("simple", "0", "auto")["simple"], "1:auto")
        self.assertTrue(self.call("simple", "0", "route=4")["conflict"])

    def test_persistence(self):
        self.assertIn("widget-layout.sh", (SHARE / "setopt.sh").read_text())
        self.assertIn("/etc/5gmodem/widget-layouts", (ROOT / "root/lib/upgrade/keep.d/5gmodem-widgets").read_text().splitlines())
        self.assertFalse((ROOT / "root/etc/5gmodem/widget-layouts").exists())
        self.assertEqual(self.call(), {"simple": "0:auto", "pro": "0:auto"})
        self.assertFalse(self.store.exists())
        data = ("route=4,ping-abc=1,services-x=1,speed=12,trial=0,cell=16,ant=2-bars,"
                "rsrp=4-ring,rsrq=4-bars,rssi=8-value,carriers=8-value,chart=16-line")
        self.call("pro", "0", data)
        self.call("simple", "0", "traffic=4")
        saved = self.call()
        self.assertEqual(saved, {"pro": "1:" + data, "simple": "1:traffic=4"})
        self.assertEqual(self.store.stat().st_mode & 0o777, 0o600)
        stamp = self.store.stat().st_ino
        self.assertEqual(self.call("pro", "1", data), saved)
        self.assertEqual(self.store.stat().st_ino, stamp)
        self.assertEqual(self.call("pro", "1", "auto")["pro"], "2:auto")
        self.assertTrue(self.call("pro", "0", data)["conflict"])
        self.assertEqual(self.call(), {"simple": "1:traffic=4", "pro": "2:auto"})

    def test_concurrency_and_invalid_input(self):
        with ThreadPoolExecutor(max_workers=2) as pool:
            result = list(pool.map(lambda value: self.call("pro", "0", value), ["route=4", "traffic=4"]))
        self.assertEqual(sum(bool(r.get("conflict")) for r in result), 1)
        saved = self.store.read_bytes()
        for data in ("", "route=1", "speed=1", "ttl=4", "cell=12", "freq=0",
                     "route=4-ring", "temp=2-", "rsrp=4-ring-bars", "chart=4-line",
                     "rsrp=4-bogus", "time=8-bars", "ping-abc=1-ring", "rssi=2,temp=0-ring",
                     "rsrp=4-ring,rsrp=2-value", "rsrp=4-half", "carriers=8-ring",
                     "ping-example.test=1", "temp=8,temp=4", "ant=3", "rsrp=2,",
                     "unknown=8", "chart=16\\ncell=16", "ping-" + "x" * 49 + "=1",
                     ",".join("ping-%d=2" % n for n in range(129))):
            self.call("pro", "1", data, valid=False)
        self.call("../", "1", "auto", valid=False)
        self.call("simple", "01", "auto", valid=False)
        self.assertEqual(self.store.read_bytes(), saved)
