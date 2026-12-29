"""The STOP key. It works from any window and belongs to the program only while the arm moves.

Two independent ways of Windows catch it: a game can switch off the first one, an administrator window can hide the second one.
"""
import ctypes
import logging
import queue
import threading
import time
from ctypes import wintypes

KEYS = {"Esc": 0x1B, "Pause": 0x13, "F8": 0x77, "F9": 0x78}   # F12 is reserved by Windows

_user = ctypes.WinDLL("user32", use_last_error=True)
_kernel = ctypes.WinDLL("kernel32", use_last_error=True)
_HOOK = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
_user.SetWindowsHookExW.argtypes = [ctypes.c_int, _HOOK, wintypes.HINSTANCE, wintypes.DWORD]
_user.SetWindowsHookExW.restype = wintypes.HHOOK
_user.CallNextHookEx.argtypes = [wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
_user.CallNextHookEx.restype = ctypes.c_ssize_t
_user.UnhookWindowsHookEx.argtypes = [wintypes.HHOOK]
_kernel.GetModuleHandleW.restype = wintypes.HMODULE

_WM_HOTKEY, _WM_KEYDOWN, _WM_SYSKEYDOWN, _WM_APP = 0x0312, 0x0100, 0x0104, 0x8000
_MOD_NOREPEAT, _MOD_SHIFT, _KEYBOARD_LL = 0x4000, 0x0004, 13


class StopKey(threading.Thread):
    def __init__(self, name="Esc"):
        super().__init__(daemon=True, name="stop key")
        self.pressed, self.pressed_at = threading.Event(), 0.0
        self._code = KEYS[name]
        self._orders, self._answers = queue.Queue(), queue.Queue()
        self._ready = threading.Event()
        self._hook = None
        self._callback = _HOOK(self._on_key)   # Windows keeps only a pointer, so the object must live
        self.watching = False
        self.start()
        self._ready.wait()

    def choose(self, name):
        self._code = KEYS[name]

    def watch(self, on):
        """Returns False when neither way is available: then the arm must not start."""
        if on == self.watching:
            return True
        self.pressed.clear()
        self._orders.put(on)
        _user.PostThreadMessageW(self.ident, _WM_APP, 0, 0)
        try:
            ok = self._answers.get(timeout=1.0)
        except queue.Empty:
            return False
        self.watching = on and ok
        return ok

    def run(self):
        message = wintypes.MSG()
        _user.PeekMessageW(ctypes.byref(message), None, 0, 0, 0)   # creates the message queue of this thread
        self._ready.set()
        while _user.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
            if message.message == _WM_HOTKEY:
                self._press()
            elif message.message == _WM_APP:
                while not self._orders.empty():
                    self._answers.put(self._register() if self._orders.get() else self._release())

    def _register(self):
        own = bool(_user.RegisterHotKey(None, 1, _MOD_NOREPEAT, self._code))
        _user.RegisterHotKey(None, 2, _MOD_NOREPEAT | _MOD_SHIFT, self._code)
        self._hook = _user.SetWindowsHookExW(_KEYBOARD_LL, self._callback, _kernel.GetModuleHandleW(None), 0)
        if not (own and self._hook):
            logging.warning("STOP key: hot key %s, hook %s", own, bool(self._hook))
        return own or bool(self._hook)

    def _release(self):
        _user.UnregisterHotKey(None, 1)
        _user.UnregisterHotKey(None, 2)
        if self._hook:
            _user.UnhookWindowsHookEx(self._hook)
            self._hook = None
        return True

    def _press(self):
        if not self.pressed.is_set():
            self.pressed_at = time.perf_counter()
            self.pressed.set()

    def _on_key(self, code, kind, data):
        # Only the STOP key is looked at. Other keys are neither kept nor written down.
        if code == 0 and kind in (_WM_KEYDOWN, _WM_SYSKEYDOWN) and ctypes.cast(data, ctypes.POINTER(wintypes.DWORD))[0] == self._code:
            self._press()
        return _user.CallNextHookEx(None, code, kind, data)
