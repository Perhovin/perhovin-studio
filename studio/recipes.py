"""The recipe of a dataset version: which episodes, cut where, with which condition, and which ones check the model."""

USUAL = "usual"
SHORTEST = 30          # frames that must stay after a cut: one second
LIMITS = {"brightness": (0, 50), "contrast": (0, 50), "saturation": (0, 80), "hue": (0, 10), "shift": (0, 5)}      # ± %
AUGMENTATION = {"on": False, "brightness": 20, "contrast": 20, "saturation": 50, "hue": 5, "shift": 0}      # the first four are the start values of LeRobot
PLAN = {"task": "Pick up the object", "target": 10, "longest": 25, "pause": 0, "before": 0.5, "after": 1.0, "wanted": [USUAL]}


def entry(source, episode=0, label=USUAL):
    return {"source": source, "episode": episode, "start": 0, "end": 0, "label": label, "use": True, "validation": False}


def recipe_of(id, info):
    """How the version was made. A dataset that was recorded or brought from outside is its own recipe."""
    recipe = info.get("recipe") or {"episodes": [entry(id, number) for number in range(info["facts"]["episodes"])], "augmentation": AUGMENTATION}
    return {"from": id, "episodes": [dict(one) for one in recipe["episodes"]], "augmentation": dict(recipe["augmentation"])}


def clean_episode(one, frames, conditions):
    """Refuses what cannot be built. frames: length of the recorded episode. conditions: ids of the project."""
    start, end = int(one["start"]), int(one["end"])
    if one["label"] not in conditions or start < 0 or end < 0 or frames - start - end < min(SHORTEST, frames):
        raise ValueError(one)
    return {"source": str(one["source"]), "episode": int(one["episode"]), "start": start, "end": end, "label": one["label"], "use": bool(one["use"]), "validation": bool(one["validation"])}


def clean_augmentation(value):
    return {"on": bool(value["on"])} | {name: max(low, min(high, round(float(value[name]), 1))) for name, (low, high) in LIMITS.items()}


def image_changes(augmentation):
    """The same in the words of LeRobot: {name: {weight, type, kwargs}}. Empty when nothing is changed."""
    part = {name: augmentation[name] / 100 for name in LIMITS} if augmentation["on"] else {}
    found = {name: ("ColorJitter", {name: [1 - part[name], 1 + part[name]]}) for name in ("brightness", "contrast", "saturation") if part.get(name)}
    if part.get("hue"):
        found["hue"] = ("ColorJitter", {"hue": [-part["hue"], part["hue"]]})
    if part.get("shift"):
        found["shift"] = ("RandomAffine", {"degrees": 0, "translate": [part["shift"], part["shift"]]})
    return {name: {"weight": 1.0, "type": kind, "kwargs": kwargs} for name, (kind, kwargs) in found.items()}


def clean_plan(plan, conditions):
    task = " ".join(str(plan["task"]).split())[:200]
    if not task:
        raise ValueError("no task")
    return {"task": task, "target": max(1, min(50, int(plan["target"]))), "longest": max(5, min(120, int(plan["longest"]))),
            "pause": max(0, min(120, int(plan.get("pause", 0)))),      # s until the next recording starts by itself, 0: never
            "before": max(0.0, min(3.0, round(float(plan["before"]), 1))), "after": max(0.0, min(5.0, round(float(plan["after"]), 1))),
            "wanted": [label for label in conditions if label in plan["wanted"]]}


def used(recipe):
    """The episodes of the new version in their order. The ones for validation are at the end: there LeRobot looks for them."""
    return sorted((one for one in recipe["episodes"] if one["use"]), key=lambda one: one["validation"])


def next_name(names, base, new_recordings):
    """1.0 → 1.1 for the same recordings, → 2.0 with new ones. names: all that were ever given."""
    numbers = [tuple(map(int, name.split("."))) for name in names if name.replace(".", "", 1).isdigit() and "." in name]
    major = int(base.split(".")[0]) if base.replace(".", "", 1).isdigit() else 0
    if new_recordings or not major:
        return f"{max((number[0] for number in numbers), default=0) + 1}.0"
    return f"{major}.{max((number[1] for number in numbers if number[0] == major), default=0) + 1}"
