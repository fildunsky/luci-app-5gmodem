import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from gi.repository import GLib

from almond_sms import SmsInbox
from modem import MESSAGING, MODEM, SMS, ModemManager


MODEM_PATH = "/org/freedesktop/ModemManager1/Modem/1"
FIRST = "/org/freedesktop/ModemManager1/SMS/1"
SECOND = "/org/freedesktop/ModemManager1/SMS/2"
THIRD = "/org/freedesktop/ModemManager1/SMS/3"


def sms(path, text):
    return {"id": path, "sender": "000000000000000", "timestamp": "2026-01-02T03:04:05+00:00", "text": text}


class SmsInboxTest(unittest.TestCase):
    def setUp(self):
        area = tempfile.TemporaryDirectory()
        self.addCleanup(area.cleanup)
        self.root = Path(area.name)
        self.mm = Mock()
        self.inbox = SmsInbox(self.mm, self.root, self.root / "seen.json")
        self.modem = {"id": "mm:" + MODEM_PATH, "statistics_id": "test-modem", "inbox": [sms(FIRST, "First")]}

    def snapshot(self):
        return json.loads(self.inbox.snapshot.read_text())

    def queue(self, action, row, name="1"):
        (self.inbox.queue / f"{name}.json").write_text(json.dumps({
            "action": action, "id": row["id"], "key": row["key"],
        }))

    def test_existing_messages_stay_read_and_new_messages_get_unread_marker(self):
        self.inbox.tick(self.modem)
        self.assertEqual(self.snapshot()["unread"], [])
        self.modem["inbox"].append(sms(SECOND, "Second"))
        self.inbox.tick(self.modem)
        row = next(m for m in self.snapshot()["messages"] if m["id"] == SECOND)
        self.assertEqual(self.snapshot()["unread"], [row["key"]])
        self.queue("seen", row)
        self.inbox.tick(self.modem)
        self.assertEqual(self.snapshot()["unread"], [])
        self.inbox = SmsInbox(self.mm, self.root, self.root / "seen.json")
        self.modem["inbox"][1]["id"] = THIRD
        self.inbox.tick(self.modem)
        self.assertEqual(self.snapshot()["unread"], [])

    def test_valid_delete_uses_modemmanager_and_keeps_other_messages(self):
        self.modem["inbox"].append(sms(SECOND, "Second"))
        self.inbox.tick(self.modem)
        row = next(m for m in self.snapshot()["messages"] if m["id"] == SECOND)
        self.queue("delete", row)
        self.inbox.tick(self.modem)
        path, interface, method, args = self.mm.call.call_args.args
        self.assertEqual((path, interface, method, args.unpack()), (MODEM_PATH, MESSAGING, "Delete", (SECOND,)))
        self.assertEqual([m["id"] for m in self.snapshot()["messages"]], [FIRST])

    def test_a_reused_object_path_does_not_delete_a_different_message(self):
        self.inbox.tick(self.modem)
        self.queue("delete", self.snapshot()["messages"][0])
        self.modem["inbox"][0]["text"] = "Replacement"
        self.inbox.tick(self.modem)
        self.mm.call.assert_not_called()
        self.assertEqual(self.snapshot()["messages"][0]["text"], "Replacement")

    def test_refresh_acknowledges_the_new_request_even_with_unchanged_messages(self):
        self.inbox.tick(self.modem)
        (self.inbox.queue / "45.json").write_text('{"action":"refresh"}')
        self.inbox.tick(self.modem)
        self.assertEqual(self.snapshot()["refresh"], "45")
        self.assertEqual(len(self.snapshot()["messages"]), 1)

    def test_transient_failure_does_not_consume_read_marker_or_report_empty_inbox(self):
        self.inbox.tick(self.modem)
        self.modem["inbox"].append(sms(SECOND, "Second"))
        self.inbox.tick(self.modem)
        self.queue("seen", next(m for m in self.snapshot()["messages"] if m["id"] == SECOND))
        self.inbox.tick({**self.modem, "inbox_error": True})
        self.assertIsNone(self.snapshot()["messages"])
        self.assertTrue((self.inbox.queue / "1.json").exists())
        self.inbox.tick(self.modem)
        self.assertEqual(self.snapshot()["unread"], [])

    def test_modemmanager_snapshot_filters_outgoing_incomplete_and_other_inboxes(self):
        manager = ModemManager()
        objects = {
            MODEM_PATH: {MODEM: {"Device": "/sys/usb", "State": 8},
                         MESSAGING: {"Messages": [FIRST, SECOND]}},
            FIRST: {SMS: {"State": 3, "Text": "Incoming"}},
            SECOND: {SMS: {"State": 2, "Text": "Incomplete"}},
            THIRD: {SMS: {"State": 3, "Text": "Different modem"}},
        }
        with patch.object(manager, "objects", return_value=objects), patch("modem.usb_device", return_value=True):
            inbox = manager.read(include_sms=True)[0]["inbox"]
        self.assertEqual([(m["id"], m["text"]) for m in inbox], [(FIRST, "Incoming")])

    def test_modemmanager_reads_sms_exported_outside_object_manager(self):
        manager = ModemManager()
        objects = {
            MODEM_PATH: {MODEM: {"Device": "/sys/usb", "State": 8},
                         MESSAGING: {"Messages": [FIRST]}},
        }
        with patch.object(manager, "objects", return_value=objects), patch("modem.usb_device", return_value=True):
            with patch.object(manager, "properties", return_value={"State": 3, "Text": "Incoming"}) as query:
                self.assertEqual(manager.read(include_sms=True)[0]["inbox"][0]["text"], "Incoming")
                query.assert_called_once_with(FIRST, SMS)
            with patch.object(manager, "properties", side_effect=GLib.Error("Temporary error")):
                self.assertTrue(manager.read(include_sms=True)[0]["inbox_error"])
