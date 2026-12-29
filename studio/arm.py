"""Watches one set of devices, real or virtual: finds them, reads them and says in codes what is wrong.

All motors are read from the one thread that calls tick(). Each camera has a thread of its own.
"""
import logging
import statistics
import threading
import time
from dataclasses import dataclass, field

from .checks import SAME_VIEW, SWAPPED, likeness
from .arm_feed import Feed
from .calibrating import Calibrating
from .devices import Busy, Moved, Unplugged
from .episodes import CAMERAS
from .safety import HEAT_MARGIN, JOINTS, OVERLOAD, SURE, USUAL, VOLTS, eased, outside

ARMS = ("leader", "follower")

ALARMS = {1: "voltage", 2: "sensor", 4: "heat", 8: "current", OVERLOAD: "overload"}
FROZEN = 1.0          # s without a new picture
REOPEN = 4.0          # s without a new picture, then the camera is opened again
TOGETHER = 2.5        # s: devices that disappear this close to each other hang on one hub
COMING_BACK = 6.0     # s: the devices of a hub return one by one
PORT_LINGERS = 5.0    # s: Windows may still list the port of a cable that is already out
HEALTH = {"voltage", "leader_gets_12v", "hot", "alarm", "alarm_voltage", "gripper_eased", "calibration_differs"}      # problems of a device that answers


@dataclass(frozen=True)
class Problem:
    id: str
    code: str
    params: dict = field(default_factory=dict, hash=False)
    details: str = ""

    @property
    def devices(self):
        one = self.params.get("device")
        return self.params.get("devices") or ([one] if one else [])


class Presence(threading.Thread):
    """Asks Windows twice a second which ports and cameras are plugged in."""

    def __init__(self, devices):
        super().__init__(daemon=True, name="presence")
        self._devices, self._closing = devices, threading.Event()
        self.ports, self.cameras = {}, set()
        self.look()

    def look(self):
        try:
            self.ports, self.cameras = self._devices.ports(), self._devices.cameras()
        except OSError:
            logging.exception("could not list the devices")

    def run(self):
        while not self._closing.wait(0.5):
            self.look()

    def close(self):
        self._closing.set()


class CameraLink(threading.Thread):
    def __init__(self, path, devices, presence, clock):
        super().__init__(daemon=True, name=f"camera {path[-60:]}")
        self.path, self.feed, self.details = path, Feed(), ""
        self.opened = 0
        self._devices, self._presence, self._clock = devices, presence, clock
        self._state, self._closing = "opening", threading.Event()

    @property
    def present(self):
        return self.path in self._presence.cameras

    @property
    def state(self):
        return self._state if self.present else "cable"

    def run(self):
        while not self._closing.is_set():
            if not self.present:
                self._state = "opening"
                self._closing.wait(0.1)
                continue
            try:
                camera = self._devices.open_camera(self.path)
            except Exception as error:   # busy, or pulled out while opening
                self.details, self._state = f"{type(error).__name__}: {error}", "busy"
                self._closing.wait(1.0)
                continue
            self.opened += 1
            self._watch(camera)
            try:
                camera.close()
            except Exception as error:
                logging.warning("camera did not close: %s", error)

    def _watch(self, camera):
        since = self._clock()
        self.feed.restart()
        while self.present and not self._closing.is_set():
            try:
                new = self.feed.put(camera.read(), self._clock())
            except Moved:
                self._state = "opening"
                return
            except Exception as error:
                self.details, new = f"{type(error).__name__}: {error}", False
                self._closing.wait(0.05)
            quiet = self._clock() - max(self.feed.at or 0.0, since)
            if new:
                self._state = "ok"
            elif quiet > FROZEN:
                self._state = "frozen"
            if quiet > REOPEN:
                return

    def close(self):
        self._closing.set()


class ArmLink:
    TRIES = 3             # one lost answer is not a failure yet

    def __init__(self, role, devices, calibration, serial):
        self.role, self.serial, self.port, self.state, self.details = role, serial, None, "never", ""
        self.position = self.read_at = self.health = None
        self.heat_limits, self.differs, self.silent = [], [], []
        self.lost_at, self.glitches = None, 0
        self.odd, self.dip, self._strange = 0, None, []            # readings in a row outside the limits; the last strange readings, for the journal
        self.calibrating = None
        self._devices, self._calibration = devices, calibration
        self._motors, self._bad, self._next_try, self._health_at, self._asked_at = None, 0, 0.0, -9.0, -9.0

    def tick(self, now, ports):
        if self.serial not in ports:
            return self._drop("cable" if self.state != "never" else "never", now)
        self.port = ports[self.serial]
        if now < self._next_try or (self._motors is None and not self._open(now)):
            return
        try:
            if self.calibrating:
                self.calibrating.look(self._motors.raw())
            position = None if self.calibrating else self._motors.positions()
            if self._bad or now - self._health_at >= 1.0 or 0 < len(self._strange) < SURE or 0 < self.odd < SURE:       # after a lost answer the motors may have started anew, without torque
                self._feel(now)
            if self.state != "ok":
                self.heat_limits, self.differs = self._motors.heat_limits(), self._compare()
        except Unplugged as error:
            self.details, self.glitches = str(error), self.glitches + 1
            self._drop("cable", now)
            self._next_try = now + 0.5
            return
        except (ConnectionError, RuntimeError) as error:
            return self._failed(error, now)
        self.position, self.read_at, self._bad, self.state, self.silent = position, now, 0, "ok", []

    def _feel(self, now):
        """Voltage, heat and alarms, once a second. A strange reading is read again in the next cycles."""
        self.health, self._health_at = self._motors.health(), now
        self.odd = self.odd + 1 if outside(self.health, VOLTS[self.role], self.heat_limits) else 0
        strange = outside(self.health, USUAL[self.role], self.heat_limits)
        if strange:
            self._strange.append(self.health)
        if self._strange and (not strange or len(self._strange) >= SURE):
            logging.warning("%s, strange readings: %s", self.role, [(one["volts"], one["heat"]) for one in self._strange])
            self.dip, self._strange = self._strange, []

    def write(self, goal):
        self._motors.write(goal)

    @property
    def held(self):
        """Some motor holds its place."""
        return bool(self.health and any(self.health["torque"]))

    def hold(self):
        self._motors.hold()
        self.position, self.health = self._motors.positions(), self._motors.health()

    def release(self):
        self._motors.release()
        self.health = self._motors.health()

    def begin_calibration(self):
        self.calibrating, self.position = Calibrating(self._motors.calibration(), self._calibration), None

    def set_middle(self):
        self._motors.set_middle()
        self.calibrating.middle_set(self._motors.calibration())

    def apply(self, calibration=None):
        """Writes a calibration into the motors, without an argument the one of the file."""
        self._motors.apply(calibration or self._calibration)
        self.calibrating, self.differs = None, self._compare()

    def compare_calibration(self):
        if self.state == "ok":
            self.differs = self._compare()

    def _compare(self):
        found = self._motors.calibration()
        return [name for name in JOINTS if not same_calibration(found[name], self._calibration[name])]

    def _open(self, now):
        try:
            self._motors = self._devices.open_motors(self.port, self._calibration)
            return True
        except Busy as error:
            if self.state != "cable" or now - self.lost_at > PORT_LINGERS:
                self.state, self.details = "busy", str(error)
        except Exception as error:
            if self.state != "cable" or now - self.lost_at > PORT_LINGERS:
                self.state, self.details = "error", f"{type(error).__name__}: {error}"
        self._next_try = now + 1.0
        return False

    def _failed(self, error, now):
        self.details, self._bad, self.glitches = f"{type(error).__name__}: {error}", self._bad + 1, self.glitches + 1
        if self.serial not in self._devices.ports():
            return self._drop("cable", now)
        if self._bad < self.TRIES:
            return
        self._forget()
        self._next_try = now + 0.5
        if now - self._asked_at > 2.0 or self.state == "ok":
            self._asked_at, self.silent = now, self._motors.silent()
        self.state = "error" if not self.silent else "power" if len(self.silent) == len(JOINTS) else "chain"

    def _drop(self, state, now):
        if self._motors is not None:
            try:
                self._motors.close()
            except Exception as error:
                logging.warning("port did not close: %s", error)
        if state == "cable" and self.state != "cable":
            self.lost_at = now
        self._forget()
        self._motors, self.state, self._bad, self._next_try, self.calibrating = None, state, 0, 0.0, None

    def _forget(self):
        """Old numbers must not look like measured ones."""
        self.position = self.health = None
        self._health_at = -9.0

    def close(self):
        self._drop(self.state, 0.0)


def same_calibration(a, b):
    return all(a[key] == b[key] for key in ("homing_offset", "range_min", "range_max"))


class Arm:
    def __init__(self, devices, calibration, known, reference=None, clock=time.perf_counter):
        """known: serial numbers of the arms and Windows names of the cameras from the last time."""
        self.devices, self.calibration, self.reference = devices, calibration, reference
        self.presence = Presence(devices)
        self.links = {role: ArmLink(role, devices, calibration[role], known.get(role)) for role in ARMS}
        self.camera_of = {role: known.get(role) for role in CAMERAS}
        self.camera_links = {}
        self.learned = {}               # what the program should remember for the next start
        self._clock, self._asked, self._lost, self._compared = clock, {}, {}, None
        self._hub, self._hub_at, self._busy_ports = [], 0.0, {}
        self.presence.start()

    @property
    def leader(self):
        return self.links["leader"]

    @property
    def follower(self):
        return self.links["follower"]

    def camera(self, role):
        return self.camera_links.get(self.camera_of[role])

    def camera_state(self, role):
        link = self.camera(role)
        if link:
            return link.state
        return "opening" if self._free_cameras() else "never"

    def _free_cameras(self):
        """Cameras that are plugged in but not recognised yet."""
        return [link for path, link in self.camera_links.items() if path in self.presence.cameras and path not in self.camera_of.values()]

    def tick(self, now):
        ports = self.presence.ports
        self._find_arms(now, ports)
        for link in self.links.values():
            link.tick(now, ports)
        self._find_cameras()
        for role in CAMERAS:
            if self.camera_state(role) != "cable":
                self._lost.pop(role, None)
            else:
                self._lost.setdefault(role, now)

    def write(self, goal):
        self.follower.write(goal)

    def _find_arms(self, now, ports):
        """A board with an unknown number is recognised by the calibration inside its motors."""
        homeless = [link for link in self.links.values() if link.serial not in ports]
        self._busy_ports = {serial: port for serial, port in self._busy_ports.items() if serial in ports and homeless}
        for serial, port in ports.items():
            if not homeless or serial in [link.serial for link in self.links.values()] or now < self._asked.get(serial, 0.0):
                continue
            self._asked[serial] = now + 5.0
            try:
                role = self._recognise(port)
            except Busy:
                self._asked[serial], self._busy_ports[serial] = now + 1.0, port
                continue
            self._busy_ports.pop(serial, None)
            link = next((link for link in homeless if link.role == role), None)
            if link:
                link.serial = self.learned[role] = serial

    def _recognise(self, port):
        try:
            motors = self.devices.open_motors(port, self.calibration["follower"])
        except Busy:
            raise
        except Exception as error:
            logging.warning("%s: %s", port, error)
            return None
        try:
            found, volts = motors.calibration(), statistics.median(motors.health()["volts"])
        except (ConnectionError, RuntimeError) as error:
            logging.warning("%s: %s", port, error)
            return None
        finally:
            motors.close()
        same = {role: sum(same_calibration(found[name], self.calibration[role][name]) for name in JOINTS) for role in ARMS}
        best = max(same, key=same.get)
        return best if same[best] >= 4 else "leader" if volts < 8 else "follower"

    def _find_cameras(self):
        present = self.presence.cameras
        for path in present - self.camera_links.keys():
            self.camera_links[path] = link = CameraLink(path, self.devices, self.presence, self._clock)
            link.start()
        free = self._free_cameras()
        missing = [role for role in CAMERAS if self.camera_of[role] not in present]
        if free and missing and all(link.feed.picture is not None for link in free):
            free.sort(key=self._likeness, reverse=True)
            if len(missing) == 1:
                self._give(missing[0], free[0])
            elif len(free) > 1:
                self._give("front", free[0])
                self._give("gripper", free[-1])
            else:
                self._give("front" if self._likeness(free[0]) >= SAME_VIEW else "gripper", free[0])
        self._undo_swap()

    def _give(self, role, link):
        self.camera_of[role] = self.learned[role] = link.path

    def _likeness(self, link):
        return likeness(link.feed.picture, self.reference) if self.reference is not None else 0.0

    def _undo_swap(self):
        """Two plugs that changed places are recognised by the picture from above."""
        links = [self.camera(role) for role in CAMERAS]
        if self.reference is None or any(link is None or link.state != "ok" for link in links):
            return
        opened = [(link.path, link.opened) for link in links]
        if opened == self._compared:
            return
        front, gripper = (self._likeness(link) for link in links)
        if gripper - front > SWAPPED:
            self.swap_cameras()
        self._compared = [(self.camera(role).path, self.camera(role).opened) for role in CAMERAS]

    def swap_cameras(self):
        front, gripper = self.camera_of["front"], self.camera_of["gripper"]
        self.camera_of = {"front": gripper, "gripper": front}
        self.learned.update(self.camera_of)

    def problems(self, now, busy_program=None):
        found, never = [], []
        lost = {role: link.lost_at for role, link in self.links.items() if link.state == "cable"} | {
            role: self._lost[role] for role in CAMERAS if role in self._lost}
        hub = self._lost_hub(lost, now)
        if hub:
            found.append(Problem("hub", "hub", {"devices": hub}))
        for role, link in self.links.items():
            where = {"device": role, "port": link.port}
            if link.state == "never":
                never.append(role)
            elif link.state == "cable" and role not in hub:
                found.append(Problem(f"cable {role}", "cable", where, link.details))
            elif link.state == "busy":
                found.append(Problem(f"busy {role}", "port_busy" if busy_program else "port_busy_unknown", where | {"program": busy_program}, link.details))
            elif link.state == "power":
                found.append(Problem(f"power {role}", "power", where | {"supply": 5 if role == "leader" else 12}, link.details))
            elif link.state == "chain":
                first = JOINTS.index(link.silent[0]) + 1
                found.append(Problem(f"chain {role}", "chain" if first > 1 else "chain_unclear",
                                     where | {"motors": [JOINTS.index(name) + 1 for name in link.silent], "before": first - 1, "after": first}, link.details))
            elif link.state == "error":
                found.append(Problem(f"error {role}", "arm_error", where, link.details))
            elif link.health:
                found += self._health_problems(link)
                if link.differs and not link.calibrating:
                    found.append(Problem(f"calibration {role}", "calibration_differs", {"device": role, "joints": link.differs}))
        for role in CAMERAS:
            state, link = self.camera_state(role), self.camera(role)
            if state == "never":
                never.append(role)
            elif state == "cable" and role not in hub:
                found.append(Problem(f"cable {role}", "camera_cable", {"device": role}, link.details))
            elif state in ("busy", "frozen"):
                found.append(Problem(f"{state} {role}", f"camera_{state}", {"device": role}, link.details))
        for port in self._busy_ports.values():
            found.append(Problem(f"busy {port}", "port_busy" if busy_program else "port_busy_unknown", {"device": "arm", "port": port, "program": busy_program}))
        if never and not self._busy_ports:
            found.insert(0, Problem("never", "not_connected", {"devices": never}))
        return found

    def _lost_hub(self, lost, now):
        together = _together(lost)
        if together:
            self._hub, self._hub_at = together, now
        elif now - self._hub_at > COMING_BACK:
            self._hub = []
        return [role for role in self._hub if role in lost]

    @staticmethod
    def _health_problems(link):
        volts, (low, high) = statistics.median(link.health["volts"]), USUAL[link.role]
        if not low <= volts <= high:
            code = "leader_gets_12v" if link.role == "leader" and volts > 8 else "voltage"
            yield Problem(f"voltage {link.role}", code, {"device": link.role, "volts": volts, "low": low, "high": high})
        for name, heat, limit in zip(JOINTS, link.health["heat"], link.heat_limits):
            if heat >= limit - HEAT_MARGIN and link.odd >= SURE:
                yield Problem(f"hot {link.role} {name}", "hot", {"device": link.role, "joint": name, "heat": heat, "limit": limit})
        for name, alarm in zip(JOINTS, link.health["alarms"]):
            if link.role == "follower" and eased(name, alarm):
                yield Problem("eased", "gripper_eased", {"device": link.role})
            elif alarm:
                yield Problem(f"alarm {link.role} {name}", "alarm_voltage" if alarm == 1 else "alarm", {"device": link.role, "joint": name, "alarms": [ALARMS[bit] for bit in ALARMS if alarm & bit]},
                              f"Status = {alarm}")

    def close(self):
        self.presence.close()
        for link in [*self.links.values(), *self.camera_links.values()]:
            link.close()

    def wait_closed(self):
        """Gives the cameras back to Windows before the process ends."""
        for link in self.camera_links.values():
            link.join(3.0)


def _together(lost):
    """The devices that disappeared at the same time, if there are at least two."""
    times = sorted(lost.items(), key=lambda item: item[1])
    groups = [[role for role, at in times if start <= at <= start + TOGETHER] for _, start in times]
    largest = max(groups, key=len, default=[])
    return largest if len(largest) > 1 else []
