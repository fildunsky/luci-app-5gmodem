#!/usr/bin/python3
"""Convert the application's SIM and network icons to spans for the LCD renderer."""

import json
import sys
from pathlib import Path

import gi

gi.require_version("Rsvg", "2.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GdkPixbuf, Rsvg


ICONS = Path(__file__).resolve().parents[2] / "luci-app-5gmodem/htdocs/luci-static/resources/icons/5gmodem"
OPERATORS = {"default": "sim", "25001": "mts", "25002": "megafon", "25011": "yota",
             "25020": "t2", "25062": "tbank", "25099": "beeline"}
SIZE = 32


def sprite(filename, size=SIZE):
    svg = Rsvg.Handle.new_from_file(str(ICONS / filename))
    output = svg.get_pixbuf().scale_simple(size, size, GdkPixbuf.InterpType.BILINEAR)
    pixels = output.get_pixels()
    channels = output.get_n_channels()
    spans = []
    for y in range(size):
        x = 0
        while x < size:
            offset = y * output.get_rowstride() + x * channels
            alpha = pixels[offset + 3] if output.get_has_alpha() else 255
            if alpha >= 160:
                rgb = "#" + pixels[offset:offset + 3].hex()
                if spans and spans[-1][1] == y and spans[-1][0] + spans[-1][2] == x and spans[-1][3] == rgb:
                    spans[-1][2] += 1
                else:
                    spans.append([x, y, 1, rgb])
            x += 1
    return spans


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "luci-app-5gmodem/tools"))
    from operator_catalog import ARTWORK, catalog
    index = catalog()
    icons = {code: sprite(f"op-{name}.svg") for code, name in OPERATORS.items()}
    for slug in sorted(set(index["names"].values())):
        icons[slug] = sprite(ARTWORK / f"op-{slug}.svg")
    for slug in set(index["regional"].values()) - set(icons) - {"tbank"}:
        icons[slug] = sprite(f"op-{slug}.svg")
    icons["ethernet"] = sprite("cwan.svg")
    icons["status_ethernet"] = sprite("cwan.svg", 16)
    print(json.dumps({"size": SIZE, "icons": icons, **index},
                     separators=(",", ":")))
