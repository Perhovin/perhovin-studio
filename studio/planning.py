"""Finds the way of the gripper to a point and looks for everything it could touch. Nothing moves here.

Inside, all places are in millimetres in the frame of the arm. The model is the one of the simulation, with the table and the things that stand on it.
"""
import math
from itertools import pairwise

import mujoco

from . import scene as things
from .kinematics import AXIS, TILTS, outside
from .safety import JOINTS

STEP = 2.0                     # °: between two looked at poses no joint turns further
LINE = 5.0                     # mm: the same for a straight line
ABOVE = 60                     # mm: the gripper comes from above when the direct way is not free
TOUCH = 1.0                    # mm: the places of the things are not known better
UNFOLDS = 2.0       # mm: parts of a folded arm that touch at the start may come this much closer while it unfolds


class No(Exception):
    """Why the arm does not go there. The window shows the text of the code."""

    def __init__(self, code, **params):
        super().__init__(code)
        self.code, self.params = code, params


class Planner:
    def __init__(self, geometry, place, scene):
        self._built = None
        self.arrange(geometry, place, scene)

    def arrange(self, geometry, place, scene):
        self.geometry, self.place, self.scene, wanted = geometry, place, scene, things.shape_of(scene)
        if self._built != wanted:
            self.model, self._built = things.build(geometry, scene, detailed=False), wanted
            self.data = mujoco.MjData(self.model)
        things.arrange(self.model, self.data, scene, place["table"])
        loose = {f"thing {one['id']}" for one in scene["things"] if not one["fixed"]}
        for geom in range(self.model.ngeom):
            body = self.model.body(self.model.geom_bodyid[geom]).name
            if body in loose:                                       # it may be touched, it is there to be taken
                self.model.geom_contype[geom] = self.model.geom_conaffinity[geom] = 0

    def hits(self, angles):
        """What the arm touches the most in this pose: the table, "thing" and its id, itself, or None. With the depth in mm."""
        found = self._touches(angles)
        return max(found.items(), key=lambda item: item[1]) if found else (None, 0.0)

    def _touches(self, angles):
        things.pose(self.model, self.data, self.geometry, angles)
        mujoco.mj_kinematics(self.model, self.data)
        mujoco.mj_collision(self.model, self.data)
        found, contact_table = {}, self.model.geom("table").id
        for contact in self.data.contact:
            bodies = {self.model.body(self.model.geom_bodyid[geom]).name for geom in contact.geom}
            what = next((body for body in bodies if body.startswith("thing ")), "table" if contact_table in contact.geom else "itself")
            found[what] = max(found.get(what, 0.0), -contact.dist * 1000)
        return found

    def _free(self, route):
        """Goes along the whole route. What is touched already may be left, but not pressed harder."""
        deep, (out, _) = self._touches(route[0]), outside(self.place, self.geometry, route[0])
        for angles in between(route):
            now = self._touches(angles)
            for what, mm in now.items():
                if mm > max(TOUCH, deep.get(what, 0.0) + (UNFOLDS if what == "itself" else 0.2)):
                    raise No("way_thing", thing=what[6:]) if what.startswith("thing ") else No(f"way_{what}")
            away, side = outside(self.place, self.geometry, angles)
            if away > max(TOUCH, out + 0.2):
                raise No("way_table" if side == "below" else "way_zone")
            deep, out = {what: deep.get(what, 0.0) if what == "itself" else mm for what, mm in now.items() if mm > TOUCH}, away

    def straight(self, start, point, gripper):
        """All joints together, so that the gripper goes along a straight line."""
        now = self.geometry.forward(start)
        begin = {key: now[key] for key in point}
        parts = max(1, math.ceil(max(math.dist([begin[k] for k in "xyz"], [point[k] for k in "xyz"]) / LINE, abs(begin["tilt"] - point["tilt"]) / STEP, abs(begin["turn"] - point["turn"]) / STEP)))
        route = [list(start)]
        for part in range(1, parts + 1):
            there = {key: begin[key] + (point[key] - begin[key]) * part / parts for key in point}
            angles = self.geometry.solve(there, route[-1][:5])
            if not angles or max(abs(a - b) for a, b in zip(angles, route[-1])) > 25:       # the arm would have to turn over on the way
                raise No("way_long")
            route.append([*angles, gripper])
        return route

    def check(self, point):
        """Raises No with the reason when the gripper cannot stand there."""
        if not TILTS[0] <= point["tilt"] <= TILTS[1]:
            raise No("tilt_limits", low=TILTS[0], high=TILTS[1])
        if point["z"] < self.place["table"] - 0.05:
            raise No("point_table", mm=math.ceil(self.place["table"] - point["z"]))
        zone = self.place["zone"]
        for side, mm in (("behind", zone["x"][0] - point["x"]), ("ahead", point["x"] - zone["x"][1]), ("right", zone["y"][0] - point["y"]), ("left", point["y"] - zone["y"][1]), ("above", point["z"] - zone["top"])):
            if mm > 0:
                raise No("point_zone", side=side, mm=math.ceil(mm))
        if self.geometry.solve(point):
            return
        lean = self.geometry.tilts(point)
        ring, away = self.geometry.ring(point["z"], point["tilt"], point["turn"]), math.hypot(point["x"] - AXIS, point["y"])
        if ring and away > ring["far"]:
            raise No("point_far", mm=math.ceil(away - ring["far"]), reach=ring["far"], tilts=lean)
        if ring and away < ring["near"]:
            raise No("point_near", mm=math.ceil(ring["near"] - away), reach=ring["near"], tilts=lean)
        ways = self.geometry.ways(**point)
        if ways:
            closest = min((self.geometry.beyond(way) for way in ways), key=lambda b: abs(b[1] - b[2]))
            raise No("point_joint", joint=JOINTS[closest[0]], needs=round(closest[1]), limit=round(closest[2]), tilts=lean)
        raise No("point_tilt", tilts=lean)

    def plan(self, start, point):
        """The route to a point {x, y, z, tilt, turn}: a list of angles that begins where the arm is. Three ways are tried, the simplest first."""
        self.check(point)
        gripper, end = start[5], self.geometry.solve(point, start[:5])
        what, deep = self.hits([*end, gripper])
        if deep > TOUCH:
            raise No("point_thing_touched", thing=what[6:]) if what.startswith("thing ") else No(f"point_{what}_touched")

        def direct():
            return self.straight(start, point, gripper)

        def by_joints():
            return [list(start), [*end, gripper]]

        def from_above():
            over = point | {"z": max(point["z"] + ABOVE, self.place["table"] + 2 * ABOVE)}
            first = self.geometry.solve(over, start[:5])
            if not first:
                raise No("way_long")
            return [list(start), *self.straight([*first, gripper], point, gripper)]

        reasons = []
        for way in (direct, by_joints, from_above):
            try:
                route = way()
                self._free(route)
                return route
            except No as reason:
                reasons.append(reason)
        raise next((reason for reason in reasons if reason.code != "way_long"), reasons[0])

    def look_along(self, poses):
        """A movement that contains points: is its way free? Raises No with the number of the step."""
        for number, pair in enumerate(pairwise(poses), 1):
            try:
                self._free(pair)
            except No as reason:
                raise No(reason.code, **reason.params, step=number) from None


def between(route):
    """Every pose of a route, close enough together."""
    yield route[0]
    for a, b in pairwise(route):
        parts = max(1, math.ceil(max(abs(p - q) for p, q in zip(a[:5], b)) / STEP))
        for part in range(1, parts + 1):
            yield [p + (q - p) * part / parts for p, q in zip(a, b)]


def drawn(geometry, route):
    """The line of the gripper along the route, for the window."""
    line = [geometry.forward(angles) for angles in between(route)]
    line = line[::max(1, len(line) // 60)] + line[-1:]
    return [[round(place[k], 1) for k in "xyz"] for place in line]


def sampled(route, most=40):
    """The route in at most this many poses, for the moving shadow in the window."""
    poses = list(between(route))
    return [[round(v, 1) for v in angles] for angles in [*poses[::max(1, math.ceil(len(poses) / most))], poses[-1]]]
