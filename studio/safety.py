"""The only part of the program that decides where the arm goes.

It knows nothing about ports, windows or clocks: time and measurements come in, one small step comes out.
Angles are in degrees, the gripper in percent.
"""
import math
from dataclasses import dataclass, field

JOINTS = ("shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll", "gripper")

LONGEST_STEP = 2 / 30   # s: a late cycle must not become a long jump
LEAD = 0.3              # s: a blocked arm is not pushed further than it moves in this time (measured lag: 0.13 s)
SMALLEST_LEAD = (3.0,) * 5 + (20.0,)     # ° and %: in the 30 episodes an arm that stood for a second was up to 1.0° away from its goal, and the gripper squeezed the tube with up to 19 %
ZONE_SPARE = 3.0        # mm: the gripper may be this far outside its zone, because the places on the table are not known better
SETTLE = 0.5            # s: the arm still counts as moving after its goal was reached
STUCK = 2.0             # s without progress towards the goal: something is in the way

# How long something may be silent while the arm moves, in seconds.
WINDOW_SILENT = 1.5
PROGRAM_SILENT = 0.5
ARM_SILENT = 0.2        # six cycles
CAMERA_SILENT = 1.0     # in the 30 episodes no camera repeated more than one picture in a row
GOAL_SILENT = 0.3

OVERLOAD = 32           # the bit in the status of a motor that has pushed too hard for too long and pushes less now
HEAT_MARGIN = 10        # °C below the point where a motor switches itself off and the arm would fall
USUAL = {"leader": (4.5, 5.5), "follower": (10.8, 13.2)}      # 10 % around the 5 V and 12 V supplies, measured at rest: 4.9 and 11.9
VOLTS = USUAL | {"follower": (10.0, 13.2)}                    # here the arm stops. Under load single motors showed 10.6; the makers allow 4 V (Seeed) or 6 V (Waveshare)
SURE = 3                # readings in a row outside the limits. One alone was wrong: 82 °C, a second later less than 60


class Refused(Exception):
    """Somebody asked for something that must not happen now. The window shows the text of the code."""

    def __init__(self, code, **params):
        super().__init__(code)
        self.code = code
        self.answer = {"refused": code} | ({"params": params} if params else {})


@dataclass(frozen=True)
class Reason:
    code: str
    params: dict = field(default_factory=dict)


@dataclass
class Facts:
    """What the rules look at in every cycle. Ages are seconds since the last good sign."""
    window: str = "ok"          # ok, closed, frozen
    program_age: float = 0.0
    arm_age: float = 0.0
    camera_ages: dict = field(default_factory=dict)
    volts: list = field(default_factory=list)
    volt_limits: tuple = (0.0, 99.0)
    heat: list = field(default_factory=list)
    heat_limits: list = field(default_factory=list)
    alarms: list = field(default_factory=list)
    odd: int = SURE             # so many readings in a row had a voltage or a temperature outside the limits


def outside(health, volts, heat_limits):
    """This reading of the motors has a voltage or a temperature outside the limits."""
    return any(not volts[0] <= v <= volts[1] for v in health["volts"]) or any(heat >= limit - HEAT_MARGIN for heat, limit in zip(health["heat"], heat_limits))


def eased(joint, alarm):
    """The gripper holds a thing and squeezes it less now. In all of the first 30 episodes it squeezed for 3 to 8 s, so this is its usual work."""
    return joint == "gripper" and alarm == OVERLOAD


def clamp(value, low, high):
    return max(low, min(high, value))


class Safety:
    def __init__(self, angles, top_speed):
        self.angles = [(float(lo), float(hi)) for lo, hi in angles]
        self.allowed = list(self.angles)
        self.top_speed = [float(v) for v in top_speed]
        self.power = False
        self.source = None       # who leads the arm now
        self.stopped = None      # Reason
        self.command = None      # the goal the motors have
        self._speed = 0.0
        self._streams = False
        self._wanted = None
        self._wanted_at = self._stepped_at = self._seen_at = 0.0
        self._arrived_at = None
        self.zone = None         # angles -> (mm outside the work zone or below the table, side), for a movement to a point
        self._guarded, self._crossed = False, None
        self._advanced_at = 0.0  # the last time the goal of the motors came closer to the wanted one

    @property
    def goal(self):
        return self._wanted if self.source else self.command

    def narrow(self, allowed):
        """A person may make the limits of the calibration narrower, never wider."""
        inside = [(max(lo, float(a)), min(hi, float(b))) for (lo, hi), (a, b) in zip(self.angles, allowed, strict=True)]
        if not all(lo < hi and math.isfinite(a) and math.isfinite(b) for (lo, hi), (a, b) in zip(inside, allowed)):
            raise ValueError("a limit from must be below its limit to")
        self.allowed = inside
        if self.source:
            self._wanted = [clamp(v, lo, hi) for v, (lo, hi) in zip(self._wanted, inside)]

    def switch_on(self, position):
        """The present position becomes the goal first, so the arm does not jerk."""
        if position is None:
            raise Refused("no_position")
        self.power, self.source, self.stopped, self.command = True, None, None, list(position)

    def switch_off(self):
        self.power, self.source, self.stopped, self.command = False, None, None, None

    def lead(self, source, speed, now, streams=False, guarded=False):
        """Gives the arm to one source. A source that streams must send a new goal all the time. guarded: the gripper may not leave the work zone."""
        if not self.power:
            raise Refused("motors_off")
        if self.stopped:
            raise Refused("stopped")
        self.source, self._speed, self._streams = source, float(speed), streams
        self._guarded, self._crossed = guarded and self.zone is not None, None
        self._wanted, self._wanted_at, self._arrived_at, self._advanced_at = list(self.command), now, None, now

    def want(self, source, goal, now):
        if source != self.source or len(goal) != len(JOINTS) or not all(math.isfinite(v) for v in goal):
            return False
        wanted = [clamp(float(v), lo, hi) for v, (lo, hi) in zip(goal, self.allowed)]
        if wanted != self._wanted:
            self._advanced_at = now
        self._wanted, self._wanted_at = wanted, now
        return True

    def finish(self):
        self.source = None

    def stop(self, reason, position):
        """Stands still where the arm really is and holds the pose until resume()."""
        if not self.power or self.stopped:
            return False
        self.source, self.stopped = None, reason
        if position is not None:
            self.command = list(position)
        return True

    def resume(self, position):
        """Holds the pose the arm has now. The interrupted movement does not go on by itself."""
        self.stopped, self.command = None, list(position)

    def step(self, now, position):
        """The next goal for the motors, or None when nothing may be sent."""
        seconds = clamp(now - self._stepped_at, 0.0, LONGEST_STEP)
        self._stepped_at = now
        if not self.power or position is None:
            return None
        if now - self._seen_at > ARM_SILENT and not self.source:
            self.command = list(position)      # the arm was out of reach and may have been moved meanwhile
        self._seen_at = now
        if self.source:
            command = [self._next(i, position[i], seconds) for i in range(len(JOINTS))]
            if self._guarded and self._leaves_zone(command):
                return self.command
            if command != self.command:
                self.command, self._advanced_at = command, now
            self._settle(now)
        return self.command

    def _leaves_zone(self, command):
        """An arm that stands outside may come in, but never goes further out."""
        away, side = self.zone(command)
        if away > ZONE_SPARE and away > self.zone(self.command)[0] + 0.01:
            self._crossed = side
        return self._crossed is not None

    def _next(self, i, position, seconds):
        speed = min(self._speed, self.top_speed[i])
        before = self.command[i]
        after = before + clamp(self._wanted[i] - before, -speed * seconds, speed * seconds)
        lead = max(SMALLEST_LEAD[i], speed * LEAD)
        blocked = abs(after - position) > lead and abs(after - position) > abs(before - position)
        return before if blocked else after

    def _settle(self, now):
        if self._streams:
            return
        if self.command != self._wanted:
            self._arrived_at = None
            if now - self._advanced_at > STUCK and not self._blocked(now):
                self.source = None       # only the gripper is left: it holds something and goes on squeezing it
        elif self._arrived_at is None:
            self._arrived_at = now
        elif now - self._arrived_at > SETTLE:
            self.source = None

    def _blocked(self, now):
        """The joint that does not come closer to its goal. The gripper may hold something, so it is not looked at."""
        if self._streams or now - self._advanced_at <= STUCK:
            return None
        distance, i = max((abs(w - c), i) for i, (w, c) in enumerate(zip(self._wanted[:5], self.command)))
        return JOINTS[i] if distance > 0 else None

    def watch(self, now, facts):
        """The first broken rule while the arm moves, or None."""
        if not self.source:
            return None
        if facts.window != "ok":
            return Reason(f"window_{facts.window}")
        if facts.program_age > PROGRAM_SILENT:
            return Reason("program_silent")
        if facts.arm_age > ARM_SILENT:
            return Reason("arm_silent")
        if self._crossed:
            return Reason("zone", {"side": self._crossed})
        for camera, age in facts.camera_ages.items():
            if age > CAMERA_SILENT:
                return Reason("camera_silent", {"device": camera})
        if self._streams and now - self._wanted_at > GOAL_SILENT:
            return Reason("late")
        for volts in facts.volts if facts.odd >= SURE else []:
            if not facts.volt_limits[0] <= volts <= facts.volt_limits[1]:
                return Reason("voltage", {"volts": round(volts, 1)})
        for joint, heat, limit in zip(JOINTS, facts.heat, facts.heat_limits) if facts.odd >= SURE else []:
            if heat >= limit - HEAT_MARGIN:
                return Reason("hot", {"joint": joint, "heat": heat})
        for joint, alarm in zip(JOINTS, facts.alarms):
            if alarm and not eased(joint, alarm):
                return Reason("alarm", {"joint": joint})
        blocked = self._blocked(now)
        return Reason("blocked", {"joint": blocked}) if blocked else None
