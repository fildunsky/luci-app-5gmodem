#!/usr/bin/python3
"""5gmodem desktop prototype for Linux."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from urllib.parse import urlsplit
from pathlib import Path
from shutil import copyfile
import re
import signal
import sys

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("WebKit2", "4.1")
gi.require_version("AyatanaAppIndicator3", "0.1")
from gi.repository import AyatanaAppIndicator3, Gio, GLib, Gtk, WebKit2

from features import Features
from gps_widgets import GpsWidgets
from luci_adapter import LuCIAdapter, modem_path
from luci_host import LuCIHost, VIEW_ROOT, checkout
from maps import Maps
from native_pages import NativePages
from modem import LinuxProvider, snapshot
from tray import TraySignal

HERE = Path(__file__).resolve().parent
APP_ID = "com.github.fildunsky.Modem5g"
APP_ICON = HERE / "5gmodem.svg"
APP_ICON_NAME = APP_ID + "-dock"
EXTERNAL_MAPS = {"yandex.ru", "www.google.com", "2gis.ru", "www.openstreetmap.org",
                 "4cells.ru", "speedmetrics.ru"}


def install_launcher():
    data_dir = Path(GLib.get_user_data_dir())
    launcher = data_dir / "applications" / (APP_ID + ".desktop")
    icon = data_dir / "icons/hicolor/scalable/apps" / (APP_ICON_NAME + ".svg")
    service = data_dir / "dbus-1/services" / (APP_ID + ".service")
    for path in (launcher, icon, service):
        path.parent.mkdir(parents=True, exist_ok=True)
    copyfile(APP_ICON, icon)
    executable = str(HERE / "app.py")
    for character in ('\\', '"', '`', '$'):
        executable = executable.replace(character, '\\' + character)
    executable = f'"{executable}"'
    activation = GLib.KeyFile.new()
    activation.set_string("D-BUS Service", "Name", APP_ID)
    activation.set_string("D-BUS Service", "Exec", executable)
    activation.save_to_file(str(service))
    entry = GLib.KeyFile.new()
    section = "Desktop Entry"
    for key, value in {
        "Type": "Application", "Name": "5gmodem",
        "Comment": "Monitor a USB cellular modem", "Exec": executable.replace("%", "%%"),
        "Icon": str(icon), "StartupWMClass": APP_ID, "Categories": "Network;Monitor;",
    }.items():
        entry.set_string(section, key, value)
    entry.set_boolean(section, "DBusActivatable", True)
    entry.save_to_file(str(launcher))
    return launcher


class Desktop(Gtk.Application):
    def __init__(self, source=None):
        super().__init__(application_id=APP_ID)
        self.source = checkout(source)
        self.modems = LinuxProvider()
        self.executor = ThreadPoolExecutor(max_workers=1)
        self.features = Features(self.modems, Path(GLib.get_user_config_dir()) / "5gmodem-desktop")
        self.adapter = LuCIAdapter(self.features)
        self.host = None
        self.window = None
        self.web = None
        self.ready = False
        self.tab_buttons = {}
        self.native = None
        self.canvas = None
        self.gps_widgets = None
        self.body = None
        self.map_page = None
        self.maps = Maps(self.features.directory, self.source)
        self.active_page = "detail"
        self.updating_tabs = False
        self.dark_settings = None
        self.pending = False
        self.current = snapshot()
        self.signal = None
        self.timer = None

    def do_startup(self):
        Gtk.Application.do_startup(self)
        self.hold()
        self.tray_signal = TraySignal()
        self.tray = AyatanaAppIndicator3.Indicator.new(
            "5gmodem", "network-cellular-signal-none-symbolic",
            AyatanaAppIndicator3.IndicatorCategory.COMMUNICATIONS,
        )
        self.tray.set_icon_theme_path(self.tray_signal.directory.name)
        self.tray_signal.update(self.tray, self.signal)
        self.tray.set_title("5gmodem")
        menu = Gtk.Menu()
        open_item = Gtk.MenuItem.new_with_label("Открыть 5gmodem")
        open_item.connect("activate", lambda _item: self.activate())
        menu.append(open_item)
        appearance = Gtk.MenuItem.new_with_label("Значок уровня сигнала")
        options = Gtk.Menu()
        appearance.set_submenu(options)
        color = Gtk.RadioMenuItem.new_with_label(None, "Цветной")
        mono = Gtk.RadioMenuItem.new_with_label_from_widget(color, "Монохромный")
        (mono if self.tray_signal.mono else color).set_active(True)
        for item, monochrome in ((color, False), (mono, True)):
            item.connect("toggled", self.change_icon, monochrome)
            options.append(item)
        menu.append(appearance)
        quit_item = Gtk.MenuItem.new_with_label("Выход")
        quit_item.connect("activate", lambda _item: self.quit())
        menu.append(quit_item)
        menu.show_all()
        self.tray.set_menu(menu)
        self.tray.set_status(AyatanaAppIndicator3.IndicatorStatus.ACTIVE)
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, self.quit)

    def change_icon(self, item, monochrome):
        if item.get_active():
            self.tray_signal.set_mono(monochrome)
            self.tray_signal.update(self.tray, self.signal)

    def dark_mode(self):
        gtk = Gtk.Settings.get_default()
        if self.dark_settings and self.dark_settings.get_string("color-scheme") == "prefer-dark":
            return True
        if self.dark_settings and self.dark_settings.get_string("color-scheme") == "prefer-light":
            return False
        return "dark" in (gtk.get_property("gtk-theme-name") or "").lower()

    def apply_theme(self, *_args):
        dark = self.dark_mode()
        Gtk.Settings.get_default().set_property("gtk-application-prefer-dark-theme", dark)
        if self.host:
            self.host.dark = dark
        if self.web and self.ready:
            value = "true" if dark else "false"
            self.web.evaluate_javascript(
                f"document.documentElement.dataset.darkmode = '{value}'",
                -1, None, None, None, None)

    def navigation_bar(self):
        bar = Gtk.FlowBox()
        bar.set_selection_mode(Gtk.SelectionMode.NONE)
        bar.set_column_spacing(4)
        bar.set_row_spacing(4)
        bar.set_max_children_per_line(len(self.host.navigation()))
        bar.set_margin_start(8)
        bar.set_margin_end(8)
        bar.set_margin_top(6)
        bar.set_margin_bottom(6)
        first = None
        for page, title in self.host.navigation():
            button = Gtk.RadioButton.new_with_label_from_widget(first, title)
            button.set_mode(False)
            button.connect("toggled", self.select_page, page)
            bar.add(button)
            self.tab_buttons[page] = button
            first = first or button
        return bar

    def select_page(self, button, page):
        if button.get_active() and not self.updating_tabs and self.native and page != self.active_page:
            self.open_page(page)

    def open_page(self, page):
        if self.gps_widgets is not None and page != "gps":
            self.gps_widgets.clear()
        self.active_page = page
        self.native.open(page)
        if page in ("detail", "gps") and (page != self.map_page or page == "detail"):
            self.map_page = page
            self.web.load_uri(self.host.page_url(page))
        self.refresh_tabs()

    def refresh_tabs(self):
        if not self.native:
            return
        main = self.adapter.uci("get", {"config": "5gmodem"})["values"]["main"]
        hidden = set()
        if main.get("show_gps") == "0":
            hidden.add("gps")
        if main.get("netonly") == "1":
            hidden.update(("gps", "sms", "sendussd", "sendat"))
        self.updating_tabs = True
        try:
            for page, button in self.tab_buttons.items():
                wrapper = button.get_parent()
                wrapper.set_no_show_all(page in hidden and page != self.active_page)
                wrapper.set_visible(not wrapper.get_no_show_all())
            self.tab_buttons[self.active_page].set_active(True)
        finally:
            self.updating_tabs = False

    def do_activate(self):
        if self.window is None:
            self.window = Gtk.ApplicationWindow(application=self, title="5gmodem")
            self.window.set_icon_from_file(str(APP_ICON))
            self.window.set_default_size(840, 660)
            self.window.connect("delete-event", self.hide_window)
            bridge = WebKit2.UserContentManager()
            schemas = Gio.SettingsSchemaSource.get_default()
            schema = schemas.lookup("org.gnome.desktop.interface", True) if schemas else None
            if schema and schema.has_key("color-scheme"):
                self.dark_settings = Gio.Settings.new_full(schema, None, None)
                self.dark_settings.connect("changed::color-scheme", self.apply_theme)
            Gtk.Settings.get_default().connect("notify::gtk-theme-name", self.apply_theme)
            self.apply_theme()
            self.host = LuCIHost(self.source, self.adapter, self.dark_mode(), self.maps)
            bridge.register_script_message_handler("desktopRouteSettings")
            bridge.connect("script-message-received::desktopRouteSettings",
                           lambda *_args: self.native.route_settings())
            bridge.register_script_message_handler("desktopGpsControls")
            bridge.connect("script-message-received::desktopGpsControls", self.receive_gps_controls)
            bridge.register_script_message_handler("desktopGpsPreferences")
            bridge.connect("script-message-received::desktopGpsPreferences", self.save_gps_preferences)
            bridge.register_script_message_handler("desktopError")
            bridge.connect("script-message-received::desktopError", self.page_error)
            self.web = WebKit2.WebView.new_with_user_content_manager(bridge)
            self.web.connect("decide-policy", self.navigation_policy)
            self.web.connect("load-changed", self.page_loaded)
            layout = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            layout.pack_start(self.navigation_bar(), False, False, 0)
            self.body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            layout.pack_start(self.body, True, True, 0)
            self.canvas = Gtk.Overlay()
            self.canvas.set_no_show_all(True)
            self.canvas.add(self.web)
            self.gps_widgets = GpsWidgets(self.canvas, self.activate_gps_control,
                                          self.focus_gps_control, self.open_external_map)
            self.web.show()
            self.body.pack_start(self.canvas, True, True, 0)
            self.window.add(layout)
            self.native = NativePages(self)
            self.open_page("detail")
        self.window.show_all()
        self.window.present()
        self.poll()
        if self.timer is None:
            self.timer = GLib.timeout_add_seconds(5, self.poll)

    def hide_window(self, window, _event):
        self.native.flush_form()
        window.hide()
        return True

    def receive_gps_controls(self, _bridge, message):
        if self.active_page == "gps":
            try:
                self.gps_widgets.update(json.loads(message.get_js_value().to_string()))
            except (KeyError, TypeError, ValueError):
                pass

    def activate_gps_control(self, key, value=None):
        if self.active_page == "gps":
            script = f"window.desktopGpsActivate?.({key}, {json.dumps(value, ensure_ascii=True)})"
            self.web.evaluate_javascript(script, -1, None, None, None, None)

    def focus_gps_control(self, key):
        if self.active_page == "gps":
            self.web.evaluate_javascript(f"window.desktopGpsFocus?.({key})", -1, None, None, None, None)

    def open_external_map(self, parsed, uri):
        if parsed.scheme == "https" and parsed.hostname in EXTERNAL_MAPS:
            Gtk.show_uri_on_window(self.window, uri, Gtk.get_current_event_time())

    def save_gps_preferences(self, _bridge, message):
        if self.active_page != "gps":
            return
        try:
            values = json.loads(message.get_js_value().to_string())
            if not isinstance(values, dict) or len(values) > 48:
                return
            preferences = {key: value for key, value in values.items()
                           if re.fullmatch(r"5gmodem\.gps\.(?:map|(?:layer|terrain|vector|external)\.[a-zA-Z0-9_-]{1,48})", key)
                           and isinstance(value, str) and len(value) <= 128}
            self.adapter.native_settings(desktop_gps_prefs=preferences)
        except (ValueError, OSError) as error:
            print(f"GPS preferences could not be saved: {error}", file=sys.stderr)

    def page_error(self, _bridge, message):
        value = message.get_js_value().to_string()
        value = re.sub(r"http://127\.0\.0\.1:[0-9]+/[a-zA-Z0-9_-]+", "<desktop>", value)
        print(f"LuCI: {value}", file=sys.stderr)

    def page_loaded(self, _web, event):
        self.ready = event == WebKit2.LoadEvent.FINISHED
        if self.ready:
            self.apply_theme()
        if self.ready and self.tray_signal.levels is None:
            script = """
                const card = await L.require('view.modem5g.networkcard');
                return JSON.stringify({
                  bars: card.signalBars(),
                  levels: Array.from({length: 101}, (_, i) => card.signalStep(i)),
                  colors: Array.from({length: 6}, (_, i) => card.signalColor(i))
                });
            """
            self.web.call_async_javascript_function(script, -1, None, None, None, None, self.tray_art_ready)

    def tray_art_ready(self, web, result):
        try:
            artwork = web.call_async_javascript_function_finish(result).to_string()
            self.tray_signal.prepare(json.loads(artwork))
            self.tray_signal.update(self.tray, self.signal)
        except (GLib.Error, OSError, ValueError) as error:
            print(f"Tray icon setup failed: {error}", file=sys.stderr)

    def poll(self):
        if not self.pending:
            self.pending = True
            hidden = not self.window.get_visible()
            future = self.executor.submit(self.read_snapshot, hidden)
            future.add_done_callback(lambda result: GLib.idle_add(self.received, result, hidden))
        return GLib.SOURCE_CONTINUE

    def received(self, future, signal_only):
        self.pending = False
        try:
            current = future.result()
        except Exception as error:
            print(f"Modem polling failed: {error}", file=sys.stderr)
            current = snapshot(status="unavailable")
        devices = current.get("modems", [])
        selected = next((device for device in devices if modem_path(device) == self.adapter.active), current["modem"])
        percent = (selected or {}).get("signal")
        if percent != self.signal:
            self.signal = percent
            self.tray_signal.update(self.tray, self.signal)
        if not signal_only:
            self.current = current
            self.adapter.update(current)
            if self.native:
                self.native.connected()
        elif self.window.get_visible():
            self.poll()
        return GLib.SOURCE_REMOVE

    def read_snapshot(self, hidden):
        signal_only = hidden and not self.features.settings["collect"]
        with self.adapter.device_lock:
            current = self.modems.read(configure_signal=not hidden, signal_only=signal_only)
        if not signal_only:
            try:
                self.features.record(current.get("modems", []))
            except OSError as error:
                print(f"Statistics could not be saved: {error}", file=sys.stderr)
        return current

    def navigation_policy(self, _web, decision, kind):
        if kind in (WebKit2.PolicyDecisionType.NAVIGATION_ACTION, WebKit2.PolicyDecisionType.NEW_WINDOW_ACTION):
            action = decision.get_navigation_action()
            uri = action.get_request().get_uri()
            base = self.host.origin + self.host.prefix + "/cgi-bin/luci" + VIEW_ROOT
            if uri.startswith(base) and kind == WebKit2.PolicyDecisionType.NAVIGATION_ACTION:
                page = urlsplit(uri).path.rsplit("/", 1)[-1]
                if page == self.active_page and page in ("detail", "gps"):
                    return False
                if page in self.tab_buttons and page != self.active_page and (
                        action.is_user_gesture() or action.get_navigation_type() == WebKit2.NavigationType.LINK_CLICKED):
                    GLib.idle_add(self.open_page, page)
            decision.ignore()
            url = urlsplit(uri)
            if action.is_user_gesture():
                self.open_external_map(url, uri)
            return True
        return False

    def do_shutdown(self):
        if self.timer is not None:
            GLib.source_remove(self.timer)
        if self.native is not None:
            self.native.disconnect_page()
        if self.web is not None:
            self.web.stop_loading()
        if self.window is not None:
            self.window.destroy()
            self.window = None
            self.web = None
        if self.host is not None:
            self.host.close()
        self.executor.shutdown(wait=True, cancel_futures=True)
        self.adapter.close()
        self.features.close()
        self.modems.close()
        self.tray_signal.close()
        Gtk.Application.do_shutdown(self)


def main():
    parser = argparse.ArgumentParser(description="5gmodem Linux desktop prototype")
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--snapshot", action="store_true", help="print one read-only modem snapshot")
    actions.add_argument("--install-launcher", action="store_true", help="register a launcher for this desktop user")
    parser.add_argument("--luci-source", help="LuCI source checkout containing modules/ and themes/")
    options = parser.parse_args()
    if options.snapshot:
        print(json.dumps(LinuxProvider().read(), ensure_ascii=False, indent=2))
        return 0
    if options.install_launcher:
        print(install_launcher())
        return 0
    GLib.set_prgname(APP_ID)
    GLib.set_application_name("5gmodem")
    return Desktop(options.luci_source).run([sys.argv[0]])


if __name__ == "__main__":
    raise SystemExit(main())
