#!/usr/bin/python3
"""Single Linux Web instance, with optional native window and tray indicator."""

import argparse
from pathlib import Path
import signal
import sys
from threading import Thread
from time import monotonic
from urllib.parse import urlsplit

import gi
from gi.repository import Gio, GLib

from luci_host import REQUEST_ERRORS, checkout, webkit_icon_style, webkit_reports
from openstick import Expired
from web import DesktopBackend, Website, WebServer
from web_net import auto_panel

APP_ID = "com.github.fildunsky.Modem5gWeb"
TITLE = "5gmodem Web"
ICON = Path(__file__).resolve().with_name("5gmodem.svg")


def install():
    destination = Path(GLib.get_user_data_dir()) / "applications" / (APP_ID + ".desktop")
    destination.parent.mkdir(exist_ok=True, parents=True)
    file = Path(__file__).resolve()
    entry = GLib.KeyFile()
    for key, value in {
        "Name": TITLE, "Type": "Application",
        "Exec": '/usr/bin/python3 -B "' + str(file).replace("%", "%%") + '"',
        "Icon": str(ICON), "StartupWMClass": APP_ID,
        "Categories": "Network;Monitor;",
    }.items():
        entry.set_string("Desktop Entry", key, value)
    entry.save_to_file(str(destination))
    return destination


def desktop_libraries():
    try:
        gi.require_version('Gtk', '3.0')
        from gi.repository import Gtk
        if not Gtk.init_check()[0]:
            return None, None
    except (ValueError, ImportError):
        return None, None
    try:
        gi.require_version('WebKit2', '4.1')
        from gi.repository import WebKit2
        return Gtk, WebKit2
    except (ValueError, ImportError):
        return Gtk, None


def percent(value):
    if isinstance(value, str) and value.isascii() and value.isdigit() and len(value) <= 3:
        value = int(value)
    if type(value) in (int, float) and 0 <= value <= 100:
        return int(value)
    return None


class TrayReader:
    """Read the selected modem without doing I/O on the GTK thread."""

    def __init__(self):
        self.worker = None
        self.retry_at = 0

    @staticmethod
    def refresh(site, peer):
        # The hidden WebKit view can suspend JS polling. Share the dashboard's
        # status cache and never log in, change the selection or queue behind AT.
        remote = peer.remote
        if not remote.lock.acquire(blocking=False):
            return
        try:
            item = site.desktop.adapter.modem()
            if (item and item['id'] == peer.path and site.tray_router(item) is peer
                    and site.desktop.provider.web.device(item).panel == peer.panel
                    and (remote.status_at is None or monotonic() - remote.status_at >= 10)):
                remote.status()
        except (Expired, *REQUEST_ERRORS):
            pass  # The last reading expires even if the router is unreachable.
        finally:
            remote.lock.release()

    def read(self, site):
        adapter = site.desktop.adapter
        now = monotonic()
        item = adapter.modem()
        if not item or now - adapter.snapshots[1] >= 30:
            return None
        local = percent(item.get('signal'))
        if item.get('transport') != 'router':
            return local
        peer = site.tray_router(item)
        if not peer:
            return local
        remote = peer.remote
        stamp = remote.status_at
        if ((stamp is None or now - stamp >= 10) and now >= self.retry_at
                and not (self.worker and self.worker.is_alive())):
            self.retry_at = now + 10
            self.worker = Thread(target=self.refresh, args=(site, peer), daemon=True)
            self.worker.start()
        if stamp is None or now - stamp >= 30:
            return local
        data = remote.data
        modem = data.get('modem', {})
        if not modem.get('present'):
            return None
        # Match RouterSession.exec: a detailed radio measurement overrides
        # the summary value. Keep private metrics out of public telemetry.
        fields = data.get('measurements') or {}
        return percent(fields.get('signal', modem.get('signal')))


def tray_available(bus):
    try:
        result = bus.call_sync('org.kde.StatusNotifierWatcher', '/StatusNotifierWatcher',
                               'org.freedesktop.DBus.Properties', 'Get',
                               GLib.Variant('(ss)', ('org.kde.StatusNotifierWatcher', 'IsStatusNotifierHostRegistered')),
                               None, Gio.DBusCallFlags.NONE, 800, None)
        return bool(result.unpack()[0])
    except GLib.Error:
        return False


Gtk, WebKit = desktop_libraries()
Application = Gtk.Application if Gtk else Gio.Application


class Launcher(Application):
    def __init__(self):
        super().__init__(application_id=APP_ID)
        self.server = self.window = self.view = self.tray = None
        self.reader = TrayReader()

    def stop(self):
        if self.window:
            self.window.destroy()
            self.window = self.view = None
        if self.server:
            self.server.shutdown()
            self.server.server_close()
            self.server.host.desktop.close()
            self.server = None

    def idle(self):
        if self.tray or self.window:
            return True
        if not self.server or monotonic() - self.server.host.activity > 600:
            self.quit()
            return False
        return True

    def do_activate(self):
        panel = auto_panel()
        if self.server and self.server.host.panel != panel:
            self.stop()
        if not self.server:
            source = checkout(None)
            desktop = DesktopBackend(panel)
            site = Website(source, "127.0.0.1", panel, desktop)
            try:
                self.server = WebServer(site, 8088)
            except OSError:
                self.server = WebServer(site, 0)
            Thread(target=self.server.serve_forever, daemon=True).start()
        self.server.host.activity = monotonic()
        self.show_page()

    def browser(self, page='detail'):
        Gio.AppInfo.launch_default_for_uri(self.server.host.origin + '/' + page, None)

    def navigation(self, _view, decision, kind):
        if kind not in (WebKit.PolicyDecisionType.NAVIGATION_ACTION, WebKit.PolicyDecisionType.NEW_WINDOW_ACTION):
            return False
        action = decision.get_navigation_action()
        uri = action.get_request().get_uri()
        if kind == WebKit.PolicyDecisionType.NAVIGATION_ACTION and uri.startswith(self.server.host.origin + '/'):
            return False
        if kind == WebKit.PolicyDecisionType.NAVIGATION_ACTION and uri.startswith('blob:' + self.server.host.origin + '/'):
            decision.download()
            return True
        decision.ignore()
        self.new_window(_view, action)
        return True

    def new_window(self, _view, action):
        # WebKit sends window.open(..., 'noopener') directly to create.
        # Return no child view so the dashboard stays in the application.
        if not action.is_user_gesture():
            return None
        uri = action.get_request().get_uri()
        if uri and urlsplit(uri).scheme in ('https', 'http'):
            Gio.AppInfo.launch_default_for_uri(uri, None)
        return None

    def close_window(self, window, _event):
        if self.tray:
            window.hide()
            return True
        self.window = self.view = None
        self.quit()
        return False

    def show_page(self, page=None):
        if not WebKit:
            self.browser(page or 'detail')
            return
        if not self.window:
            self.window = Gtk.ApplicationWindow(application=self, title=TITLE)
            self.window.set_default_size(1120, 780)
            self.window.set_icon_from_file(str(ICON))
            self.window.connect('delete-event', self.close_window)
            self.view = WebKit.WebView()
            webkit_icon_style(WebKit, self.view.get_user_content_manager())
            webkit_reports(self.view, self.server.host.origin)
            self.view.connect('decide-policy', self.navigation)
            self.view.connect('create', self.new_window)
            self.window.add(self.view)
            self.view.show()
            page = page or 'detail'
        if page:
            self.view.load_uri(self.server.host.origin + '/' + page)
        self.window.present()

    def update_signal(self):
        if self.server and self.tray:
            self.tray.update(self.reader.read(self.server.host))
        return True

    def do_startup(self):
        Application.do_startup(self)
        self.hold()
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, self.quit)
        GLib.timeout_add_seconds(60, self.idle)
        if Gtk and self.get_dbus_connection() and tray_available(self.get_dbus_connection()):
            from tray import TrayMenu
            actions = [('Открыть ' + TITLE, self.activate)]
            if WebKit:
                actions.append(('Открыть в браузере', self.browser))
            actions.extend([('SMS', lambda: self.show_page('sms')), ('Настройки', lambda: self.show_page('settings'))])
            try:
                self.tray = TrayMenu("5gmodem-web", TITLE, actions, self.quit)
            except (OSError, ImportError, AttributeError, ValueError, GLib.Error) as error:
                print(f"Tray unavailable: {error}", file=sys.stderr)
            else:
                GLib.timeout_add_seconds(2, self.update_signal)

    def do_shutdown(self):
        if self.tray:
            self.tray.close()
        self.stop()
        Application.do_shutdown(self)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--install", action="store_true")
    if parser.parse_args().install:
        print(install())
    else:
        GLib.set_prgname(APP_ID)
        GLib.set_application_name(TITLE)
        raise SystemExit(Launcher().run([APP_ID]))
