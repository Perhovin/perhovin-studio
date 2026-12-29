"""What the program knows about the table: the zero of the arm, the work zone and the places of the things. All of it can be changed.

Millimetres and degrees in the frame of the arm. A turn of 0° points away from the arm.
"""
import math
import re

from .kinematics import FOOT, FRONT_EDGE

# Estimated from 74 pictures of 23 December 2026: the drawn arm was moved over the recorded one until both had the same outline.
ZERO = [0.0, -6.0, -0.5, -2.0, -91.0]                     # ° from the calibration of 18 December to the model
PICTURE = (640, 480)                                      # pixels of both cameras
MAT = {"there": False, "x": 196, "y": 170, "turn": 4, "size": [297, 420], "colour": "#1d4d56"}
# The masses are guesses, a person weighs the real things.
BLOCK = {"id": "object", "name": ["Object", "Предмет"], "shape": "box", "size": [30, 30, 30], "colour": "#d9442f", "mass": 30, "x": 230, "y": 60, "turn": 0, "fixed": False}
TRAY = {"id": "container", "name": ["Container", "Ёмкость"], "shape": "tray", "size": [150, 120, 60], "colour": "#8fa3ad", "mass": 100, "x": 210, "y": 208, "turn": 5, "fixed": True}
TUBE = {"id": "tube", "name": ["Tube", "Пробирка"], "shape": "tube", "size": [115, 29, 34], "colour": "#1a2985", "mass": 14, "x": 223, "y": 29, "turn": 5, "fixed": False}
SCENE = {"things": [], "mat": MAT, "light": 1.0, "camera": 441, "friction": 0.6}
SHAPES = ("box", "cylinder", "ball", "tube", "tray", "spot")      # the tube lies and has a cap, the tray is open on top, the spot is only painted on the table
STANDS = ("tray", "spot")                                 # these are never taken
THINGS = 8                                                # more would make the physics too slow for 30 cycles per second
WALL = 4                                                  # mm of a tray
PLACE = {
    "table": FOOT,                                        # height of the table
    "origin": [FRONT_EDGE, 0.0, FOOT],                    # where the user counts from: the table under the middle of the front edge of the base
    "zone": {"x": [-60, 420], "y": [-320, 320], "top": 420},
}
RULER = [(80, 0, 5), (200, 0, 5), (140, 50, 5), (80, -140, 5), (190, -120, 5)]       # places to measure, from the front edge of the base and the table
THING_LIMITS = {"x": (-50, 450), "y": (-400, 400), "turn": (-180, 180), "mass": (1, 1000), "size": (5, 400)}
SCENE_LIMITS = {"light": (0.3, 1.7), "camera": (380, 700), "friction": (0.1, 1.5)}
ZONE_LIMITS = {"x": (-450, 480), "y": (-450, 450), "top": (50, 550)}
TABLE_LIMITS = (-60, 60)                                  # the arm may stand on a board, or the table lies lower


def low(value, ends):
    return max(ends[0], min(ends[1], float(value)))


def _colour(value):
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", str(value)):
        raise ValueError(value)
    return value.lower()


def _name(name):
    """A text of the person, or a ready one in two languages."""
    clean = lambda text: " ".join(str(text).split())[:40]
    found = [clean(one) for one in name] if isinstance(name, list) else clean(name)
    if not found or (isinstance(found, list) and len(found) != 2):
        raise ValueError(name)
    return found


def clean_thing(thing):
    shape = thing["shape"]
    if shape not in SHAPES or not re.fullmatch(r"[a-z0-9-]{1,30}", thing["id"]) or thing["id"] in ("table", "base"):
        raise ValueError(thing)
    size = [round(low(value, THING_LIMITS["size"]), 1) for value in thing["size"]]
    if len(size) != 3:
        raise ValueError(thing)
    if shape in ("cylinder", "ball"):
        size = [size[0], size[0], size[2] if shape == "cylinder" else size[0]]
    if shape == "tube":                                    # thickness, the cap is a little wider, and there is room for the cap and the point
        size = [max(size[0], 40.0), max(size[1], 8.0), round(min(max(size[1], 8.0) + 5, 400.0), 1)]
    if shape == "tray":
        size = [max(size[0], 20.0), max(size[1], 20.0), max(size[2], 10.0)]
    if shape == "spot":
        size[2] = 1
    return {"id": thing["id"], "name": _name(thing["name"]), "shape": shape, "size": size, "colour": _colour(thing["colour"]), "mass": low(thing["mass"], THING_LIMITS["mass"]),
            **{key: low(thing[key], THING_LIMITS[key]) for key in ("x", "y", "turn")}, "fixed": shape in STANDS or bool(thing["fixed"])}


def with_things(scene):
    """The scene of a project that was made for one tube and one box."""
    if "things" in scene:
        return scene
    tube, box = scene["tube"], scene["box"]
    things = [TUBE | {key: tube[key] for key in ("x", "y", "turn")} | {"mass": scene["mass"]}]
    if box["there"]:
        things.append(TRAY | {"id": "box", "name": ["Box", "Коробка"], "size": [197, 150, 120], "colour": "#b8997a"} | {key: box[key] for key in ("x", "y", "turn")})
    return {"things": things, "mat": MAT | {"there": True}, **{key: scene[key] for key in SCENE_LIMITS}}


def clean_scene(scene):
    scene = with_things(scene)
    things, mat = [clean_thing(one) for one in scene["things"][:THINGS]], MAT | scene["mat"]
    if len({one["id"] for one in things}) != len(things):
        raise ValueError("two things with one id")
    return {"things": things, "mat": {"there": bool(mat["there"]), **{key: low(mat[key], THING_LIMITS[key]) for key in ("x", "y", "turn")}, "size": [low(v, (50, 900)) for v in mat["size"]], "colour": _colour(mat["colour"])},
            **{name: low(scene[name], ends) for name, ends in SCENE_LIMITS.items()}}


def taken(scene):
    """The thing that the arm takes: the first one that is not fixed. None without it."""
    return next((one for one in scene["things"] if not one["fixed"]), None)


def aim(scene):
    """Where it belongs: the first open container, otherwise the first mark on the table, otherwise the next loose thing with a flat top. None without them."""
    flat = [one for one in scene["things"] if not one["fixed"] and one["shape"] in ("box", "cylinder")]
    below = next((one for one in flat if one is not taken(scene)), None)
    return next((one for shape in STANDS for one in scene["things"] if one["shape"] == shape), below)


def clean_place(place):
    zone = {side: sorted(low(v, ZONE_LIMITS[side]) for v in place["zone"][side]) for side in "xy"} | {"top": low(place["zone"]["top"], ZONE_LIMITS["top"])}
    if any(hi - lo < 50 for lo, hi in (zone["x"], zone["y"])):
        raise ValueError("the work zone is too small")
    x, y, z = place["origin"]
    return {"table": low(place["table"], TABLE_LIMITS), "origin": [low(x, (-500, 500)), low(y, (-500, 500)), low(z, (-100, 500))], "zone": zone}


def ruler_points(place):
    """The five places in the frame of the arm. The gripper looks straight down."""
    return [{"x": x + FRONT_EDGE, "y": y, "z": z + place["table"], "tilt": -90, "turn": 0} for x, y, z in RULER]


def above(geometry, thing, place, height=None, tilt=-90):
    """A place above a thing with the open jaws on both sides of its narrow side. height: of the end of the jaws above the table. None when the arm does not reach it."""
    (long, wide, high), found = thing["size"], None
    height = max(60, high + 30) if height is None else height
    narrow = 90 if wide <= long or thing["shape"] == "tube" else 0
    half = min(long, wide) / 2
    for across in (narrow, narrow - 180):
        jaws = math.radians(thing["turn"] + across)              # from the fixed jaw to the one that moves
        point = {"x": thing["x"] - (half + 3) * math.cos(jaws), "y": thing["y"] - (half + 3) * math.sin(jaws), "z": place["table"] + height, "tilt": tilt}
        turn = 0.0
        for _ in range(4):                                       # the turn of the wrist moves the place of the wrist a little, so a few rounds
            angles = geometry.solve(point | {"turn": turn})
            if not angles:
                break
            now = geometry.forward([*angles, 50])
            open_to = math.atan2(now["jaw"][1] - now["y"], now["jaw"][0] - now["x"])
            turn += (math.degrees(jaws - open_to) + 180) % 360 - 180
        else:
            if (not found or abs(turn) < abs(found["turn"])) and geometry.solve(point | {"turn": turn}):
                found = point | {"turn": turn}
    return found and {key: round(value, 1) for key, value in found.items()}
