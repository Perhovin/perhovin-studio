"""Stands in for the STOP key, so that a test does not take a key away from the person at this computer."""
import threading

from studio.stop_key import KEYS


class Key:
    def __init__(self, name="Esc", free=True):
        self.pressed, self.pressed_at, self.watching = threading.Event(), 0.0, False
        self._free = free
        self.choose(name)

    def choose(self, name):
        self.code = KEYS[name]

    def watch(self, on):
        self.watching = on and self._free
        return self._free or not on
