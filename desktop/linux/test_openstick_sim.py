import unittest
from unittest.mock import patch

import openstick_sim as sim


class SimWatch(unittest.TestCase):
    def setUp(self):
        self.modem = dict(transport="mm", id="mm:1", control="qmi", primary_port="cdc-wdm2", active_slot=2)
        self.target = sim.target_from_modem(self.modem)
        self.live = {"primary-port": "cdc-wdm2", "primary-sim-slot": "2", "state": "failed",
                     "state-failed-reason": "sim-missing"}
        for ctx in (patch.object(sim.Path, "exists", return_value=True),
                    patch.object(sim, "_mm_json", return_value={"modem": {"generic": self.live}})):
            ctx.start()
            self.addCleanup(ctx.stop)

    def test_mbim_rejected_even_on_shared_driver_node(self):
        self.assertIsNone(sim.target_from_modem(dict(self.modem, control="mbim")))

    def test_late_insert_after_power_budget(self):
        state = {}
        with patch.object(sim, "read_uim_card_status", return_value=("ok", "absent", "")) as card, \
             patch.object(sim, "read_live_sim_iccid", return_value=("ok", "test")), \
             patch.object(sim, "power_cycle_uim", return_value=(True, "")) as power, \
             patch.object(sim, "reinit_modem_for_sim", return_value=(True, "")) as reset:
            for _ in range(6):
                sim.sim_hotplug_step(self.target, state)
            self.assertEqual(power.call_count, 3)
            card.return_value = ("ok", "present", "ready")
            for _ in range(2):
                sim.sim_hotplug_step(self.target, state)
            reset.assert_called_once_with(self.target, power_cycle=False, apply_fn=None, sync_wait=True)

    def test_file_error_does_not_reset_connected_modem(self):
        self.live.update(state="connected", sim="/test")
        with patch.object(sim, "_run", return_value=(0, "SW1: '0x6A' SW2: '0x82'", "")), \
             patch.object(sim, "reinit_modem_for_sim") as reset:
            sim.sim_hotplug_step(self.target, {"known_present": True})
            reset.assert_not_called()

    def test_stale_slot_blocks_manual_refresh(self):
        self.live["primary-sim-slot"] = "1"
        with patch.object(sim, "power_cycle_uim") as power, patch.object(sim, "_run") as run:
            self.target["connection"] = "test"
            self.assertFalse(sim.refresh_sim(self.target)[0])
            power.assert_not_called()
            run.assert_not_called()
