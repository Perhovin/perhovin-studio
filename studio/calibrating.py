"""Calibration of one arm by hand: first the middle of every joint, then its ends. The numbers are the same as LeRobot's.

The new calibration is only measured here. The motors get their old one back at the end, also when it is cancelled.
"""
from .safety import JOINTS

DEGREES = 360 / 4095          # per step of the motor, as LeRobot counts
MIDDLE = 2047                 # where the pose of the first step stands on the new scale
FULL_TURN = "wrist_roll"      # its ends are not searched, it gets the whole turn. So its 0° is the pose of the first step
SHORTEST = 341                # steps, 30°: less means that a joint was forgotten


def path(motor):
    return (motor["range_max"] - motor["range_min"]) * DEGREES


def zero(motor):
    """Place of 0° on the motor itself, in steps. A Feetech motor subtracts the offset from what it measures."""
    return (motor["range_min"] + motor["range_max"]) / 2 + motor["homing_offset"]


def _within_half_a_turn(degrees):
    return (degrees + 180) % 360 - 180


def moved(old, new):
    """Degrees between the old and the new 0° of one joint."""
    return _within_half_a_turn((zero(new) - zero(old)) * DEGREES)


class Calibrating:
    def __init__(self, before, old):
        self.before, self._old, self.step = before, old, "middle"      # before: what the motors get back
        self.now, self._last, self.jumped = None, None, set()
        self.low = self.high = self._offsets = None

    def middle_set(self, registers):
        self._offsets, self._last = {name: registers[name]["homing_offset"] for name in JOINTS}, None
        self.step = "ranges"

    def look(self, raw):
        """Every reading of the motors, in steps."""
        if self.step == "middle":          # the motors still have the old calibration, so its 0° helps to find the middle
            self.now = [_within_half_a_turn((v - (motor["range_min"] + motor["range_max"]) / 2) * DEGREES) for v, motor in zip(raw, (self._old[name] for name in JOINTS))]
            return
        self.now = [(v - MIDDLE) * DEGREES for v in raw]
        if self.step == "ranges":
            self.low, self.high = list(map(min, self.low or raw, raw)), list(map(max, self.high or raw, raw))
            # Nobody turns a joint by half a turn between two readings. If it looks so, its scale went over the edge.
            self.jumped |= {name for name, a, b in zip(JOINTS, self._last or raw, raw) if name != FULL_TURN and abs(a - b) > MIDDLE}
            self._last = raw

    @property
    def short(self):
        """Joints that were not moved from end to end yet."""
        return [name for i, name in enumerate(JOINTS) if name != FULL_TURN and (not self.low or self.high[i] - self.low[i] < SHORTEST)]

    def result(self):
        ends = [(0, 4095) if name == FULL_TURN else (self.low[i], self.high[i]) for i, name in enumerate(JOINTS)]
        return {name: {"id": i + 1, "drive_mode": self._old[name]["drive_mode"], "homing_offset": self._offsets[name], "range_min": low, "range_max": high}
                for i, (name, (low, high)) in enumerate(zip(JOINTS, ends))}

    def state(self):
        tidy = lambda values: [round(v, 1) for v in values]
        shown = {"step": self.step, "old": tidy(path(self._old[name]) for name in JOINTS), "now": self.now and tidy(self.now), "jumped": sorted(self.jumped, key=JOINTS.index)}
        if self.low:
            new = self.result()
            shown |= {"low": tidy((v - MIDDLE) * DEGREES for v in self.low), "high": tidy((v - MIDDLE) * DEGREES for v in self.high), "short": self.short,
                      "new": tidy(path(new[name]) for name in JOINTS), "moved": tidy(moved(self._old[name], new[name]) for name in JOINTS)}
        return shown
