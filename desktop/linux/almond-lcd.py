#!/usr/bin/python3
"""5gmodem Network screen for the 480×320 Almond+ display."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from time import monotonic

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk, Pango

from almond_backend import AlmondBackend


CSS = b"""
.modem-screen { background: #f0f2f5; color: #304050; padding: 8px; font-size: 13px; }
.modem-screen button, .modem-screen entry { padding: 3px 8px; min-height: 27px; margin: 0; }
.modem-screen button, .modem-screen entry { background: #fff; color: #304050; border: 1px solid #cbd4df; border-radius: 5px; box-shadow: none; text-shadow: none; }
.modem-screen spinbutton { min-height: 0; }
.modem-screen button.modem-action { background: #2469a6; color: #fff; border-color: #2469a6; }
.lcd-statusbar { background: #161b22; color: #c9d1d9; padding: 3px 8px; }
.lcd-statusbar label { font: bold 13px monospace; }
button.lcd-back { background: #a40e26; color: #fff; border: 0; border-radius: 0; padding: 4px 8px; min-height: 23px; }
button.lcd-back:active { background: #6e0a18; }
.modem-screen button:disabled, .modem-screen entry:disabled { opacity: 0.53; }
.modem-card { background: #fff; border: 1px solid #d5dde6; border-radius: 8px; padding: 6px 10px; }
.modem-heading { font-size: 12px; font-weight: bold; color: #4f6578; }
.modem-model { font-size: 16px; font-weight: bold; }
.modem-reading { font: bold 17px monospace; }
.modem-caption { color: #596e82; font-size: 11px; }
.modem-notice { color: #8d4007; font-size: 11px; }
.modem-badge { background: #e7eef6; color: #34516a; padding: 3px 6px; border-radius: 5px; font-size: 11px; }
.modem-bars { padding: 2px 6px; }
.modem-bar { background: #d3dae2; border-radius: 2px; }
.modem-bars.q0 .modem-bar.on { background: #d95c5c; }
.modem-bars.q1 .modem-bar.on { background: #d97a3c; }
.modem-bars.q2 .modem-bar.on { background: #7fae3a; }
.modem-bars.q3 .modem-bar.on { background: #2fb885; }
.modem-meter trough { background: transparent; padding: 0; border: 0; }
.modem-meter block { min-width: 4px; min-height: 4px; background: #e2e8ef; border: 0; margin-right: 2px; border-radius: 2px; }
.modem-meter.q0 block.filled { background: #d95c5c; }
.modem-meter.q1 block.filled { background: #d97a3c; }
.modem-meter.q2 block.filled { background: #7fae3a; }
.modem-meter.q3 block.filled { background: #2fb885; }
.lcd-style { background: #0d1117; color: #c9d1d9; }
.lcd-style .modem-card { background: #161b22; color: #c9d1d9; border-radius: 0; }
.lcd-style .modem-card { border: 1px solid #30363d; border-left: 3px solid #58a6ff; }
.lcd-style button, .lcd-style entry { background: #21262d; color: #c9d1d9; border-color: #30363d; border-radius: 0; }
.lcd-style button.modem-action { background: #58a6ff; color: #0d1117; border-color: #58a6ff; }
.lcd-style .modem-heading { color: #58a6ff; }
.lcd-style .modem-caption { color: #9eabb9; }
.lcd-style .modem-badge { background: #21262d; color: #c9d1d9; border-radius: 0; }
.lcd-style .modem-meter block.empty, .lcd-style .modem-bar { background: #30363d; }
.lcd-style .modem-notice { color: #e8853a; }
"""

STATES = {
    "failed": "Ошибка модема", "initializing": "Определение модема", "locked": "SIM заблокирована",
    "disabled": "Готов к подключению", "disabling": "Выключение", "enabling": "Подготовка радио…",
    "enabled": "Ожидание сети", "searching": "Поиск сети", "registered": "Зарегистрирован",
    "disconnecting": "Отключение…", "connecting": "Подключение…", "connected": "Подключён",
}

METRIC_LEVELS = {
    "rsrp": ((-110, -100, -90), (-115, -105, -95)),
    "rsrq": ((-17, -13, -10), (-15, -13, -10)),
    "sinr": ((0, 10, 20), (0, 10, 20)),
}


def label(text="", style=None):
    widget = Gtk.Label(label=text, xalign=0, ellipsize=Pango.EllipsizeMode.END)
    if style:
        widget.get_style_context().add_class(style)
    return widget


def quality(widget, level):
    css = widget.get_style_context()
    if level is not None and css.has_class(f"q{level}"):
        return
    for index in range(4):
        if css.has_class(f"q{index}"):
            css.remove_class(f"q{index}")
    if level is not None:
        css.add_class(f"q{level}")


class NetworkScreen:
    def __init__(self, backend, windowed=False):
        self.backend = backend
        self.work = ThreadPoolExecutor(max_workers=1)
        self.busy = False
        self.polling = False
        self.modem = None
        self.action_error = ""
        self.auto_at = {}
        self.manual_disconnect = set()
        self.window = Gtk.Window(title="5gmodem • Сеть")
        self.window.set_default_size(480, 320)
        self.window.set_decorated(windowed)
        self.window.connect("destroy", Gtk.main_quit)
        css = Gtk.CssProvider()
        css.load_from_data(CSS)
        # The Almond image sets larger controls through GTK's user stylesheet.
        Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_USER + 1)

        self.root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5)
        for css_class in ("modem-screen", "lcd-style"):
            self.root.get_style_context().add_class(css_class)
        frame = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        head = Gtk.Box()
        head.get_style_context().add_class("lcd-statusbar")
        head.pack_start(label("5gmodem"), True, True, 0)
        self.clock = Gtk.Label()
        head.set_center_widget(self.clock)
        self.clock.set_text(datetime.now().strftime("%H:%M"))
        self.radio_status = Gtk.Label(xalign=1)
        head.pack_end(self.radio_status, True, True, 0)
        frame.pack_start(head, False, False, 0)
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        scroll.add(self.root)
        frame.pack_start(scroll, True, True, 0)
        back = Gtk.Button(label="‹  Назад")
        back.get_style_context().add_class("lcd-back")
        back.connect("clicked", lambda *_: self.window.destroy())
        frame.pack_end(back, False, False, 0)
        self.window.add(frame)

        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        card.get_style_context().add_class("modem-card")
        card.pack_start(label("Модем", "modem-heading"), False, False, 0)
        summary = Gtk.Box(spacing=8)
        signal = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        self.bars = Gtk.Box(spacing=3, valign=Gtk.Align.END)
        self.bars.get_style_context().add_class("modem-bars")
        self.segments = []
        for height in (5, 9, 13, 17, 21):
            segment = Gtk.EventBox(valign=Gtk.Align.END)
            segment.set_size_request(6, height)
            segment.get_style_context().add_class("modem-bar")
            self.bars.pack_start(segment, False, False, 0)
            self.segments.append(segment)
        self.signal = Gtk.Label()
        self.signal.get_style_context().add_class("modem-caption")
        signal.pack_start(self.bars, False, False, 0)
        signal.pack_start(self.signal, False, False, 0)
        summary.pack_start(signal, False, False, 0)
        identity = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        self.model = label(style="modem-model")
        self.network = label()
        identity.pack_start(self.model, False, False, 0)
        identity.pack_start(self.network, False, False, 0)
        summary.pack_start(identity, True, True, 0)
        self.status = label(style="modem-badge")
        self.status.set_no_show_all(True)
        self.status.set_valign(Gtk.Align.CENTER)
        summary.pack_end(self.status, False, False, 0)
        card.pack_start(summary, False, False, 0)
        self.link = label(style="modem-caption")
        card.pack_start(self.link, False, False, 0)
        self.root.pack_start(card, False, False, 0)

        radio = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        radio.get_style_context().add_class("modem-card")
        radio.pack_start(label("Сигнал", "modem-heading"), False, False, 0)
        metrics = Gtk.Box(homogeneous=True, spacing=8)
        self.readings = {}
        for name, unit in (("RSRP", "дБм"), ("RSRQ", "дБ"), ("SINR", "дБ")):
            column = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            column.pack_start(label(f"{name} · {unit}", "modem-caption"), False, False, 0)
            reading = label("—", "modem-reading")
            column.pack_start(reading, False, False, 0)
            meter = Gtk.LevelBar.new_for_interval(0, 4)
            meter.set_mode(Gtk.LevelBarMode.DISCRETE)
            meter.get_style_context().add_class("modem-meter")
            column.pack_start(meter, False, False, 0)
            self.readings[name.lower()] = (reading, meter)
            metrics.pack_start(column, True, True, 0)
        radio.pack_start(metrics, False, False, 0)
        self.root.pack_start(radio, False, False, 0)

        options = Gtk.Box(spacing=5)
        options.pack_start(label("APN"), False, False, 0)
        self.apn = Gtk.Entry(placeholder_text="Авто", max_length=100)
        self.apn.set_width_chars(5)
        options.pack_start(self.apn, True, True, 0)
        options.pack_start(label("Метрика"), False, False, 0)
        self.metric = Gtk.SpinButton.new_with_range(1, 32767, 10)
        self.metric.set_value(700)
        self.metric.set_width_chars(4)
        options.pack_start(self.metric, False, False, 0)
        self.connect = Gtk.Button(label="Подключить")
        self.connect.get_style_context().add_class("modem-action")
        self.connect.connect("clicked", self.dial)
        options.pack_end(self.connect, False, False, 0)
        self.root.pack_start(options, False, False, 0)

        self.notice = label(style="modem-notice")
        self.notice.set_tooltip_text("")
        self.root.pack_start(self.notice, False, False, 0)
        self.paint(None)
        if not windowed:
            self.window.fullscreen()
        self.window.show_all()
        self.window.set_focus(back)
        self.window.present()

    def paint(self, modem):
        self.modem = modem
        data = modem or {}
        self.model.set_text(data.get("name") or ("USB-модем" if modem else "USB-модем не обнаружен"))
        network = (data.get("operator"), data.get("mode"))
        self.network.set_text("  ·  ".join(value for value in network if value)
                              or ("Оператор не определён" if modem else "Подключите USB-модем"))
        status = "Нет SIM" if data.get("sim_state") == "absent" else STATES.get(data.get("state"), "")
        self.status.set_text("Радио отключено" if data.get("radio_blocked") else status)
        self.status.set_visible(bool(modem))
        self.radio_status.set_text(data.get("mode") or "")
        percent = data.get("signal")
        self.signal.set_text("—" if percent is None else f"{percent}%")
        bars = 0 if not percent else min(5, percent // 20 + 1)
        quality(self.bars, max(0, bars - 2))
        for index, bar in enumerate(self.segments):
            css = bar.get_style_context()
            (css.add_class if index < bars else css.remove_class)("on")
        metrics = data.get("metrics", {})
        values = metrics.get("values", {})
        for key, (reading, meter) in self.readings.items():
            value = values.get(key)
            reading.set_text("—" if value is None else f"{value:g}")
            thresholds = METRIC_LEVELS[key][metrics.get("rat") == "nr"]
            level = sum(value >= edge for edge in thresholds) if value is not None else None
            quality(meter, level)
            meter.set_value(level + 1 if level is not None else 0)
        link = data.get("connection", {})
        seconds = link.get("seconds")
        duration = f"{seconds // 3600:02d}:{seconds // 60 % 60:02d}:{seconds % 60:02d}" if seconds is not None else None
        address = link.get("ipv4") or link.get("ipv6")
        self.link.set_text("  ·  ".join(value for value in (link.get("interface"), address, duration) if value) or
                           ("Мобильные данные отключены" if modem else ""))
        owner = data.get("connection_owner")
        self.connect.set_label("Отключить" if owner == "lcd" else "Подключить")
        blocked = data.get("sim_state") in ("absent", "locked") or data.get("state") in (
            "connected", "connecting", "disconnecting")
        self.connect.set_sensitive(not self.busy and bool(modem) and not data.get("dial_error")
                                   and (owner == "lcd" or (owner is None and not blocked)))
        self.apn.set_sensitive(not self.busy and not owner)
        self.metric.set_sensitive(not self.busy and not owner)

    def message(self, result):
        self.notice.set_text(result)
        self.notice.set_tooltip_text(result or None)

    def poll(self):
        self.clock.set_text(datetime.now().strftime("%H:%M"))
        if not self.busy and not self.polling:
            self.polling = True
            self.work.submit(self.backend.read).add_done_callback(
                lambda result: GLib.idle_add(self.refreshed, result))
        return GLib.SOURCE_CONTINUE

    def refreshed(self, result):
        self.polling = False
        if self.busy:
            return GLib.SOURCE_REMOVE
        try:
            modem = result.result()
        except Exception as error:
            self.paint(None)
            self.message(str(error))
        else:
            self.paint(modem)
            self.message(self.action_error or (modem or {}).get("dial_error") or self.backend.telemetry_error)
            if (modem and modem["state"] == "registered" and not modem.get("roaming")
                    and not modem.get("connection_owner") and self.connect.get_sensitive()
                    and modem["id"] not in self.manual_disconnect
                    and monotonic() >= self.auto_at.get(modem["id"], 0)
                    and not self.apn.has_focus() and not self.metric.has_focus()):
                self.dial(None)
        return GLib.SOURCE_REMOVE

    def dial(self, _button):
        if self.busy or not self.modem:
            return
        connect = self.modem.get("connection_owner") != "lcd"
        apn, metric = self.apn.get_text(), self.metric.get_value_as_int()
        modem_id = self.modem["id"]
        if connect:
            self.manual_disconnect.discard(modem_id)
            self.auto_at[modem_id] = monotonic() + 45
        else:
            self.manual_disconnect.add(modem_id)
        self.action_error = ""
        self.busy = True
        self.paint(self.modem)
        self.message("Подключение…" if connect else "Отключение…")
        self.work.submit(self.backend.change_connection, modem_id, connect, apn, metric).add_done_callback(
            lambda result: GLib.idle_add(self.dialed, result))

    def dialed(self, result):
        self.busy = False
        try:
            result.result()
        except Exception as error:
            self.action_error = str(error)
        self.poll()
        return GLib.SOURCE_REMOVE

    def run(self):
        self.poll()
        timer = GLib.timeout_add_seconds(5, self.poll)
        try:
            Gtk.main()
        finally:
            GLib.source_remove(timer)
            self.work.shutdown()
            self.backend.mm.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--windowed", action="store_true")
    parser.add_argument("--telemetry", type=Path, default=Path("/tmp/5gmodem/tele.json"))
    args = parser.parse_args()
    NetworkScreen(AlmondBackend(args.telemetry), args.windowed).run()


if __name__ == "__main__":
    main()
