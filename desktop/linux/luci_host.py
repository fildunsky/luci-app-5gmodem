"""Serve the original LuCI pages in an isolated loopback WebKit origin."""

from gettext import GNUTranslations
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import json
import os
from mimetypes import guess_type
from pathlib import Path
import re
from secrets import token_urlsafe
from subprocess import run, SubprocessError
from threading import Lock, Thread
from telemetry import write_json
from urllib.parse import parse_qs, unquote, urlsplit

try:
    from gi.repository import GLib
    PLATFORM_ERRORS = (GLib.Error,)
except ImportError:  # The headless OpenStick backend needs only the standard library.
    PLATFORM_ERRORS = ()

REQUEST_ERRORS = (ValueError, KeyError, TypeError, IndexError, OSError, SubprocessError) + PLATFORM_ERRORS

ROOT = Path(__file__).resolve().parents[2]
PACKAGE = ROOT / "luci-app-5gmodem"
STATIC = PACKAGE / "htdocs/luci-static"
ASSET_TYPES = frozenset({".js", ".css", ".svg", ".png", ".gif", ".webp", ".woff2"})
MENU = PACKAGE / "root/usr/share/luci/menu.d/luci-app-5gmodem.json"
TEMPLATES = PACKAGE / "root/etc/5gmodem/modem"
EMBEDDED = {"esim", "detail", "diagnostics", "gps"}
PAGES = EMBEDDED | {"sms", "sendussd", "stats", "sendat", "settings"}
VIEW_ROOT = "/admin/modem/5gmodem/"
FILES = "/etc/5gmodem/modem/"
GPS_CONTROLS = Path(__file__).with_name("gps-controls.js")
CSP = ("default-src 'none'; script-src 'self' 'unsafe-inline' 'unsafe-eval' https://cdn.jsdelivr.net; "
       "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
       "img-src 'self' data: blob: https:; font-src 'self' data: https:; "
       "connect-src 'self' https://cdn.jsdelivr.net https://tiles.openfreemap.org "
       "https://s3.amazonaws.com https://elevation-tiles-prod.s3.amazonaws.com; "
       "worker-src 'self' blob:; frame-ancestors 'none'; base-uri 'none'")


def save_diagnostic(directory, text, name):
    """Create a private report, without accepting paths or replacing earlier files."""
    from diagnostics import report_header
    if (not re.fullmatch(r'5gmodem-diag-[0-9]{8}-[0-9]{4}(?:-anon)?\.txt', name)
            or not text.startswith(report_header() + "\n") or len(text) > 512 * 1024):
        raise ValueError("Invalid report")
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    for index in range(1000):
        target = directory / (name if not index else f"{name[:-4]} ({index}).txt")
        try:
            fd = os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            continue
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as file:
                file.write(text)
        except OSError:
            target.unlink(missing_ok=True)
            raise
        return target
    raise FileExistsError("Too many reports")


def webkit_reports(view, origin):
    """WebKit blocks blob: navigation. Only accept reports from our own Modem page."""
    manager = view.get_user_content_manager()
    if not hasattr(manager, 'register_script_message_handler_with_reply'):
        return

    def save(_manager, value, reply):
        try:
            if (view.get_uri() or '').split('?', 1)[0].split('#', 1)[0] != origin + '/diagnostics':
                raise ValueError("Wrong page")
            data = json.loads(value.to_string())
            directory = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DOWNLOAD)
            save_diagnostic(Path(directory) if directory else Path.home() / 'Downloads', data['text'], data['name'])
        except (ValueError, KeyError, TypeError, AttributeError, OSError, RecursionError):
            reply.return_error_message("Could not save report")
        else:
            reply.return_value(value.new_boolean(value.get_context(), True))
        return True

    manager.connect("script-message-with-reply-received::saveModemReport", save)
    manager.register_script_message_handler_with_reply("saveModemReport", None)


def webkit_icon_style(webkit, manager):
    # WebKitGTK rasterizes masks inside SVG images at CSS resolution even
    # on HiDPI screens. Give the mask twice the pixels at the same layout size.
    css = """
    @media (min-resolution: 1.5dppx) {
      img:is(#simicon, .tg-esim-himg, .tg-esim-pic img, .tg-stats-trname img, .modemtab-ic,
             .netpri-name > .netpri-ic[src*="/op-"]) {
        width: calc(2 * var(--tg-icon-size, 16px)) !important;
        height: calc(2 * var(--tg-icon-size, 16px)) !important;
        max-width: none !important;
        zoom: 0.5 !important;
      }
    }
    """
    manager.add_style_sheet(webkit.UserStyleSheet.new(
        css, webkit.UserContentInjectedFrames.TOP_FRAME, webkit.UserStyleLevel.USER, None, None))


def checkout(explicit):
    candidates = (Path(explicit),) if explicit else (
        ROOT / "desktop/vendor/luci", Path.home() / "Desktop/openwrt/snapshot/feeds/luci",
    )
    for root in candidates:
        if (root / "modules/luci-base/htdocs/luci-static/resources/luci.js").is_file():
            return root
    raise ValueError("Укажите путь к исходникам LuCI через --luci-source.")


def russian_catalog():
    bundled = Path(__file__).with_name("catalog.json")
    if bundled.is_file():
        return json.loads(bundled.read_text())
    try:
        result = run(["msgfmt", "-o", "-", str(PACKAGE / "po-ru/5gmodem.po")],
                     capture_output=True, check=True, timeout=5)
        return GNUTranslations(BytesIO(result.stdout))._catalog
    except (OSError, ValueError, SubprocessError):
        return {}


def safe_child(root, relative):
    path = (root / relative).resolve()
    return path if path.is_relative_to(root.resolve()) else None


def split_command(value):
    # LuCI fs.exec_direct escapes whitespace and backslashes, not shell quotes.
    return [re.sub(r"\\(.)", r"\1", token) for token in re.findall(r"(?:\\.|[^\\\s])+", value)]


def output(value):
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, allow_nan=False)


def target_options(command, args):
    # Recipient and body are literal SMS data, even if they look like a
    # for= selector or a virtual port. Apply the same rule to USB peers.
    if command == "/usr/share/5gmodem/smsbridge.sh" and args and args[0] == "send":
        return args[3:]
    return args


_favorites_lock = Lock()


def valid_favorites(key, rows):
    return (isinstance(key, str) and key.startswith("5gmodem:at:favorites:") and isinstance(rows, list) and all(
        isinstance(row, dict) and row.get("type") == "cmd" and
        isinstance(row.get("name"), str) and isinstance(row.get("code"), str) and
        re.fullmatch(r"AT[^\r\n]*", row["code"], re.I) for row in rows))


def save_favorites(path, env):
    """Apply one browser edit on the server, including imports from older clients."""
    if not isinstance(env, dict) or not isinstance(env.get("TG_AT_FAVORITES"), str):
        raise ValueError("Missing AT favorite edit")
    edit = json.loads(env["TG_AT_FAVORITES"])
    if not isinstance(edit, dict) or not valid_favorites(edit.get("key"), edit.get("items")) or not edit["items"]:
        raise ValueError("Invalid AT favorite edit")
    key, action, items = edit["key"], edit["action"], edit["items"]
    path.parent.mkdir(parents=True, exist_ok=True)
    with _favorites_lock, path.with_suffix(".lock").open("a") as lock:
        if os.name == "posix":
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            groups = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            groups = {}
        if not isinstance(groups, dict) or not all(valid_favorites(k, v) for k, v in groups.items()):
            raise ValueError("Invalid AT favorites")
        rows = groups.get(key, [])
        names = {row["code"]: row["name"] for row in rows}
        if action == "import":
            for row in items:
                if row["code"] not in names:
                    rows.append(row)
                    names[row["code"]] = row["name"]
        else:
            code = items[0]["code"]
            if len(items) != 1 or action not in ("put", "remove") or edit["previous"] != names.get(code):
                raise ValueError("Invalid or outdated AT favorite edit")
            rows = [row for row in rows if row["code"] != code]
            if action == "put":
                rows.insert(0, items[0])
        if rows:
            groups[key] = rows
        else:
            groups.pop(key, None)
        if len(json.dumps(groups, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) > 32768:
            raise ValueError("AT favorites full")
        write_json(path, groups, 0o600)
        return {"rows": rows}


_layout_lock = Lock()
_LAYOUT_KEYS = set("route speed rsrp sinr rsrq rssi rscp ecio temp traffic time quota rates chart stack compare ant "
                   "carriers neighbors trial ttl reboot freq cell hist checks timeline modems second watchdog quality handover gps".split())
_READINGS = set("rsrp sinr rsrq rssi rscp ecio temp".split())
_METERS = _READINGS | {"ant", "carriers", "cell", "neighbors", "trial", "modems"}
_STYLES = {
    "ring": _METERS,
    "delta": _READINGS - {"temp"},
    "histogram": {"ping"},
    "pace": {"quota"},
    **{style + axis: {"rates"} for style in ("scales", "plot") for axis in ("", "fixed")},
    "bars": _METERS,
    "smooth": _METERS,
    "value": _METERS | {"time", "traffic"},
    "line": {"chart"},
    "range": {"ant"},
    **{style: {"checks"} for style in ("answers", "delay")},
    **{style: {"stack"} for style in ("signal", "bands", "temps", "session", "events", "cycle", "smart")},
    **{view + axis: {"compare"} for view in ("cells", "aerials", "rates", "latency") for axis in ("", "fixed")},
}


def valid_layout(value):
    """Same compact format as widget-layout.sh. Zero marks a hidden automatic card."""
    if value == "auto":
        return True
    if not isinstance(value, str) or not 1 <= len(value) <= 8192 or value.count(",") >= 128:
        return False
    seen = set()
    visible = False
    for item in value.split(","):
        key, _, spec = item.partition("=")
        if re.search(r"-b[012]\Z", spec):
            if spec.startswith("0-") or not re.fullmatch(r"route|speed|(?:ping|services)-[a-z0-9]+", key):
                return False
            spec = spec[:-3]
        raw = spec
        if re.search(r"-m[0-9a-f]{6}\Z", spec):
            if key != "cell" or spec.endswith("-mffffff"):
                return False
            spec = spec[:-8]
        if spec.endswith("-fit"):
            if key not in ("ant", "carriers"):
                return False
            spec = spec[:-4]
        spec = re.sub(r"-h[123]\Z", "", spec)
        size, suffix, style = spec.partition("-")
        if size in ("0", "1") and raw != size:
            return False
        tile = re.fullmatch(r"(ping|services)-[a-z0-9]{1,48}", key)
        group = re.fullmatch(r"group[1-4]", key)
        if group:
            if not re.fullmatch(r"r[a-k]{2}|[rgf][a-k]{4}", style) or len(set(style[1:])) != len(style)-1:
                return False
        elif suffix and not (key == "route" and spec == "4-wide") and (tile[1] if tile else key) not in _STYLES.get(style, ()):
            return False
        if (group or key in ("checks", "modems", "watchdog", "quality", "handover")) and size not in ("4", "8", "16"):
            return False
        if key == "second" and size != "16":
            return False
        if key == "gps" and size not in ("2", "4", "8", "16"):
            return False
        if key == "timeline" and size not in ("8", "16"):
            return False
        if key in seen or (not tile and not group and key not in _LAYOUT_KEYS):
            return False
        if size not in ("0", "1", "2", "4", "8", "12", "16"):
            return False
        if size == "1" and not tile and key not in ("route", "speed") or size == "12" and key != "speed":
            return False
        if size != "0":
            if key == "route" and size == "2":
                return False
            visible = True
        seen.add(key)
    return visible


def valid_widget_record(mode, data):
    if mode == "look":
        return isinstance(data, str) and re.fullmatch(r"(?:none|soft|full)-(?:auto|bars|ring|value)(?:-(?:auto|blue|green|purple|rose)-[0-3][0-9a-f]{2})?", data)
    return mode in ("pro", "simple", "phonepro", "phonesimple") and valid_layout(data)


def widget_sets(path, args):
    """Keep up to four versioned drafts per mode, independent of the active layout."""
    if len(args) not in (2, 5) or args[1] not in ("pro", "simple"):
        raise ValueError("Invalid preset request")
    file = path.with_name("widget-sets-" + args[1] + ".json")
    try:
        presets = json.loads(file.read_text(encoding="utf-8"))
    except FileNotFoundError:
        presets = {}
    if not isinstance(presets, dict):
        raise ValueError("Invalid presets")
    if len(args) == 5:
        slot, revision, record = args[2:]
        name, _, layout = record.partition(":")
        if (not re.fullmatch("[1-4]", slot) or not re.fullmatch("0|[1-9][0-9]{0,8}", revision)
                or record != "none:auto" and (not re.fullmatch("(?:[0-9a-f]{2}){1,96}", name)
                                              or layout == "auto" or not valid_layout(layout))):
            raise ValueError("Invalid preset")
        if presets.get(slot, "0:").partition(":")[0] != revision:
            return {"conflict": True}
        presets[slot] = f"{int(revision) + 1}:{record}"
        write_json(file, presets, 0o600)
    return {"sets": presets}


def widget_layouts(path, args):
    # All browsers, including Web on Windows, share the same server state.
    with _layout_lock:
        if args and args[0] == "sets":
            return widget_sets(path, args)
        try:
            layouts = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            layouts = {"pro": "0:auto", "simple": "0:auto"}
        if not isinstance(layouts, dict) or set(layouts) - {"look", "phonepro", "phonesimple"} != {"pro", "simple"}:
            raise ValueError("Invalid layout file")
        for mode, row in layouts.items():
            if not isinstance(row, str) or not re.match(r"^(0|[1-9][0-9]{0,8}):", row) or not valid_widget_record(mode, row.partition(":")[2]):
                raise ValueError("Invalid layout record")
        if not args:
            return layouts
        if len(args) not in (3, 5):
            raise ValueError("Invalid layout request")
        mode, version, data = args[:3]
        if not re.fullmatch(r"0|[1-9][0-9]{0,8}", version) or not valid_widget_record(mode, data):
            raise ValueError("Invalid layout")
        if layouts.get(mode, "0:auto").partition(":")[0] != version:
            return {"conflict": True}
        if len(args) == 5:
            look_version, look = args[3:]
            if (mode == "look" or not re.fullmatch(r"0|[1-9][0-9]{0,8}", look_version)
                    or not valid_widget_record("look", look)):
                raise ValueError("Invalid appearance")
            if layouts.get("look", "0:soft-auto").partition(":")[0] != look_version:
                return {"conflict": True}
            layouts["look"] = f"{int(look_version) + 1}:{look}"
        if len(args) == 5 or version == "0" or layouts[mode] != version + ":" + data:
            layouts[mode] = f"{int(version) + 1}:{data}"
            write_json(path, layouts, 0o600)
        return layouts


class LuCIHost:
    def __init__(self, source, adapter, dark=False, maps=None):
        self.source = source
        self.dark = dark
        self.maps = maps
        self.favorites_path = (Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
                               / "5gmodem-desktop" / "at-favorites.json")
        self.layout_path = self.favorites_path.with_name("widget-layouts.json")
        self.adapter = adapter
        self.token = token_urlsafe(24)
        self.prefix = "/" + self.token
        self.catalog = {key: value for key, value in russian_catalog().items() if isinstance(key, str)}
        self.menu = json.loads(MENU.read_text())
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.host = self
        self.origin = "http://127.0.0.1:" + str(self.server.server_port)
        self.url = self.origin + self.prefix + "/cgi-bin/luci" + VIEW_ROOT + "detail"
        self.thread = Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()

    def navigation(self):
        entries = sorted(self.menu.items(), key=lambda item: item[1].get("order", 999))
        return [(path.rsplit("/", 1)[-1], self.catalog.get(value["title"], value["title"]))
                for path, value in entries if path.rsplit("/", 1)[-1] in PAGES
                and path.startswith(VIEW_ROOT.lstrip("/"))]

    def page_url(self, page):
        return self.origin + self.prefix + "/cgi-bin/luci" + VIEW_ROOT + page

    def page(self, name):
        root = self.prefix + "/cgi-bin/luci"
        static = self.prefix + "/luci-static"
        lang = "ru"
        tabs = []
        for key, title in self.navigation():
            active = "cbi-tab" if key == name else "cbi-tab-disabled"
            tabs.append(f'<li class="{active}"><a href="{root}{VIEW_ROOT}{key}">{escape(title)}</a></li>')
        environment = {"resource": static + "/resources", "media": static + "/bootstrap",
                       "scriptname": root, "requestpath": (VIEW_ROOT + name).strip("/").split("/"),
                       "ubuspath": self.prefix + "/ubus", "sessionid": self.token, "token": self.token,
                       "pollinterval": 5, "documentroot": "/www", "desktop": True, "desktopMap": name == "gps",
                       "nodespec": {"satisfied": True, "readonly": False}}
        translation = json.dumps(self.catalog, ensure_ascii=True).replace("<", "\\u003c")
        module = "view." + self.menu[(VIEW_ROOT + name).strip("/")]["action"]["path"].replace("/", ".")
        dark = "true" if self.dark else "false"
        prefs = self.adapter.uci("get", {"config": "5gmodem"})["values"]["main"].get("desktop_gps_prefs", {}) if name == "gps" else {}
        preferences = json.dumps(prefs, ensure_ascii=True).replace("<", "\\u003c")
        view_class = "desktop-gps" if name == "gps" else "desktop-network"
        gps_controls = f'<script defer src="{self.prefix}/desktop-gps-controls.js"></script>' if name == "gps" else ""
        return f'''<!doctype html><html lang="{lang}" class="{view_class}" data-darkmode="{dark}"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>5gmodem</title>
<link rel="stylesheet" href="{static}/bootstrap/cascade.css">
<link rel="stylesheet" href="{static}/bootstrap/mobile.css">
<style>body #maincontent {{max-width:1100px;margin:0 auto;padding:12px}}
#desktop-menu, #view > .cbi-page-actions {{display:none}}
.desktop-gps body #maincontent {{width:100%;max-width:none;box-sizing:border-box}}
.desktop-gps [data-desktop-gps-slot] {{opacity:0!important}}
.desktop-gps .tg-gps-layers select {{min-height:30px}}
.desktop-gps .tg-gps-layers label:has(> input[type="checkbox"]) {{align-items:flex-start;line-height:22px}}
.desktop-gps .tg-gps-layers label > input[type="checkbox"] {{width:20px;height:22px;appearance:none}}
.desktop-gps .tg-gps .leaflet-bar:is(.tg-gps-ctl,.leaflet-control-zoom) {{border:0;box-shadow:none}}
.desktop-gps .tg-gps-ctl > * + * {{margin-left:2px}}</style>
<script>const catalog = {translation};
window.desktopPage = {json.dumps(name)};
if (window.desktopPage === 'gps') {{
  Object.entries({preferences}).forEach(([key, value]) => localStorage.setItem(key, value));
}}
window.addEventListener('error', event => {{
  if (window.webkit?.messageHandlers?.desktopError) window.webkit.messageHandlers.desktopError.postMessage(String(event.message));
}});</script>
<script src="{static}/resources/cbi.js"></script>
<script>window._ = value => catalog[value] || value;</script>
<script src="{static}/resources/luci.js"></script>{gps_controls}</head>
<body><main id="maincontent"><nav id="desktop-menu"><ul class="tabs cbi-tabmenu">{''.join(tabs)}</ul></nav>
<div id="view"></div></main><script>
window.L = new LuCI({json.dumps(environment)});
L.require({json.dumps(module)}).catch(error => {{
  document.getElementById('view').textContent = String(error);
  window.webkit?.messageHandlers?.desktopError?.postMessage(String(error));
}});
</script></body></html>'''

    def static(self, relative):
        if relative.startswith("resources/"):
            roots = [STATIC, self.source / "modules/luci-base/htdocs/luci-static"]
        elif relative.startswith("bootstrap/"):
            roots = [self.source / "themes/luci-theme-bootstrap/htdocs/luci-static"]
        else:
            return None
        for root in roots:
            path = safe_child(root, relative)
            if path and path.is_file() and path.suffix in ASSET_TYPES:
                return path
        return None

    def execute(self, command, args, env=None):
        if command == "/usr/share/5gmodem/setopt.sh" and args[:1] == ["overview"]:
            if (len(args) in (3, 4) and args[2] in ("map", "status", "none")
                    and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.:-]{0,95}", args[1])
                    and (len(args) == 3 or args[3] == "second")):
                return {"modems": self.adapter.overview(*args[1:]) if hasattr(self.adapter, "overview") else []}
            if len(args) != 1:
                raise ValueError("Invalid overview arguments")
            # A paired panel can issue USB/LAN requests from exec(). Only read
            # the native provider's last publication, even in a paired session.
            return {"modems": self.adapter.overview() if hasattr(self.adapter, "overview") else []}
        if command == "/usr/share/5gmodem/setopt.sh" and args == ["favorites"]:
            return save_favorites(self.favorites_path, env)
        if command == "/usr/share/5gmodem/setopt.sh" and args and args[0] == "widgets":
            return widget_layouts(self.layout_path, args[1:])
        if command == "/usr/share/5gmodem/smsbridge.sh" and args and args[0] == "target":
            if len(args) < 3 or not args[1]:
                raise ValueError("Missing SMS target")
            return self.adapter.exec(command, args[2:], {"SMS_MODEM": args[1]})
        return self.adapter.exec(command, args, env)

    def file(self, method, values):
        if method == "exec":
            try:
                value = self.execute(values["command"], values.get("params"), values.get("env"))
                return {"code": 0, "stdout": output(value), "stderr": ""}
            except REQUEST_ERRORS as error:
                return {"code": 1, "stdout": "", "stderr": str(error)}
        path = values.get("path", "")
        if method == "read" and path == "/tmp/5gmodem/listmodems.cache":
            return {"data": output(self.adapter.modems())}
        if path == FILES + "at-favorites.json" and method == "read":
            try:
                return {"data": self.favorites_path.read_text(encoding="utf-8")}
            except FileNotFoundError:
                return {"data": "{}"}
        if path.startswith(FILES):
            file = safe_child(TEMPLATES, path[len(FILES):])
            if file:
                if method == "list" and file.is_dir():
                    return {"entries": [{"name": item.name, "type": "file"} for item in file.iterdir()
                                        if item.is_file() and item.suffix == ".user"]}
                if method == "read" and file.is_file() and file.suffix == ".user":
                    return {"data": file.read_text()}
        if method == "list":
            return {"entries": []}
        raise ValueError("File is unavailable on Linux")

    def rpc(self, request):
        ident = request.get("id")
        status = 0
        value = {}
        try:
            if request["method"] == "list":
                return {"jsonrpc": "2.0", "id": ident, "result": {}}
            if request["method"] != "call":
                raise ValueError("Unsupported RPC request")
            token, service, method, params = request["params"]
            params = params or {}
            if token != self.token:
                status = 6
            elif service == "uci":
                value = self.adapter.uci(method, params)
            elif service == "file":
                value = self.file(method, params)
            elif service == "session" and method == "access":
                value = {"access": params.get("scope") == "uci" and params.get("object") == "5gmodem"}
            elif service == "luci" and method == "getFeatures":
                value = {}
            elif service == "5gmodem_maps" and self.maps:
                value = self.maps.call(method, params)
            else:
                status = 3
        except REQUEST_ERRORS:
            status = 3
        return {"jsonrpc": "2.0", "id": ident, "result": [status, value] if status == 0 else [status]}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def reply(self, status, data=b"", content_type="text/plain;charset=utf-8"):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("Referrer-Policy", "strict-origin" if self.path_inside() == "/cgi-bin/luci" + VIEW_ROOT + "gps" else "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def path_inside(self):
        host = self.server.host
        if self.headers.get("Host") != urlsplit(host.origin).netloc:
            return None
        path = unquote(urlsplit(self.path).path)
        return path[len(host.prefix):] if path.startswith(host.prefix + "/") else None

    def do_GET(self):
        host = self.server.host
        path = self.path_inside() or ""
        if path.startswith("/cgi-bin/luci" + VIEW_ROOT):
            page = path.rsplit("/", 1)[-1]
            if page in EMBEDDED:
                return self.reply(200, host.page(page).encode(), "text/html;charset=utf-8")
        if path == "/desktop-gps-controls.js":
            return self.reply(200, GPS_CONTROLS.read_bytes(), "text/javascript;charset=utf-8")
        if path.startswith("/luci-static/"):
            asset = host.static(path.removeprefix("/luci-static/"))
            if asset:
                return self.reply(200, asset.read_bytes(), guess_type(asset.name)[0] or "application/octet-stream")
        return self.reply(404)

    def do_POST(self):
        host = self.server.host
        path = self.path_inside()
        origin = self.headers.get("Origin")
        if not path or (origin and origin != host.origin) or self.headers.get("Sec-Fetch-Site") == "cross-site":
            return self.reply(403)
        try:
            size = int(self.headers.get("Content-Length", 0))
            if not 0 < size <= 1_000_000:
                return self.reply(400)
            body = self.rfile.read(size)
            if path == "/ubus" or path.startswith("/ubus/"):
                request = json.loads(body)
                value = [host.rpc(item) for item in request] if isinstance(request, list) else host.rpc(request)
                return self.reply(200, output(value).encode(), "application/json")
            form = parse_qs(body.decode())
            if form.get("sessionid") != [host.token]:
                return self.reply(403)
            if path == "/cgi-bin/cgi-exec":
                command, *args = split_command(form["command"][0])
                return self.reply(200, output(host.execute(command, args)).encode())
            if path == "/cgi-bin/cgi-download":
                result = host.file("read", {"path": form["path"][0]})
                return self.reply(200, result["data"].encode())
        except REQUEST_ERRORS:
            return self.reply(400)
        return self.reply(404)
