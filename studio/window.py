"""The window: Microsoft Edge in app mode, with a profile of its own and without a way to the internet."""
import ctypes
import subprocess
import winreg
import zlib
from ctypes import wintypes

from .storage import LOCAL

TITLE, CLASS = "Perhovin Studio", "Chrome_WidgetWin_1"
FLAGS = [
    "--no-first-run", "--no-default-browser-check", "--disable-extensions", "--disable-sync", "--disable-background-networking", "--disable-component-update",
    "--disable-component-extensions-with-background-pages",        # 90 MB less
    "--proxy-server=127.0.0.1:9",        # nobody listens there, so only this computer can be reached: 127.0.0.1 never goes through a proxy
    # A window behind other windows must go on saying that it is alive.
    "--disable-background-timer-throttling", "--disable-renderer-backgrounding", "--disable-backgrounding-occluded-windows",
    "--window-size=1440,900",
]
_ALREADY_EXISTS, _RESTORE = 183, 9
_WARNING, _QUESTION, _IN_FRONT, _YES_NO, _SECOND, _YES = 0x30, 0x20, 0x50000, 0x4, 0x100, 6
_user = ctypes.WinDLL("user32", use_last_error=True)
_kernel = ctypes.WinDLL("kernel32", use_last_error=True)
_kernel.CreateMutexW.restype = wintypes.HANDLE
_kernel.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
_kernel.CloseHandle.argtypes = [wintypes.HANDLE]
_LOOK = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)


def edge():
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\msedge.exe") as key:
        return winreg.QueryValue(key, None)


def open_window(url):
    return subprocess.Popen([edge(), f"--app={url}", f"--user-data-dir={LOCAL / 'window'}", *FLAGS])


def only_copy():
    """Takes a name that only one program can have. Returns None when another copy has it."""
    handle = _kernel.CreateMutexW(None, False, rf"Local\PerhovinStudio-{zlib.crc32(str(LOCAL).lower().encode()):x}")      # tests have a folder of their own
    if ctypes.get_last_error() != _ALREADY_EXISTS:
        return handle
    _kernel.CloseHandle(handle)
    return None


def let_go(name):
    _kernel.CloseHandle(name)


def bring_to_front():
    """Shows the window of the copy that is already running. Returns False when it has no window."""
    found = []

    def look(window, _):
        title, kind = ctypes.create_unicode_buffer(64), ctypes.create_unicode_buffer(64)
        _user.GetWindowTextW(window, title, 64)
        _user.GetClassNameW(window, kind, 64)
        if title.value == TITLE and kind.value == CLASS and _user.IsWindowVisible(window):
            found.append(window)
        return True

    _user.EnumWindows(_LOOK(look), 0)
    for window in found:
        if _user.IsIconic(window):
            _user.ShowWindow(window, _RESTORE)
        _user.SetForegroundWindow(window)
    return bool(found)


def tell(text):
    """A plain Windows message for the time when there is no window."""
    _user.MessageBoxW(None, text, TITLE, _WARNING | _IN_FRONT)


def ask_to_release(raised, language):
    """The question after the window was closed. While it is open, the motors hold the arm. For a raised arm "no" is the button that Enter presses."""
    texts = {
        ("en", False): "Release the motors?\n\nThe arm is folded in the pose of rest, it only settles a little.",
        ("en", True): "Release the motors?\n\nCAREFUL: the arm is not in the pose of rest. Without power it FALLS. Hold it with your hand first, then press “Yes”.",
        ("ru", False): "Освободить моторы?\n\nРука сложена в позе покоя, она только немного осядет.",
        ("ru", True): "Освободить моторы?\n\nОСТОРОЖНО: рука не в позе покоя. Без питания она УПАДЁТ. Сначала придержи её рукой, потом нажми «Yes» («Да»).",
    }
    no = {"en": "\n\n“No”: the motors go on holding the arm. With time they get warm.", "ru": "\n\n«No» («Нет»): моторы продолжат держать руку. Со временем они греются."}
    language = language if language in no else "en"
    return _user.MessageBoxW(None, texts[language, raised] + no[language], TITLE, _YES_NO | _IN_FRONT | ((_WARNING | _SECOND) if raised else _QUESTION)) == _YES
