"""Looks at recorded episodes: still parts, jerks, missed frames, repeated pictures. It only measures, a person decides."""
import numpy as np

from .guides import RATE
from .table import PICTURE as SIZE

STILL = 2.0           # ° (% for the gripper): closer than this to a pose counts as standing in it
SAME = 0.02           # of 255: a smaller mean difference between two neighbour pictures means the same picture


def look(action, state, times=None):
    """What the checks need to know about the movement of one episode."""
    away = lambda pose: np.flatnonzero(np.abs(state - pose).max(1) > STILL)
    from_first, from_last = away(state[0]), away(state[-1])
    speed = np.abs(np.diff(state, axis=0)).max() * RATE if len(state) > 1 else 0.0
    jerk = np.abs(np.diff(state, n=2, axis=0)).max() if len(state) > 2 else 0.0
    gaps = np.diff(times) * 1000 if times is not None and len(times) > 1 else np.zeros(1)
    even = times is None or np.abs(gaps - 1000 / RATE).max() < 0.1       # LeRobot writes even times, whatever happened
    return {
        "frames": len(state), "moves": bool(len(from_first)), "head": int(from_first[0]) if len(from_first) else 0,
        "tail": len(state) - 1 - int(from_last[-1]) if len(from_last) else 0,
        "speed": round(float(speed), 1), "jerk": round(float(jerk), 2), "gap": None if even else round(float(gaps.max())),
    }


def _found(colours, look, area, least):
    """[middle, pixels] of the largest patch of this colour. colours: the picture in HSV."""
    import cv2
    low, high, zone = look["low"], look["high"], np.zeros(colours.shape[:2], np.uint8)
    x0, y0, x1, y1 = area or (0, 0, colours.shape[1], colours.shape[0])
    zone[y0:y1, x0:x1] = 255
    # Red lies at both ends of the circle of colours.
    parts = [(low, high)] if low[0] <= high[0] else [(low, [179, *high[1:]]), ([0, *low[1:]], high)]
    seen = sum(cv2.inRange(colours, tuple(a), tuple(b)) for a, b in parts)
    count, _, boxes, centres = cv2.connectedComponentsWithStats(seen & zone)
    if count < 2:
        return None
    best = 1 + int(np.argmax(boxes[1:, cv2.CC_STAT_AREA]))
    return ([round(float(v), 1) for v in centres[best]], int(boxes[best, cv2.CC_STAT_AREA])) if boxes[best, cv2.CC_STAT_AREA] >= least else None


def find(picture, look, end=False):
    """Middle of the object in a picture from above, in pixels. None when it is not seen, or when the project does not say what to look for. end: the last picture, there the object may lie anywhere."""
    import cv2
    if not look or picture is None:
        return None
    found = _found(cv2.cvtColor(picture, cv2.COLOR_RGB2HSV), look, None if end else look["area"], look.get("least_end", look["least"]) if end else look["least"])
    return found and found[0]


def at_end(picture, look, goal):
    """ "in" or "out" of the goal in the last picture from above, None when the object is not seen or there is no goal."""
    at = find(picture, look, True) if goal else None
    return at and ("in" if goal[0] < at[0] < goal[2] and goal[1] < at[1] < goal[3] else "out")


PALE = 70              # saturation of 255: below this an object has the colour of the table or of a shadow
AROUND = 4             # pixels around the click


def pick(content, report):
    """The colour under a click on the picture of the window. content: {"picture": JPEG, "x", "y"}. Returns what to look for from now on."""
    import cv2
    picture = cv2.imdecode(np.frombuffer(content["picture"], np.uint8), cv2.IMREAD_COLOR)
    if picture.shape[1::-1] != SIZE:
        picture = cv2.resize(picture, SIZE)
    colours = cv2.cvtColor(picture, cv2.COLOR_BGR2HSV)
    x, y = (min(max(int(round(content[key])), 0), limit - 1) for key, limit in zip("xy", SIZE))
    patch = colours[max(0, y - AROUND):y + AROUND + 1, max(0, x - AROUND):x + AROUND + 1].reshape(-1, 3).astype(int)
    hue = patch[:, 0] * np.pi / 90                                      # a circle, so 179 and 1 are neighbours
    h = int(round(np.arctan2(np.sin(hue).mean(), np.cos(hue).mean()) * 90 / np.pi)) % 180
    sat, light = (int(v) for v in np.median(patch[:, 1:], axis=0))
    if sat < PALE or light < 40:
        return {"refused": "look_pale"}
    look = {"low": [(h - 9) % 180, max(PALE - 10, sat - 90), max(30, light - 100)], "high": [(h + 9) % 180, 255, 255], "area": None, "least": 40}
    zone = _found(colours, look, None, 40)
    if not zone:
        return {"refused": "look_small"}
    at, size = zone
    if np.hypot(at[0] - x, at[1] - y) > max(60, 2 * size ** 0.5):       # something else has the same colour and is larger
        return {"refused": "look_other"}
    b, g, red = (int(v) for v in np.median(picture[max(0, y - AROUND):y + AROUND + 1, max(0, x - AROUND):x + AROUND + 1].reshape(-1, 3), axis=0))
    return look | {"least": max(40, size // 4), "colour": f"#{red:02x}{g:02x}{b:02x}", "seen": at}


def look_at_pictures(file, start, frames):
    """The longest row of repeated pictures in one episode of a video, and its first picture."""
    import av
    before = first = None
    run = longest = number = 0
    with av.open(str(file)) as video:
        stream = video.streams.video[0]
        video.seek(int(start / stream.time_base), stream=stream)
        for frame in video.decode(stream):
            if frame.time < start - 0.5 / RATE:
                continue
            small = frame.reformat(160, 120, "gray").to_ndarray().astype(np.int16)
            if before is None:
                first = frame.to_ndarray(format="rgb24")
            else:
                run = run + 1 if np.abs(small - before).mean() < SAME else 0
                longest = max(longest, run)
            before, number = small, number + 1
            if number == frames:
                break
    return longest, first


def repeats(states):
    """{episode: earlier episode that is almost the same movement}."""
    thin, found = [state[::3] for state in states], {}
    for i, a in enumerate(thin):
        for j, b in enumerate(thin[:i]):
            length = min(len(a), len(b))
            if abs(len(a) - len(b)) < 0.2 * length and np.abs(a[:length] - b[:length]).mean() < 1:
                found[i] = j
                break
    return found


def middle_and_spread(pieces):
    """Mean and spread of every joint over several episodes."""
    if not pieces:
        return None
    values = np.concatenate(pieces)
    return {"mean": values.mean(0).round(2).tolist(), "std": values.std(0).round(2).tolist(), "frames": len(values)}
