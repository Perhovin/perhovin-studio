"""Pretended hardware on its lowest level: the bus of rustypot, the capture of OpenCV and the lists of Windows. Everything above them is the real program.

For the whole program install() works in the process of the arm. WORK/hands.json says what people do with the arm and its cables:
  {"follower": [6 angles] or "sweep" or "wave", "dead": ["follower"], "out": ["leader", "front"], "held": "elbow_flex", "tube": 30, "size": 3}
WORK/motors.json keeps the registers, because real motors keep their power and their goal when a program ends.
"""
import itertools
import json
import math
import os
import time
from pathlib import Path

import cv2
import numpy as np
import rustypot
from lerobot.motors import SerialMotorsBus

from bench import CALIBRATION, scene
from studio import devices
from studio.safety import JOINTS

REGISTERS = rustypot.find_model("sts3215")[1]
NUMBERS = itertools.count(100)
BUSES = {}
STEPS = 4095 / 360            # per degree, as LeRobot counts
LAG = 0.1                     # s
SAG = {2: 5, 3: -5}           # steps that the weight of the arm keeps a motor away from its goal
HAND = 120                    # °/s
SQUEEZE = 2.0                 # s until the motor of the gripper reports an overload. The real one did after 2 to 3 s on 28 December 2026


class Bus:
    """Six motors with their registers behind one port."""

    def __init__(self, calibration, volts=119):
        self.dead, self.gone, self.held, self.closed, self.writes = set(), False, False, True, []
        self.values = {motor["id"]: {
            "model_number": 777, "present_position": (motor["range_min"] + motor["range_max"]) // 2, "present_voltage": volts, "present_temperature": 29 + motor["id"],
            "status": 0, "torque_enable": 0, "max_temperature_limit": 70, "min_position_limit": motor["range_min"], "max_position_limit": motor["range_max"],
            "homing_offset": motor["homing_offset"], "goal_position": 0, "return_delay_time": 0, "maximum_acceleration": 254, "acceleration": 0, "operating_mode": 0,
            "p_coefficient": 32, "i_coefficient": 0, "d_coefficient": 32, "max_torque_limit": 1000, "protection_current": 500, "overload_torque": 80} for motor in calibration.values()}

    def open(self):
        if self.gone:
            raise FileNotFoundError("The system cannot find the file specified. (os error 2)")
        if self.held or not self.closed:
            raise PermissionError("Access is denied. (os error 5)")
        self.closed = False
        return self

    def sync_read_register_with_error(self, ids, name, retries=0):
        assert REGISTERS.register(name), name
        if self.gone or self.closed:
            raise PermissionError("Access is denied. (os error 5)")
        if self.dead & set(ids):
            time.sleep(0.02)
            raise TimeoutError("no answer")
        return [(self.values[i][name], 0) for i in ids]

    def read_register_with_error(self, number, name, retries=0):
        return self.sync_read_register_with_error([number], name)[0]

    def write_register_with_error(self, number, name, value, retries=0):
        assert REGISTERS.register(name), name
        self.writes.append((number, name, value))
        motor = self.values[number]
        if name == "homing_offset":
            motor["present_position"] += motor["homing_offset"] - value
        motor[name] = value
        return 0

    def sync_write_register(self, ids, name, values, retries=0):
        for number, value in zip(ids, values):
            self.write_register_with_error(number, name, value)

    def set_torque(self, ids, on, retries=0):
        for number in ids:
            self.write_register_with_error(number, "torque_enable", int(on))
        return {}

    def close(self):
        self.closed = True


SerialMotorsBus._open_bus = lambda self: BUSES[self.port].open()


def plug(role, **more):
    port = f"COM{next(NUMBERS)}"
    BUSES[port] = bus = Bus(CALIBRATION[role], **more)
    return port, bus


class Capture:                      # not a child of cv2.VideoCapture: such children break the memory of Python
    """Stands in for the capture of OpenCV: a counter 30 times per second. Pulled out, it repeats its last picture once per second and says that all is well."""
    pulled = False
    opened = []

    def __init__(self, index, backend):
        self._settings, self._number, self._open, self._next = {}, 0, True, time.perf_counter()
        self._index = index
        Capture.opened.append((index, int(backend)))

    def isOpened(self):
        return self._open

    def set(self, name, value):
        self._settings[name] = value
        return True

    def get(self, name):
        return self._settings.get(name, 0)

    def read(self):
        self._next = max(self._next + (1.0 if self.pulled else 1 / 30), time.perf_counter() - 0.1)      # a camera keeps its own time, however long the last picture was looked at
        time.sleep(max(0.0, self._next - time.perf_counter()))
        self._number += not self.pulled
        return True, self.picture()

    def picture(self):
        picture = np.zeros((480, 640, 3), np.uint8)
        picture[:, :, 0], picture[:, :, 2] = 200, self._number % 256       # blue is constant, red counts
        return picture

    def release(self):
        self._open = False


# The arm of a whole program

PORTS = {"leader": "COM201", "follower": "COM202"}
CAMERAS = {name: rf"\\?\usb#vid_1e45&pid_8022&mi_00#pretended-{name}#global" for name in ("front", "gripper")}


class World:
    """What people do, and what the motors remember."""

    def __init__(self, work, calibration):
        self.work, self.hands, self._read_at = work, {}, -1.0
        self.arms = {role: Turning(self, role, calibration[role]) for role in PORTS}
        try:
            for role, saved in json.loads((work / "motors.json").read_text()).items():
                self.arms[role].load(saved)
        except OSError:
            pass
        self._saved_at = 0.0

    def look(self):
        now = time.perf_counter()
        if now - self._read_at > 0.03:
            self._read_at = now
            try:
                self.hands = json.loads((self.work / "hands.json").read_text())
            except (OSError, ValueError):
                pass
        return self.hands

    def out(self, name):
        return name in self.look().get("out", ())

    def save(self, now, at_once=False):
        if not at_once and now - self._saved_at < 0.1:
            return
        self._saved_at, part = now, self.work / "motors.part"
        try:
            part.write_text(json.dumps({role: arm.state() for role, arm in self.arms.items()}))
            os.replace(part, self.work / "motors.json")
        except OSError:
            pass                          # the test reads it just now


class Turning(Bus):
    """Motors that really turn: after their goal when they have power, otherwise after the hand of a person."""

    def __init__(self, world, role, calibration):
        super().__init__(calibration, volts=49 if role == "leader" else 119)
        self.world, self.role, self.december = world, role, [calibration[name] for name in JOINTS]
        self.place = [self.where(i, angle) for i, angle in enumerate([0, -90, 90, 60, 0, 20])]      # steps on the motor itself, whatever its calibration says
        self.squeezed = None
        self.at, self.notes = time.perf_counter(), {"jump": 0.0, "released": 0, "fastest": 0.0, "fallen": 0}

    def where(self, i, value):
        """Place of an angle (or of a percent of the gripper) that the calibration of December gives it."""
        motor = self.december[i]
        low, high = motor["range_min"], motor["range_max"]
        return motor["homing_offset"] + (low + (high - low) * value / 100 if i == 5 else (low + high) / 2 + value * STEPS)

    def state(self):
        return {"values": self.values, "place": self.place, "notes": self.notes, "angles": [round((p - self.where(i, 0)) / (STEPS if i < 5 else (self.where(5, 100) - self.where(5, 0)) / 100), 2) for i, p in enumerate(self.place)]}

    def load(self, saved):
        self.values, self.place, self.notes = {int(number): values for number, values in saved["values"].items()}, saved["place"], saved["notes"]

    def turn(self):
        now, hands = time.perf_counter(), self.world.look()
        seconds, self.at = min(now - self.at, 0.2), now
        dead, before, hand = self.role in hands.get("dead", ()), list(self.place), hands.get(self.role)
        if dead and not self.dead:                       # the motors forget everything in their working memory, and the arm sinks
            self.notes["fallen"] += 1
            for i, motor in enumerate(self.values.values()):
                motor.update(torque_enable=0, goal_position=0)
            self.place[1] -= 12 * STEPS
        self.dead, self.gone = set(range(1, 7)) if dead else set(), self.world.out(self.role)
        for i, motor in enumerate(self.values.values()):
            if motor["torque_enable"]:
                goal = motor["goal_position"] + motor["homing_offset"] + SAG.get(i + 1, 0)
                if i == 5:
                    held = "tube" in hands and goal < self.where(5, hands["tube"] - 3)
                    self.squeezed = (self.squeezed or now) if held else None
                    motor["status"] = 32 if held and now - self.squeezed > SQUEEZE else 0
                    goal = self.where(5, hands["tube"]) if held else goal
                if hands.get("held") != JOINTS[i]:
                    self.place[i] += (goal - self.place[i]) * (1 - math.exp(-seconds / LAG))
            elif hand is not None:
                self.place[i] += max(-HAND * STEPS * seconds, min(HAND * STEPS * seconds, self.hand(i, hand, now) - self.place[i]))
            motor["present_position"] = round(self.place[i] - motor["homing_offset"]) % 4096
        if seconds > 0.005 and self.values[1]["torque_enable"]:
            self.notes["fastest"] = max(self.notes["fastest"], *(abs(a - b) / STEPS / seconds for a, b in zip(self.place[:5], before)))
        self.world.save(now)

    def hand(self, i, hand, now):
        motor = self.december[i]
        if hand == "sweep":                              # every joint from end to end, the wrist turns only a little
            share = 0.5 + 0.5 * math.sin(now * 2 * math.pi / 5 + i) * (0.1 if i == 4 else 1)
            return motor["homing_offset"] + motor["range_min"] + (motor["range_max"] - motor["range_min"]) * share
        if hand == "wave":                               # like a person who works with the leader. "size": 3 is as fast as the 30 episodes
            return self.where(i, [20, -40, 50, 40, 10, 40][i] + 10 * self.world.hands.get("size", 1) * math.sin(now * (1.3 + 0.17 * i)))
        return self.where(i, hand[i])

    def open(self):
        self.turn()
        return super().open()

    def sync_read_register_with_error(self, ids, name, retries=0):
        self.turn()
        return super().sync_read_register_with_error(ids, name, retries)

    def write_register_with_error(self, number, name, value, retries=0):
        self.turn()
        motor = self.values[number]
        if self.dead or self.gone:
            raise TimeoutError("no answer")
        if name == "torque_enable" and value and not motor["torque_enable"]:
            self.notes["jump"] = max(self.notes["jump"], abs(motor["goal_position"] - motor["present_position"]) / STEPS)
        if name == "torque_enable" and motor["torque_enable"] and not value:
            self.notes["released"] += 1
        super().write_register_with_error(number, name, value)
        motor["present_position"] = round(self.place[number - 1] - motor["homing_offset"]) % 4096
        if name != "goal_position":
            self.world.save(time.perf_counter(), at_once=True)
        self.writes.clear()
        return 0


def install(work):
    """Only for the process of the arm. STUDIO_NO_DEVICES stays set, so without this nothing at all is found."""
    from bench import CALIBRATION
    world = World(work, CALIBRATION)
    BUSES.update({PORTS[role]: arm for role, arm in world.arms.items()})
    pictures = [scene(name)[:, :, ::-1].copy() for name in ("front", "gripper")]

    class Film(Capture):
        @property
        def pulled(self):
            return world.out(list(CAMERAS)[self._index])

        def picture(self):
            return cv2.add(pictures[self._index], (self._number % 7, 0, 0, 0))

    cv2.VideoCapture = Film
    devices.RealDevices.ports = lambda self: {f"pretended {role}": port for role, port in PORTS.items() if not world.out(role)}
    devices.RealDevices.cameras = lambda self: {path for name, path in CAMERAS.items() if not world.out(name)}
    devices._camera_order = lambda: list(CAMERAS.values())
