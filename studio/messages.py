"""Texts for people in both languages. The window uses the same file."""
import json
from pathlib import Path

TEXTS = json.loads((Path(__file__).parent / "messages.json").read_text(encoding="utf-8"))
ENGLISH = 0
CONDITIONS = lambda: []           # of the open project, set by program.py


def name(key, value):
    if key == "condition":
        found = next((one["name"] for one in CONDITIONS() if one["id"] == value), str(value))
        return found[ENGLISH] if isinstance(found, list) else found
    if isinstance(value, list):
        return ", ".join(name(key, item) for item in value)
    if key in ("device", "devices") and value == "gripper":
        value = "gripper_camera"
    return TEXTS["names"].get(value, [str(value)])[ENGLISH] if isinstance(value, str) else str(value)


def fill(text, params):
    for key, value in params.items():
        text = text.replace("{%s}" % key, name(key, value))
    return text


def describe(code, params):
    """One English line for the journal file."""
    params = dict(params)
    if code in ("problem", "solved"):
        texts = TEXTS["problems"][params.pop("code")]
        params["problem"], params["why"] = fill(texts["what"][ENGLISH], params), fill(texts["why"][ENGLISH], params)
        params["back"] = fill(texts.get("back", TEXTS["solved"])[ENGLISH], params)
    if "cause" in params:
        params["cause"] = TEXTS["problems"][params["cause"]]["what"][ENGLISH]
    if code == "stopped":
        params["reason"] = fill(TEXTS["reasons"][params["reason"]][ENGLISH], params)
    texts = TEXTS["events"][code]
    what, more = (fill(texts[part][ENGLISH], params) for part in ("what", "more"))
    return f"{what}. {more}".rstrip(". ") + "."
