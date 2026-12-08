import os
from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2] / "root/usr/share/5gmodem"


class SessionWatchScheduleTest(unittest.TestCase):
    def run_cycles(self, config="", *, queue=False, standby=False, cleanup=False,
                   no_at=False, main="@5gmodem[0]"):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in ("smsq", "state"):
                (root / name).mkdir()
            if queue:
                (root / "smsq/pending.sms").touch()
            if cleanup:
                (root / "state/health").mkdir()
                (root / "state/gpsfeed_nmea").touch()
                (root / "wireless").write_text("wireless.sta.parked_by_5gmodem='1'\n")
            (root / "config").write_text(
                f"5gmodem.{main}=5gmodem\n5gmodem.{main}.active_modem='1-1'\n"
                "5gmodem.m_1_1=modem\n" + config
            )
            (root / "lib.sh").symlink_to(ROOT / "lib.sh")
            for name in ("atlock.sh", "netonly.sh"):
                (root / name).touch()
            for name in ("simwait", "health", "stats", "buttons", "tgnotify", "smscmd",
                         "smsbridge", "telemetry", "gpsfeed", "stapark", "mobile"):
                script = root / (name + ".sh")
                script.write_text(
                    '#!/bin/sh\nprintf "%s %s %s\\n" "$NOW" "${0##*/}" "$*" >> "$EVENTS"\n'
                )
                script.chmod(0o755)
            watcher = (ROOT / "sessionwatch.sh").read_text()
            watcher = watcher.replace("RES=/usr/share/5gmodem", 'RES="$FIXTURE"')
            watcher = watcher.replace("/tmp/5gmodem", "$FIXTURE/state")
            watcher = watcher.replace("/etc/5gmodem/smsq", "$FIXTURE/smsq")
            functions, marker, loop = watcher.rpartition('case "$1" in')
            stubs = '''
export NOW=0
sleep() {
    NOW=$((NOW + $1))
    [ "$NOW" -le 180 ] || exit 0
}
_now() { printf '%s\\n' "$NOW"; }
_start_protoguard() { :; }
_recover_stray_proxy() { :; }
_page_refresh() { :; }
warm_active() { :; }
warm_snapshots() { :; }
_reg_refresh() { _REG_FLAT="1-1 m_1_1 wan mbim - direct"; }
standby_active() { [ "$STANDBY" = 1 ]; }
bg_at_off() { [ "$NO_AT" = 1 ]; }
check_once() { printf '%s redial\\n' "$NOW" >> "$EVENTS"; }
uci() {
    case "$*" in
        '-q show 5gmodem')
            printf '%s snapshot\\n' "$NOW" >> "$EVENTS"
            cat "$FIXTURE/config" ;;
        '-q show wireless')
            [ -f "$FIXTURE/wireless" ] && cat "$FIXTURE/wireless" ;;
        *) return 1 ;;
    esac
}
'''
            result = subprocess.run(
                ["sh", "-c", functions + stubs + marker + loop],
                text=True, capture_output=True, check=True, timeout=10,
                env={**os.environ, "FIXTURE": directory, "EVENTS": str(root / "events"),
                     "STANDBY": str(int(standby)), "NO_AT": str(int(no_at))},
            )
            self.assertEqual(result.stderr, "")
            return (root / "events").read_text().splitlines()

    def test_idle_only_runs_due_tasks_and_preserves_sim_dial_and_queue(self):
        events = self.run_cycles(
            "5gmodem.@5gmodem[0].show_stats='0'\n5gmodem.tele.enabled='0'\n"
            "5gmodem.sms.mirror_interval='0'\n5gmodem.@5gmodem[0].show_gps='0'\n"
            "5gmodem.@5gmodem[0].gps_nmea_port='9000'\n",
            queue=True,
        )
        self.assertEqual(events, [
            f"{now} {event}" for now in range(30, 181, 30)
            for event in ("snapshot", "simwait.sh tick", "redial", "smsbridge.sh queue-run")
        ])

    def test_archive_has_its_own_cadence_and_queue_runs_even_during_standby(self):
        for option in ("archive", "fwd_delete"):
            with self.subTest(option=option):
                events = self.run_cycles(f"5gmodem.sms.{option}='1'\n", queue=True, standby=True)
                self.assertEqual([x for x in events if x.endswith("archive-run")],
                                 ["30 smsbridge.sh archive-run", "150 smsbridge.sh archive-run"])
                self.assertEqual([x for x in events if x.endswith("queue-run")],
                                 [f"{n} smsbridge.sh queue-run" for n in range(30, 181, 30)])
                self.assertFalse(any(x.endswith(("redial", "simwait.sh tick")) for x in events))

    def test_background_at_disable_does_not_block_queued_sms(self):
        events = self.run_cycles("5gmodem.sms.archive='1'\n5gmodem.sms.cmd_enabled='1'\n",
                                 queue=True, no_at=True)
        self.assertFalse(any(x.endswith(("archive-run", "smscmd.sh run")) for x in events))
        self.assertIn("30 smsbridge.sh queue-run", events)

    def test_disabled_services_keep_cleanup_and_empty_sms_queue_is_skipped(self):
        events = self.run_cycles(cleanup=True)
        self.assertIn("30 health.sh tick", events)
        self.assertIn("30 gpsfeed.sh tick", events)
        self.assertIn("30 stapark.sh tick", events)
        self.assertFalse(any(x.endswith("queue-run") for x in events))

    def test_explicitly_enabled_jobs_run_and_named_settings_are_recognized(self):
        events = self.run_cycles(
            "5gmodem.primary.show_stats='0'\n5gmodem.primary.gps_time='1'\n"
            "5gmodem.primary.airplane='1'\n5gmodem.health.enabled='1'\n"
            "5gmodem.health.sta_park='1'\n5gmodem.sms.ntfy_enabled='1'\n"
            "5gmodem.sms.cmd_enabled='1'\n5gmodem.sms.mirror_interval='0'\n",
            main="primary",
        )
        for event in ("health.sh tick", "gpsfeed.sh tick", "mobile.sh tick",
                      "stapark.sh tick", "tgnotify.sh tick", "smscmd.sh run"):
            self.assertIn(f"30 {event}", events)
        self.assertNotIn("30 stats.sh tick", events)
        netonly = self.run_cycles("5gmodem.primary.netonly='1'\n", main="primary", queue=True)
        self.assertFalse(any(x.endswith(("redial", "simwait.sh tick", "queue-run")) for x in netonly))


if __name__ == "__main__":
    unittest.main()
