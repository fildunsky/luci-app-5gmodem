"""Desktop WebKit integration and the Linux Web tray indicator."""
from threading import Lock
from time import monotonic
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import web_launcher as launcher
from openstick import OpenStick
from web import Session, Website
from web_net import USBPanel
from web_peer import RouterSession
from web_widgets import Dashboard


class ExternalLinks(unittest.TestCase):
    def test_map_popup_uses_system_browser_only_for_a_click(self):
        uri = 'https://4cells.ru/?plmn=00101&tech=4&num=1'
        action = Mock()
        action.get_request.return_value.get_uri.return_value = uri
        with patch.object(launcher.Gio.AppInfo, 'launch_default_for_uri') as launch:
            action.is_user_gesture.return_value = False
            launcher.Launcher.new_window(None, None, action)
            action.is_user_gesture.return_value = True
            for other in ('about:blank', 'file:///example', 'javascript:void(0)'):
                action.get_request.return_value.get_uri.return_value = other
                launcher.Launcher.new_window(None, None, action)
            launch.assert_not_called()
            action.get_request.return_value.get_uri.return_value = uri
            self.assertIsNone(launcher.Launcher.new_window(None, None, action))
            launch.assert_called_once_with(uri, None)


class TraySignalTest(unittest.TestCase):
    def setUp(self):
        self.panel = USBPanel('lan_test', 'lan-1', '', 'eth0', '192.0.2.1', 'lan')
        self.item = dict(id=self.panel.key, transport='router', signal=None)
        self.native = Mock(snapshots=([self.item], monotonic()))
        self.native.modem.return_value = self.item
        device = SimpleNamespace(panel=self.panel)
        self.site = Website.__new__(Website)
        self.site.lock = Lock()
        self.site.desktop = SimpleNamespace(adapter=self.native, provider=Mock())
        web = self.site.desktop.provider.web
        web.modems = {self.panel.key: device}
        web.device.return_value = device
        self.peer = RouterSession.__new__(RouterSession)
        self.peer.native = self.native
        self.peer.panel, self.peer.path, self.peer.paired = self.panel, self.panel.key, True
        self.remote = self.peer.remote = OpenStick(Mock(interface='eth0'))
        self.remote.data = dict(modem=dict(present=True, signal=48), measurements=dict(signal='64'))
        self.remote.status_at = monotonic()
        self.session = Session(Dashboard(self.peer, Mock()))
        self.site.sessions = {self.session.token: self.session}
        self.reader = launcher.TrayReader()

    def test_paired_signal_matches_the_card_without_extra_requests(self):
        self.assertEqual(self.reader.read(self.site), 64)
        self.remote.data['measurements'].clear()
        self.assertEqual(self.reader.read(self.site), 48)
        self.remote.data['modem']['present'] = False
        self.assertIsNone(self.reader.read(self.site))
        self.remote.panel.request.assert_not_called()
        self.assertIsNone(self.item['signal'])

    def test_only_selected_live_pairing_can_contribute(self):
        self.native.modem.return_value = dict(id='mm:0', transport='mm', signal=0)
        self.assertEqual(self.reader.read(self.site), 0)
        self.native.modem.return_value = self.item
        self.peer.paired = False
        self.assertIsNone(self.reader.read(self.site))
        self.peer.paired = True
        self.peer.panel = USBPanel('lan_test', 'lan-2', '', 'eth1', '192.0.2.1', 'lan')
        self.assertIsNone(self.reader.read(self.site))
        self.peer.panel = self.panel
        self.session.last -= 1801
        self.assertIsNone(self.reader.read(self.site))
        self.remote.panel.request.assert_not_called()

    def test_usb_public_data_and_stale_or_invalid_values(self):
        self.site.sessions.clear()
        for value in (0, 100, '17', 41.5):
            self.item['signal'] = value
            self.assertEqual(self.reader.read(self.site), int(value))
        for value in ('-', True, '101', -1, None):
            self.item['signal'] = value
            self.assertIsNone(self.reader.read(self.site))
        self.item['signal'] = 68
        self.native.snapshots = ([self.item], monotonic()-31)
        self.assertIsNone(self.reader.read(self.site))

    def test_hidden_window_refreshes_only_idle_status(self):
        self.remote.status_at -= 31
        self.remote.panel.request.return_value = dict(modem=dict(present=True, signal=72))
        self.assertIsNone(self.reader.read(self.site))
        self.reader.worker.join(2)
        self.assertEqual(self.reader.read(self.site), 72)
        self.remote.panel.request.assert_called_once_with('status')

    def test_slow_router_does_not_queue_behind_another_request(self):
        self.remote.status_at -= 31
        with self.remote.lock:
            self.assertIsNone(self.reader.read(self.site))
            self.reader.worker.join(1)
            self.assertFalse(self.reader.worker.is_alive())
        self.remote.panel.request.assert_not_called()

    def test_unreachable_router_expires_and_retries_are_limited(self):
        self.remote.status_at -= 31
        self.remote.panel.request.side_effect = OSError()
        self.assertIsNone(self.reader.read(self.site))
        self.reader.worker.join(1)
        self.assertIsNone(self.reader.read(self.site))
        self.remote.panel.request.assert_called_once_with('status')
