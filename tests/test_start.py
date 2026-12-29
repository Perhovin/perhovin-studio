"""The program the way the shortcut starts it: pythonw, its own Edge window, a second copy, closing. All of it on a hidden desktop."""
import asyncio
import ctypes
import os
import re
import sqlite3
import sys
import tempfile
import threading
import unittest
import winreg
from concurrent.futures import ThreadPoolExecutor
from ctypes import wintypes
from pathlib import Path
from unittest import mock

import psutil

from bench import make_project
from studio import __main__ as start
from studio.window import CLASS, TITLE
from test_program import GOAL, Connection

user, kernel = ctypes.WinDLL("user32", use_last_error=True), ctypes.WinDLL("kernel32", use_last_error=True)
user.CreateDesktopW.restype = wintypes.HANDLE
user.CreateDesktopW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p]
user.SetThreadDesktop.argtypes = user.CloseDesktop.argtypes = [wintypes.HANDLE]
LOOK = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
MINIMIZE, CLOSE = 6, 0x0010


class Startup(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("reserved", wintypes.LPWSTR), ("desktop", wintypes.LPWSTR), ("title", wintypes.LPWSTR), ("numbers", wintypes.DWORD * 8),
                ("show", wintypes.WORD), ("size2", wintypes.WORD), ("reserved2", ctypes.c_void_p), ("handles", wintypes.HANDLE * 3)]


class Started(ctypes.Structure):
    _fields_ = [("process", wintypes.HANDLE), ("thread", wintypes.HANDLE), ("pid", wintypes.DWORD), ("thread_id", wintypes.DWORD)]


def autostart():
    """Programs that Windows starts with the computer. Edge likes to add itself."""
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run") as key:
        return {winreg.EnumValue(key, i)[0] for i in range(winreg.QueryInfoKey(key)[1])}


class MessageTest(unittest.TestCase):
    def test_a_held_arm_is_not_forgotten_when_the_program_closes(self):
        for left_on, order in ((False, ["closed"]), (True, ["closed", "told"])):
            done = []

            async def run():
                return left_on
            with mock.patch.object(start, "run", run), mock.patch.object(start.window, "only_copy", lambda: 7), \
                    mock.patch.object(start.window, "let_go", lambda name: done.append("closed")), mock.patch.object(start.window, "tell", lambda text: done.append("told")):
                start.main()
            self.assertEqual(done, order)


class StartTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temporary.cleanup)
        self.folder, self.name = Path(temporary.name), f"Perhovin Studio{os.getpid()}"
        make_project(self.folder / "data")
        (self.folder / "local").mkdir()
        (self.folder / "local/folder.txt").write_text(str(self.folder / "data"))
        self.desktop = user.CreateDesktopW(self.name, None, None, 0, 0x10000000, None)
        self.assertTrue(self.desktop)
        self.addCleanup(user.CloseDesktop, self.desktop)
        self.there = ThreadPoolExecutor(1, initializer=user.SetThreadDesktop, initargs=(self.desktop,))
        self.addCleanup(self.there.shutdown)
        self.addCleanup(self.end)

    def end(self):
        for process in self.family():
            try:
                process.kill()
            except psutil.Error:
                pass

    def family(self):
        """Everything that was started from the folder of this test."""
        found = []
        for process in psutil.process_iter():
            try:
                if process.name() in ("msedge.exe", "pythonw.exe") and str(self.folder / "local") == process.environ().get("STUDIO_LOCAL"):
                    found.append(process)
            except psutil.Error:
                pass
        return found

    def watch_connections(self):
        """Collects every address that the program and its window talk to."""
        found, done = set(), threading.Event()

        def look():
            while not done.wait(0.3):
                for process in self.family():
                    try:
                        found.update(c.raddr.ip for c in process.net_connections() if c.raddr)
                    except psutil.Error:
                        pass
        thread = threading.Thread(target=look, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(done.set)
        return found

    def start(self):
        startup, started = Startup(desktop=self.name), Started()
        startup.size = ctypes.sizeof(startup)
        places = {"STUDIO_LOCAL": str(self.folder / "local"), "STUDIO_NO_DEVICES": "1", "USERPROFILE": str(self.folder / "home"), "PYTHONDONTWRITEBYTECODE": "1"}
        block = ctypes.create_unicode_buffer("\0".join(f"{k}={v}" for k, v in (dict(os.environ) | places).items()) + "\0\0")
        command = ctypes.create_unicode_buffer(f'"{Path(sys.executable).with_name("pythonw.exe")}" -m studio')
        done = kernel.CreateProcessW(None, command, None, None, False, 0x400, block, str(Path(__file__).resolve().parents[1]), ctypes.byref(startup), ctypes.byref(started))
        self.assertTrue(done, ctypes.get_last_error())
        kernel.CloseHandle(wintypes.HANDLE(started.thread))
        kernel.CloseHandle(wintypes.HANDLE(started.process))
        return psutil.Process(started.pid)

    def windows(self):
        found = []

        def look(window, _):
            title, kind = ctypes.create_unicode_buffer(64), ctypes.create_unicode_buffer(64)
            user.GetWindowTextW(window, title, 64)
            user.GetClassNameW(window, kind, 64)
            if user.IsWindowVisible(window) and (title.value, kind.value) == (TITLE, CLASS):
                found.append(window)
            return True
        self.there.submit(user.EnumWindows, LOOK(look), 0).result()
        return found

    async def until(self, condition, what, seconds=25):
        for _ in range(int(seconds / 0.2)):
            if found := await asyncio.to_thread(condition):
                return found
            await asyncio.sleep(0.2)
        crash = self.folder / "local/crash.log"
        self.fail(f"{what} did not happen. {crash.read_text() if crash.exists() else ''}")

    async def test_window(self):
        started_with_windows = autostart()
        program, addresses = self.start(), self.watch_connections()
        window, = await self.until(self.windows, "the window")
        address = next(re.search(r"--app=http://(127\.0\.0\.1:\d+)/#(\S+)", " ".join(p.cmdline())) for p in self.family() if "--app=" in " ".join(p.cmdline()))
        test = Connection()
        await test.open(*address.groups())
        test.beating = False                                # only the real window says that it is alive
        await test.virtual_arm()
        await test.do("stop_key", value="Pause")
        await test.do("speed", value=5)
        self.assertIsNone(await test.do("power", on=True))

        self.there.submit(user.ShowWindow, window, MINIMIZE).result()
        self.assertIsNone(await test.do("slide", goal=GOAL))         # ten seconds and more on the way
        await asyncio.sleep(3)
        self.assertIsNone(test.live["stopped"], "a minimized window still says that it is alive")
        self.assertEqual(test.live["source"], "sliders")

        second = self.start()
        await asyncio.to_thread(second.wait, 10)
        self.assertEqual(self.windows(), [window])
        self.assertFalse(self.there.submit(user.IsIconic, window).result(), "the second start shows the window of the first")

        self.assertEqual(test.live["source"], "sliders")
        edge = [p for p in self.family() if p.name() == "msedge.exe"]
        for process in edge:
            process.suspend()
        await test.until(lambda: test.live["stopped"], 4)
        self.assertEqual(test.live["stopped"]["code"], "window_frozen")
        for process in edge:
            process.resume()
        await test.close()

        self.assertEqual(addresses, {"127.0.0.1"}, "nothing goes to the internet")
        family = self.family()
        self.assertGreaterEqual(len(family), 4)
        user.PostMessageW(wintypes.HWND(window), CLOSE, 0, 0)
        _, alive = await asyncio.to_thread(psutil.wait_procs, family, 20)
        self.assertEqual([p.name() for p in alive], [])
        await asyncio.sleep(2)
        self.assertEqual(self.family(), [], "Edge did not start itself again")
        self.assertEqual(autostart(), started_with_windows)
        self.assertFalse(program.is_running())
        self.assertFalse((self.folder / "local/crash.log").exists())
        journal = sqlite3.connect(self.folder / "data/journal.sqlite")
        self.addCleanup(journal.close)
        self.assertEqual(journal.execute("select code from events where code like 'program%' order by id").fetchall(), [("program_started",), ("program_closed",)])


if __name__ == "__main__":
    unittest.main()
