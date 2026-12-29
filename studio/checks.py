"""“Check everything”: compares what was measured now with the episodes of a dataset. Nothing is opened or moved here."""
import statistics

import cv2
import numpy as np

from .safety import HEAT_MARGIN, JOINTS

SUPPLY = {"leader": 5, "follower": 12}
SHIFT_OK = 7.0        # pixels: the first model of this arm worked with a shift of about 6–7
TURN_OK = 1.0         # degrees
ENOUGH_PICTURES = 28  # per second, 30 are wanted
LIGHT_MARGIN = 10     # of 255 levels around the range of the training starts
SHARP_PART = 0.5      # of the least sharp training start: a blur of 0.6 pixels already falls below
SAME_VIEW = 0.5       # likeness to the training picture; measured: 0.76–0.90 from above, about −0.15 from the gripper
SWAPPED = 0.4         # the gripper camera is more like the view from above by at least this much


def _gray(picture):
    return cv2.cvtColor(picture, cv2.COLOR_RGB2GRAY)


def likeness(a, b):
    """1 means the same view, around 0 a different one."""
    a, b = (cv2.GaussianBlur(cv2.resize(_gray(p), (160, 120)), (5, 5), 0).astype(float).ravel() for p in (a, b))
    return float(np.corrcoef(a, b)[0, 1]) if a.std() and b.std() else 0.0


def sharpness(picture):
    return float(cv2.Laplacian(_gray(picture), cv2.CV_64F).var())


def brightness(picture):
    return float(_gray(picture).mean())


def view_shift(reference, picture):
    """How far the view moved: (pixels right, pixels down, degrees), or None when the views cannot be compared.

    Only the upper part is used: below are the arm and the things that lie anywhere.
    """
    a, b = (_gray(p)[:340].astype(np.float32) / 255 for p in (reference, picture))
    small = [cv2.GaussianBlur(cv2.resize(p, None, fx=0.25, fy=0.25, interpolation=cv2.INTER_AREA), (0, 0), 3) for p in (a, b)]
    move = np.eye(2, 3, dtype=np.float32)
    try:
        _, move = cv2.findTransformECC(*small, move, cv2.MOTION_EUCLIDEAN, (3, 200, 1e-5))
        move[:, 2] *= 4
        score, move = cv2.findTransformECC(a, b, move, cv2.MOTION_EUCLIDEAN, (3, 100, 1e-5))
    except cv2.error:
        return None
    if score < 0.6:
        return None
    x, y = move @ np.array([320, 240, 1.0]) - [320, 240]
    return float(x), float(y), float(np.degrees(np.arctan2(move[1, 0], move[0, 0])))


def nearest(views, picture):
    """The picture of the training that is most like this one. In a part of the episodes the camera may have stood a little differently."""
    upper = lambda p: p[:len(p) * 17 // 24]
    return cv2.resize(max(views, key=lambda view: likeness(upper(view), upper(picture))), picture.shape[1::-1])


def seen_pictures(seen):
    """seen: what a dataset shows, see Data.seen(). Reads its pictures from above."""
    pictures = [cv2.imread(file) for file in seen["views"]]
    return seen | {"views": [cv2.cvtColor(picture, cv2.COLOR_BGR2RGB) for picture in pictures if picture is not None]}


def look(pictures, seen):
    """Compares one picture of each camera with those of the training. seen: {"dataset": id, "cameras": ranges, "views": pictures from above}."""
    result, training = [], seen["cameras"]

    def add(state, code, **params):
        result.append({"state": state, "code": code, "params": params})

    reference = nearest(seen["views"], pictures["front"]) if "front" in pictures else None
    absent = [role for role in ("front", "gripper") if role not in pictures]
    if absent:
        add("bad", "cameras_missing", devices=absent)
    else:
        like = {role: round(likeness(picture, reference), 2) for role, picture in pictures.items()}
        code = "cameras_swapped" if like["gripper"] - like["front"] > SWAPPED else "cameras_ok" if like["front"] >= SAME_VIEW else "cameras_unlike"
        add({"cameras_ok": "good", "cameras_unlike": "warn"}.get(code, "bad"), code, front=like["front"], gripper=like["gripper"])
    if not pictures:
        for code in ("sharp_skipped", "light_skipped", "view_skipped"):
            add("none", code)
        return result

    sharp = {role: (round(sharpness(picture)), training[role]["sharpness"][0] * SHARP_PART) for role, picture in pictures.items()}
    blurred = next((role for role, (value, least) in sharp.items() if value < least), None)
    shown = blurred or next(iter(sharp))
    add("warn" if blurred else "good", "sharp_bad" if blurred else "sharp_ok", device=shown, value=sharp[shown][0],
        low=round(training[shown]["sharpness"][0]), high=round(training[shown]["sharpness"][1]))

    light = {role: round(brightness(picture)) for role, picture in pictures.items()}
    other = next((role for role, value in light.items()
                  if not training[role]["brightness"][0] - LIGHT_MARGIN <= value <= training[role]["brightness"][1] + LIGHT_MARGIN), None)
    shown = other or next(iter(light))
    add("warn" if other else "good", "light_bad" if other else "light_ok", device=shown, value=light[shown],
        low=round(training[shown]["brightness"][0]), high=round(training[shown]["brightness"][1]))

    shift = view_shift(reference, pictures["front"]) if "front" in pictures else None
    if shift is None:
        add("warn" if "front" in pictures else "none", "view_unknown" if "front" in pictures else "view_skipped")
    else:
        pixels, moved = round(float(np.hypot(*shift[:2]))), np.hypot(*shift[:2]) > SHIFT_OK or abs(shift[2]) > TURN_OK
        add("warn" if moved else "good", "view_moved" if moved else "view_ok", pixels=pixels, right=round(shift[0]), down=round(shift[1]), degrees=round(abs(shift[2]), 1), dataset=seen["dataset"])
    return result


def run(arms, cameras, seen, drawn=False):
    """arms and cameras hold plain measurements. Returns the results in the order of the screen. seen None: there is nothing to compare the pictures with. drawn: they come from the simulation."""
    result = []

    def add(state, code, **params):
        result.append({"state": state, "code": code, "params": params})

    for role, link in arms.items():
        if link["state"] != "ok":
            add("bad", "motors_missing", device=role)
            continue
        volts, (low, high) = round(statistics.median(link["volts"]), 1), link["volts_ok"]
        add("good" if low <= volts <= high else "bad", "motors_ok" if low <= volts <= high else "motors_volts",
            device=role, port=link["port"], volts=volts, supply=SUPPLY[role])

    working = {role: link for role, link in arms.items() if link["state"] == "ok"}
    if working:
        hottest = max((heat, role, name, limit) for role, link in working.items() for heat, name, limit in zip(link["heat"], JOINTS, link["heat_limits"]))
        heat, role, name, limit = hottest
        coldest = min(min(link["heat"]) for link in working.values())
        too_hot = any(h >= top - HEAT_MARGIN for link in working.values() for h, top in zip(link["heat"], link["heat_limits"]))
        add("bad" if too_hot else "good", "heat_bad" if too_hot else "heat_ok", low=coldest, high=heat, device=role, joint=name, limit=limit)
        differs = {role: link["differs"] for role, link in working.items() if link["differs"]}
        if differs:
            role, joints = next(iter(differs.items()))
            add("bad", "calibration_differs", device=role, joints=joints)
        else:
            add("good", "calibration_ok", devices=list(working))
    else:
        add("none", "heat_skipped")
        add("none", "calibration_skipped")

    if drawn:
        add("none", "pictures_drawn")
        return result
    pictures = {role: camera["picture"] for role, camera in cameras.items() if camera["state"] == "ok" and camera["picture"] is not None}
    if seen:
        result += look(pictures, seen)
    else:
        absent = [role for role in ("front", "gripper") if role not in pictures]
        add("bad" if absent else "good", "cameras_missing" if absent else "cameras_work", **({"devices": absent} if absent else {}))
        add("none", "view_unset")
    if not pictures:
        add("none", "pictures_skipped")
        return result

    rates = {role: cameras[role]["rate"] for role in pictures}
    if None in rates.values():
        add("none", "pictures_early")
        return result
    slow = min(rates, key=rates.get)
    rate = round(rates[slow])
    add("good" if rate >= ENOUGH_PICTURES else "warn", "pictures_ok" if rate >= ENOUGH_PICTURES else "pictures_few", device=slow, rate=rate)
    return result
