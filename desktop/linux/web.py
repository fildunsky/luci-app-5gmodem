#!/usr/bin/python3
"""Standalone LuCI views, backed by Linux desktop services or an AI OpenStick."""

import argparse
from collections import deque
from functools import lru_cache
import gzip
from html import escape
from http.server import ThreadingHTTPServer
from ipaddress import IPv4Address
import json
from mimetypes import guess_type
import os
import sys
from pathlib import Path
from secrets import token_urlsafe
import socket
from threading import BoundedSemaphore, Event, Lock, Thread
from time import monotonic
from urllib.parse import parse_qs, unquote, urlsplit

from luci_host import (CSP as DESKTOP_CSP, Handler, LuCIHost, MENU, REQUEST_ERRORS, VIEW_ROOT, checkout, output,
                       PAGES as LUCI_PAGES, russian_catalog, split_command)
from openstick import Expired, Panel
from web_peer import Combined, RouterSession, connect, router_certificate
from web_net import ipv4, stick_interface
from web_telemetry import HTTP_PATH, WebTelemetry
from web_widgets import Dashboard, Widgets
from web_access import Access
from web_update import Updates
from usb_pair import Controllers, USBService

HERE = Path(__file__).resolve().parent
BASE = "/"
LEGACY_BASE = "/cgi-bin/luci" + VIEW_ROOT
PAGES = LUCI_PAGES | {"align"}

# One viewBox and stroke weight for all sizes of the Web navigation.
NAV_ICONS = {
    "detail": "M4 20v-3M9 20v-7M14 20V9M19 20V4",
    "diagnostics": "M4 12h16a2 2 0 0 1 2 2v4a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2v-4a2 2 0 0 1 2-2ZM5 12V4m14 8V4M6 16h.1M10 16h.1M15 16h3",
    "sms": "M4 4.5h16a2 2 0 0 1 2 2v11a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2v-11a2 2 0 0 1 2-2ZM3 6l9 7 9-7",
    "sendussd": "M10 3 6 21M18 3l-4 18M4 8h17M3 16h17",
    "esim": "M7 3h7l5 5v11a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2Zm2 8h6v6H9z",
    "gps": "M12 22S4.5 15 4.5 9.5a7.5 7.5 0 1 1 15 0C19.5 15 12 22 12 22Zm3-12.5a3 3 0 1 1-6 0 3 3 0 1 1 6 0",
    "align": "M14 9a2 2 0 1 1-4 0 2 2 0 1 1 4 0M7 21l5-10 5 10M8.5 18h7M7.8 5a6 6 0 0 0 0 8M16.2 5a6 6 0 0 1 0 8M5 2a10 10 0 0 0 0 14M19 2a10 10 0 0 1 0 14",
    "stats": "M3 3v17h18M7 14l4-5 4 3 6-8",
    "sendat": "m4 6 6 6-6 6m9 0h7",
    "settings": "M4 7h3m5 0h8M4 17h8m5 0h3M12 7a2.5 2.5 0 1 1-5 0 2.5 2.5 0 1 1 5 0Zm5 10a2.5 2.5 0 1 1-5 0 2.5 2.5 0 1 1 5 0Z",
}


def page_route(path, pages):
    """Only UI pages have aliases. Static files, auth and LuCI RPC keep their paths."""
    if not path:
        return None
    if path == "/" or path in (LEGACY_BASE, LEGACY_BASE.rstrip("/")):
        return ""
    name = path.removeprefix(LEGACY_BASE) if path.startswith(LEGACY_BASE) else path[1:]
    name = name.removesuffix("/")
    return name if name in pages else None


CSP = ("default-src 'none'; script-src 'self' 'unsafe-eval'; style-src 'self' 'unsafe-inline'; "
       "img-src 'self' data: blob:; font-src 'self' data:; connect-src 'self'; "
       "frame-ancestors 'none'; form-action 'self'; base-uri 'none'")


class DesktopBackend:
    """The same provider and compatibility layer as the GTK application, without GTK."""
    def __init__(self, panel=None):
        from features import Features
        from luci_adapter import LuCIAdapter
        from modem import LinuxProvider
        self.provider = LinuxProvider(passive_discovery=True)
        if panel:
            self.provider.skip_usb = (Path('/sys/class/net') / panel[1] / 'device').resolve().parent.name
        directory = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "5gmodem-web"
        self.provider.web.directory = directory
        self.features = Features(self.provider, directory)
        self.widgets = Widgets(directory / "widgets.json", False)

        class BrowserAdapter(LuCIAdapter):
            def exec(self, command, args, overrides=None):
                out = super().exec(command, args, overrides)
                if command == "/usr/share/5gmodem/5gmodem.sh" and not out and not (args and args[0] == "hist"):
                    return {"error": "no_modem", "onbus": "0", "panel_available": bool(panel)}
                return out

        self.adapter = BrowserAdapter(self.features)
        self.widgets.links = self.adapter.links
        self.widgets.link_settings = lambda: self.adapter.config["main"]
        self.adapter.config["main"]["show_ttl"] = "0"
        self.stop = Event()
        self.thread = Thread(target=self.poll, daemon=True)
        self.thread.start()

    def poll(self):
        from modem_snapshot import publish_panel
        while not self.stop.is_set():
            try:
                with self.adapter.device_lock:
                    sample = self.provider.read(configure_signal=True)
                self.widgets.update_modems(sample["modems"])
                panels = self.provider.web.modems
                self.adapter.update(sample, panels=panels)
                if self.features.settings["collect"]:
                    self.adapter.links.sample(sample["modems"], self.adapter.config["main"].get("desktop_hidden", []))
                panel = next((m for m in sample["modems"] if m["id"] in panels), None)
                publish_panel(panel, panels[panel["id"]].stamp if panel else 0)
                try:
                    self.features.record(sample["modems"])
                except OSError:
                    pass
            except REQUEST_ERRORS:
                self.widgets.update_modems([])
                self.adapter.update({"modems": []})
            self.stop.wait(5)

    def close(self):
        self.stop.set()
        self.thread.join()
        self.adapter.close()
        self.features.close()
        self.provider.close()


class Session(LuCIHost):
    """One LuCI RPC context. The panel cookie never leaves the backend."""
    def __init__(self, adapter):
        self.token = token_urlsafe(32)
        self.adapter = adapter
        self.maps = None
        self.last = monotonic()
        self.usb_resume = False
        self.usb_retry = 0
        self.usb_lock = Lock()
        self.usb_window = None


class Website:
    static = LuCIHost.static

    def __init__(self, source, address, panel=None, desktop=None, *, openstick_api=False, openstick_netmode=False):
        self.activity = monotonic()
        self.source = source
        self.address = address
        self.panel = panel
        self.desktop = desktop
        if isinstance(desktop, DesktopBackend):
            desktop.adapter.local_dialer = address == "127.0.0.1"
        self.lock = Lock()
        self.attempts = deque()
        self.sessions = {}
        self.updates = Updates(address == "127.0.0.1" and bool(desktop))
        self.menu = json.loads(MENU.read_text())
        self.pages = PAGES if desktop and os.name != "nt" else PAGES - {"esim"}
        directory = desktop.features.directory if desktop else Path("/var/lib/5gmodem-web")
        self.widgets = (desktop.widgets if isinstance(desktop, DesktopBackend) else
                        Widgets(directory / "widgets.json", not desktop))
        self.favorites_path = directory / "at-favorites.json"
        self.layout_path = directory / "widget-layouts.json"
        self.telemetry = WebTelemetry(directory)
        self.widgets.telemetry = self.telemetry
        self.catalog = {k: v for k, v in russian_catalog().items() if isinstance(k, str) and k}
        self.access = Access(directory / 'access') if desktop else None
        self.usb = USBService(self, directory) if desktop and os.name != "nt" else None
        self.controllers = Controllers(directory) if desktop else None
        self.bridge = None
        if openstick_api:
            if not desktop or panel:
                raise ValueError("The OpenStick API needs the local Linux modem provider")
            from openstick_api import OpenStickAPI
            self.bridge = OpenStickAPI(self, netmode=openstick_netmode)

    def export(self, *, discover=False, scheduled=True):
        cfg = self.telemetry.config
        modem, gps, external = None, {}, {}
        if cfg["enabled"] and self.desktop:
            adapter = self.desktop.adapter
            if monotonic() - adapter.snapshots[1] < 30:
                modem = adapter.modem()
            if modem and cfg["publish_gps"] and "gps" in modem.get("capabilities", []):
                gps = adapter.gps_call("status", modem)
        elif cfg["enabled"]:
            row, stamp = getattr(self.widgets, "stick_sample", ({}, 0))
            if row and row.get("onbus") == "1" and monotonic() - stamp < 30:
                modem = dict(id=row.get("path"), name=row.get("modem"), operator=row.get("operator_name"),
                             mode=(row.get("mode") or "").split(" ")[0], signal=row.get("signal"), luci=row,
                             state="connected" if row.get("conn_time_sec") is not None else "registered",
                             sim_state=row.get("sim_state"), metrics={"values": row},
                             connection=dict(ipv4=row.get("ipaddr"), interface=row.get("iface")))
                fix, stamp = getattr(self.widgets, "stick_gps", ({}, 0))
                if monotonic() - stamp < 30:
                    gps = fix
        iface = (modem or {}).get("connection", {}).get("interface")
        if cfg["publish_ip"] and iface:
            external = self.widgets.location(iface, cached_only=True)
        self.telemetry.publish(modem, external, gps, discover, scheduled)

    def options(self):
        return {"mode": self.access.state() if self.access else "device",
                "peer": bool(self.desktop and self.panel), "lan": self.address != "127.0.0.1",
                **({"netmode": True} if self.bridge and self.bridge.netmode else {}),
                **({"windows": True} if os.name == "nt" else {})}

    def allow_attempt(self):
        self.expire()
        while self.attempts and monotonic() - self.attempts[0] > 60:
            self.attempts.popleft()
        if len(self.attempts) >= 8 or len(self.sessions) >= 24:
            return False
        self.attempts.append(monotonic())
        return True

    def create(self, adapter, *, resume=False):
        session = Session(adapter)
        session.favorites_path = self.favorites_path
        session.layout_path = self.layout_path
        session.usb_resume = resume
        self.sessions[session.token] = session
        self.attempts.clear()
        return session.token

    def login(self, data):
        with self.lock:
            if not self.allow_attempt():
                return None
            if self.access:
                if data.get("setup") or not self.access.verify(data.get("password", "")):
                    raise Expired()
                return self.create(Dashboard(self.desktop.adapter, self.widgets), resume=True)
        api = self.device_login(data)
        with self.lock:
            return self.create(Dashboard(api, self.widgets) if api.local_radio else api)

    def device_login(self, data):
        user, password = data.get("login"), data.get("password")
        if not self.panel or not all(isinstance(s, str) and 0 < len(s) <= 512 for s in (user, password)):
            raise ValueError("Missing device account")
        return connect(Panel(*self.panel), user, password)

    def attach(self, session, data):
        if not self.desktop or not self.panel:
            raise ValueError("No matching USB peer")
        with self.lock:
            if not self.allow_attempt():
                return None
        peer = self.device_login(data)
        with self.lock:
            if self.sessions.get(session.token) is not session:
                raise Expired()
            self.sessions.pop(session.token)
            return self.create(Dashboard(Combined(peer, self.desktop.adapter), self.widgets))

    def change_password(self, session, data):
        with self.lock:
            if not self.access or not self.allow_attempt():
                return None
            if self.sessions.get(session.token) is not session or not self.access.verify(data.get("old", "")):
                raise Expired()
            self.access.save(data.get("password"))
            self.sessions.clear()
            if self.bridge:
                self.bridge.sessions.clear()
            return self.create(session.adapter, resume=session.usb_resume)

    def detach(self, session):
        if not self.desktop or not isinstance(getattr(session.adapter, "inner", None), Combined):
            raise ValueError("No attached modem")
        with self.lock:
            if self.sessions.pop(session.token, None) is not session:
                raise Expired()
            token = self.create(Dashboard(self.desktop.adapter, self.widgets))
        try:
            session.adapter.logout()
        except (Expired, OSError, ValueError):
            pass
        return token

    def expire(self):
        for token, session in list(self.sessions.items()):
            if monotonic() - session.last >= 1800:
                del self.sessions[token]

    def session(self, token):
        with self.lock:
            self.expire()
            if not isinstance(token, str) or token not in self.sessions:
                raise Expired()
            session = self.sessions[token]
            self.activity = session.last = monotonic()
        if session.usb_resume and self.controllers.home.is_dir():
            self.resume_usb(session)
        return session

    def tray_router(self, item):
        """Use only a live dashboard pairing for the selected device incarnation."""
        device = self.desktop.provider.web.modems.get(item['id'])
        if not device:
            return None
        with self.lock:
            self.expire()
            peers = (s.adapter.inner for s in self.sessions.values() if isinstance(s.adapter, Dashboard))
            return max((peer for peer in peers if isinstance(peer, RouterSession) and peer.paired
                        and peer.path == item['id'] and peer.panel == device.panel),
                       key=lambda peer: peer.remote.status_at or 0, default=None)

    def resume_usb(self, session):
        # A USB modem may finish booting well after the dashboard. Never wait
        # on a USB request with the global login/session lock held.
        with session.usb_lock:
            if not session.usb_resume or monotonic() < session.usb_retry:
                return
            native = self.desktop.adapter
            item = native.modem()
            if not item or item.get("transport") != "router":
                return
            try:
                panel = self.desktop.provider.web.device(item).panel
                record = self.controllers.saved(panel)
                if not record:
                    return
                inner = RouterSession(native, panel, record=record)
            except (Expired, *REQUEST_ERRORS):
                session.usb_retry = monotonic() + 30
                return
            with self.lock:
                if self.sessions.get(session.token) is session and self.controllers.saved(panel) == record:
                    session.adapter.inner = inner
                    session.usb_resume = False
                    return
            inner.logout()
            raise Expired()

    def forget(self, session):
        with self.lock:
            self.sessions.pop(session.token, None)
        if hasattr(session.adapter, "logout"):
            try:
                session.adapter.logout()
            except (Expired, OSError, ValueError):
                pass

    def page(self, name):
        return self._page(name, self.widgets.config["align_enabled"] == "1")

    @lru_cache(maxsize=24)
    def _page(self, name, alignment):
        links = []
        for key, entry in sorted(self.menu.items(), key=lambda item: item[1].get("order", 999)):
            page = key.split("/")[-1]
            if page in self.pages:
                current = ' aria-current="page"' if name == page else ""
                title = entry["title"]
                caption = escape(self.catalog.get(title, title))
                icon = f'<svg viewBox="0 0 24 24" aria-hidden="true"><path d="{NAV_ICONS[page]}"/></svg>'
                hidden = ' hidden' if page == 'align' and not alignment and page != name else ''
                links.append(f'<a href="{BASE}{page}" data-web-page="{page}"{current}{hidden} '
                             f'aria-label="{caption}" title="{caption}">{icon}<span>{caption}</span></a>')
        entry = self.menu[(VIEW_ROOT + (name or "detail")).strip("/")]
        module = "view." + entry["action"]["path"].replace("/", ".")
        html = (HERE / "web.html").read_text()
        scripts = ("luci-static/resources/cbi.js", "catalog.js", "luci-static/resources/luci.js")
        tags = "".join(f'<script defer src="/{s}"></script>' for s in scripts) if name else ""
        return (html.replace("@SCRIPTS@", tags).replace("@NAV@", "".join(links)).replace("@MODULE@", module)
                .replace("@MODE@", "stick" if not self.desktop else "linux").replace("@PAGE@", name)
                .encode())

    def asset(self, path, compress):
        if path == "/catalog.js":
            return self._asset(path, compress, None, None)
        elif path in ("/web.js", "/web.css", "/5gmodem.svg"):
            file = HERE / path[1:]
        elif path.startswith("/luci-static/"):
            file = self.static(path[len("/luci-static/"):])
            if not file:
                return None
        else:
            return None
        # A hard refresh should pick up an edited LuCI view without
        # restarting the Linux backend or losing the selected modem.
        try:
            info = file.stat()
            return self._asset(path, compress, file, (info.st_ino, info.st_mtime_ns, info.st_size))
        except FileNotFoundError:
            return None

    @lru_cache(maxsize=256)
    def _asset(self, path, compress, file, version):
        if file is None:
            content = ("window._ = (function(strings){ return function(s){return Object.hasOwn(strings, s) ? "
                       "strings[s] : s;};})(" + json.dumps(self.catalog, ensure_ascii=False) + ");").encode()
        else:
            content = file.read_bytes()
        mime = ("text/javascript" if path.endswith(".js") else
                guess_type(path)[0] or "application/octet-stream")
        return mime, gzip.compress(content, 3) if compress else content


class WebHandler(Handler):
    def path_inside(self):
        host = self.server.host
        req_host = self.headers.get("Host")
        allowed = {urlsplit(host.origin).netloc}
        if host.bridge is not None:
            allowed |= {urlsplit(o).netloc for o in host.bridge.allowed_origins()}
        if req_host not in allowed:
            return None
        path = unquote(urlsplit(self.path).path)
        return path[len(host.prefix):] if path.startswith(host.prefix + "/") else None

    def reply(self, status, data=b"", content_type="text/plain;charset=utf-8", asset=False, zipped=False, *, cookie=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        if self.server.host.bridge is not None and self.path_inside() == "/":
            self.send_header("X-5gmodem-API", "openstick")
        if cookie is not None:
            self.send_header("Set-Cookie", cookie)
        self.send_header("Cache-Control", "private,max-age=60" if asset else "no-store")
        self.send_header("Content-Security-Policy", DESKTOP_CSP if self.path_inside() == BASE + "gps" else CSP)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "strict-origin" if self.path_inside() == BASE + "gps" else "no-referrer")
        if asset:
            self.send_header("Vary", "Accept-Encoding")
        if zipped:
            self.send_header("Content-Encoding", "gzip")
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def json(self, data):
        self.reply(200, output(data).encode(), "application/json")

    def openstick(self, path, body=None):
        bridge = self.server.host.bridge
        if bridge is None:
            return self.reply(404)
        try:
            if body is not None and self.headers.get_content_type() != "application/json":
                return self.reply(400)
            data = json.loads(body) if body is not None else None
            if body is not None and not isinstance(data, dict):
                return self.reply(400)
            code, result, cookie = bridge.request(path[5:], data, self.headers)
            return self.reply(code, output(result).encode(), "application/json", cookie=cookie)
        except (RecursionError, *REQUEST_ERRORS):
            return self.reply(400, b'{"ok":false}', "application/json")

    def do_GET(self):
        host = self.server.host
        path = self.path_inside()
        if path and path.startswith("/api/"):
            return self.openstick(path)
        if path == "/access":
            return self.json(host.options())
        if path == HTTP_PATH:
            data = host.telemetry.public()
            return self.reply(404) if data is None else self.json(data)
        page = page_route(path, host.pages)
        if page is not None:
            canonical = BASE + page
            if path != canonical:
                query = urlsplit(self.path).query
                self.send_response(302)
                self.send_header("Location", canonical + ("?" + query if query else ""))
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            return self.reply(200, host.page(page), "text/html;charset=utf-8")
        zipped = "gzip" in self.headers.get("Accept-Encoding", "")
        asset = host.asset(path, zipped) if path and len(path) < 400 else None
        if asset:
            return self.reply(200, asset[1], asset[0], True, zipped)
        return self.reply(404)

    def do_POST(self):
        host = self.server.host
        path = self.path_inside()
        origin = self.headers.get("Origin")
        allowed = {host.origin}
        if path and path.startswith("/api/") and host.bridge is not None:
            allowed |= host.bridge.allowed_origins()
        if not path or origin not in allowed:
            return self.reply(403)
        session = None
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 131072 or self.headers.get("Transfer-Encoding"):
                return self.reply(400)
            body = self.rfile.read(size)
            if path.startswith("/api/"):
                return self.openstick(path, body)
            if path == "/usb-api" and host.usb:
                data = json.loads(body)
                session = host.session(data["token"])
                action = data.get("action", "status")
                return self.json(host.usb.manage(action, data.get("id")))
            if path == "/lan-panel" and host.desktop and sys.platform in ('linux', 'win32'):
                if self.client_address[0] != '127.0.0.1' and host.access.state() == 'open':
                    return self.reply(403)
                data = json.loads(body)
                session = host.session(data["token"])
                from web_net import lan_panel
                home = host.controllers.home / 'lan'
                if 'address' not in data:
                    return self.json(sorted(p.stem for p in home.glob('*.json')))
                address = str(IPv4Address(data['address']))
                if data.get('forget') is True:
                    with host.controllers.lock:
                        (home / (address + '.json')).unlink(missing_ok=True)
                    if isinstance(session.adapter.inner, RouterSession) and session.adapter.inner.panel.address == address:
                        session.adapter.inner.logout()
                        session.adapter.inner = host.desktop.adapter
                else:
                    with host.lock:
                        if not host.allow_attempt():
                            return self.reply(429)
                    panel = lan_panel(address)
                    host.controllers.enroll(panel, data['code'])
                    session.usb_resume = True
                    session.usb_retry = 0
                return self.json({'ok': True})
            if path == "/usb-panel" and host.desktop:
                data = json.loads(body)
                session = host.session(data["token"])
                native = host.desktop.adapter
                active = session.adapter.exec("/usr/share/5gmodem/modemswitch.sh", ["active"])
                item = native.modem(active) if active else None
                if data.get('launch') is True:
                    if not item or data.get('path') != active or item.get('transport') not in ('router', 'hilink'):
                        return self.reply(409)
                    from usb_window import launch
                    panel = host.desktop.provider.web.device(item).panel
                    if panel.key != active:
                        return self.reply(409)
                    return self.json(launch(self.server, session, panel, self.client_address[0],
                                            item['transport'] == 'router'))
                if item and item.get("transport") == "router":
                    panel = host.desktop.provider.web.device(item).panel
                    if isinstance(session.adapter.inner, Combined):
                        return self.reply(409) if "path" in data else self.json({})
                    paired = isinstance(session.adapter.inner, RouterSession)
                    bindings = host.controllers
                    saved = bindings.saved(panel)
                    if "path" not in data:
                        return self.json(dict(path=active, name=item["name"], router=True,
                                              lan=panel.address if panel.driver == 'lan' else None,
                                              saved=bool(saved), peer=saved.get('id'),
                                              open=host.access.state() == 'open',
                                              legacy=bool(router_certificate(panel)),
                                              paired=paired and session.adapter.inner.panel == panel))
                    if active != data["path"]:
                        return self.reply(409)
                    if data.get("disconnect") is True or data.get("forget") is True:
                        if data.get("forget"):
                            if not saved:
                                return self.reply(409)
                            bindings.forget(panel)
                        inner = native
                    else:
                        with host.lock:
                            if not host.allow_attempt():
                                return self.reply(429)
                        record = saved
                        if "code" in data:
                            if saved:
                                return self.reply(409)
                            record = bindings.enroll(panel, data["code"])
                        inner = RouterSession(native, panel, data.get("password"), record=record)
                    with host.lock:
                        if host.sessions.get(session.token) is not session:
                            raise Expired()
                        host.sessions.pop(session.token)
                        token = host.create(Dashboard(inner, host.widgets))
                    if paired:
                        session.adapter.inner.logout()
                    return self.json({"token": token})
                if item and item.get("transport") == "hilink" and "path" not in data:
                    panel_only = "web_access" not in item.get("capabilities", [])
                    options = {} if panel_only else host.desktop.provider.web.device(item).login_options(item)
                    return self.json(dict(path=active, name=item["name"], hilink=True,
                                          panelOnly=panel_only, **options))
                if not item or "web_access" not in item.get("capabilities", []):
                    return self.reply(409) if "path" in data else self.json({})
                if "path" not in data:
                    return self.json({"path": active, "name": item["name"]})
                if data["path"] != active:
                    return self.reply(409)
                if data.get("forgetLogin") is True:
                    host.desktop.provider.web.device(item).forget_login(item)
                    return self.json({"ok": True})
                with host.lock:
                    if not host.allow_attempt():
                        return self.reply(429)
                panel_device = host.desktop.provider.web.device(item)
                panel_device.login(
                    data.get("login"), data.get("password"), item=item,
                    preset=data.get("preset") is True, remember=data.get("remember") is True)
                native.invalidate_sms(item["id"])
                return self.json({"ok": True, **panel_device.login_options(item)})
            if path == "/detach":
                return self.json({"token": host.detach(host.session(json.loads(body)["token"]))})
            if path in ("/attach", "/password"):
                data = json.loads(body)
                caller = host.session(data["token"])
                token = host.attach(caller, data) if path == "/attach" else host.change_password(caller, data)
                return self.json({"token": token}) if token else self.reply(429)
            if path == "/web-update":
                if self.headers.get_content_type() != "application/json" or not host.desktop:
                    return self.reply(403)
                data = json.loads(body)
                host.session(data["token"])
                action = data.get("action", "status")
                if action == "restart":
                    if host.updates.request("status")["stage"] != "ready":
                        return self.reply(409)
                    self.json({"ok": True})
                    self.server.restart = True
                    self.server.shutdown()
                    return
                return self.json(host.updates.request(action, data.get("version")))
            if path == "/network-mode":
                if self.headers.get_content_type() != "application/json" or not host.bridge or not host.bridge.netmode:
                    return self.reply(404)
                data = json.loads(body)
                session = host.session(data["token"])
                if not isinstance(session.adapter, Dashboard):
                    return self.reply(403)
                import net_mode
                if "mode" not in data:
                    cfg = net_mode.load_config()
                    return self.json({**net_mode.get_job_status(), "mode": cfg.get("mode", "nat"),
                                      "usb_profile": cfg.get("usb_profile", "openstick")})
                mode = str(data["mode"])
                if mode not in ("nat", "bridge"):
                    return self.reply(400)
                adapter = host.desktop.adapter
                with adapter.device_lock:
                    devices, stamp = adapter.snapshots
                    modems = [m for m in devices if m["transport"] == "mm"]
                    if monotonic() - stamp > 30:
                        return self.reply(503)
                    if len(modems) != 1:
                        return self.reply(409)
                    target = {"modem_id": modems[0]["id"]}
                    try:
                        adapter.start_network_job(net_mode.start_mode_job, mode, target=target)
                    except ValueError:
                        return self.reply(409)
                return self.json({"ok": True, "state": "running", "mode": mode})
            if path in ("/widgets", "/telemetry"):
                data = json.loads(body)
                session = host.session(data["token"])
                if not isinstance(session.adapter, Dashboard):
                    return self.reply(403)
                if path == "/telemetry":
                    if "config" in data:
                        host.telemetry.settings(data["config"])
                    if "config" in data or data.get("discover") is True:
                        host.export(discover=data.get("discover") is True, scheduled=False)
                    return self.json(host.telemetry.settings())
                return self.json(session.adapter.widgets.settings(data.get("config")))
            if path == "/login":
                if self.headers.get_content_type() != "application/json":
                    return self.reply(400)
                token = host.login(json.loads(body))
                return self.json({"token": token}) if token else self.reply(429)
            if path in ("/ready", "/logout"):
                session = host.session(json.loads(body)["token"])
                if path == "/logout":
                    host.forget(session)
                elif hasattr(session.adapter, "status"):
                    with session.adapter.lock:
                        session.adapter.status()
                return self.json({"ok": True})
            if path == "/peer" and self.server.interface and host.panel and not host.desktop:
                data = json.loads(body)
                session = host.session(data["token"])
                if data.get("config"):
                    return self.json(session.adapter.uci("get", {"config": "5gmodem"}))
                return self.json({"value": session.adapter.exec(data["command"], data["args"])})
            if path == "/ubus" or path.startswith("/ubus/"):
                def rpc(item):
                    nonlocal session
                    if item.get("method") == "list":
                        return {"jsonrpc": "2.0", "id": item.get("id"), "result": {}}
                    session = host.session(item["params"][0])
                    return session.rpc(item)
                req = json.loads(body)
                if isinstance(req, list) and len(req) > 40:
                    return self.reply(400)
                return self.json([rpc(item) for item in req] if isinstance(req, list) else rpc(req))
            form = parse_qs(body.decode())
            session = host.session(form["sessionid"][0])
            if path == "/cgi-bin/cgi-exec":
                command, *args = split_command(form["command"][0])
                return self.reply(200, output(session.adapter.exec(command, args)).encode())
            if path == "/cgi-bin/cgi-download":
                return self.reply(200, session.file("read", {"path": form["path"][0]})["data"].encode())
        except Expired:
            if session:
                host.forget(session)
            return self.reply(401)
        except (AttributeError, RecursionError, *REQUEST_ERRORS):
            return self.reply(400)
        return self.reply(404)


class WebServer(ThreadingHTTPServer):
    request_queue_size = 24

    def __init__(self, site, port, interface=None):
        self.slots = BoundedSemaphore(12)
        super().__init__((site.address, port), WebHandler, bind_and_activate=False)
        self.interface = interface
        self.network = ipv4(interface).network if interface and site.desktop else None
        if interface:
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, interface.encode() + b"\0")
        self.server_bind()
        self.server_activate()
        self.host = site
        site.origin = f"http://{site.address}" + ("" if self.server_port == 80 else f":{self.server_port}")
        site.prefix = ""

    def service_actions(self):
        if monotonic() - getattr(self, "_last_check", 0) < 10:
            return
        self._last_check = monotonic()
        with self.host.lock:
            self.host.expire()
        try:
            if self.host.usb:
                self.host.usb.refresh()
            self.host.export()
        except REQUEST_ERRORS:
            self.host.telemetry.publish(None)
        try:
            self.host.widgets.background(self.host.layout_path)
        except REQUEST_ERRORS:
            pass
        # systemd restarts the service after USB address changes.
        if self.interface and str(ipv4(self.interface).ip) != self.host.address:
            raise OSError("Interface address changed")

    def server_close(self):
        if getattr(self, 'host', None):
            with self.host.lock:
                for session in self.host.sessions.values():
                    session.usb_window = None
            if self.host.usb:
                self.host.usb.close()
        super().server_close()

    def verify_request(self, request, client_address):
        if self.network is None or IPv4Address(client_address[0]) in self.network:
            return True
        return self.host.bridge is not None and client_address[0] in self.host.bridge.allowed_clients()

    def process_request(self, request, client_address):
        request.settimeout(12)
        if self.slots.acquire(blocking=False):
            super().process_request(request, client_address)
        else:
            self.shutdown_request(request)

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--lan", metavar="INTERFACE", help="Bind to this LAN only, accepting on-link clients")
    mode.add_argument("--on-stick", action="store_true", help="Run on Debian AI OpenStick, bound only to USB")
    mode.add_argument("--openstick", type=IPv4Address, help="Local Linux server using the given USB peer")
    parser.add_argument("--port", type=int, default=8088)
    parser.add_argument("--openstick-api", action="store_true",
                        help="Serve the OpenWrt OpenStick client from one local ModemManager modem")
    parser.add_argument("--openstick-netmode", action="store_true",
                        help="Allow IP passthrough, NAT and USB profile changes via /api/network-mode")
    parser.add_argument("--luci-source")
    parser.add_argument("--open", action="store_true", help="Launch the local browser")
    if os.name == "nt":
        parser.add_argument("--tray", action="store_true", help="Run in the Windows notification area")
    args = parser.parse_args()
    tray = getattr(args, "tray", False)
    if tray:
        import windows_tray
        if windows_tray.existing():
            return
    if args.openstick_netmode and not args.openstick_api:
        parser.error("--openstick-netmode requires --openstick-api")
    if args.openstick_api and (args.on_stick or args.openstick):
        parser.error("--openstick-api needs a local modem, not an OpenStick panel")
    address, interface, panel = "127.0.0.1", None, None
    if args.on_stick:
        interface = "usb0"
        address = str(ipv4(interface).ip)
        panel = (address, None)
    if args.lan:
        interface = args.lan
        addr = ipv4(interface)
        if not addr.ip.is_private or addr.ip.is_loopback or not addr.network.prefixlen:
            parser.error("Choose a private LAN interface")
        address = str(addr.ip)
    if args.openstick_netmode:
        import net_mode
        cfg = net_mode.load_config()
        if interface != cfg.get("usb_iface", "usb0") or address != cfg["mgmt_ip"] or args.port != 80:
            parser.error("--openstick-netmode requires --lan on the configured USB address and --port 80")
    if args.openstick:
        panel = (str(args.openstick), stick_interface(args.openstick))
    source = checkout(args.luci_source)
    if os.name == "nt":
        if interface or panel or args.openstick_api:
            parser.error("Windows Web only listens on localhost")
        from windows_backend import WindowsBackend
        desktop = WindowsBackend()
    else:
        desktop = None if args.on_stick else DesktopBackend(panel)
    try:
        site = Website(source, address, panel, desktop, openstick_api=args.openstick_api, openstick_netmode=args.openstick_netmode)
        if args.openstick_netmode and Path("/etc/openstick-bridge/config.json").is_file():
            import net_mode
            result = net_mode.apply_current()
            if not result["ok"]:
                print("OpenStick network setup deferred:", result["error"], flush=True)
        if args.openstick_api and site.bridge is not None:
            import openstick_sim
            Thread(target=openstick_sim.sim_hotplug_loop, args=(site.bridge.sim_target, net_mode.apply_current if args.openstick_netmode else None), daemon=True).start()
        with WebServer(site, args.port, interface) as server:
            url = site.origin + "/"
            if tray:
                windows_tray.run(server, args.open)
            elif args.open and not args.on_stick:
                import webbrowser
                webbrowser.open(url)
            elif args.on_stick or os.isatty(1):
                print(url, flush=True)
            if not tray:
                server.serve_forever()
            if getattr(server, "restart", False):
                raise SystemExit(75)
    except KeyboardInterrupt:
        pass
    finally:
        if desktop:
            desktop.close()


if __name__ == "__main__":
    main()
