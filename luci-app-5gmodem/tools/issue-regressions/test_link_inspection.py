from pathlib import Path
import tempfile
import unittest
import subprocess
from test_runtime_audit import SHARE


class LinkInspection(unittest.TestCase):
    def test_profile_list_preserves_variant_guards(self):
        import sys
        listing = subprocess.check_output([sys.executable, str(Path(__file__).resolve().parents[1] / 'profile-list.py')], text=True)
        rows = [line for line in listing.splitlines() if '| 2cb7:0210 |' in line]
        self.assertEqual(len(rows), 2)
        self.assertNotIn('L830-EB', rows[0])
        self.assertIn('model=L830-EB', rows[1])
        self.assertIn(r'qmi\|qmiraw', listing)

    def simulate(self, scenario, kind='lte', value='3', shell=('busybox','ash')):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            script=(SHARE/'cell-trial.sh').read_text()
            script=script.replace('action=$1\nshift', '''
sleep() { :; }
ping() {
    [ "$1" = -I ] && [ "$2" = wwan0 ] || exit 44
    [ "$3" = -c ] || exit 44
    [ "$scenario" != offline ] && { [ ! -f changed ] || [ "$scenario" = limited ] && [ "$6" = 2 ]; } || return 1
}
curl() { [ "$scenario" = limited ]; }
action=$1
shift''')
            (root/'trial').write_text(script)
            # Same command protocol as the Linux adapter. A successful alternative
            # route must not count as a successful test through this device.
            import os
            proc=subprocess.Popen([*shell,'trial','linux','guard',kind,value],cwd=root,text=True,
                env=dict(os.environ,scenario=scenario),stdin=subprocess.PIPE,stdout=subprocess.PIPE)
            original={'mode':'1','arch':'sa','cell':'off'}.get(kind,'1 3')
            current=original
            writes=[]
            try:
                for line in proc.stdout:
                    req=line.strip()
                    if req=='identity': reply='selected'
                    elif req=='sample': reply='1 1200 2 -80 10 wwan0 1'
                    elif req.startswith('support-'): reply='1 3 7'
                    elif req=='lock' or req.startswith('read-'):
                        reply='7' if writes and scenario=='foreign' else current
                    elif req.startswith(('write-','apply ')):
                        current=req.partition(' ')[2].partition(' expected')[0]
                        writes.append(current)
                        (root/'changed').touch()
                        reply='ok'
                    else: self.fail(req)
                    print('ok:'+reply,file=proc.stdin,flush=True)
                proc.wait(timeout=2)
                return (root/'state').read_text().strip(),writes
            finally:
                proc.stdin.close()
                proc.stdout.close()
                if proc.poll() is None: proc.kill();proc.wait()

    def test_recovery(self):
        for shell in [('busybox','ash'),('/bin/sh',)]:
            for kind,value,original in [('lte','3','1 3'),('nsa','3','1 3'),('mode','3','1'),('arch','nsa','sa'),('cell','cell 1200 5','off')]:
                with self.subTest(kind=kind,shell=shell):
                    self.assertEqual(self.simulate('lost',kind,value,shell),('rolled_back',[value,original]))
                    self.assertEqual(self.simulate('limited',kind,value,shell),('done',[value]))

    def test_no_blind_changes(self):
        self.assertEqual(self.simulate('offline'),('rejected',[]))
        self.assertEqual(self.simulate('foreign'),('restore_failed',['3']))
        self.assertEqual(self.simulate('lost','lte','9'),('rejected',[]))
