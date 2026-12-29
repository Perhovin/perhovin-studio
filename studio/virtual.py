"""A leader, a follower and two cameras that exist only in memory.

The rest of the program cannot tell them from the real ones. They also break in the way the real ones did
when their cables were pulled out on 27 December 2026.
"""
import math
import threading
import time

import numpy as np

from .devices import Busy, Unplugged
from .episodes import CAMERAS, Pictures
from .guides import RATE
from .safety import JOINTS, clamp

LAG = 4 / 30      # s: the follower of the first recordings was four frames behind
HAND_SPEED = 60   # °/s of the invisible hand on its way to the first pose of an episode
PORTS = {"leader": "COM14", "follower": "COM15"}
SERIALS = {role: f"virtual {role}" for role in PORTS}
PATHS = {camera: f"virtual {camera}" for camera in CAMERAS}

# What each fault takes away. "late" is a fault of the one who leads the arm, not of a device.
FAULTS = {
    "follower_cable": {"follower"}, "leader_cable": {"leader"}, "hub": {"leader", "follower", "front"}, "camera_cable": {"front"},
    "power": set(), "chain": set(), "port_busy": set(), "camera_frozen": set(), "voltage": set(), "hot": set(), "alarm": set(), "late": set(),
}


class VirtualDevices:
    kind = "virtual"

    def __init__(self, calibration, rest, episodes=None, clock=time.perf_counter, simulation=None, painter=None):
        """Without a simulation the follower just goes to its goal, and the cameras give the recorded pictures."""
        self.calibration, self.episodes, self.clock = calibration, episodes, clock
        self.simulation, self.painter = simulation, painter
        self.shows = None              # gives the commands of a whole attempt when there are no episodes to repeat
        self.lent = None               # (real devices, serial number): the leader of the user leads the virtual follower
        self.loading = None            # thread that reads the episodes
        self.faults = set()
        self.angles = {role: list(rest) for role in PORTS}
        self.goal = list(rest)
        self.torque = {role: 0 for role in PORTS}
        self.registers = {role: {name: dict(motor) for name, motor in calibration[role].items()} for role in PORTS}
        self.swept = {}                # role: when an invisible hand began to move its joints from end to end
        self.hand = False              # the invisible hand moves the leader: as in the recorded episodes, one after another, or as self.shows says
        self._played, self._action, self._row, self._hand_at = -1, None, None, clock()
        self._once = self._waits = False
        self.shown, self.showing = (0, 0.0), None      # episode and second whose pictures the cameras give, and another recording than self.episodes
        self._moved_at = clock()

    def pulled(self, device):
        return any(device in FAULTS[name] for name in self.faults)

    def ports(self):
        found = {SERIALS[role]: port for role, port in PORTS.items() if not self.pulled(role)}
        if self.lent:
            devices, serial = self.lent
            found.pop(SERIALS["leader"], None)
            found |= {number: port for number, port in devices.ports().items() if number == serial}
        return found

    def cameras(self):
        return {PATHS[camera] for camera in CAMERAS if not self.pulled(camera)}

    def open_motors(self, port, calibration):
        if self.lent and port in [port for number, port in self.lent[0].ports().items() if number == self.lent[1]]:
            return self.lent[0].open_motors(port, calibration)
        role = next(role for role, name in PORTS.items() if name == port)
        if role == "follower" and "port_busy" in self.faults:
            raise Busy("Access is denied. (os error 5)")
        return VirtualMotors(self, role)

    def open_camera(self, path):
        if self.loading:
            self.loading.join()
        return VirtualCamera(self, next(camera for camera, name in PATHS.items() if name == path))

    def move(self):
        now = self.clock()
        part = 1 - math.exp(-max(0.0, now - self._moved_at) / LAG)
        self._moved_at = now
        if "power" in self.faults:
            self.torque["follower"] = 0
        if not self.torque["follower"]:
            self.goal = list(self.angles["follower"])
        if self.simulation:
            self.angles["follower"] = self.simulation.run(now, self.goal, bool(self.torque["follower"]))
            return
        self.angles["follower"] = [q + (g - q) * part for q, g in zip(self.angles["follower"], self.goal)]

    def begin_episode(self):
        """The invisible hand shows the task once from the beginning and then waits."""
        self._action, self._once, self._waits = None, True, False
        if self.simulation:
            self.simulation.put_back()

    def move_leader(self):
        now = self.clock()
        seconds, self._hand_at = min(now - self._hand_at, 0.1), now
        if self.hand == "meet" and not self.lent:           # it brings the leader to the follower, then it shows an episode
            step = HAND_SPEED * seconds
            self.angles["leader"] = [a + clamp(b - a, -step, step) for a, b in zip(self.angles["leader"], self.goal)]
            if max(abs(a - b) for a, b in zip(self.angles["leader"], self.goal)) < 0.5:
                self.hand, self._action, self._waits, self._once = True, None, False, True
            return
        if not self.hand or not (self.episodes or self.shows) or self.lent:
            self._once = self._waits = False
            return
        if self._waits:
            return
        if self._action is None:
            if self.episodes:
                self._played = (self._played + 1) % len(self.episodes)
            self._action, self._row = self.episodes.signals(self._played)[0] if self.episodes else self.shows(), None
        if self._row is None:
            step, first = HAND_SPEED * seconds, self._action[0]
            self.angles["leader"] = [a + clamp(b - a, -step, step) for a, b in zip(self.angles["leader"], first)]
            if max(abs(a - b) for a, b in zip(self.angles["leader"], first)) < 0.01:
                self._row = 0.0
                if self.shows and not self.episodes and self.simulation:
                    self.simulation.put_back()                  # like a person before the next attempt
            return
        self._row += seconds * RATE
        if self._row >= len(self._action):
            self._action, self._waits = None, self._once
            return
        self.angles["leader"] = list(self._action[int(self._row)])
        if self.episodes:
            self.shown, self.showing = (self._played, int(self._row) / RATE), None


class VirtualMotors:
    def __init__(self, world, role):
        self._world, self._role = world, role
        self._open = True

    def _ask(self):
        faults, name = self._world.faults, "Failed to sync read 'Present_Position' from motor IDs [1, 2, 3, 4, 5, 6] after 1 tries."
        if not self._open or self._world.pulled(self._role):
            self._open = False         # like Windows: the old connection never works again
            raise Unplugged(f"{name} Access is denied.")
        if self._role == "follower" and faults & {"power", "chain"}:
            self._world.move()
            raise ConnectionError(f"{name} No answer in time.")

    def positions(self):
        self._ask()
        self._world.move() if self._role == "follower" else self._world.move_leader()
        return list(self._world.angles[self._role])

    def health(self):
        self._ask()
        faults = self._world.faults if self._role == "follower" else set()
        volts = 4.9 if self._role == "leader" else 9.4 if "voltage" in faults else 11.9
        heat, alarms = [25 if self._role == "leader" else 30] * 6, [0] * 6
        if "hot" in faults:
            heat[2] = 61
        if "alarm" in faults:
            alarms[1] = 32
        return {"volts": [volts] * 6, "heat": heat, "alarms": alarms, "torque": [self._world.torque[self._role]] * 6}

    def heat_limits(self):
        return [70] * 6

    def calibration(self):
        self._ask()
        return {name: dict(motor) for name, motor in self._world.registers[self._role].items()}

    def raw(self):
        self._ask()
        begun = self._world.swept.get(self._role)
        part = math.sin(self._world.clock() - begun) if begun is not None else 0.0
        return [round(2047 + part * (m["range_max"] - m["range_min"]) / 2) for m in self._world.calibration[self._role].values()]

    def set_middle(self):
        self._ask()
        self._world.swept[self._role] = self._world.clock()
        for name, motor in self._world.calibration[self._role].items():
            middle = (motor["range_min"] + motor["range_max"]) // 2
            self._world.registers[self._role][name] |= {"homing_offset": middle + motor["homing_offset"] - 2047, "range_min": 0, "range_max": 4095}

    def apply(self, calibration):
        self._ask()
        self._world.swept.pop(self._role, None)
        self._world.registers[self._role] = {name: dict(motor) for name, motor in calibration.items()}

    def hold(self):
        self._ask()
        self._world.move()
        self._world.goal, self._world.torque["follower"] = list(self._world.angles["follower"]), 1       # the leader is never held

    def release(self):
        self._ask()
        self._world.torque[self._role] = 0

    def silent(self):
        if self._role != "follower" or not self._world.faults & {"power", "chain"}:
            return []
        return list(JOINTS) if "power" in self._world.faults else list(JOINTS[3:])

    def write(self, goal):
        self._ask()
        self._world.move()
        self._world.goal = list(goal)

    def close(self):
        self._open = False


class VirtualCamera:
    """Gives the pictures of the simulation or the recorded ones, 30 per second."""

    def __init__(self, world, name):
        self._world, self._name = world, name
        self._videos, self._last, self._flicker, self._seen = {}, None, 0, 0
        self._next_at = time.perf_counter()
        self._pause = threading.Event()

    def read(self):
        if self._last is not None and self._world.pulled(self._name):
            self._pause.wait(1.0)      # an unplugged camera repeats its last picture once per second
            return self._last
        if self._world.painter and not self._world.painter.failed:
            return self._drawn(self._world.painter)
        self._next_at = max(self._next_at + 1 / 30, time.perf_counter() - 0.2)      # after a short delay it catches up
        time.sleep(max(0.0, self._next_at - time.perf_counter()))
        if self._last is None or not (self._name == "front" and "camera_frozen" in self._world.faults):
            self._last = self._picture()
        return self._last

    def _drawn(self, painter):
        feed = painter.feeds[self._name]
        with painter.new:
            painter.new.wait_for(lambda: feed.number != self._seen or painter.failed, 1.0)
        if self._last is None or not (self._name == "front" and "camera_frozen" in self._world.faults):
            self._seen, self._last = feed.number, feed.picture if feed.picture is not None else self._picture()
        else:
            self._pause.wait(1 / 30)
        return self._last

    def _picture(self):
        episodes, (episode, second) = self._world.showing or self._world.episodes, self._world.shown
        if episodes is None:
            picture = np.full((480, 640, 3), 90, np.uint8)
        else:
            file, start = episodes.video(episode, self._name)
            if file not in self._videos:
                self._videos[file] = Pictures(file)
            picture = self._videos[file].at(start + second).copy()
        self._flicker ^= 1
        picture[0, 0, 0] = picture[0, 0, 0] & 254 | self._flicker   # a living camera never gives two equal pictures
        return picture

    def close(self):
        self._pause.set()
        for video in self._videos.values():
            video.close()
