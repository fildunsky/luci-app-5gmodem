"""The Web bridge and LCD should agree, including MM objects outside the main tree."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from gi.repository import GLib

from almond_sms import SmsInbox
from features import Features
from luci_adapter import LuCIAdapter, modem_path
from modem import MODEM, MESSAGING, SMS, ModemManager
from usb_sms import Inbox

BASE = "/org/freedesktop/ModemManager1"
M = BASE + "/Modem/1"
A, B, C = (BASE + "/SMS/" + str(i) for i in range(3))
BRIDGE = "/usr/share/5gmodem/smsbridge.sh"


class WebInbox(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.manager = ModemManager()
        self.messages = {A: {"State": 3, "Text": "one"}, B: {"State": 3, "Text": "two"},
                         C: {"State": 5, "PduType": 2, "Text": "out"}}
        self.paths = [A]
        self.manager.objects = Mock(return_value={M: {MODEM: {}, MESSAGING: {"Messages": self.paths}}})
        self.manager.properties = Mock(side_effect=lambda path, _: self.messages[path])
        self.manager.call = Mock()
        self.modem = {"id": "mm:" + M, "transport": "mm", "statistics_id": "test",
                      "capabilities": ["sms_read", "sms_write"]}
        self.features = Features(SimpleNamespace(modemmanager=self.manager), self.root)
        self.addCleanup(self.features.close)
        self.adapter = LuCIAdapter(self.features)
        self.addCleanup(self.adapter.close)
        self.adapter.update({"modems": [self.modem]})

    def call(self, *args):
        return self.adapter.exec(BRIDGE, list(args))

    def test_usb_preview_separates_counts_and_import(self):
        item = dict(self.modem, transport='hilink', id='web_1-2_1', name='USB')
        self.adapter.update({'modems': [item]})
        selected = 'for=' + modem_path(item)
        config = self.adapter.uci('get', {'config': '5gmodem'})['values']
        self.assertEqual(config['sms']['readport'], '/dev/5gmodem/' + config['main']['active_modem'])
        rows = Inbox('SM', 3, 10, 1)
        for part in (1, 2):
            rows.append(dict(id='usb/' + str(part), number='0000', text='example', time='',
                             outgoing=False, reference=5, part=part, total=2))
        done = Inbox('SM', 3, 10, 0)
        done.extend(rows)
        done.append(dict(id='usb/3', number='0000', text='test', time='', outgoing=False))
        with patch.object(self.adapter, 'call_device', side_effect=[rows, done]) as call:
            with self.assertRaises(ValueError):
                self.call('usb-import', selected)
            self.assertEqual(self.call('newcount', selected), '1')
            self.assertIn('Storage type: SM, used: 3, total: 10', self.call('status', selected))
            preview = self.call('recv', selected)
            self.assertTrue(preview['read_only'])
            self.assertEqual([(r['reference'], r['part'], r['total']) for r in preview['msg']],
                             [(5, 1, 2), (5, 2, 2)])
            self.assertFalse(self.adapter.sms_shown[item['id']])
            with self.assertRaises(ValueError):
                self.call('usb-import')
            self.assertEqual(call.call_count, 1)
            self.assertEqual(self.call('usb-import', selected), {'imported': True})
            self.assertEqual(self.call('newcount', selected), '0')
            self.assertEqual(len(self.call('recv', selected)['msg']), 3)
            self.assertEqual([x.args[0] for x in call.call_args_list], ['sms.list', 'sms.import'])
            with self.assertRaises(ValueError):
                self.call('usb-import', selected)

    def test_external_objects_and_read_state(self):
        self.assertEqual(self.call("newcount", "for=" + modem_path(self.modem)), "0")
        self.manager.properties.assert_called_once_with(A, SMS)
        self.paths.extend([B, C])
        self.adapter.invalidate_sms(self.modem["id"])
        self.assertEqual(self.call("newcount"), "1")
        self.assertIn("used: 2", self.call("status"))
        data = self.call("recv")["msg"]
        self.assertEqual([(m["content"], m["native_read"]) for m in data], [("one", 1), ("two", 0)])
        self.assertEqual(self.call("sent")["msg"][0]["content"], "out")
        self.call("markread", "1")
        self.assertEqual(self.call("newcount"), "0")
        self.adapter.invalidate_sms(self.modem["id"])
        self.assertEqual(self.call("newcount"), "0")
        self.manager.call.assert_not_called()

    def test_temporary_mm_error_does_not_replace_list_with_empty(self):
        self.manager.properties.side_effect = GLib.Error("temporary")
        self.assertIn("error", self.call("recv"))
        self.manager.properties.side_effect = lambda path, _: self.messages[path]
        self.assertEqual(len(self.call("recv")["msg"]), 1)

    def test_shared_queue_matches_owner_and_sim(self):
        inbox = SmsInbox(self.manager, self.root, self.root / "seen.json")
        self.modem.update(dial={}, inbox=[])
        inbox.tick(self.modem)
        self.modem["inbox"] = [{"id": A, "sender": "demo", "text": "test", "timestamp": ""}]
        inbox.tick(self.modem)
        with patch("sms_common.ENDPOINT", self.root / "modems.sock"):
            self.assertEqual(self.call("newcount"), "1")
            msg, = self.call("recv")["msg"]
            self.assertEqual((msg["index"], msg["native_read"]), (0, 0))
            self.assertEqual(self.call("newcount"), "1")
            self.call("markread", "0")
            inbox.tick(self.modem)
            self.assertEqual(json.loads(inbox.snapshot.read_text())["unread"], [])
            self.assertEqual(self.call("newcount"), "0")
            self.assertEqual(self.call("recv")["msg"][0]["native_read"], 1)
            self.modem["statistics_id"] = "other"
            self.assertIn("error", self.call("recv"))
            self.manager.properties.assert_not_called()
            self.manager.call.assert_not_called()

    def test_verify_bypasses_cache_and_old_batch_cannot_use_another_tabs_snapshot(self):
        old = self.call("recv", "ME", "", "verify")
        self.messages[A]["Text"] = "replacement"
        new = self.call("recv", "ME", "", "verify")
        self.assertNotEqual(old["snapshot"], new["snapshot"])
        self.assertEqual(new["msg"][0]["content"], "replacement")
        result = self.call("delete-start", str(old["msg"][0]["index"]), "ME", "", old["snapshot"])
        self.assertEqual(result["state"], "changed")
        self.manager.call.assert_not_called()

    def test_reused_id_not_deleted(self):
        self.call("recv")
        self.messages[A]["Text"] = "replacement"
        result = self.adapter.delete_sms(self.modem, [0], self.adapter.sms_shown[self.modem["id"]])
        self.assertEqual(result["ok"], [])
        self.manager.call.assert_not_called()
