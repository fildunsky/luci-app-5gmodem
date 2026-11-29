"""Position native GTK controls in the slots supplied by the LuCI GPS view."""

from urllib.parse import urlsplit

from gi.repository import Gdk, Gtk, Pango


class GpsWidgets:
    def __init__(self, overlay, activate, focus, open_link):
        self.overlay = overlay
        self.activate = activate
        self.focus = focus
        self.open_link = open_link
        self.widgets = {}
        self.syncing = False
        self.positions = {}
        overlay.connect("get-child-position", self.position)
        self.style = Gtk.CssProvider()
        self.style.load_from_data(b"""
            .gps-native, .gps-native button { min-height: 0; min-width: 0; padding: 0 3px; }
            .gps-native check { margin: 0; padding: 0; }
            .gps-native.check-slot { padding: 0; }
            .gps-native.map-button {
                border: 0;
                border-radius: 4px;
                box-shadow: none;
                background-image: none;
                outline-style: none;
            }
            .gps-native.map-button:focus {
                outline: 1px dashed alpha(currentColor, 0.6);
                outline-offset: -2px;
            }
        """)

    def clear(self):
        for widget, _ in self.widgets.values():
            widget.destroy()
        self.widgets.clear()
        self.positions.clear()

    def position(self, overlay, widget, allocation):
        slot = self.positions.get(widget)
        if slot is None:
            return False
        page_width, page_height, left, top, width, height = slot
        sx = overlay.get_allocated_width() / page_width
        sy = overlay.get_allocated_height() / page_height
        allocation.x = max(0, round(left * sx))
        allocation.y = max(0, round(top * sy))
        allocation.width = max(1, round((left + width) * sx) - allocation.x)
        allocation.height = max(1, round((top + height) * sy) - allocation.y)
        return True

    def update(self, payload):
        try:
            page_width, page_height = int(payload["width"]), int(payload["height"])
            controls = payload["controls"]
            if min(page_width, page_height) <= 0 or len(controls) > 140:
                return
        except (KeyError, TypeError, ValueError):
            return
        width = self.overlay.get_allocated_width()
        height = self.overlay.get_allocated_height()
        if min(width, height) <= 1:
            return
        remaining = set(self.widgets)
        for control in controls:
            key = control["id"]
            left, top, w, h = control["rect"]
            if not isinstance(key, int) or not all(isinstance(value, int) for value in (left, top, w, h)):
                continue
            design = {name: value for name, value in control.items() if name != "rect"}
            widget, previous = self.widgets.get(key, (None, None))
            recreated = ("type", "title", "icon", "options", "mapButton")
            if previous is None or any(design[name] != previous[name] for name in recreated):
                if widget is not None:
                    self.positions.pop(widget, None)
                    widget.destroy()
                widget = self.make(control)
            self.widgets[key] = widget, design
            if previous != design:
                self.sync(widget, control)
            self.positions[widget] = (page_width, page_height, left, top, w, h)
            widget.show_all()
            remaining.discard(key)
        for key in remaining:
            widget, _ = self.widgets.pop(key)
            self.positions.pop(widget, None)
            widget.destroy()
        self.overlay.queue_resize()

    def make(self, item):
        key = item["id"]
        title = item["title"] or item["label"]
        if item["type"] == "check":
            control = Gtk.CheckButton()
            control.connect("toggled", lambda widget: self.changed(key, widget.get_active()))
        elif item["type"] == "select":
            control = Gtk.ComboBoxText()
            for value, label, disabled in item["options"]:
                if not disabled or value == item["value"]:
                    control.append(value, label)
            for cell in control.get_cells():
                if isinstance(cell, Gtk.CellRendererText):
                    cell.set_property("ellipsize", Pango.EllipsizeMode.END)
            control.connect("changed", lambda widget: self.changed(key, widget.get_active_id()))
            control.connect("notify::popup-shown", lambda widget, _param:
                            self.focus(key) if widget.get_property("popup-shown") else None)
        else:
            control = Gtk.Button(label=item["label"] or title)
            if item["icon"]:
                image = Gtk.Image.new_from_icon_name(item["icon"], Gtk.IconSize.MENU)
                control.set_label("")
                control.set_image(image)
                control.set_always_show_image(True)
            control.connect("clicked", lambda _button: self.press(self.widgets[key][1]))
        control.set_can_focus(True)
        control.set_tooltip_text(title)
        if title:
            control.get_accessible().set_name(title)
        style = control.get_style_context()
        style.add_class("gps-native")
        if item["type"] == "check":
            style.add_class("check-slot")
        if item["mapButton"]:
            style.add_class("map-button")
            control.set_focus_on_click(False)
        style.add_provider(self.style, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        control.set_halign(Gtk.Align.FILL)
        control.set_valign(Gtk.Align.FILL)
        self.overlay.add_overlay(control)
        return control

    def changed(self, key, value):
        if not self.syncing:
            self.activate(key, value)

    def sync(self, widget, item):
        self.syncing = True
        try:
            widget.set_sensitive(item["enabled"])
            if item["type"] == "check":
                widget.set_active(item["active"])
            elif item["type"] == "select":
                widget.set_active_id(item["value"])
            else:
                if not item["icon"]:
                    title = item["label"] or item["title"]
                    if item["expanded"] is not None:
                        title = ("▾ " if item["expanded"] == "true" else "▸ ") + title
                    widget.set_label(title)
                style = widget.get_style_context()
                if item["active"]:
                    style.add_class("suggested-action")
                else:
                    style.remove_class("suggested-action")
        finally:
            self.syncing = False

    def press(self, item):
        if item["copy"]:
            Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).set_text(item["copy"], -1)
        elif item["link"]:
            self.open_link(urlsplit(item["link"]), item["link"])
        else:
            self.activate(item["id"])
