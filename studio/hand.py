"""The invisible hand of the virtual leader shows the task for the things of the scene, so a new project can be tried out before anything is recorded."""
import numpy as np

from .guides import RATE
from .table import above, aim, taken

SPEED = 70.0           # °/s of the fastest joint
GRIP = 0.6             # s for the gripper to open or close
STILL = 0.3            # s at the end
DOWN = (-90, -80, -70, -60)         # °: straight down where the arm reaches it
CARRY = (*DOWN, -45, -30, -15, 0)   # high above the table the gripper may lean more
OVER = 45              # mm between the thing in the gripper and what it passes


def _open(thing):
    """Percent: wide enough for the thing, but not wider than needed."""
    return min(95.0, 35 + min(thing["size"][:2]) * 1.0)


def _down(geometry, thing, place, heights, near):
    """Angles above a thing at several heights, all with one tilt. None when the arm does not reach."""
    for tilt in DOWN:
        points = [above(geometry, thing, place, height, tilt) for height in heights]
        if all(points):
            turn = points[-1]["turn"]
            found = [geometry.solve(point | {"turn": turn}, near) for point in points]
            if all(found):
                return found
    return None


def _over(geometry, place, x, y, height, half, turn, near, tilts=CARRY):
    """Angles that hold the middle between the jaws above (x, y), with the wrist turned as before."""
    for tilt in tilts:
        point, angles = {"x": x, "y": y, "z": place["table"] + height, "tilt": tilt, "turn": turn}, None
        for _ in range(5):
            angles = geometry.solve(point, near)
            if not angles:
                break
            now = geometry.forward([*angles, 50])
            away = np.array([now["jaw"][0] - now["x"], now["jaw"][1] - now["y"]])
            point["x"], point["y"] = (np.array([x, y]) - away / np.linalg.norm(away) * half).tolist()
        if angles:
            return angles
    return None


def _smooth(stops):
    """stops: (six angles, seconds at least). Goes from one to the next, soft at both ends."""
    rows, now = [np.array(stops[0][0], float)], np.array(stops[0][0], float)
    for goal, least in stops[1:]:
        goal = np.array(goal, float)
        seconds = max(least, float(np.abs(goal[:5] - now[:5]).max()) * 1.5 / SPEED)
        part = np.linspace(0, 1, max(2, round(seconds * RATE)) + 1)[1:, None]
        rows.extend(now + (goal - now) * part * part * (3 - 2 * part))
        now = goal
    return np.array(rows)


def shown(geometry, place, scene, rest):
    """Commands to the six joints, 30 per second: from the pose of rest and back to it."""
    thing, goal = taken(scene), aim(scene)
    touched = thing or next((one for one in scene["things"] if one["fixed"] and one["shape"] not in ("tray", "spot")), None)
    way = touched and (_show_taking(geometry, place, touched, goal, rest) if thing else _show_touch(geometry, place, touched, rest))
    return _show_nothing(rest) if way is None else way


def _show_taking(geometry, place, thing, goal, rest):
    high, half = thing["size"][2], min(thing["size"][:2]) / 2
    grip = min(6.0, high / 3)              # the ends of the jaws reach below the middle, otherwise round things slip out
    there = _down(geometry, thing, place, (grip + OVER, grip), rest[:5])
    if not there:
        return None
    wide, shut, end = _open(thing), 2.0, []
    if goal:
        tray = goal["shape"] == "tray"
        top = 0 if goal["shape"] == "spot" else goal["size"][2]
        let = top + grip + (10 if tray else 3)
        carry, turn = _over(geometry, place, goal["x"], goal["y"], let + OVER, half, there[1][4], there[0]), there[1][4]
        to = carry and _over(geometry, place, goal["x"], goal["y"], let, half, turn, carry, CARRY if tray else DOWN)
        if not to:
            return None
        lift = _over(geometry, place, thing["x"], thing["y"], let + OVER, half, turn, there[0]) or there[0]
        end = [([*lift, shut], 0.8), ([*carry, shut], 0.8), ([*to, shut], 0.6), ([*to, wide], GRIP), ([*carry, wide], 0.6)]
    else:
        end = [([*there[0], shut], 0.8), ([*there[1], shut], 0.8), ([*there[1], wide], GRIP), ([*there[0], wide], 0.6)]
    return _smooth([(rest, 0), ([*there[0], wide], 0.8), ([*there[1], wide], 0.8), ([*there[1], shut], GRIP), ([*there[1], shut], 0.3), *end, (rest, 0.8), (rest, STILL)])


def _show_touch(geometry, place, thing, rest):
    """The closed gripper goes down on the thing and up again."""
    high = thing["size"][2]
    way = _down(geometry, thing | {"size": [1, 1, high]}, place, (high + OVER, high + 4), rest[:5])
    return way and _smooth([(rest, 0), ([*way[0], 2], 0.8), ([*way[1], 2], 0.6), ([*way[1], 2], 0.4), ([*way[0], 2], 0.6), (rest, 0.8), (rest, STILL)])


def _show_nothing(rest):
    """There is nothing to take or out of reach: the arm only looks around a little."""
    away = [rest[0] + 25, rest[1] + 30, rest[2] - 20, rest[3], rest[4], 40]
    return _smooth([(rest, 0), (away, 1.0), ([rest[0] - 25, *away[1:]], 1.0), (rest, 1.0), (rest, STILL)])
