"""Tray artwork generated from the shared Network signal indicator."""

from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree.ElementTree import Element, SubElement, tostring

from gi.repository import GLib


class TraySignal:
    def __init__(self):
        self.config = Path(GLib.get_user_config_dir()) / "5gmodem-desktop/tray-style"
        try:
            self.mono = self.config.read_text().strip() == "mono"
        except OSError:
            self.mono = False

        self.directory = TemporaryDirectory(prefix="5gmodem-tray-")
        self.levels = None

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
