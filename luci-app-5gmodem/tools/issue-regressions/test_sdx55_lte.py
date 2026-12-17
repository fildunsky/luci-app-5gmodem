"""SDX55 long lists, read-back and port readiness (#122)."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2] / 'root/usr/share/5gmodem'
ALL = '1 2 3 4 5 7 8 12 13 14 17 18 19 20 25 26 28 29 30 32 34 71'


def reply(selected):
    disabled = [b for b in ALL.split() if b not in selected.split()]
    return (f"LTE, Enable Bands :{selected.replace(' ', ',')}\r\n"
            f"LTE, Disable Bands :{','.join(disabled)}\r\nNR5G,Enable Bands:78\r\nOK")


class LTE(unittest.TestCase):
    def write(self, wanted, after, ok=True, before=reply('7'), reject=False, profile='05c690d5',
              status='OK', write_rc=0, read_rc=0):
        script = r"""
        . "$RES/$PROFILE"
        _DEVICE=/dev/null
        _BP_REPLY="$BEFORE"
        sleep() { :; }
        logger() { :; }
        sms_tool() {
            case "$4" in
                'AT^BAND_PREF?')
                    if [ -f written ]; then
                        if [ -f delayed ]; then echo "$AFTER"; else touch delayed; echo "$BEFORE"; fi
                    else echo "$BEFORE"; fi; return "$READ_RC" ;;
                *) echo "$4" >>written; printf '%s' "$STATUS"; return "$WRITE_RC" ;;
            esac
        }
        setbands "$WANTED"
        """
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, RES=str(ROOT / 'modemband'), BEFORE=before, AFTER=after,
                       WANTED=wanted, PROFILE=profile, STATUS='ERROR' if reject else status,
                       WRITE_RC=str(write_rc), READ_RC=str(read_rc))
            result = subprocess.run(['busybox', 'ash', '-c', script], env=env, cwd=tmp)
            self.assertEqual(result.returncode, 0 if ok else 1)
            trace = Path(tmp, 'written')
            return trace.read_text().splitlines() if trace.exists() else []

    def test_long_lists(self):
        twenty = ALL.rsplit(' ', 2)[0]
        self.assertEqual(self.write(twenty, reply(twenty)),
                         ['AT^BAND_PREF=LTE,2,' + twenty.replace(' ', ',')])
        almost = ALL.rsplit(' ', 1)[0]
        self.assertEqual(self.write(almost, reply(almost)), ['AT^BAND_PREF=LTE,2,' + almost.replace(' ', ',')])

    def test_other_sdx55_accepts_long_standard_list_and_checks_it(self):
        cmd = ['AT^BAND_PREF=LTE,2,' + ALL.replace(' ', ',')]
        self.assertEqual(self.write(ALL, reply(ALL), profile='1e2d00b7'), cmd)
        self.assertEqual(self.write(ALL, reply('7'), profile='1e2d00b7', ok=False), cmd)

    def test_ignored_long_write(self):
        almost = ALL.rsplit(' ', 1)[0]
        self.assertEqual(self.write(almost, reply('7'), ok=False), ['AT^BAND_PREF=LTE,2,' + almost.replace(' ', ',')])
        self.assertEqual(self.write('default', reply('7'), ok=False),
                         ['AT^BAND_PREF=LTE,2,' + ALL.replace(' ', ',')])

    def test_all_or_rejected_write(self):
        cmd = ['AT^BAND_PREF=LTE,2,' + ALL.replace(' ', ',')]
        self.assertEqual(self.write('default', reply(ALL)), cmd)
        self.assertEqual(self.write(ALL, reply('7'), ok=False, reject=True), cmd)

    def test_silent_ok_unknown_and_incomplete(self):
        self.assertEqual(self.write('3', reply('7'), ok=False), ['AT^BAND_PREF=LTE,2,3'])
        self.assertEqual(self.write('3', reply('3').split('LTE, Disable')[0], ok=False), ['AT^BAND_PREF=LTE,2,3'])
        self.assertEqual(self.write('99', '', ok=False), [])
        self.assertEqual(self.write('default', '', before=reply('7').split('LTE, Disable')[0], ok=False), [])

    def test_stock_sms_tool(self):
        def stock(bands):
            return reply(bands).replace('LTE, ', ' LTE,').replace('\r\nOK', '')
        cmd = ['AT^BAND_PREF=LTE,2,3']
        for status in ('', '\r\n', 'OK'):
            self.assertEqual(self.write('3', stock('3'), before=stock('7'), status=status), cmd)
            self.assertEqual(self.write('3', stock('7'), before=stock('7'), status=status, ok=False), cmd)
        self.assertEqual(self.write('3', stock('3'), status='', write_rc=1, ok=False), cmd)
        self.assertEqual(self.write('3', stock('3'), status='', read_rc=1, ok=False), [])
        self.assertEqual(self.write('3', stock('3'), reject=True, ok=False), cmd)
        self.assertEqual(self.write('3', stock('3')+'\n+CME ERROR: 3', status='', ok=False), cmd)
        self.assertEqual(self.write('3', stock('3 7'), status='', ok=False), cmd)
        self.assertEqual(self.write('3', '', status='', ok=False), cmd)

    def test_retest_without_ok(self):
        bands = '1 2 3 4 5 7 8 12 13 14 17 18 19 20 25 26 28 29 30 32 34 38 39 40 41 42 46 48 66 71'
        def stock(active):
            disabled = ','.join(b for b in bands.split() if b not in active.split())
            return (' LTE,Enable Bands :' + active.replace(' ', ',') + ',\r\n LTE,Disable Bands:' +
                    disabled + (',' if disabled else '') + '\r\n NR5G,Enable Bands :78,')
        previous = stock(bands)
        for wanted in ('7', bands.rsplit(' ', 1)[0], 'default'):
            actual = bands if wanted == 'default' else wanted
            self.assertEqual(self.write(wanted, stock(actual), before=previous, status=''),
                             ['AT^BAND_PREF=LTE,2,' + actual.replace(' ', ',')])
            previous = stock(actual)
        self.assertEqual(self.write('7 43', '', before=previous, ok=False), [])

    def test_cli_only_saves_confirmed_lte(self):
        src = (ROOT / 'bands.sh').read_text()
        start = src.index('\n\t"setbands")', src.index('_band_write() {'))
        branch = src[start:src.index('\n\t"setall")', start)]
        script = """
        _LTE_VERIFIED_WRITE=1
        setbands() { return "$RC"; }
        _band_write() { "$1" "$2"; }
        _persist_bands() { echo "saved $2"; }
        case "$1" in
        """ + branch + """
        esac
        exit 0
        """
        for rc in (0, 1):
            result = subprocess.run(['busybox', 'ash', '-c', script, 'bands.sh', 'setbands', 'default'],
                env=dict(os.environ, RC=str(rc)), capture_output=True, text=True)
            self.assertEqual(result.returncode, rc, result.stderr)
            self.assertEqual(result.stdout.strip(), 'LTE selection not confirmed' if rc else 'saved default')

    def test_wait_for_same_usb_device(self):
        src = (ROOT / 'bands.sh').read_text()
        start = src.index('_band_wait_usb_at() {')
        script = src[start:src.index('\n}', start)+2].replace('/sys/bus/usb/devices', '.')
        script = script.replace('. /usr/share/5gmodem/lib.sh;', ':;').replace(
            '. /usr/share/5gmodem/quirks.sh', ':') + """
        _AMP=1-1 _AVIDPID=05c690d5
        uci() { case "$*" in *.proto) echo modemmanager ;; *) echo /dev/null ;; esac; }
pgrep() { return 1; }
mm_at_allowed() { [ "$attempt" -gt 15 ]; }
        tty_usbpath() { echo "$PATH_SEEN"; }
        sleep() { echo "$NUM" >1-1/devnum; }
        _band_wait_usb_at /dev/missing
        """
        with tempfile.TemporaryDirectory() as tmp:
            node = Path(tmp, '1-1')
            node.mkdir()
            (node / 'idVendor').write_text('05c6')
            (node / 'idProduct').write_text('90d5')
            for path, num, success in [('1-1', '3', True), ('1-2', '3', False), ('1-1', '4', False)]:
                (node / 'devnum').write_text('3\n')
                result = subprocess.run(['busybox', 'ash', '-c', script], cwd=tmp,
                    env=dict(os.environ, PATH_SEEN=path, NUM=num), capture_output=True, text=True)
                self.assertEqual(result.returncode, 0 if success else 1)
                self.assertEqual(result.stdout.strip(), '/dev/null' if success else '')


if __name__ == '__main__':
    unittest.main()
