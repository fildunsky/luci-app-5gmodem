"""GTK pages around the shared Network and map canvases."""

import re

from gi.repository import GLib, Gtk, Pango

from features import DOWNLOAD_DEFAULT, UPLOAD_DEFAULT
from luci_adapter import TEMPLATES, modem_path
from luci_host import EMBEDDED
from service_cards import DEFAULT_CARD_BACKGROUND, SERVICES, presets

DOWNLOADS = (
    ("Cloudflare", DOWNLOAD_DEFAULT),
    ("Internetometer (Yandex CDN)", "internetometer"),
    ("Selectel", "https://speedtest.selectel.ru/1GB"),
    ("Yandex", "http://mirror.yandex.ru/debian/ls-lR.gz"),
    ("Tele2", "http://speedtest.tele2.net/1GB.zip"),
    ("Hetzner", "https://speed.hetzner.de/1GB.bin"),
)
UPLOADS = (
    ("Cloudflare", UPLOAD_DEFAULT),
    ("Internetometer (Yandex CDN)", "internetometer"),
    ("Rostelecom", "https://speedtest.rt.ru/backend/empty.php"),
    ("Yandex", "https://yandex.ru/internet/api/v1/upload"),
    ("LibreSpeed", "https://librespeed.org/backend/empty.php"),
    ("LibreSpeed Helsinki", "https://www.librespeed.fi/backend/empty.php"),
)
ACCOUNT_ERRORS = {
    "rejected": "Сервис отклонил вход",
    "network": "Не удалось подключиться к сервису",
    "unavailable": "Сервис недоступен",
    "rate_limited": "Сервис ограничил частоту запросов. Попробуйте позже.",
    "password_required": "Введите пароль",
    "invalid": "Проверьте логин и пароль",
    "storage": "Не удалось сохранить учётную запись",
    "busy": "Уже выполняется операция с учётной записью",
}
PAGE_FEATURES = {"sms": "sms_read", "sendat": "at", "sendussd": "ussd"}


def label(text="", wrap=False):
    return Gtk.Label(label=str(text), xalign=0, wrap=wrap, selectable=wrap)


def vertical(spacing=8):
    return Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=spacing)


def button(text, handler):
    widget = Gtk.Button(label=text)
    widget.connect("clicked", lambda _widget: handler())
    return widget


def entry_line(placeholder="", value=""):
    result = Gtk.Entry(placeholder_text=placeholder, text=value)
    result.set_hexpand(True)
    return result


def row(parent, title, widget):
    line = Gtk.Box(spacing=12)
    caption = label(title)
    caption.set_hexpand(True)
    line.pack_start(caption, True, True, 0)
    line.pack_end(widget, False, False, 0)
    parent.pack_start(line, False, False, 0)


def heading(parent, text):
    title = label(text)
    title.get_style_context().add_class("heading")
    parent.pack_start(title, False, False, 3)


def radio_view(text=None):
    text_view = Gtk.TextView(editable=False, cursor_visible=False, wrap_mode=Gtk.WrapMode.WORD_CHAR)
    scroll = Gtk.ScrolledWindow()
    scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
    scroll.set_min_content_height(130)
    scroll.add(text_view)
    if text:
        text_view.get_buffer().set_text(text)
    return scroll, text_view.get_buffer()


class NativePages:
    def __init__(self, app):
        self.app = app
        self.adapter = app.adapter
        self.current = "detail"
        self.page = None
        self.debounce = {}
        self.pending_form = {}
        self.ussd_reply = False
        self.route_dialog = None

    def flush_form(self):
        for timer in self.debounce.values():
            GLib.source_remove(timer)
        self.debounce.clear()
        for update in self.pending_form.values():
            update()
        self.pending_form.clear()

    def disconnect_page(self):
        self.flush_form()

    def open(self, key):
        self.disconnect_page()
        self.current = key
        if self.page is not None:
            self.page.destroy()
            self.page = None
        embedded = key in EMBEDDED
        self.app.canvas.set_visible(embedded)
        if embedded:
            return
        page = vertical()
        page.set_border_width(12)
        self.page = Gtk.ScrolledWindow()
        self.page.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.page.add(page)
        self.app.body.pack_start(self.page, True, True, 0)
        screens = {"settings": self.settings, "sms": self.sms,
                   "sendussd": self.ussd, "stats": self.stats, "sendat": self.at}
        self.selected_id = (self.adapter.modem() or {}).get("id")
        if key in PAGE_FEATURES and len(self.adapter.snapshots[0]) > 1:
            devices = self.adapter.snapshots[0]
            self.choice(page, "Модем", [(item["name"], modem_path(item)) for item in devices],
                        self.adapter.active or modem_path(self.adapter.modem()), self.select_modem)
        screens[key](page)
        self.page.show_all()

    def select_modem(self, path):
        if path and self.adapter.modem(path):
            self.adapter.active = path
            self.open(self.current)

    def connected(self):
        if self.current not in PAGE_FEATURES:
            return
        if (self.adapter.modem() or {}).get("id") != getattr(self, "selected_id", None):
            self.open(self.current)

    def run(self, task, callback, status=None, lock=None):
        view = self.page
        if lock is not None:
            lock.set_sensitive(False)
        if status is not None:
            status.set_text("Выполняется…")
        future = self.adapter.executor.submit(task)

        def finish():
            if view is not self.page:
                return GLib.SOURCE_REMOVE
            if lock is not None:
                lock.set_sensitive(True)
            try:
                result = future.result()
                if status is not None:
                    status.set_text("")
                callback(result)
            except Exception as error:
                if status is not None:
                    status.set_text(str(error) if isinstance(error, (ValueError, GLib.Error)) else "Операция не выполнена.")
            return GLib.SOURCE_REMOVE

        future.add_done_callback(lambda _future: GLib.idle_add(finish))

    def can(self, page):
        modem = self.adapter.modem()
        return bool(modem and PAGE_FEATURES[page] in modem.get("capabilities", ()))

    def set_config(self, status, **changes):
        try:
            self.adapter.native_settings(**changes)
            self.app.refresh_tabs()
            status.set_text("")
        except (OSError, ValueError) as error:
            status.set_text(str(error))

    def delay(self, key, update):
        if key in self.debounce:
            GLib.source_remove(self.debounce.pop(key))
        self.pending_form[key] = update

        def save():
            self.debounce.pop(key, None)
            self.pending_form.pop(key)()
            return GLib.SOURCE_REMOVE

        self.debounce[key] = GLib.timeout_add(450, save)

    def settings(self, page):
        main = self.adapter.uci("get", {"config": "5gmodem"})["values"]["main"]
        status = label("", True)

        def toggle(title, key, default="1"):
            switch = Gtk.Switch(active=main.get(key, default) == "1")
            switch.connect("notify::active", lambda widget, _param:
                           self.set_config(status, **{key: "1" if widget.get_active() else "0"}))
            row(page, title, switch)

        heading(page, "Основное")
        for text, key, default in (
            ("Только интернет-приоритеты", "netonly", "0"),
            ("Упрощённый вид страницы «Сеть»", "simple_view", "0"),
            ("Собирать статистику", "show_stats", "0"),
            ("Показывать вкладку GPS", "show_gps", "1"),
            ("Показывать историю сигнала", "show_history", "1"),
        ):
            toggle(text, key, default)
        heading(page, "Внешний вид")
        for text, key in (("Интернет-приоритеты", "widget_netpri"), ("Пинг", "widget_status"), ("Спидтест", "widget_speedtest")):
            toggle(text, key)
        self.choice(page, "Фон карточек", (("Без фона", "0"), ("Номер приоритета", "1"), ("Иконки", "icon")),
                    main.get("netpri_rank", DEFAULT_CARD_BACKGROUND), lambda value: self.set_config(status, netpri_rank=value))
        hosts = [item["host"] for item in self.adapter.uci("get", {"config": "5gmodem"})["values"].values()
                 if item[".type"] == "pingwidget" and "host" in item]
        text = entry_line("github.com, yandex.ru", ", ".join(hosts))

        def save_hosts():
            try:
                self.adapter.set_ping_hosts(text.get_text().replace(",", " ").split())
                status.set_text("")
            except (OSError, ValueError) as error:
                status.set_text(str(error))

        text.connect("changed", lambda _widget: self.delay("ping", save_hosts))
        row(page, "Сервисы для пинга", text)
        def add_host(button):
            value = button.get_active_id()
            if value and value not in text.get_text().replace(",", " ").split():
                text.set_text((text.get_text().strip() + ", " + value).lstrip(", "))
            button.set_active(-1)
        hosts_menu = Gtk.ComboBoxText()
        for host, title in presets().items():
            hosts_menu.append(host, title)
        hosts_menu.connect("changed", add_host)
        row(page, "Добавить проверку", hosts_menu)
        heading(page, "Сервисы")
        toggle("Карточки сервисов", "widget_services", "0")
        for key, (title, _) in SERVICES.items():
            section = "linux_service_" + key
            switch = Gtk.Switch(active=section in self.adapter.config)
            def service(widget, _param, name=section, service_id=key):
                if widget.get_active():
                    self.adapter.config[name] = {".name": name, ".type": "svcwidget", "service": service_id}
                else:
                    self.adapter.config.pop(name, None)
                self.adapter.save()
            switch.connect("notify::active", service)
            row(page, title, switch)
        heading(page, "Спидтест")
        for title, key, choices, default in (
            ("Источник загрузки", "speedtest_url", DOWNLOADS, DOWNLOAD_DEFAULT),
            ("Сервер отдачи", "speedtest_up_url", UPLOADS, UPLOAD_DEFAULT),
        ):
            current = main.get(key, default)
            self.choice(page, title, choices, current,
                        lambda value, key=key: self.set_config(status, **{key: value}), editable=True)
        heading(page, "Учётные записи карт")
        self.accounts(page)
        page.pack_start(status, False, False, 0)

    def choice(self, parent, title, choices, current, save, editable=False):
        widget = Gtk.ComboBoxText.new_with_entry() if editable else Gtk.ComboBoxText()
        for name, value in choices:
            widget.append(value, name)
        widget.set_active_id(current)
        if editable:
            entry = widget.get_child()
            entry.set_placeholder_text("HTTP(S)-адрес")
            if not widget.get_active_id():
                entry.set_text(current)

            def edited():
                value = widget.get_active_id() or entry.get_text().strip()
                if value:
                    save(value)

            widget.connect("changed", lambda _widget: self.delay(title, edited))
            entry.connect("changed", lambda _entry: self.delay(title, edited))
        else:
            widget.connect("changed", lambda control: save(control.get_active_id()))
        row(parent, title, widget)
        return widget

    def route_settings(self):
        if self.route_dialog is not None:
            self.route_dialog.present()
            return
        dialog = self.route_dialog = Gtk.Dialog(title="Интернет-приоритеты", transient_for=self.app.window, modal=True)
        dialog.set_default_size(540, 380)
        dialog.add_button("Закрыть", Gtk.ResponseType.CLOSE)
        panel = vertical()
        panel.set_border_width(12)
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.add(panel)
        dialog.get_content_area().pack_start(scroll, True, True, 0)
        status = label("Читаю интерфейсы…", True)
        panel.pack_start(status, False, False, 0)
        hidden = set()

        def closed(*_args):
            self.flush_form()
            self.route_dialog = None
            dialog.destroy()

        dialog.connect("response", closed)
        dialog.show_all()

        def refresh_network():
            if self.app.ready:
                self.app.web.evaluate_javascript("window.desktopRefreshRoutes?.()", -1, None, None, None, None)

        def save_visibility():
            self.run(lambda: self.adapter.netpri_call("setvisibility", sorted(hidden)),
                     lambda _result: refresh_network(), status)

        def display(rows):
            if self.route_dialog is not dialog:
                return
            status.set_text("")
            for entry in rows:
                iface = entry["iface"]
                if not entry["visible"]:
                    hidden.add(iface)
                title = entry.get("sub") or iface
                if entry.get("type") == "wifi" and entry.get("label") != title:
                    title = entry["label"] + " · " + title
                check = Gtk.CheckButton(label=title, active=entry["visible"])
                panel.pack_start(check, False, False, 0)

                def update_visibility(widget, iface=iface):
                    if widget.get_active():
                        hidden.discard(iface)
                    else:
                        hidden.add(iface)
                    self.delay("interface-visibility", save_visibility)

                check.connect("toggled", update_visibility)
                if not entry["has_route"]:
                    extra = label("Нет маршрута по умолчанию")
                    extra.set_margin_start(24)
                    panel.pack_start(extra, False, False, 0)
                if entry["route_editable"]:
                    for family, metric in entry["metrics"].items():
                        spin = Gtk.SpinButton.new_with_range(1 if family == "6" else 0, 2147483647, 1)
                        spin.set_numeric(True)
                        spin.set_value(metric)

                        def update_metric(widget, iface=iface, family=family):
                            value = str(int(widget.get_value()))
                            self.delay((iface, family), lambda: self.run(
                                lambda: self.adapter.netpri_call("setmetric", [iface, family, value]),
                                lambda _result: refresh_network(), status))

                        spin.connect("value-changed", update_metric)
                        row(panel, f"Метрика IPv{family}", spin)
                panel.pack_start(Gtk.Separator(), False, False, 2)
            panel.show_all()

        self.run(self.adapter.route_list, display, status)

    def accounts(self, page):
        inputs = {}
        for key, service, login_field in (("fourcells", "4Cells", "login"),
                                           ("speedmetrics", "Speedmetrics", "speedmetrics_login")):
            block = vertical(5)
            group = Gtk.Expander(label=service)
            group.add(block)
            page.pack_start(group, False, False, 0)
            login, password, status = entry_line("Логин"), entry_line("Пароль"), label("", True)
            password.set_visibility(False)
            password.set_input_purpose(Gtk.InputPurpose.PASSWORD)

            def sign_in(key=key, login=login, password=password, status=status):
                values = {"service": key, "login": login.get_text().strip(), "password": password.get_text()}
                password.set_text("")

                def result(data):
                    if data.get("ok"):
                        status.set_text("Вход выполнен")
                    else:
                        status.set_text(ACCOUNT_ERRORS.get(data.get("error"), "Не удалось войти"))
                self.run(lambda: self.app.maps.call("login", values), result, status, inputs[key][2])

            submit = button("Войти", sign_in)
            password.connect("activate", lambda _entry, f=sign_in: f())
            block.pack_start(login, False, False, 0)
            block.pack_start(password, False, False, 0)
            block.pack_start(submit, False, False, 0)
            block.pack_start(status, False, False, 0)
            inputs[key] = (login, password, submit, login_field, status)

        def account_status(result):
            for key, (login, password, _submit, field, status) in inputs.items():
                if not result.get("ok"):
                    status.set_text(ACCOUNT_ERRORS.get(result.get("error"), "Не удалось проверить учётную запись"))
                    continue
                if not login.get_text():
                    login.set_text(result.get(field, ""))
                if result.get("configured" if key == "fourcells" else "speedmetrics_configured"):
                    password.set_placeholder_text("Пароль сохранён")

        self.run(lambda: self.app.maps.call("status"), account_status)

    def device(self, action, data, callback, status, lock=None):
        modem = self.adapter.modem()
        self.run(lambda: self.adapter.call_device(action, data, modem), callback, status, lock)

    def sms(self, page):
        heading(page, "SMS")
        status = label("", True)
        page.pack_start(status, False, False, 0)
        if not self.can("sms"):
            status.set_text("Чтение SMS недоступно для выбранного модема.")
            return
        writable = "sms_write" in self.adapter.modem()["capabilities"]
        toolbar = Gtk.Box(spacing=6)
        page.pack_start(toolbar, False, False, 0)
        messages = Gtk.TreeStore(str, str, str, str, str)
        view = Gtk.TreeView(model=messages)
        for title, index in (("Номер", 1), ("Время", 2), ("Сообщение", 3)):
            renderer = Gtk.CellRendererText(ellipsize=Pango.EllipsizeMode.END)
            column = Gtk.TreeViewColumn(title, renderer, text=index)
            column.set_resizable(True)
            if index == 3:
                column.set_expand(True)
            view.append_column(column)
        list_scroll = Gtk.ScrolledWindow()
        list_scroll.set_min_content_height(180)
        list_scroll.add(view)
        page.pack_start(list_scroll, True, True, 0)
        scroll, buffer = radio_view()
        page.pack_start(scroll, True, True, 0)

        def refresh():
            def loaded(rows):
                messages.clear()
                groups = {}
                for msg in rows:
                    groups.setdefault(msg["number"], []).append(msg)
                for number, thread in groups.items():
                    last = thread[0]
                    parent = messages.append(None, ("", number, last["time"], f"{len(thread)} SMS", last["text"]))
                    for msg in thread:
                        direction = "↑" if msg["outgoing"] else "↓"
                        preview = msg["text"].replace("\n", " ")
                        messages.append(parent, (msg["id"], direction, msg["time"], preview, msg["text"]))
                status.set_text(f"Сообщений: {len(rows)}")
            self.device("sms.list", {}, loaded, status, refresh_button)

        refresh_button = button("Обновить", refresh)
        toolbar.pack_start(refresh_button, False, False, 0)

        def selected(selection):
            model, item = selection.get_selected()
            buffer.set_text(model[item][4] if item else "")

        view.get_selection().connect("changed", selected)
        if writable:
            def delete():
                model, item = view.get_selection().get_selected()
                if not item or not model[item][0]:
                    return
                identity = model[item][0]
                dialog = Gtk.MessageDialog(transient_for=self.app.window, modal=True,
                                           buttons=Gtk.ButtonsType.OK_CANCEL, text="Удалить выбранное SMS?")
                answer = dialog.run()
                dialog.destroy()
                if answer == Gtk.ResponseType.OK:
                    self.device("sms.delete", {"id": identity}, lambda _result: refresh(), status)
            toolbar.pack_start(button("Удалить", delete), False, False, 0)
            toolbar.pack_start(button("Новое SMS", lambda: self.compose(status, refresh)), False, False, 0)
        refresh()

    def compose(self, status, refresh):
        dialog = Gtk.Dialog(title="Новое SMS", transient_for=self.app.window, modal=True)
        dialog.add_button("Отмена", Gtk.ResponseType.CANCEL)
        dialog.add_button("Отправить", Gtk.ResponseType.OK)
        number = entry_line("Номер")
        body = entry_line("Сообщение")
        dialog.get_content_area().pack_start(number, False, False, 7)
        dialog.get_content_area().pack_start(body, False, False, 7)
        dialog.show_all()
        answer = dialog.run()
        data = {"number": number.get_text(), "text": body.get_text()}
        dialog.destroy()
        if answer == Gtk.ResponseType.OK:
            def sent(result):
                if result.get("queued"):
                    status.set_text("SMS в очереди. Повторим отправку, когда модем освободится.")
                else:
                    refresh()
            self.device("sms.send", data, sent, status)

    def ussd(self, page):
        heading(page, "USSD")
        status = label("", True)
        code = entry_line("Код или ответ")
        self.ussd_reply = False

        def response(result):
            self.ussd_reply = result.get("reply", False)
            status.set_text(result.get("text") or "Готово.")

        def send():
            self.device("ussd.reply" if self.ussd_reply else "ussd.start", {"code": code.get_text()}, response, status, send_button)

        send_button = button("Отправить", send)
        cancel = button("Завершить сеанс", lambda: self.device("ussd.cancel", {}, response, status))
        for control in (code, send_button, cancel):
            control.set_sensitive(self.can("sendussd"))
            page.pack_start(control, False, False, 0)
        code.connect("activate", lambda _control: send() if send_button.get_sensitive() else None)
        modem = self.adapter.modem()
        if self.can("sendussd") and modem["transport"] == "mm":
            switch = Gtk.CheckButton.new_with_label("Переключать модем в 3G для USSD")
            switch.set_tooltip_text("Мобильное соединение временно прервётся.")
            switch.set_active(self.adapter.ussd_3g(modem))

            def toggle(control):
                try:
                    self.adapter.set_ussd_3g(modem, control.get_active())
                except (OSError, ValueError) as error:
                    with control.handler_block(handler):
                        control.set_active(self.adapter.ussd_3g(modem))
                    status.set_text(str(error))

            handler = switch.connect("toggled", toggle)
            page.pack_start(switch, False, False, 0)
        if not self.can("sendussd"):
            status.set_text("USSD недоступен для выбранного модема.")
        page.pack_start(status, False, False, 0)

    def at(self, page):
        heading(page, "AT")
        status = label("Для выполнения команд через ModemManager нужен режим отладки.", True)
        command = entry_line("ATI")
        scroll, reply = radio_view()

        def send():
            text = command.get_text()
            if re.search(r'\+(?:QPCIE|QFASTBOOT|QPRTPARA)|\+QCFG\s*=\s*"(?:usbcfg|data_interface|pcie/mode)"\s*,',
                         text, re.IGNORECASE):
                dialog = Gtk.MessageDialog(transient_for=self.app.window, modal=True,
                                           buttons=Gtk.ButtonsType.OK_CANCEL,
                                           text="Команда может изменить режим или порты модема. Выполнить?")
                answer = dialog.run()
                dialog.destroy()
                if answer != Gtk.ResponseType.OK:
                    return
            data = {"command": text}
            self.device("at.send", data, lambda result: (reply.set_text(result.get("text", "")), status.set_text("")),
                        status, send_button)

        send_button = button("Выполнить", send)
        command.connect("activate", lambda _control: send() if send_button.get_sensitive() else None)
        for control in (command, send_button):
            control.set_sensitive(self.can("sendat"))
            page.pack_start(control, False, False, 0)
        if not self.can("sendat"):
            status.set_text("AT-порт недоступен для выбранного модема.")
        templates = Gtk.ComboBoxText()
        for line in (TEMPLATES / "atcmmds/generic.user").read_text().splitlines():
            if line.lstrip().upper().startswith("AT"):
                templates.append_text(line.strip())
        templates.connect("changed", lambda control: command.set_text(control.get_active_text() or ""))
        row(page, "Шаблон", templates)
        page.pack_start(status, False, False, 0)
        page.pack_start(scroll, True, True, 0)

    def stats(self, page):
        heading(page, "Статистика")
        status = label("Сбор статистики включается в настройках.", True)
        page.pack_start(status, False, False, 0)
        graph = Gtk.DrawingArea()
        graph.set_size_request(-1, 160)
        page.pack_start(graph, False, False, 0)
        scroll, summary = radio_view()
        page.pack_start(scroll, True, True, 0)
        signals = []

        def draw(widget, cr):
            if not signals:
                return False
            width, height = widget.get_allocated_width() - 24, widget.get_allocated_height() - 24
            start = min(points[0][0] for points in signals)
            duration = max(60, max(points[-1][0] for points in signals) - start)
            cr.set_line_width(1)
            cr.set_source_rgba(0.5, 0.5, 0.5, 0.35)
            for fraction in (0, 0.25, 0.5, 0.75, 1):
                y = 12 + height * fraction
                cr.move_to(12, y)
                cr.line_to(12 + width, y)
            cr.stroke()
            palette = ((0.18, 0.65, 0.39), (0.27, 0.57, 0.85), (0.83, 0.46, 0.24))
            for index, points in enumerate(signals):
                cr.set_source_rgb(*palette[index % len(palette)])
                cr.set_line_width(2)
                for timestamp, value in points:
                    cr.line_to(12 + width * (timestamp - start) / duration,
                               12 + height * (1 - max(0, min(100, value)) / 100))
                cr.stroke()
            return False

        graph.connect("draw", draw)

        def refresh():
            data = self.adapter.stats_call("bundle", [])
            listing, series, traffic = data["list"], data["series"], data["traffic"]
            signals[:] = [points for points in series.values() if points]
            graph.set_visible(bool(signals))
            graph.set_no_show_all(not signals)
            graph.queue_draw()
            lines = []
            for name, points in series.items():
                if points:
                    values = [item[1] for item in points]
                    lines.append(f"{listing['labels'].get(name, name)}: {values[-1]}% · среднее {sum(values)/len(values):.0f}%")
            for name, values in traffic.items():
                month = name.rsplit("|", 1)[-1]
                lines.append(f"{month}  ↓ {values['rx']/1048576:.1f} МиБ  ↑ {values['tx']/1048576:.1f} МиБ")
            summary.set_text("\n".join(lines) or "Данных пока нет.")
            status.set_text("Сбор включён." if listing["enabled"] else "Сбор статистики выключен.")
        page.pack_start(button("Обновить", refresh), False, False, 0)
        refresh()
