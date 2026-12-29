"""Where the gripper is for given angles, and which angles bring it to a given point.

The arm is the official model of SO-ARM100 (Simulation/SO101/so101_new_calib.urdf, Apache-2.0). Millimetres and
degrees, the gripper in percent. X looks away from the arm, Y to its left, Z up. The zero is the one of the model:
on the table under the arm, 64.6 mm behind the front edge of the base.

Three joints (lift, elbow, wrist) move in one upright plane that the base turns. So the angles have an exact formula:
first the turn of the plane, then a triangle made of the upper arm, the forearm and the way to the wrist.
"""
import math

from .safety import JOINTS

CHAIN = (                      # place and turn of each joint in the frame of the one before
    ((38.8353, 0, 62.4), (math.pi, 0, -math.pi)),
    ((-30.3992, -18.2778, -54.2), (-math.pi / 2, -math.pi / 2, 0)),
    ((-112.57, -28, 0), (0, 0, math.pi / 2)),
    ((-134.9, 5.2, 0), (0, 0, -math.pi / 2)),
    ((0, -61.1, 18.1), (math.pi / 2, 0.0486795, math.pi)),
)
TIP = (-7.9, 0, -104.4)        # end of the jaw that does not move, on its inner side
JAW = (20.2, 18.8, -23.4)      # axis of the jaw that moves
JAW_END = (0, -82, 19)         # its end in its own frame
JAW_CLOSED = -10               # ° of the model at 0 %
FRONT_EDGE = 64.6              # of the foot of the base
FOOT = -2.4                    # lowest point of the base: the arm stands on the table with it
AXIS = CHAIN[0][0][0]          # X of the axis the base turns around
TILTS = (-120, 90)             # °: -90 looks straight down, 0 is level
SPARE = 0.05                   # °: an angle that is exactly at a limit still fits


def _turn(rpy):
    (sr, sp, sy), (cr, cp, cy) = map(math.sin, rpy), map(math.cos, rpy)
    return ((cy * cp, cy * sp * sr - sy * cr, cy * sp * cr + sy * sr), (sy * cp, sy * sp * sr + cy * cr, sy * sp * cr - cy * sr), (-sp, cp * sr, cp * cr))


def _times(a, b):
    return tuple(tuple(sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)) for i in range(3))


def _add(place, frame, v):
    return tuple(place[i] + sum(frame[i][k] * v[k] for k in range(3)) for i in range(3))


_CHAIN = tuple((place, _turn(rpy)) for place, rpy in CHAIN)
_JAW_TURN = _turn((math.pi / 2, 0, 0))


def _joints(angles):
    """Centres of the five joints and the frame of the gripper."""
    place, frame, places = (0.0, 0.0, 0.0), ((1, 0, 0), (0, 1, 0), (0, 0, 1)), []
    for (offset, turn), angle in zip(_CHAIN, angles):
        place = _add(place, frame, offset)
        frame = _times(_times(frame, turn), _turn((0, 0, math.radians(angle))))
        places.append(place)
    return places, frame


def _lengths():
    """Of the upper arm and the forearm, and their directions in the upright plane when all angles are 0."""
    (_, lift, elbow, wrist, _), _ = _joints((0,) * 5)
    bone = lambda a, b: (math.hypot(b[0] - a[0], b[2] - a[2]), math.degrees(math.atan2(b[2] - a[2], b[0] - a[0])))
    return lift, bone(lift, elbow), bone(elbow, wrist)


LIFT, (UPPER, UPPER_AT), (FORE, FORE_AT) = _lengths()


class Geometry:
    """One arm. zero: what has to be added to its five angles to get the angles of the model. jaw: ° between closed and open."""

    def __init__(self, limits, zero=(0,) * 5, jaw=110.0):
        self.limits, self.zero, self.jaw = [tuple(limit) for limit in limits], list(zero), jaw

    def model(self, angles):
        return [a + z for a, z in zip(angles, self.zero)] + [JAW_CLOSED + self.jaw * angles[5] / 100]

    def forward(self, angles):
        """x, y, z of the end of the fixed jaw, tilt, turn, and jaw: the end of the other one."""
        model = self.model(angles)
        places, frame = _joints(model)
        x, y, z = _add(places[-1], frame, TIP)
        hinge, turned = _add(places[-1], frame, JAW), _times(_times(frame, _JAW_TURN), _turn((0, 0, math.radians(model[5]))))
        ahead = math.radians(-model[0])
        tilt = math.degrees(math.atan2(-frame[2][2], -frame[0][2] * math.cos(ahead) - frame[1][2] * math.sin(ahead)))
        return {"x": x, "y": y, "z": z, "tilt": tilt, "turn": angles[4], "jaw": _add(hinge, turned, JAW_END)}

    def lowest(self, angles):
        found = self.forward(angles)
        return min(found["z"], found["jaw"][2])

    def ways(self, x, y, z, tilt, turn):
        """Every set of five angles that brings the gripper there, without looking at the limits. Two or none."""
        roll = turn + self.zero[4]
        places, frame = _joints((0, 0, 0, 0, roll))
        tip, wrist, level = _add(places[-1], frame, TIP), places[3], math.degrees(math.atan2(-frame[2][2], -frame[0][2]))
        dx, dy, side = x - AXIS, y, tip[1]
        radius = math.hypot(dx, dy)
        if radius <= abs(side):
            return []
        ahead = math.sqrt(radius ** 2 - side ** 2)
        pan = math.atan2(dy, dx) - math.atan2(side, ahead)
        lean = math.radians(tilt - level)                    # how far the last part has to turn in the upright plane, up is positive
        rx, rz = tip[0] - wrist[0], tip[2] - wrist[2]
        wx = AXIS + ahead - (rx * math.cos(lean) - rz * math.sin(lean)) - LIFT[0]
        wz = z - (rx * math.sin(lean) + rz * math.cos(lean)) - LIFT[2]
        far = math.hypot(wx, wz)
        if not abs(UPPER - FORE) < far < UPPER + FORE:
            return []
        up, bend = math.degrees(math.atan2(wz, wx)), math.degrees(math.acos((UPPER ** 2 + far ** 2 - FORE ** 2) / (2 * UPPER * far)))
        found = []
        for upper in (up + bend, up - bend):
            ex, ez = wx - UPPER * math.cos(math.radians(upper)), wz - UPPER * math.sin(math.radians(upper))
            fore = math.degrees(math.atan2(ez, ex))
            first, both = _half(upper - UPPER_AT), _half(fore - FORE_AT)          # angles grow downwards, the plane counts upwards
            model = (-math.degrees(pan), -first, -_half(both - first), -_half(math.degrees(lean) - both), roll)
            found.append([_half(m - z) for m, z in zip(model[:4], self.zero)] + [turn])
        return found

    def beyond(self, angles):
        """The joint that would have to leave its limits the most: its number, the angle it needs and the limit. None when all fit."""
        worst = max((max(lo - a, a - hi), i) for i, (a, (lo, hi)) in enumerate(zip(angles, self.limits)))
        if worst[0] <= SPARE:
            return None
        i = worst[1]
        return i, angles[i], self.limits[i][angles[i] > self.limits[i][1]]

    def solve(self, point, near=None):
        """The five angles for a point {x, y, z, tilt, turn}, or None. near: angles, the closer way is taken."""
        fitting = [way for way in self.ways(**point) if not self.beyond(way)]
        if not fitting:
            return None
        best = min(fitting, key=lambda way: max(abs(a - b) for a, b in zip(way, near)) if near else -way[1])
        return [min(max(a, lo), hi) for a, (lo, hi) in zip(best, self.limits)]

    def ring(self, z, tilt, turn, step=5):
        """Between which distances from the axis of the base the gripper can stand at this height and tilt, and how far the base turns. None when nowhere."""
        ways = [(r, self.solve({"x": AXIS + r, "y": 0.0, "z": z, "tilt": tilt, "turn": turn})) for r in range(20, 480, step)]
        good = [r for r, way in ways if way]
        if not good:
            return None
        return {"near": good[0], "far": good[-1], "from": round(-self.limits[0][1] - self.zero[0], 1), "to": round(-self.limits[0][0] - self.zero[0], 1)}

    def tilts(self, point, step=5):
        """The tilts that are possible at this place, from and to around the one that is closest to the wanted. None when there is none."""
        good = [t for t in range(TILTS[0], TILTS[1] + 1, step) if self.solve(point | {"tilt": t})]
        if not good:
            return None
        lo = hi = min(good, key=lambda t: abs(t - point["tilt"]))
        while lo - step in good:
            lo -= step
        while hi + step in good:
            hi += step
        return [lo, hi]


def _half(degrees):
    return (degrees + 180) % 360 - 180


def outside(place, geometry, angles):
    """How many mm the gripper is outside the work zone or below the table: 0 inside. Also the side."""
    now, zone = geometry.forward(angles), place["zone"]
    (x, y, z), jaw = (now["x"], now["y"], now["z"]), now["jaw"]
    ways = {"below": place["table"] - min(z, jaw[2]), "behind": zone["x"][0] - min(x, jaw[0]), "ahead": max(x, jaw[0]) - zone["x"][1],
            "right": zone["y"][0] - min(y, jaw[1]), "left": max(y, jaw[1]) - zone["y"][1], "above": max(z, jaw[2]) - zone["top"]}
    side = max(ways, key=ways.get)
    return max(0.0, ways[side]), side


def corrected(zero, points, geometry):
    """A better zero of the first four joints from places measured with a ruler, by least squares.

    points: [{"angles": ..., "measured": [x, y, z]}]. The zero stays close to the old one: a ruler is exact to about a millimetre, and 1° moves the gripper by up to 7 mm.
    """
    import numpy as np
    zero = np.array(zero, float)
    start = zero.copy()
    place = lambda zero, angles: np.array([(found := Geometry(geometry.limits, zero, geometry.jaw).forward(angles))[k] for k in "xyz"])
    for _ in range(8):
        rows, rest = [np.eye(4) * 0.3], [(start - zero)[:4] * 0.3]
        for point in points:
            now = place(zero, point["angles"])
            rows.append(np.stack([(place(zero + np.eye(5)[i], point["angles"]) - now) for i in range(4)], 1))
            rest.append(np.array(point["measured"]) - now)
        zero[:4] += np.linalg.lstsq(np.concatenate(rows), np.concatenate(rest), rcond=None)[0]
    return [round(float(v), 2) for v in zero]


assert len(JOINTS) == len(CHAIN) + 1
