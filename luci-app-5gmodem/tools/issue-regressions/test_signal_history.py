"""Run the actual OpenWrt history writer and reader against synthetic snapshots."""
import json
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest


BASE = Path(__file__).resolve().parents[2] / "root/usr/share/5gmodem"
COLLECTOR = (BASE / "5gmodem.sh").read_text()
FUNCTIONS = COLLECTOR[COLLECTOR.index("_history_read()"):COLLECTOR.index("_resolve_missing_path()")]


class SignalHistoryTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.history = self.root / "history"

    def run_history(self, code, *, ash=False):
        shell = ["busybox", "ash"] if ash else ["sh"]
        command = '''
RES=$1
HIST=history
CACHE=snapshot
uptime_s() { cut -d. -f1 /proc/uptime; }
''' + ("awk() { busybox awk \"$@\"; }\n" if ash else "") + FUNCTIONS + code + "\n_history_read"
        return json.loads(subprocess.check_output([*shell, "-c", command, "test", str(BASE)], cwd=self.root))

    @unittest.skipUnless(shutil.which("ucode"), "requires ucode")
    def test_native_snapshot_without_a_page_or_an_at_port(self):
        snapshot = self.root / "snapshot"
        row = dict(backend="fg360", path="ccci", pband="B7 @ 20 MHz", pci=0, earfcn=3100,
                   rsrp=-92.25, sinr=0, s1band="B7", s1pci=1, s1earfcn=3200, s1rsrp=-101,
                   s2band="B3", s2state="deactivated", s2rsrp=-110, s3band="B3",
                   s4band="n78", s4rsrq=-11.5, s4rssi=-70, imsi="000000000000000")
        snapshot.write_text(json.dumps(row))
        result = self.run_history("_history_record")
        self.assertEqual(result[0][1:], ["-92.25", "-", "0", "-", "0", "3100", "B7", [
            [1, "-101", "-", "-", "-", "1", "3200", "B7"],
            [4, "-", "-11.5", "-", "-70", "-", "-", "n78"]]])
        self.assertNotIn("000000000000000", self.history.read_text())
        for invalid in [dict(row, age=30), dict(row, error="busy"), dict(row, onbus="0"), {}]:
            snapshot.write_text(json.dumps(invalid))
            self.assertEqual(len(self.run_history("_history_record")), 1)
        self.assertIn('&& _history_record', COLLECTOR[COLLECTOR.index('if _fg_snapshot'):COLLECTOR.index('_fg_operator=')])

    def test_at_slots_without_ucode_and_legacy_pcc(self):
        for ash in [False, True] if shutil.which("busybox") else [False]:
            result = self.run_history(r'''
now=$(uptime_s)
echo "$((now - 100)) -85 -9 12 -66 1 3150 B7 @ 20 MHz" > "$HIST"
echo "$((now - 601)) -123 - - - - - B3" >> "$HIST"
echo "$((now + 5)) -111 - - - - - B1" >> "$HIST"
echo "$now invalid - - - - - B3" >> "$HIST"
PBAND="B3 (1800 MHz)" RSRP=-89.5 EARFCN=1500 PCI=0
S1BAND="B7 @ 15 MHz" S1RSRP=-97 S1PCI=0 S1SINR=0 S1EARFCN=3210
S2BAND=B3 S2RSRP=-100 S2STATE=inactive
S3BAND=B7
S4BAND=n78 S4SINR=11
_history_record at
''', ash=ash)
            self.assertEqual(len(result), 2)
            self.assertEqual(result[0][7:], ["B7 @ 20 MHz"])
            self.assertEqual(result[1][1:], ["-89.5", "-", "-", "-", "0", "1500", "B3 (1800 MHz)", [
                [1, "-97", "-", "0", "-", "0", "3210", "B7 @ 15 MHz"],
                [4, "-", "-", "11", "-", "-", "-", "n78"]]])

    def test_at_device_counters_have_no_mib_rounding(self):
        for ash in [False, True] if shutil.which("busybox") else [False]:
            self.history.unlink(missing_ok=True)
            result = self.run_history('''
PBAND=B3 RSRP=-91 TEMP="39.5 &deg;C" CT=100
_SN_RX_BYTES=10737418241 _SN_TX_BYTES=0
_history_record at
S1RSRP=-103 S1BAND=B7 _SN_RX_BYTES=10737418246 TEMP="-2 °C"
_history_record at
''', ash=ash)
            self.assertEqual(result[0][8:], [[], ["39.5", "10737418241B", "0B", "100"]])
            self.assertEqual(result[1][8][0][0], 1)
            self.assertEqual(result[1][9], ["-2", "10737418246B", "0B", "100"])

    @unittest.skipUnless(shutil.which("ucode"), "requires ucode")
    def test_native_device_metrics_with_and_without_signal(self):
        snapshot = self.root / "snapshot"
        snapshot.write_text(json.dumps(dict(mtemp="41.2 &deg;C", rx="2.0 GiB", tx="1.5 MiB",
                                            rx_bytes="2147483654", conn_time_sec=700)))
        result = self.run_history("_history_record")
        self.assertEqual(result[0][8:], [[], ["41.2", "2147483654B", "1.5MiB", "700"]])
        snapshot.write_text(json.dumps(dict(mtemp="invalid", rx="ignore", tx="bad", rsrp=-92)))
        self.assertEqual(len(self.run_history("_history_record")[1]), 8)
        snapshot.write_text(json.dumps(dict(mtemp=0, rx="0 B", tx_bytes=15, rsrp=-92, s3band="B7", s3rsrp=-98)))
        result = self.run_history("_history_record")
        self.assertEqual(result[-1][8][0][0], 3)
        self.assertEqual(result[-1][9], ["0", "0B", "15B", "-"])

    def test_bounds_and_empty_primary(self):
        result = self.run_history('''
now=$(uptime_s)
awk -v now="$now" 'BEGIN { for (i=0;i<260;i++) print now-260+i, "-90 - - - - - B3" }' > "$HIST"
S2BAND=B7 S2RSSI=-88
_history_record at
''')
        self.assertEqual(len(result), 240)
        self.assertEqual(result[-1][8], [[2, "-", "-", "-", "-88", "-", "-", "B7"]])


if __name__ == "__main__":
    unittest.main()
