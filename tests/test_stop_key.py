"""The STOP key with real key presses of Windows. It presses Pause on the desktop of the person at this computer, so it runs only when asked:

PRESS_KEYS=1 python tests/run.py test_stop_key
"""
import asyncio
import ctypes
import os
import tempfile
import threading
import time
import unittest
from ctypes import wintypes

from studio.stop_key import KEYS, StopKey
from test_program import Running

user = ctypes.WinDLL("user32", use_last_error=True)
ONE_AT_A_TIME = threading.Lock()
SHIFT, PAUSE = 0x10, KEYS["Pause"]


class Key(ctypes.Structure):
    _fields_ = [("code", wintypes.WORD), ("scan", wintypes.WORD), ("flags", wintypes.DWORD), ("time", wintypes.DWORD), ("extra", ctypes.c_size_t)]


class Input(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("key", Key), ("rest", ctypes.c_ubyte * 8)]


def press(*codes):
    steps = [Input(1, Key(code, 0, 0, 0, 0)) for code in codes] + [Input(1, Key(code, 0, 2, 0, 0)) for code in reversed(codes)]
    if user.SendInput(len(steps), (Input * len(steps))(*steps), ctypes.sizeof(Input)) != len(steps):
        raise unittest.SkipTest("Windows did not accept the key: a game or an administrator window is in front")


class MessageTest(unittest.TestCase):
    """What Windows would say about a key. Nothing is pressed and no key is taken."""

    def test_both_ways_remember_the_moment_of_the_press(self):
        key, codes = StopKey("Pause"), {name: wintypes.DWORD(code) for name, code in KEYS.items()}
        from_hook = lambda name, kind=0x0100: key._on_key(0, kind, ctypes.addressof(codes[name]))
        from_hook("F9"), from_hook("Pause", 0x0101)         # another key, and the release of this one
        self.assertFalse(key.pressed.is_set())
        for way in (lambda: from_hook("Pause"), lambda: user.PostThreadMessageW(key.ident, 0x0312, 1, 0)):
            start = time.perf_counter()
            way()
            self.assertTrue(key.pressed.wait(1))
            self.assertTrue(start <= key.pressed_at <= time.perf_counter())
            first = key.pressed_at
            way()                                           # both ways see one press, the first one counts
            time.sleep(0.05)
            self.assertEqual(key.pressed_at, first)
            key.pressed.clear()
        key.choose("F9")
        from_hook("Pause")
        self.assertFalse(key.pressed.is_set())
        from_hook("F9")
        self.assertTrue(key.pressed.is_set())


@unittest.skipUnless(os.environ.get("PRESS_KEYS"), "presses a real key")
class StopKeyTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        ONE_AT_A_TIME.acquire()
        self.addCleanup(ONE_AT_A_TIME.release)

    def make(self, kind=StopKey):
        key = kind("Pause")
        self.addCleanup(key.watch, False)
        self.assertTrue(key.watch(True))
        return key

    def test_the_key_is_caught_only_while_the_arm_moves(self):
        key = self.make()
        delays = []
        for _ in range(5):
            key.pressed.clear()
            start = time.perf_counter()
            press(PAUSE)
            self.assertTrue(key.pressed.wait(1))
            delays.append((time.perf_counter() - start) * 1000)
            time.sleep(0.05)
        print("caught after", [round(d, 1) for d in delays], "ms")
        key.pressed.clear()
        press(SHIFT, PAUSE)
        self.assertTrue(key.pressed.wait(1), "with Shift")
        key.watch(False)
        press(PAUSE)
        self.assertFalse(key.pressed.wait(0.3))

    async def test_the_key_stops_the_arm_of_the_whole_program(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            async with Running(folder) as p:
                await p.virtual_arm()
                await p.do("stop_key", value="Pause")
                await p.moving()
                start = time.perf_counter()
                press(PAUSE)
                await p.until(lambda: p.live["stopped"], 1)
                print(f"the window knows after {(time.perf_counter() - start) * 1000:.0f} ms")
                self.assertEqual(p.live["stopped"]["code"], "you_key")
                await asyncio.sleep(0.5)
                place = p.live["arms"]["follower"]["position"][0]
                self.assertLess(place, 58)
                await asyncio.sleep(0.5)
                self.assertAlmostEqual(p.live["arms"]["follower"]["position"][0], place, delta=0.3)

    def test_the_hot_key_alone_is_enough(self):
        class NoHook(StopKey):
            def _on_key(self, code, kind, data):
                return 0
        key = self.make(NoHook)
        press(PAUSE)
        self.assertTrue(key.pressed.wait(1))

    def test_the_hook_alone_is_enough(self):
        """Another program has taken the hot key."""
        ready, done = threading.Event(), threading.Event()

        def other_program():
            self.taken = user.RegisterHotKey(None, 7, 0, PAUSE)
            ready.set()
            done.wait()
            user.UnregisterHotKey(None, 7)
        thread = threading.Thread(target=other_program)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(done.set)
        ready.wait()
        self.assertTrue(self.taken)
        key = self.make()
        press(PAUSE)
        self.assertTrue(key.pressed.wait(1))


if __name__ == "__main__":
    unittest.main()
