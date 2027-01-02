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

    def test_optional_overview_cards(self):
        for key in ("watchdog", "quality", "handover"):
            for bad in ("0", "1", "2", "4-ring", "8-fit"):
                self.call("pro", "0", key + "=" + bad, valid=False)
        for bad in ("0", "1", "12", "8-ring", "4-fit"):
            self.call("pro", "0", "gps=" + bad, valid=False)
        for bad in ("second=8","second=0","modems=2","modems=8-plot","second=16-ring"):
            self.call("pro", "0", bad, valid=False)
        layout = "second=16,modems=8-ring,watchdog=4,quality=4,handover=8,gps=2"
        self.assertEqual(self.call("simple", "0", layout)["simple"], "1:" + layout)

    def test_shared_look_and_compact_priority(self):
        self.store.write_text("3:route=4\n2:auto\n")
        look = self.call("look", "0", "full-bars")
        self.assertEqual(look, {"pro": "3:route=4", "simple": "2:auto", "look": "1:full-bars"})
        layout = "route=1,speed=1,trial=8-bars,neighbors=16-smooth,rsrp=4-smooth,cell=8-bars"
        self.assertEqual(self.call("pro", "3", layout)["look"], look["look"])
        self.assertTrue(self.call("look", "0", "none-auto")["conflict"])
        for bad in ("", "auto", "soft", "soft-line", "soft-bars-extra", "route=4"):
            self.call("look", "1", bad, valid=False)
        self.call("look", "1", "soft-auto")
        self.assertEqual(self.call(), {"pro": "4:" + layout, "simple": "2:auto", "look": "2:soft-auto"})

    def test_meter_defaults_preserve_layout(self):
        self.call("pro", "0", "rsrp=4,rsrq=4-bars")
        for rev, style in enumerate(("ring", "value", "auto", "bars")):
            look = "soft-" + style + "-rose-021"
            self.call("look", str(rev), look)
            self.assertEqual(self.call()["look"], f"{rev+1}:{look}")
            self.assertEqual(self.call()["pro"], "1:rsrp=4,rsrq=4-bars")
        for invalid in ("soft-rings", "full-value-rose-400", "full-ring-auto", "soft-ring-auto-000-"):
            self.call("look", "4", invalid, valid=False)

    def test_radio_meters(self):
        for revision, style in enumerate(('ring', 'value', 'bars', 'smooth')):
            layout = (f'cell=8-{style}-m000040,neighbors=16-{style},trial=4-{style},'
                      f'ant=8-{style}-fit,carriers=2-{style}')
            self.call("pro", str(revision), layout)
            self.assertEqual(self.call()["pro"], f'{revision+1}:{layout}')

    def test_compact_controls(self):
        for size in (2, 4):
            value = f"cell={size}-bars-m000040,neighbors={size}-smooth,trial={size}-bars,reboot={size},freq={size}"
            self.call("pro", str(size // 2 - 1), value)
            self.assertEqual(self.call()["pro"].split(":", 1)[1], value)
        for key in ("cell", "neighbors", "trial", "reboot", "freq"):
            self.call("pro", "2", f"{key}=1", valid=False)
            self.call("pro", "2", f"{key}=12", valid=False)

    def test_per_card_background(self):
        value = "route=1-b2,ping-a=2-histogram-h1-b1,services-b=1-b0,speed=12-h2-b2,rsrp=2-value-h2"
        self.assertEqual(self.call("pro", "0", value)["pro"], "1:" + value)
        for bad in ("speed=1-b3", "route=4-b2-b2", "speed=1-h3-b0", "rsrp=4-b2",
                    "services-7=0-b2,route=4", "ping-a=2-b2-h1", "cell=16-b2"):
            self.call("pro", "1", bad, valid=False)
        self.assertEqual(self.call()["pro"], "1:" + value)

    def test_cell_and_summary_commit_together(self):
        layout = "cell=8-bars-h2-m000040,freq=16"
        look = "full-bars-purple-3ff"
        saved = self.call("pro", "0", layout, "0", look)
        self.assertEqual(saved, dict(pro="1:" + layout, simple="0:auto", look="1:" + look))
        self.assertTrue(self.call("simple", "0", "auto", "0", look)["conflict"])
        self.assertTrue(self.call("pro", "0", layout, "1", "soft-bars")["conflict"])
        self.call("look", "1", look, "1", look, valid=False)
        for bad in ("soft-bars-red-099", "full-bars-rose-400", "soft-bars-rose-001-x", "none-auto-rose-"):
            self.call("pro", "1", layout, "1", bad, valid=False)
        for bad in ("cell=8-mffffff", "freq=8-m000100", "cell=0-m000001,freq=8",
                    "cell=8-m00001", "cell=8-m111111-h1", "cell=8-m1234567"):
            self.call("pro", "1", bad, valid=False)
        self.assertEqual(self.call(), saved)
        self.assertEqual(self.call("pro", "1", layout, "1", "none-auto")["look"], "2:none-auto")

    def test_phone_profiles_and_custom_dimensions(self):
        profile = "route=4-wide-b2,hist=2,ttl=4,chart=2-line,rsrp=4-ring-h3,ant=2-h1-fit,carriers=4-fit,stack=16-cycle,compare=8-cellsfixed-h2"
        self.store.write_text("4:route=1,speed=1\n2:auto\n")
        self.call("phonesimple", "0", "traffic=4-value-h1,stack=8-session")
        self.call("phonepro", "0", profile)
        self.call("look", "0", "full-bars")
        self.call("simple", "2", "temp=8")
        saved = self.call()
        self.assertEqual(saved, dict(pro="4:route=1,speed=1", simple="3:temp=8", phonepro="1:" + profile,
                                     phonesimple="1:traffic=4-value-h1,stack=8-session", look="1:full-bars"))
        self.assertTrue(self.call("phonepro", "0", "auto")["conflict"])
        for bad in ("compare=1-rates", "stack=8-bars", "compare=16-temps", "ant=0-fit,temp=8",
                    "route=4-fit", "traffic=8-h4", "carriers=8-h2-h3", "rsrp=4-h1-ring", "stack=8-"):
            self.call("phonepro", "1", bad, valid=False)
        self.assertEqual(self.call(), saved)
        self.assertEqual(self.call("phonepro", "1", "auto")["phonepro"], "2:auto")

    def test_group_and_presets_are_independent(self):
        layout = "group1=8-fabcd-h2,checks=4-delay,group4=4-rhi,ant=8-range-fit,timeline=16,stack=4-smart"
        self.call("pro", "0", "traffic=4")
        self.call("phonesimple", "0", layout)
        original = self.store.read_bytes()
        name = "Тест".encode().hex()
        item = name + ":" + layout
        self.assertEqual(self.call("sets", "pro"), {"sets": {}})
        self.assertEqual(self.call("sets", "pro", "1", "0", item)["sets"]["1"], "1:" + item)
        self.assertTrue(self.call("sets", "pro", "1", "0", item)["conflict"])
        self.assertEqual(self.call("sets", "simple")["sets"], {})
        self.assertEqual(self.call("sets", "pro", "1", "1", "none:auto")["sets"]["1"], "2:none:auto")
        self.assertTrue(self.call("sets", "pro", "1", "1", item)["conflict"])
        for invalid in ("group1=8", "group1=4-ra", "group1=8-gabcc", "group1=2-rab",
                        "group4=4-raz", "group5=4-rab", "rsrp=4-fabcd", "checks=4-cycle",
                        "ant=8-smart", "timeline=4", "checks=2", "stack=4-answers"):
            self.call("pro", "1", invalid, valid=False)
            self.call("sets", "pro", "2", "0", name + ":" + invalid, valid=False)
        for mode, slot, value in (("../", "1", item), ("simple", "5", item),
                                  ("simple", "1", "a:time=4"), ("pro", "2", name + ":auto")):
            self.call("sets", mode, slot, "0", value, valid=False)
        self.assertEqual(original, self.store.read_bytes())

    def test_persistence(self):
        self.assertIn("widget-layout.sh", (SHARE / "setopt.sh").read_text())
        keep = (ROOT / "root/lib/upgrade/keep.d/5gmodem-widgets").read_text().splitlines()
        self.assertIn("/etc/5gmodem/widget-layouts", keep)
        self.assertIn("/etc/5gmodem/widget-sets/", keep)
        self.assertFalse((ROOT / "root/etc/5gmodem/widget-layouts").exists())
        self.assertEqual(self.call(), {"simple": "0:auto", "pro": "0:auto"})
        self.assertFalse(self.store.exists())
        data = ("route=4,ping-abc=2-histogram-h1,services-x=1,speed=12,trial=0,cell=16,ant=2-bars,quota=4-pace,rates=4-plotfixed,sinr=8-delta,"
                "rsrp=4-ring,rsrq=4-bars,rssi=8-value,carriers=2-value,chart=4-line,ttl=2,hist=4,stack=4-cycle,compare=2-rates")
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
        for data in ("", "route=2", "temp=4-delta", "ping-a=1-histogram", "services-b=2-histogram", "rates=4-pace", "quota=4-fixed", "speed=1-bars", "trial=8-delta", "cell=16-range", "neighbors=8-delta", "route=1-bars", "ttl=1", "cell=12", "freq=0",
                     "route=4-ring", "temp=2-", "rsrp=4-ring-bars", "chart=1-line", "chart=4-wide", "route=8-wide",
                     "rsrp=4-bogus", "time=8-bars", "ping-abc=1-ring", "rssi=2,temp=0-ring",
                     "rsrp=4-ring,rsrp=2-value", "rsrp=4-half", "carriers=8-delta",
                     "ping-example.test=1", "temp=8,temp=4", "ant=3", "rsrp=2,",
                     "unknown=8", "chart=16\\ncell=16", "ping-" + "x" * 49 + "=1",
                     ",".join("ping-%d=2" % n for n in range(129))):
            self.call("pro", "1", data, valid=False)
        self.call("../", "1", "auto", valid=False)
        self.call("simple", "01", "auto", valid=False)
        self.assertEqual(self.store.read_bytes(), saved)
