"""Windows notification area. Keep the message loop separate from HTTP and radio I/O."""
import ctypes as c
from ctypes import wintypes as w
import os
from pathlib import Path
from threading import Event, Thread
from time import monotonic

from openstick import Expired
from web_peer import RouterSession

TITLE = '5gmodem Web'
CLASS = '5gmodem.Web.Tray'
CALLBACK, ACTIVATE = 0x8001, 0x8002
ASSETS = Path(__file__).resolve().parents[2] / 'tray'


def signal(site):
    with site.lock:
        session = max(site.sessions.values(), key=lambda s: s.last, default=None)
    if not session:
        return None
    adapter = session.adapter.inner
    if not isinstance(adapter, RouterSession):
        return None
    item = adapter.native.modem()
    if not item or adapter.native.device(item).panel != adapter.panel:
        return None
    with adapter.remote.lock:
        state = adapter.remote.status()
        if not state.get('present'):
            return None
        value = adapter.remote.radio.get('metrics', {}).get('signal', state.get('signal'))
        try:
            percent = float(value)
        except (ValueError, TypeError):
            return None
        return int(percent) if 0 <= percent <= 100 else None


def monochrome_color():
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r'Software\Microsoft\Windows\CurrentVersion\Themes\Personalize') as key:
            return 'dark' if winreg.QueryValueEx(key, 'SystemUsesLightTheme')[0] else 'light'
    except OSError:
        return 'light'


def existing():
    user = c.WinDLL('user32')
    user.FindWindowW.restype = w.HWND
    kernel = c.WinDLL('kernel32', use_last_error=True)
    kernel.CreateMutexW.restype = w.HANDLE
    # Keep the handle alive until process exit, including while the server starts.
    mutex = kernel.CreateMutexW(None, False, 'Local\\' + CLASS)
    if not mutex:
        raise c.WinError(c.get_last_error())
    if c.get_last_error() != 183:  # ERROR_ALREADY_EXISTS
        return False
    for _ in range(50):
        hwnd = user.FindWindowW(CLASS, TITLE)
        if hwnd:
            user.PostMessageW(w.HWND(hwnd), ACTIVATE, 0, 0)
            return True
        Event().wait(.1)
    raise OSError('Another instance is still starting')


class Icon(c.Structure):
    _fields_ = [('size', w.DWORD), ('window', w.HWND), ('id', w.UINT), ('flags', w.UINT),
                ('callback', w.UINT), ('icon', w.HICON), ('tip', w.WCHAR * 128),
                ('state', w.DWORD), ('mask', w.DWORD), ('info', w.WCHAR * 256),
                ('version', w.UINT), ('title', w.WCHAR * 64), ('infoFlags', w.DWORD),
                ('guid', c.c_byte * 16), ('balloon', w.HICON)]


def run(server, show):
    user, kernel, shell = (c.WinDLL(name, use_last_error=True) for name in ('user32', 'kernel32', 'shell32'))
    proc = c.WINFUNCTYPE(c.c_ssize_t, w.HWND, w.UINT, w.WPARAM, w.LPARAM)

    class Window(c.Structure):
        _fields_ = [('style', w.UINT), ('callback', proc), ('classExtra', c.c_int), ('extra', c.c_int),
                    ('instance', w.HINSTANCE), ('icon', w.HICON), ('cursor', w.HANDLE),
                    ('background', w.HBRUSH), ('menu', w.LPCWSTR), ('name', w.LPCWSTR)]

    def api(name, result, *args, dll=user):
        fn = getattr(dll, name)
        fn.restype, fn.argtypes = result, args
        return fn

    notify = api('Shell_NotifyIconW', w.BOOL, w.DWORD, c.POINTER(Icon), dll=shell)
    load = api('LoadImageW', w.HANDLE, w.HINSTANCE, w.LPCWSTR, w.UINT, c.c_int, c.c_int, w.UINT)
    create = api('CreateWindowExW', w.HWND, w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD,
                 c.c_int, c.c_int, c.c_int, c.c_int, w.HWND, w.HMENU, w.HINSTANCE, w.LPVOID)
    default = api('DefWindowProcW', c.c_ssize_t, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
    append = api('AppendMenuW', w.BOOL, w.HMENU, w.UINT, c.c_size_t, w.LPCWSTR)
    popup = api('TrackPopupMenu', w.UINT, w.HMENU, w.UINT, c.c_int, c.c_int, c.c_int, w.HWND, w.LPVOID)
    menu_create = api('CreatePopupMenu', w.HMENU)
    post = api('PostMessageW', w.BOOL, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
    taskbar = user.RegisterWindowMessageW('TaskbarCreated')
    instance = api('GetModuleHandleW', w.HINSTANCE, w.LPCWSTR, dll=kernel)(None)
    config = server.host.desktop.features.directory / 'tray-style'
    levels = (ASSETS / 'levels').read_bytes()
    try:
        mono = config.read_text('ascii').strip() == 'mono'
    except OSError:
        mono = False
    data = Icon(size=c.sizeof(Icon), id=1, flags=7, callback=CALLBACK)
    sample = (None, 0)
    previous = None
    stop = Event()

    def poll():
        nonlocal sample
        while not stop.is_set():
            try:
                value = signal(server.host)
            except (Expired, OSError, TypeError, KeyError, ValueError, OverflowError):
                value = None
            sample = (value, monotonic())
            stop.wait(5)

    def update(reset=False):
        nonlocal previous
        value, stamp = sample
        if monotonic() - stamp > 30:
            value = None
        style = monochrome_color() if mono else 'color'
        if not reset and previous == (value, style):
            return
        level = levels[value or 0]
        size = user.GetSystemMetrics(49) or 16
        icon = load(None, str(ASSETS / f'{style}-{level}.ico'), 1, size, size, 0x10)
        if not icon:
            raise c.WinError(c.get_last_error())
        old, data.icon = data.icon, icon
        data.tip = TITLE + (' · Нет данных о сигнале' if value is None else f' · Сигнал {value}%')
        if notify(0 if reset else 1, c.byref(data)) or notify(0, c.byref(data)):
            previous = (value, style)
        else:
            previous = None
        if old:
            user.DestroyIcon(w.HICON(old))

    def browse(route):
        try:
            os.startfile(server.host.origin + route)
        except OSError:
            user.MessageBoxW(None, server.host.origin + route, TITLE, 0x40)

    def menu(hwnd):
        nonlocal mono
        pos = w.POINT()
        user.GetCursorPos(c.byref(pos))
        handle = w.HMENU(menu_create())
        try:
            append(handle, 1, 0, data.tip)
            append(handle, 0x800, 0, None)
            for i, label in enumerate(('Открыть 5gmodem Web', 'SMS', 'Настройки'), 1):
                append(handle, 0, i, label)
            append(handle, 0x800, 0, None)
            append(handle, 8 if mono else 0, 4, 'Монохромный значок')
            append(handle, 0, 5, 'Выйти')
            user.SetForegroundWindow(w.HWND(hwnd))
            choice = popup(handle, 0x102, pos.x, pos.y, 0, hwnd, None)
            post(hwnd, 0, 0, 0)
        finally:
            user.DestroyMenu(handle)
        if 1 <= choice <= 3:
            browse(('/detail', '/sms', '/settings')[choice - 1])
        elif choice == 4:
            mono = not mono
            update()
            try:
                config.parent.mkdir(parents=True, exist_ok=True)
                config.write_text('mono' if mono else 'color', encoding='ascii')
            except OSError:
                pass
        elif choice == 5:
            post(hwnd, 0x10, 0, 0)

    @proc
    def handle(hwnd, msg, wp, lp):
        if msg == ACTIVATE or (msg == CALLBACK and lp == 0x202):
            browse('/detail')
        elif msg == CALLBACK and lp == 0x205:
            menu(hwnd)
        elif msg == taskbar or msg == 0x113:
            update(msg == taskbar)
        elif msg == 0x10:
            user.PostQuitMessage(0)
        else:
            return default(hwnd, msg, wp, lp)
        return 0

    wc = Window(callback=handle, instance=instance, name=CLASS)
    if not user.RegisterClassW(c.byref(wc)):
        raise c.WinError(c.get_last_error())
    hwnd = create(0, CLASS, TITLE, 0, 0, 0, 0, 0, None, None, instance, None)
    if not hwnd:
        raise c.WinError(c.get_last_error())
    data.window = hwnd

    def serve():
        try:
            server.serve_forever()
        finally:
            post(hwnd, 0x10, 0, 0)

    thread = Thread(target=serve, daemon=True)
    thread.start()
    try:
        update(True)
        user.SetTimer(w.HWND(hwnd), 1, 2000, None)
        Thread(target=poll, daemon=True).start()
        if show:
            browse('/detail')
        message = w.MSG()
        while user.GetMessageW(c.byref(message), None, 0, 0) > 0:
            user.TranslateMessage(c.byref(message))
            user.DispatchMessageW(c.byref(message))
    finally:
        stop.set()
        notify(2, c.byref(data))
        if data.icon:
            user.DestroyIcon(w.HICON(data.icon))
        user.DestroyWindow(w.HWND(hwnd))
        server.shutdown()
        thread.join()
