"""Private statistics and link checks, no live interfaces needed."""
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
from time import monotonic
from unittest import TestCase
from unittest.mock import patch

from features import Features
from luci_adapter import LuCIAdapter
from radio_common import sim_fields


class LinkChecks(TestCase):
    def test_linux_installs_shared_checks(self):
        from profile_catalog import RES, stage_profiles
        with TemporaryDirectory() as tmp:
            stage_profiles(Path(tmp))
            self.assertEqual((Path(tmp) / 'cell-trial.sh').read_bytes(), (RES / 'cell-trial.sh').read_bytes())
            self.assertFalse((Path(tmp) / 'link-inspect.sh').exists())

    def test_sim_moves_and_counter_resets(self):
        with TemporaryDirectory() as tmp:
            features = Features(None, tmp)
            features.settings["collect"] = True
            first = "00000000000000000001"
            second = "00000000000000000002"
            def sample(at, device, sim, received):
                modem = dict(name='test', statistics_id=device, luci=dict(iccid=sim,s1rsrp='-88',s2rsrp='-999'),
                             signal=70, connection=dict(rx_bytes=received, tx_bytes=10))
                with patch('features.time',return_value=at):
                    features.record([modem])
                return modem
            sample(60,'a',first,100)
            sample(120,'a',first,700)
            sample(180,'a',second,2000)
            sample(240,'a',second,2300)
            sample(300,'a',second,0)
            sample(360,'b',first,10000)
            last=sample(420,'b',first,10600)
            self.assertNotIn(first,(Path(tmp)/'stats.json').read_text())
            reopened=Features(None,tmp)
            api=LuCIAdapter.__new__(LuCIAdapter)
            api.features=reopened
            from uplink_health import LinkHistory
            api.links = LinkHistory()
            api.config = {"main": {}}
            api.snapshots=([last],monotonic())
            bundle=api.stats_call('bundle',[])
            self.assertEqual(sorted(r['rx'] for r in bundle['traffic'].values()),[300,1200])
            self.assertEqual(bundle['series']['rsrp.modem_2_s1'][-1],[420,-88])
            self.assertNotIn('rsrp.modem_2_s2',bundle['series'])
            traffic = api.stats_call('traffic', [])
            selected = sim_fields({'iccid': first}, {})
            sim_key = selected['traffic_key']
            self.assertNotIn(first, sim_key)
            self.assertEqual(sum(r['rx'] for k,r in traffic.items() if k.startswith(sim_key + '|')), 1200)
            self.assertNotEqual(sim_key, sim_fields(selected, {'identity': {'iccid': second}})['traffic_key'])
            self.assertNotIn('traffic_key', sim_fields(selected, {}, 'absent'))
            self.assertEqual(sorted(p[1] for k,v in bundle['series'].items() if k.startswith('rate.') for p in v),[5,10,10])
            api.stats_call('reset',[])
            self.assertEqual(Features(None,tmp).monthly,{})

    def test_removed_inspection_does_not_run_commands(self):
        api = LuCIAdapter.__new__(LuCIAdapter)
        with patch('subprocess.run') as run:
            for action in ('inspect', 'probe', 'pause', 'resume'):
                self.assertEqual(api.netpri_call(action, ['wwan9']), {})
            run.assert_not_called()

    def test_guard_rechecks_identity_and_supported_modes(self):
        api=LuCIAdapter.__new__(LuCIAdapter)
        api.device_lock=Lock()
        dev=dict(transport='mm',capabilities=['at'],details=dict(imei='000000000000000'))
        api.snapshots=([dev],monotonic())
        key=api.trial_key(dev)
        with patch('luci_adapter.band_call',return_value=dict(modes=[dict(id='4g:none')],currentmode='4g:none')) as call:
            self.assertEqual(api.trial_rpc(key,'read-mode'),'4g:none')
            with self.assertRaises(ValueError):
                api.trial_rpc(key,'write-mode 3g:none')
            self.assertTrue(all(c.args[1]=='jsonrefresh' for c in call.call_args_list))
            api.snapshots=([dev,dev],monotonic())
            with self.assertRaises(ValueError):
                api.trial_rpc(key,'write-mode 4g:none')
