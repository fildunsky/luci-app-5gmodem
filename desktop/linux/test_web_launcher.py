"""External links from the embedded WebKit window."""
import unittest
from unittest.mock import Mock, patch

import web_launcher as launcher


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
