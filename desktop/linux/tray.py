"""Tray artwork generated from the shared Network signal indicator."""

from bisect import bisect_right
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from xml.etree.ElementTree import Element, SubElement, tostring

from luci_host import STATIC


def artwork():
    source = (STATIC / 'resources/view/modem5g/networkcard.js').read_text()
    style = json.loads(re.search(r'^var SIGNAL_STYLE = (\{.*?^\});', source, re.M | re.S)[1])
    return dict(levels=[bisect_right(style['steps'], percent) for percent in range(101)],
                colors=[style['colors'][index] for index in style['ink']],
                bars=[dict(x=x, y=y, width=style['width'], height=round(style['bottom'] - y, 1))
                      for x, y in style['bars']])


class TraySignal:
    def __init__(self):
        from gi.repository import GLib
        self.config = Path(GLib.get_user_config_dir()) / "5gmodem-desktop/tray-style"
        try:
            self.mono = self.config.read_text().strip() == "mono"
        except OSError:
            self.mono = False

        self.directory = TemporaryDirectory(prefix="5gmodem-tray-")
        self.prepare(artwork())

    def prepare(self, data):
        self.levels = data["levels"]
        # The same bar centers and heights as the card, with an extra 1.5 SVG units
        # of space between bars so they stay distinct at a 16-pixel tray size.
        bars = [dict(bar, x=bar["x"] + 0.75, width=bar["width"] - 1.5, rx=1.5)
                for bar in data["bars"]]
        for level, color in enumerate(data["colors"]):
            for mono in (False, True):
                svg = Element("svg", {"xmlns": "http://www.w3.org/2000/svg",
                                      "viewBox": "0 -8 48 48", "width": "48", "height": "48"})
                ink = "#2e3436" if mono else color
                for index, bar in enumerate(bars):
                    SubElement(svg, "rect", {**{key: str(value) for key, value in bar.items()},
                                             "fill": ink,
                                             "fill-opacity": "1" if index < level else "0.35"})
                (Path(self.directory.name) / (self.name(level, mono) + ".svg")).write_bytes(tostring(svg))

    @staticmethod
    def name(level, mono):
        return f"5gmodem-signal-{level}" + ("-symbolic" if mono else "")

    def update(self, indicator, percent):
        if self.levels is None:
            return
        level = self.levels[min(100, max(0, int(percent)))] if percent is not None else 0
        description = f"5gmodem · Сигнал {percent}%" if percent is not None else "5gmodem · Нет данных о сигнале"
        indicator.set_icon_full(self.name(level, self.mono), description)

    def set_mono(self, mono):
        self.mono = mono
        try:
            self.config.parent.mkdir(parents=True, exist_ok=True)
            pending = self.config.with_suffix(".tmp")
            pending.write_text("mono\n" if mono else "color\n")
            pending.replace(self.config)
        except OSError:
            pass

    def close(self):
        self.directory.cleanup()


def _indicator(key, title, menu, directory):
    import gi
    try:
        gi.require_version('AyatanaAppIndicator3', '0.1')
        from gi.repository import AyatanaAppIndicator3 as App
    except (ValueError, ImportError):
        return _NativeIndicator(key, title, menu, directory)
    item = App.Indicator.new(key, 'network-cellular-signal-none-symbolic', App.IndicatorCategory.COMMUNICATIONS)
    item.set_title(title)
    item.set_icon_theme_path(directory)
    item.set_menu(menu)
    item.set_status(App.IndicatorStatus.ACTIVE)
    return item


class _NativeIndicator:
    """Ubuntu may have the runtime but no Ayatana introspection package."""
    def __init__(self, key, title, menu, directory):
        from ctypes import CDLL, c_void_p, c_char_p, c_int, py_object, pythonapi
        lib = self.lib = CDLL('libayatana-appindicator3.so.1')
        lib.app_indicator_new.argtypes = [c_char_p, c_char_p, c_int]
        lib.app_indicator_new.restype = c_void_p
        for name, args in [('set_title', [c_char_p]), ('set_icon_theme_path', [c_char_p]),
                           ('set_menu', [c_void_p]), ('set_status', [c_int]),
                           ('set_icon_full', [c_char_p, c_char_p])]:
            function = getattr(lib, 'app_indicator_' + name)
            function.argtypes = [c_void_p, *args]
            function.restype = None
        pointer = pythonapi.PyCapsule_GetPointer
        pointer.argtypes = [py_object, c_char_p]
        pointer.restype = c_void_p
        gtk_menu = pointer(menu.__gpointer__, None)
        self.obj = lib.app_indicator_new(key.encode(), b'network-cellular-signal-none-symbolic', 1)
        if not self.obj:
            raise OSError('Indicator not available')
        lib.app_indicator_set_title(self.obj, title.encode())
        lib.app_indicator_set_icon_theme_path(self.obj, directory.encode())
        lib.app_indicator_set_menu(self.obj, gtk_menu)
        lib.app_indicator_set_status(self.obj, 1)

    def set_icon_full(self, name, description):
        self.lib.app_indicator_set_icon_full(self.obj, name.encode(), description.encode())

    def close(self):
        from ctypes import c_void_p
        self.lib.app_indicator_set_status(self.obj, 0)
        self.lib.g_object_unref(c_void_p(self.obj))
        self.obj = None


class TrayMenu:
    """Shared GTK menu. Both launchers use the snapshot already shown on screen."""
    def __init__(self, key, title, actions, quit_app):
        from gi.repository import Gtk
        self.signal = TraySignal()
        self.percent = None
        self.menu = Gtk.Menu()
        for label, callback in actions:
            item = Gtk.MenuItem.new_with_label(label)
            item.connect('activate', lambda _, run=callback: run())
            self.menu.append(item)
        self.menu.append(Gtk.SeparatorMenuItem())
        self.status = Gtk.MenuItem.new_with_label('Нет данных о сигнале')
        self.status.set_sensitive(False)
        self.menu.append(self.status)
        appearance = Gtk.MenuItem.new_with_label('Значок уровня сигнала')
        options = Gtk.Menu()
        appearance.set_submenu(options)
        color = Gtk.RadioMenuItem.new_with_label(None, 'Цветной')
        mono = Gtk.RadioMenuItem.new_with_label_from_widget(color, 'Монохромный')
        (mono if self.signal.mono else color).set_active(True)
        for item, monochrome in ((color, False), (mono, True)):
            item.connect('toggled', self.change_icon, monochrome)
            options.append(item)
        self.menu.append(appearance)
        self.menu.append(Gtk.SeparatorMenuItem())
        exit_item = Gtk.MenuItem.new_with_label('Выход')
        exit_item.connect('activate', lambda _: quit_app())
        self.menu.append(exit_item)
        self.menu.show_all()
        self.indicator = _indicator(key, title, self.menu, self.signal.directory.name)
        self.signal.update(self.indicator, None)

    def change_icon(self, item, monochrome):
        if item.get_active():
            self.signal.set_mono(monochrome)
            self.signal.update(self.indicator, self.percent)

    def update(self, percent):
        if self.percent == percent:
            return
        self.percent = percent
        self.status.set_label('Нет данных о сигнале' if percent is None else f'Уровень сигнала · {percent}%')
        self.signal.update(self.indicator, percent)

    def close(self):
        if isinstance(self.indicator, _NativeIndicator):
            self.indicator.close()
        self.indicator = None
        self.menu.destroy()
        self.signal.close()
