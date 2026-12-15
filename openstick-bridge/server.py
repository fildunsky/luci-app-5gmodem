#!/usr/bin/env python3
"""Unified HTTP API & Web UI for OpenStick Debian (compatible with luci-app-5gmodem)."""
from __future__ import annotations

import ctypes
from http import cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import secrets
import sys
import threading
import time
from typing import Any
from urllib.parse import urlsplit

import modem_ctrl
import net_mode

HOST = "0.0.0.0"
PORT = 80
SESSION_TTL = 3600

_LIBCRYPT = ctypes.CDLL("libcrypt.so.1")
_LIBCRYPT.crypt.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
_LIBCRYPT.crypt.restype = ctypes.c_char_p

_SESSIONS_LOCK = threading.Lock()
_SESSIONS: dict[str, dict[str, Any]] = {}


def verify_unix_password(username: str, password: str) -> bool:
    if not username or not password or ":" in username or "\n" in username:
        return False
    try:
        for line in Path("/etc/shadow").read_text().splitlines():
            parts = line.split(":")
            if len(parts) < 2 or parts[0] != username:
                continue
            hashed = parts[1]
            if not hashed or hashed.startswith(("!", "*")):
                return False
            res = _LIBCRYPT.crypt(password.encode("utf-8"), hashed.encode("utf-8"))
            if not res:
                return False
            return secrets.compare_digest(res.decode("utf-8", "replace"), hashed)
    except OSError:
        return False
    return False


def read_netdev_bytes(dev: str = "usb0") -> tuple[int, int]:
    try:
        rx = int((Path(f"/sys/class/net/{dev}/statistics/rx_bytes")).read_text().strip())
        tx = int((Path(f"/sys/class/net/{dev}/statistics/tx_bytes")).read_text().strip())
        return rx, tx
    except (OSError, ValueError):
        return 0, 0


INDEX_HTML = r"""<!doctype html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>AI OpenStick</title>
<style>
:root{--bg:#0f172a;--card:#1e293b;--border:#334155;--text:#f1f5f9;--muted:#94a3b8;--accent:#38bdf8;--ok:#22c55e;--warn:#f59e0b;--err:#ef4444}
*{box-sizing:border-box}body{margin:0;font-family:system-ui,-apple-system,sans-serif;background:var(--bg);color:var(--text);line-height:1.45}
.wrap{max-width:960px;margin:0 auto;padding:16px}
.head{display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;margin-bottom:16px}
h1{font-size:1.25rem;margin:0}h2{font-size:1rem;margin:0 0 10px;color:var(--accent)}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:12px;margin-bottom:12px}
.card{background:var(--card);border:1px solid var(--border);border-radius:10px;padding:14px}
.kv{display:grid;grid-template-columns:130px 1fr;gap:6px 10px;font-size:.9rem}
.k{color:var(--muted)}.v{font-weight:500;word-break:break-word}
.row{display:flex;gap:8px;flex-wrap:wrap;align-items:center}
input,select,textarea{background:#0b1220;color:var(--text);border:1px solid var(--border);border-radius:7px;padding:7px 10px;font:inherit}
button{background:var(--accent);color:#06121e;border:0;border-radius:7px;padding:7px 13px;font-weight:600;cursor:pointer}
button.sec{background:#334155;color:var(--text)}button.warn{background:var(--warn);color:#111}button.danger{background:var(--err);color:#fff}
button:disabled{opacity:.5;cursor:not-allowed}
.pill{display:inline-block;padding:2px 8px;border-radius:999px;font-size:.8rem;font-weight:600;background:#334155}
.pill.ok{background:rgba(34,197,94,.2);color:var(--ok)}.pill.warn{background:rgba(245,158,11,.2);color:var(--warn)}
.bands{display:flex;flex-wrap:wrap;gap:6px;margin:8px 0}
.band-lbl{display:inline-flex;align-items:center;gap:5px;padding:4px 8px;border:1px solid var(--border);border-radius:6px;font-size:.85rem;cursor:pointer}
.sms-item{border-top:1px solid var(--border);padding:8px 0;font-size:.9rem}.sms-item:first-child{border-top:0}
pre{background:#0b1220;border:1px solid var(--border);border-radius:7px;padding:10px;white-space:pre-wrap;font-size:.85rem;margin:8px 0 0}
.hidden{display:none!important}.msg{margin-top:8px;font-size:.85rem;color:var(--muted)}
</style>
</head>
<body>
<div class="wrap">
  <div class="head">
    <h1>OpenStick Панель управления</h1>
    <div id="top-actions" class="row hidden">
      <span id="badge-net" class="pill">...</span>
      <span id="badge-usb" class="pill">...</span>
      <button class="sec" onclick="logout()">Выйти</button>
    </div>
  </div>

  <div id="login-card" class="card" style="max-width:380px;margin:40px auto">
    <h2>Вход</h2>
    <div class="row" style="flex-direction:column;align-items:stretch">
      <input id="l-user" placeholder="Логин" value="user">
      <input id="l-pass" type="password" placeholder="Пароль" onkeydown="if(event.key==='Enter')login()">
      <button onclick="login()">Войти</button>
      <div id="l-err" class="msg"></div>
    </div>
  </div>

  <div id="app" class="hidden">
    <div class="grid">
      <div class="card">
        <h2>Состояние и сигнал</h2>
        <div id="kv-modem" class="kv"></div>
      </div>
      <div class="card">
        <h2>Радиоканал (QMI) и температура</h2>
        <div id="kv-qmi" class="kv"></div>
      </div>
    </div>

    <div class="grid">
      <div class="card">
        <h2>Режим сети и диапазоны</h2>
        <div class="row" style="margin-bottom:10px">
          <select id="net-mode">
            <option value="auto">Auto (4G/3G/2G)</option>
            <option value="4g">Только 4G (LTE)</option>
            <option value="3g">Только 3G</option>
            <option value="2g">Только 2G</option>
          </select>
          <button onclick="setMode()">Применить режим</button>
        </div>
        <div id="bands-box" class="bands"></div>
        <button class="sec" onclick="saveBands()">Применить выбранные бэнды</button>
        <div id="radio-msg" class="msg"></div>
      </div>

      <div class="card">
        <h2>Мост (IP Passthrough) и USB</h2>
        <div id="kv-net" class="kv" style="margin-bottom:10px"></div>
        <div class="row">
          <button id="btn-bridge" onclick="setNetMode('bridge')">Включить Мост</button>
          <button id="btn-nat" class="sec" onclick="setNetMode('nat')">Включить NAT</button>
          <button class="sec" onclick="reconnectLte()">Переподключить LTE</button>
          <button class="sec" onclick="refreshSim()">Перечитать SIM</button>
        </div>
        <div class="row" style="margin-top:10px">
          <button class="sec" onclick="setUsb('openstick')">USB: 18d1:d001 (OpenStick)</button>
          <button class="sec" onclick="setUsb('gadget')">USB: 1d6b:0104 (Gadget)</button>
        </div>
        <div id="net-msg" class="msg"></div>
      </div>
    </div>

    <div class="grid">
      <div class="card">
        <h2>SMS</h2>
        <div class="row" style="margin-bottom:8px">
          <input id="sms-num" placeholder="Номер (+7...)" style="flex:1">
          <input id="sms-txt" placeholder="Текст сообщения" style="flex:2">
          <button onclick="sendSms()">Отправить</button>
        </div>
        <div class="row" style="margin-bottom:8px">
          <button class="sec" onclick="loadSms('in')">Входящие</button>
          <button class="sec" onclick="loadSms('out')">Исходящие</button>
        </div>
        <div id="sms-list"></div>
      </div>

      <div class="card">
        <h2>USSD</h2>
        <div class="row">
          <input id="ussd-code" placeholder="*100#" style="flex:1" onkeydown="if(event.key==='Enter')sendUssd('initiate')">
          <button onclick="sendUssd('initiate')">Отправить</button>
          <button class="sec" onclick="sendUssd('respond')">Ответить</button>
          <button class="sec" onclick="sendUssd('cancel')">Сброс</button>
        </div>
        <pre id="ussd-out">Готов к запросу</pre>
      </div>
    </div>
  </div>
</div>

<script>
let CSRF = '';
let SMS_DIR = 'in';
let TIMER = null;

async function api(url, data) {
  const opts = { headers: { 'Accept': 'application/json' } };
  if (data !== undefined) {
    opts.method = 'POST';
    opts.headers['Content-Type'] = 'application/json';
    if (CSRF) opts.headers['X-CSRF-Token'] = CSRF;
    opts.body = JSON.stringify(data);
  }
  const r = await fetch(url, opts);
  if (r.status === 401 && url !== '/api/login') {
    showLogin();
    throw new Error('Unauthorized');
  }
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.error || ('HTTP ' + r.status));
  return j;
}

function showLogin() {
  clearInterval(TIMER);
  document.getElementById('login-card').classList.remove('hidden');
  document.getElementById('app').classList.add('hidden');
  document.getElementById('top-actions').classList.add('hidden');
}

function showApp() {
  document.getElementById('login-card').classList.add('hidden');
  document.getElementById('app').classList.remove('hidden');
  document.getElementById('top-actions').classList.remove('hidden');
  refresh();
  loadSms(SMS_DIR);
  clearInterval(TIMER);
  TIMER = setInterval(refresh, 4000);
}

async function login() {
  const u = document.getElementById('l-user').value.trim();
  const p = document.getElementById('l-pass').value;
  document.getElementById('l-err').textContent = '';
  try {
    const res = await api('/api/login', { login: u, password: p });
    CSRF = res.csrf || '';
    showApp();
  } catch (e) {
    document.getElementById('l-err').textContent = 'Ошибка: ' + e.message;
  }
}

async function logout() {
  try { await api('/api/logout', {}); } catch (_) {}
  CSRF = '';
  showLogin();
}

function kvRows(el, pairs) {
  el.innerHTML = pairs.map(([k, v]) => `<div class="k">${k}</div><div class="v">${v ?? '-'}</div>`).join('');
}

let LAST_BANDS_KEY = '';
async function refresh() {
  try {
    const st = await api('/api/status');
    const m = st.modem || {};
    const q = st.qmi || {};
    const b = st.bearer || {};
    const v4 = b.ipv4 || {};
    const v6 = b.ipv6 || {};
    const temps = (st.temperatures || []).map(t => `${t.name}: ${t.celsius}°C`).join(', ');

    const netMode = st.network_mode || 'nat';
    const bNet = document.getElementById('badge-net');
    bNet.textContent = netMode === 'bridge' ? 'Режим: МОСТ' : 'Режим: NAT';
    bNet.className = 'pill ' + (netMode === 'bridge' ? 'ok' : 'warn');
    document.getElementById('badge-usb').textContent = st.usb_profile === 'openstick' ? 'USB: 18d1:d001' : 'USB: 1d6b:0104';

    kvRows(document.getElementById('kv-modem'), [
      ['Оператор', m.operator || '-'],
      ['Состояние', `${m.state || '-'} (${m.registration || '-'})`],
      ['Технология', (m.technology || '-').toUpperCase() + (q.band ? ' | ' + q.band : '')],
      ['Сигнал', m.signal != null ? m.signal + '%' : '-'],
      ['APN / IMEI', `${b.apn || '-'} / ${m.imei || '-'}`],
      ['IPv4 провайдера', v4.address ? `${v4.address}/${v4.prefix} (gw ${v4.gateway})` : '-'],
      ['IPv6 провайдера', v6.address ? `${v6.address}/${v6.prefix}` : '-'],
    ]);

    kvRows(document.getElementById('kv-qmi'), [
      ['RSRP / RSRQ', `${q.rsrp ?? '-'} dBm / ${q.rsrq ?? '-'} dB`],
      ['SINR / RSSI', `${q.sinr ?? '-'} dB / ${q.rssi ?? '-'} dBm`],
      ['Band / EARFCN', `${q.band ?? '-'} / ${q.earfcn ?? '-'}`],
      ['PCI / TAC', `${q.pci ?? '-'} / ${q.tac ?? '-'}`],
      ['Cell ID / eNB', `${q.cid ?? '-'} / ${q.enbid ?? '-'}`],
      ['TA / Дистанция', q.ta != null ? `${q.ta} (~${q.bs_distance} м)` : '-'],
      ['Температуры', temps || '-'],
    ]);

    kvRows(document.getElementById('kv-net'), [
      ['Режим', netMode === 'bridge' ? 'Мост (IP Passthrough без NAT)' : 'Маршрутизатор (NAT)'],
      ['Management IP', '192.168.5.1/24 (usb0)'],
      ['DNS оператора', (v4.dns || []).join(', ') || '-'],
    ]);

    const sel = document.getElementById('net-mode');
    if (document.activeElement !== sel && m.mode) sel.value = m.mode;

    const sup = m.supported_bands || [];
    const cur = new Set(m.current_bands || []);
    const key = sup.join(',') + '|' + [...cur].join(',');
    if (key !== LAST_BANDS_KEY) {
      LAST_BANDS_KEY = key;
      document.getElementById('bands-box').innerHTML = sup.map(band =>
        `<label class="band-lbl"><input type="checkbox" value="${band}" ${cur.has(band)?'checked':''}>${band}</label>`
      ).join('');
    }
  } catch (e) {}
}

async function setMode() {
  const mode = document.getElementById('net-mode').value;
  document.getElementById('radio-msg').textContent = 'Применяю...';
  try {
    await api('/api/radio', { mode });
    document.getElementById('radio-msg').textContent = 'Режим обновлён';
    setTimeout(refresh, 1200);
  } catch (e) { document.getElementById('radio-msg').textContent = e.message; }
}

async function saveBands() {
  const bands = [...document.querySelectorAll('#bands-box input:checked')].map(i => i.value);
  document.getElementById('radio-msg').textContent = 'Применяю диапазоны...';
  try {
    await api('/api/bands', { bands });
    document.getElementById('radio-msg').textContent = 'Диапазоны обновлены';
    setTimeout(refresh, 1500);
  } catch (e) { document.getElementById('radio-msg').textContent = e.message; }
}

async function setNetMode(mode) {
  document.getElementById('net-msg').textContent = 'Переключаю сетевой режим... (DHCP обновится за пару секунд)';
  try {
    const r = await api('/api/network-mode', { mode });
    document.getElementById('net-msg').textContent = r.ok ? ('Готово: ' + mode) : (r.error || 'Ошибка');
    setTimeout(refresh, 2500);
  } catch (e) { document.getElementById('net-msg').textContent = e.message; }
}

async function setUsb(usb_profile) {
  document.getElementById('net-msg').textContent = 'Перезагружаю USB gadget...';
  try {
    await api('/api/network-mode', { usb_profile });
    setTimeout(refresh, 3500);
  } catch (e) { document.getElementById('net-msg').textContent = e.message; }
}

async function reconnectLte() {
  document.getElementById('net-msg').textContent = 'Переподключаю LTE...';
  try {
    await api('/api/network-mode', { reconnect: true });
    setTimeout(refresh, 3000);
  } catch (e) { document.getElementById('net-msg').textContent = e.message; }
}

async function refreshSim() {
  document.getElementById('net-msg').textContent = 'Перезапускаю SIM и модем (~10 с)...';
  try {
    await api('/api/sim/refresh', {});
    setTimeout(refresh, 6000);
    setTimeout(refresh, 12000);
  } catch (e) { document.getElementById('net-msg').textContent = e.message; }
}

async function loadSms(dir) {
  SMS_DIR = dir;
  const list = document.getElementById('sms-list');
  list.textContent = 'Загрузка...';
  try {
    const msgs = await api(dir === 'out' ? '/api/sms/outgoing' : '/api/sms');
    list.innerHTML = msgs.length ? msgs.map(m =>
      `<div class="sms-item"><div><b>${m.number || '-'}</b> <span class="k">${m.time || ''}</span> <button class="danger" style="padding:2px 7px;font-size:.75rem;float:right" onclick="delSms('${m.id}')">Удалить</button></div><div>${(m.text||'').replace(/</g,'&lt;')}</div></div>`
    ).join('') : '<div class="msg">Сообщений нет</div>';
  } catch (e) { list.textContent = e.message; }
}

async function sendSms() {
  const number = document.getElementById('sms-num').value.trim();
  const text = document.getElementById('sms-txt').value;
  try {
    await api('/api/sms/send', { number, text });
    document.getElementById('sms-txt').value = '';
    loadSms('out');
  } catch (e) { alert(e.message); }
}

async function delSms(id) {
  try { await api('/api/sms/delete', { id }); loadSms(SMS_DIR); } catch (e) { alert(e.message); }
}

async function sendUssd(action) {
  const code = document.getElementById('ussd-code').value.trim();
  document.getElementById('ussd-out').textContent = 'Выполняется...';
  try {
    const r = await api('/api/ussd', { action, code });
    document.getElementById('ussd-out').textContent = r.reply || '(пустой ответ)';
  } catch (e) { document.getElementById('ussd-out').textContent = e.message; }
}

(async () => {
  try {
    const s = await api('/api/session');
    if (s.authenticated) { CSRF = s.csrf || ''; showApp(); return; }
  } catch (_) {}
  showLogin();
})();
</script>
</body>
</html>
"""


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:
        pass

    def _send(self, code: int, body: bytes, ctype: str, extra_headers: list[tuple[str, str]] | None = None) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if extra_headers:
            for k, v in extra_headers:
                self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, code: int, data: Any, extra_headers: list[tuple[str, str]] | None = None) -> None:
        raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self._send(code, raw, "application/json; charset=utf-8", extra_headers)

    def _read_json(self) -> dict[str, Any] | None:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            return None
        if length < 0 or length > 65536:
            return None
        raw = self.rfile.read(length) if length else b"{}"
        try:
            obj = json.loads(raw.decode("utf-8"))
            return obj if isinstance(obj, dict) else None
        except (UnicodeDecodeError, ValueError):
            return None

    def _session(self) -> dict[str, Any] | None:
        raw_cookie = self.headers.get("Cookie", "")
        if not raw_cookie:
            return None
        c = cookies.SimpleCookie()
        try:
            c.load(raw_cookie)
        except cookies.CookieError:
            return None
        morsel = c.get("openstick_session")
        if not morsel:
            return None
        tok = morsel.value
        now = time.monotonic()
        with _SESSIONS_LOCK:
            sess = _SESSIONS.get(tok)
            if not sess:
                return None
            if now - sess["seen"] > SESSION_TTL:
                _SESSIONS.pop(tok, None)
                return None
            sess["seen"] = now
            return dict(sess)

    def _require_auth(self, check_csrf: bool = False) -> dict[str, Any] | None:
        sess = self._session()
        if not sess:
            self._json(401, {"error": "Unauthorized"})
            return None
        if check_csrf:
            tok = self.headers.get("X-CSRF-Token", "")
            if not tok or not secrets.compare_digest(tok, sess["csrf"]):
                self._json(403, {"error": "Invalid CSRF token"})
                return None
        return sess

    def do_HEAD(self) -> None:
        self.do_GET()

    def do_GET(self) -> None:
        path = urlsplit(self.path).path
        if path == "/" or path == "/index.html":
            self._send(200, INDEX_HTML.encode("utf-8"), "text/html; charset=utf-8")
            return
        if path == "/cgi-bin/5gmodem-tele":
            self._json(200, modem_ctrl.build_remote_tele())
            return
        if path == "/api/session":
            sess = self._session()
            if sess:
                self._json(200, {"authenticated": True, "username": sess["user"], "csrf": sess["csrf"]})
            else:
                self._json(200, {"authenticated": False})
            return
        if path == "/api/status":
            if not self._require_auth():
                return
            st = modem_ctrl.get_status()
            cfg = net_mode.load_config()
            rx, tx = read_netdev_bytes("usb0")
            st["network_mode"] = cfg.get("mode", "nat")
            st["usb_profile"] = cfg.get("usb_profile", "openstick")
            st["usb0_stats"] = {"rx_bytes": rx, "tx_bytes": tx}
            self._json(200, st)
            return
        if path == "/api/sms":
            if not self._require_auth():
                return
            self._json(200, modem_ctrl.list_sms("in"))
            return
        if path == "/api/sms/outgoing":
            if not self._require_auth():
                return
            self._json(200, modem_ctrl.list_sms("out"))
            return
        if path == "/api/gps":
            if not self._require_auth():
                return
            self._json(200, modem_ctrl.get_gps())
            return
        self._json(404, {"error": "Not found"})

    def do_POST(self) -> None:
        path = urlsplit(self.path).path
        if path == "/api/login":
            data = self._read_json()
            if data is None:
                self._json(400, {"error": "Invalid JSON"})
                return
            user = str(data.get("login") or data.get("username") or "").strip()
            pwd = str(data.get("password") or "")
            if not verify_unix_password(user, pwd):
                self._json(401, {"error": "Invalid credentials"})
                return
            tok = secrets.token_urlsafe(24)
            csrf = secrets.token_urlsafe(24)
            with _SESSIONS_LOCK:
                _SESSIONS[tok] = {"user": user, "csrf": csrf, "seen": time.monotonic()}
            hdrs = [("Set-Cookie", f"openstick_session={tok}; Path=/; Max-Age={SESSION_TTL}; HttpOnly")]
            self._json(200, {"authenticated": True, "username": user, "csrf": csrf}, hdrs)
            return

        if path == "/api/logout":
            raw_cookie = self.headers.get("Cookie", "")
            c = cookies.SimpleCookie()
            try:
                c.load(raw_cookie)
                morsel = c.get("openstick_session")
                if morsel:
                    with _SESSIONS_LOCK:
                        _SESSIONS.pop(morsel.value, None)
            except cookies.CookieError:
                pass
            hdrs = [("Set-Cookie", "openstick_session=; Path=/; Max-Age=0; HttpOnly")]
            self._json(200, {"ok": True}, hdrs)
            return

        if not self._require_auth(check_csrf=True):
            return

        data = self._read_json()
        if data is None:
            self._json(400, {"error": "Invalid JSON"})
            return

        if path == "/api/radio":
            ok, msg = modem_ctrl.set_radio_mode(str(data.get("mode") or ""))
            self._json(200 if ok else 400, {"ok": ok, "error": "" if ok else msg})
            return

        if path == "/api/bands":
            if "lte" in data or "3g" in data:
                st = modem_ctrl.get_status().get("modem") or {}
                sup = st.get("supported_bands") or []
                cur = st.get("current_bands") or []
                keep_2g = [b for b in cur if not b.startswith(("eutran-", "utran-"))] or [b for b in sup if not b.startswith(("eutran-", "utran-"))]
                lte_raw = str(data.get("lte") or "").strip()
                u3g_raw = str(data.get("3g") or "").strip()
                if lte_raw == "default":
                    lte_list = [b for b in sup if b.startswith("eutran-")]
                elif lte_raw:
                    lte_list = [f"eutran-{x}" for x in re.split(r"[\s,]+", lte_raw) if x.isdigit()]
                else:
                    lte_list = [b for b in cur if b.startswith("eutran-")]
                if u3g_raw == "default":
                    u3g_list = [b for b in sup if b.startswith("utran-")]
                elif u3g_raw:
                    u3g_list = [f"utran-{x}" for x in re.split(r"[\s,]+", u3g_raw) if x.isdigit()]
                else:
                    u3g_list = [b for b in cur if b.startswith("utran-")]
                bands = [b for b in (keep_2g + u3g_list + lte_list) if b in sup] if sup else (keep_2g + u3g_list + lte_list)
            else:
                bands = data.get("bands")
                if not isinstance(bands, list):
                    self._json(400, {"error": "bands must be a list"})
                    return
            ok, msg = modem_ctrl.set_bands([str(x) for x in bands])
            self._json(200 if ok else 400, {"ok": ok, "error": "" if ok else msg})
            return

        if path == "/api/sms/send":
            ok, msg = modem_ctrl.send_sms(str(data.get("number") or ""), str(data.get("text") or ""))
            self._json(200 if ok else 400, {"success": ok, "id": msg if ok else "", "error": "" if ok else msg})
            return

        if path == "/api/sms/delete":
            ok, msg = modem_ctrl.delete_sms(str(data.get("id") or ""))
            self._json(200 if ok else 400, {"success": ok, "error": "" if ok else msg})
            return

        if path == "/api/ussd":
            ok, res = modem_ctrl.ussd(str(data.get("action") or ""), str(data.get("code") or ""))
            self._json(200 if ok else 400, res)
            return

        if path == "/api/gps":
            if "enabled" in data:
                enable = bool(data.get("enabled"))
            else:
                enable = str(data.get("action") or "").lower() in ("on", "1", "true", "enable")
            ok, res = modem_ctrl.set_gps(enable)
            self._json(200 if ok else 400, res)
            return

        if path == "/api/sim/refresh":
            ok, res = modem_ctrl.refresh_sim(net_mode.apply_current)
            self._json(200 if ok else 400, res)
            return

        if path == "/api/network-mode":
            if data.get("reconnect"):
                rc, out, err = modem_ctrl.run_cmd(["nmcli", "connection", "up", "lte"], timeout=20)
                if rc == 0:
                    net_mode.apply_current(bounce=False)
                self._json(200 if rc == 0 else 400, {"ok": rc == 0, "error": (err or out).strip()})
                return
            if "mode" in data:
                mode = str(data["mode"])
                # Apply after replying if usb0 bounce is needed
                def _apply():
                    time.sleep(0.3)
                    net_mode.set_network_mode(mode)

                threading.Thread(target=_apply, daemon=True).start()
                self._json(200, {"ok": True, "mode": mode})
                return
            if "usb_profile" in data:
                prof = str(data["usb_profile"])

                def _usb():
                    time.sleep(0.3)
                    net_mode.apply_usb_profile(prof, restart_service=True)

                threading.Thread(target=_usb, daemon=True).start()
                self._json(200, {"ok": True, "usb_profile": prof})
                return
            self._json(400, {"error": "Unsupported parameters"})
            return

        self._json(404, {"error": "Not found"})


def main() -> None:
    net_mode.apply_current(bounce=False)
    threading.Thread(
        target=modem_ctrl.sim_hotplug_loop,
        args=(net_mode.apply_current,),
        daemon=True,
    ).start()
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    server.daemon_threads = True
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
