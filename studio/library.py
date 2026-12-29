"""Poses, movements, scenes and what was measured with a ruler. Every change is a new file next to the old ones, deleted things go to the trash folder."""
import math
import os
from datetime import datetime

from .safety import JOINTS
from .storage import read_json, write_json
from .table import clean_scene

SPEEDS = (5, 90)      # °/s
PAUSES = (0, 30)      # s
REST = "rest"         # the pose of rest from the first episodes of this arm
REST_NAMES = {"Rest", "Покой"}


def _numbers(values, count):
    return len(values) == count and all(math.isfinite(value) for value in values)


def _good_point(point):
    return _numbers([point["asked"][key] for key in ("x", "y", "z", "tilt", "turn")] + point["measured"], 8) and _numbers(point["angles"], 6) and math.isfinite(point["mm"])


GOOD = {                      # what makes a file of each kind whole
    "poses": lambda it: isinstance(it["calibration"], str) and _numbers(it["angles"], len(JOINTS)) and (not it.get("point") or _numbers([it["point"][key] for key in ("x", "y", "z", "tilt", "turn")], 5)),
    "movements": lambda it: len(it["steps"]) > 0 and all(isinstance(step["pose"], str) and _numbers([step["speed"], step["pause"]], 2) for step in it["steps"]),
    "scenes": lambda it: bool(clean_scene(it["scene"])),
    "zeros": lambda it: isinstance(it["calibration"], str) and _numbers(it["zero"], 5) and it["source"] in ("pictures", "ruler"),
    "rulers": lambda it: isinstance(it["calibration"], str) and _numbers(it["zero"], 5) and all(point is None or _good_point(point) for point in it["points"]),
}


def _read(kind, file):
    """None when the file is not whole or somebody made a mistake while editing it by hand."""
    try:
        content = read_json(file)
        if content["version"] == int(file.stem) and isinstance(content["name"], str) and isinstance(content["made"], str) and GOOD[kind](content):
            return content
    except (ValueError, KeyError, TypeError, AttributeError):
        pass
    return None


class Library:
    def __init__(self, folder):
        self.folder = folder
        self.things = {}
        for kind in GOOD:
            (folder / kind).mkdir(exist_ok=True)
            self.things[kind] = found = {}
            for place in sorted((folder / kind).iterdir()):
                files = sorted((file for file in place.glob("*.json") if file.stem.isdigit()), key=lambda file: int(file.stem))
                if versions := [content for file in files if (content := _read(kind, file))]:
                    found[place.name] = versions

    def now(self, kind, id):
        return self.things[kind][id][-1]

    def save(self, kind, id, content):
        """Returns the id. Without one this is something new."""
        made = datetime.now()
        id = id or made.strftime("%Y-%m-%d-%H%M%S-%f")[:21]
        place = self.folder / kind / id
        place.mkdir(exist_ok=True)
        number = 1 + max((int(file.stem) for file in place.glob("*.json") if file.stem.isdigit()), default=0)
        content = content | {"made": made.isoformat(timespec="seconds"), "version": number}
        write_json(place / f"{number}.json", content)
        self.things[kind].setdefault(id, []).append(content)
        return id

    def free_name(self, kind, name):
        """Two poses with one name could not be told apart in a movement."""
        taken = REST_NAMES | {versions[-1]["name"] for versions in self.things[kind].values()}
        return next(found for found in (name, *(f"{name} {number}" for number in range(2, len(taken) + 3))) if found not in taken)

    def return_version(self, kind, id, number):
        """The old version is copied to the top, so nothing between is lost."""
        old = next(v for v in self.things[kind][id] if v["version"] == number)
        self.save(kind, id, {key: value for key, value in old.items() if key not in ("made", "version")})

    def delete(self, kind, id):
        trash = self.folder / "trash"
        trash.mkdir(exist_ok=True)
        os.replace(self.folder / kind / id, trash / f"{kind}-{id}-{datetime.now():%Y%m%d%H%M%S%f}")
        del self.things[kind][id]

    def used(self, pose):
        """Also by an old version of a movement, because it can be returned."""
        return any(step["pose"] == pose for versions in self.things["movements"].values() for version in versions for step in version["steps"])


def clean_name(text):
    name = " ".join(str(text).split())[:60]
    if not name:
        raise ValueError("no name")
    return name


def clean_steps(steps, poses):
    low = lambda value, ends: max(ends[0], min(ends[1], float(value)))
    if not 1 <= len(steps) <= 50 or any(step["pose"] not in poses for step in steps):
        raise ValueError("steps")
    return [{"pose": step["pose"], "speed": low(step["speed"], SPEEDS), "pause": low(step["pause"], PAUSES)} for step in steps]


def rounded(angles, digits=1):
    if len(angles) != len(JOINTS) or not all(math.isfinite(float(v)) for v in angles):
        raise ValueError("angles")
    return [round(float(v), digits) for v in angles]
