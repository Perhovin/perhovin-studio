"""Who tells the arm where to go: a recorded episode, the leader or a movement made of poses.

A guide only names the next goal. The safety module decides how much of it the arm gets.
"""
import math
from bisect import bisect_right
from itertools import pairwise

from .safety import ARM_SILENT, JOINTS, SETTLE, Reason, clamp

RATE = 30
EXACT = 1.5           # °: a pose is reached. In the 30 episodes an arm that stood for a second was up to 1.0° away from its goal
NEAR = 4.0            # °: also good, when the arm does not come closer because of its weight
LATEST = 2.0          # s: a pose that is not reached by then is blocked by something
KNOWN = 5.0           # s: a model that has led the arm so long without a STOP is not new any more


class Halt(Exception):
    def __init__(self, code, **params):
        super().__init__(code)
        self.reason = Reason(code, params)


def far(position, goal, joints=5):
    """The joint that is furthest from its goal, with its distance. The gripper may hold something, so it is not looked at."""
    distance, i = max((abs(p - g), i) for i, (p, g) in enumerate(zip(position[:joints], goal)))
    return distance, JOINTS[i]


class Player:
    """Repeats a recorded episode: slowly to its first pose, then in time with its pictures."""
    source = "episode"

    def __init__(self, recording, episode, slow_speed, full_speed, cut=(0, 0), rate=1.0, world=None, key="", name=None):
        """cut: frames to leave out at both ends. rate: 0.5 is half as fast as it was recorded. world: the virtual devices, None for the real arm."""
        self.recording, self.episode, self.rate, self.world, self.key = recording, episode, rate, world, key
        self.name = episode if name is None else name
        self._from, action, measured = cut[0], *recording.signals(episode)
        self.action, self._measured = (values[cut[0]:len(values) - cut[1]] for values in (action, measured))
        self._apart = []           # ° between the virtual arm and the recorded one at the same moment
        if world and world.simulation:
            world.simulation.put_back()
        self.speed, self._full_speed, self.started, self.second = slow_speed, full_speed, None, 0.0
        self._show(0)

    def _show(self, row):
        if self.world:
            self.world.shown, self.world.showing = (self.episode, (self._from + row) / RATE), self.recording

    def goal(self, now, position):
        """The next goal, or None at the end."""
        if self.started is None:
            if far(position, self.action[0], 6)[0] > 2:
                return self.action[0]
            self.started, self.speed = now, self._full_speed
        self.second = (now - self.started) * self.rate
        row = int(self.second * RATE)
        if row >= len(self.action):
            self._show(0)
            return None
        self._show(row)
        self._apart.append([abs(p - q) for p, q in zip(position[:5], self._measured[row].tolist())])
        after = self.action[min(row + 1, len(self.action) - 1)]
        return self.action[row] + (after - self.action[row]) * (self.second * RATE - row)

    def ended(self):
        if not self.world or not self.world.simulation or not self._apart:
            return "episode_finished", {"episode": self.name, "key": self.key}
        worst = max((max(row[i] for row in self._apart), i) for i in range(5))
        middle = sum(map(sum, self._apart)) / len(self._apart) / 5
        return "episode_simulated", {"episode": self.name, "middle": round(middle, 1), "most": round(worst[0], 1), "joint": JOINTS[worst[1]], "tube": {True: "goal_reached", False: "goal_missed", None: "goal_none"}[self.world.simulation.things()["there"]]}


class Follow:
    """The follower repeats the leader: slowly until both have the same pose, then at once."""
    source = "leader"

    def __init__(self, leader, slow_speed, full_speed, safety):
        self._leader, self.speed, self._full_speed, self._safety = leader, slow_speed, full_speed, safety
        self.joined_at = None

    def goal(self, now, position):
        if self._leader.position is None or now - self._leader.read_at > ARM_SILENT:
            raise Halt("leader_silent")
        goal = [clamp(v, lo, hi) for v, (lo, hi) in zip(self._leader.position, self._safety.allowed)]
        if self.joined_at is None and far(position, goal)[0] < NEAR:
            self.joined_at, self.speed = now, self._full_speed
        return goal


class Steps:
    """A movement: from pose to pose, all joints arrive together. Between two poses it is a straight line of angles, or the route of a step to a point."""

    def __init__(self, steps, start, allowed, top_speed, name="", key=None, point=None):
        self.steps, self._top_speed, self.point, self.source, self.places = [], top_speed, point, "point" if point else "movement", [[round(float(v), 1) for v in start]]
        for step in steps:
            route, speed, pause = [[float(v) for v in angles] for angles in step.get("route") or [step["angles"]]], float(step["speed"]), float(step["pause"])
            if speed <= 0 or not all(map(math.isfinite, (speed, pause, *(v for angles in route for v in angles)))):
                raise ValueError("a step of the movement is not a number")
            self.steps.append(([[clamp(v, lo, hi) for v, (lo, hi) in zip(angles, allowed, strict=True)] for angles in route], speed, pause))
        self.speed = 1.2 * max(speed for _, speed, _ in self.steps)      # a little more, so that a late joint can catch up
        self.name, self.key, self.number, self._began = name, key, 0, None
        self._begin(list(start), None)

    def _begin(self, start, now):
        self._from, self._began, self._arrived = start, now, None
        self._closest, self._closer_at = math.inf, now
        route, speed, _ = self.steps[self.number]
        self._line = [start, *route]
        self._times = [0.0]                # s from the beginning of the step to each pose of its route
        for a, b in pairwise(self._line):
            self._times.append(self._times[-1] + max(abs(q - p) / min(speed, top) for p, q, top in zip(a, b, self._top_speed)))

    def goal(self, now, position):
        if self._began is None:
            self._begin(self._from, now)
        route, _, pause = self.steps[self.number]
        to, needed, passed = route[-1], self._times[-1], now - self._began
        distance, joint = far(position, to)
        if distance < self._closest - 0.3:
            self._closest, self._closer_at = distance, now
        if passed >= needed:
            waited = now - max(self._closer_at, self._began + needed)       # s without coming closer
            if self._arrived is None and (distance < EXACT or (distance < NEAR and waited > SETTLE)):
                self._arrived = now
                self.places.append([round(v, 1) for v in position])
            if self._arrived is None and waited > LATEST:
                raise Halt("blocked", joint=joint)
            last = self.number == len(self.steps) - 1
            if self._arrived is not None and now - self._arrived >= (max(pause, SETTLE) if last else pause):
                if last:
                    return None
                self.number += 1
                self._begin(to, now)
            return to
        i = bisect_right(self._times, passed)
        part = (passed - self._times[i - 1]) / (self._times[i] - self._times[i - 1])
        return [a + (b - a) * part for a, b in zip(self._line[i - 1], self._line[i])]

    def ended(self):
        return "movement_finished", {"name": self.name, "key": self.key, "places": self.places}


class StopWatch:
    """Measures how long the arm goes on after a person pressed STOP or a rule was broken."""
    LASTS = 1.0           # s of watching
    STILL = 0.5           # °: smaller changes are trembling

    def __init__(self, way, now, before, position, seconds):
        self.way, self.pressed_at, self._began, self._seen = way, now, now, [(now, list(position))]
        self.speed = max(abs(a - b) for a, b in zip(before[:5], position)) / seconds

    def look(self, now, position):
        """Returns the result when it is ready."""
        self._seen.append((now, list(position)))
        if now - self._began < self.LASTS:
            return None
        last = self._seen[-1][1]
        moving = [at for at, q in self._seen if far(q, last)[0] > self.STILL]
        still = next((at for at, _ in self._seen if not moving or at > moving[-1]), now)
        return {"way": self.way, "ms": round((still - self.pressed_at) * 1000), "degrees": round(far(self._seen[0][1], last)[0], 1), "speed": round(self.speed)}
