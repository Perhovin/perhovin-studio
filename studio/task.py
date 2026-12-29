"""What a project is about: its conditions, reasons of failures, the thing to look for, the goal in the picture and the view of the camera. Nothing here knows a certain thing or table."""
import os
from datetime import datetime

from .safety import Refused
from .table import BLOCK, MAT, PICTURE as SIZE, SCENE, TRAY, TUBE

LATER = object()                    # the answer comes later

USUAL = "usual"
REASONS = ("reach", "closed", "dropped", "box", "stood", "danger", "other")        # they fit every task. "box": the goal was missed
MOST = 40                                                                          # conditions of one project


def _condition(id, name, about):
    return {"id": id, "name": name, "about": about, "picture": None, "at": None}


USUAL_ONE = _condition(USUAL, ["Usual place", "Обычное место"], ["Everything stands as in most of your work.", "Всё стоит так, как чаще всего бывает в работе."])
TURNED = _condition("turned", ["Turned", "Повёрнут"], ["The object lies at the usual place but turned by about 30°.", "Предмет на обычном месте, но повёрнут примерно на 30°."])
MOVED = _condition("moved", ["New place", "Новое место"], ["The object lies about 5 cm away from the usual place.", "Предмет сдвинут от обычного места примерно на 5 см."])
CLOSE = _condition("close", ["Next to the container", "Вплотную к ёмкости"], ["The object almost touches the container.", "Предмет почти касается ёмкости."])
LIGHT = _condition("light", ["Another light", "Другой свет"], ["The usual place, but the lamp or the curtain is different.", "Место обычное, но лампа или штора не как всегда."])


def _tube(cap, tilt, place):
    """The conditions of the first project with this arm. at: where the cap is seen, measured in its episodes."""
    names = {"usual": ("usual place", "обычное место"), "near_wall": ("next to the wall", "у стенки"), "new_place": ("new place", "новое место")}[place]
    one = [f"Cap on the {cap}{', tilted' if tilt else ''}, {names[0]}", f"Колпачок {'слева' if cap == 'left' else 'справа'}{', наклон' if tilt else ''}, {names[1]}"]
    more = [f"Cap on the {cap}, tube {'turned by about 30°' if tilt else 'along the box'}, {({'usual': 'the usual place', 'near_wall': 'right at the wall of the box', 'new_place': 'at the right edge of the mat'})[place]}.",
            f"Колпачок {'слева' if cap == 'left' else 'справа'}, пробирка {'повёрнута примерно на 30°' if tilt else 'вдоль коробки'}, {({'usual': 'обычное место', 'near_wall': 'вплотную к стенке коробки', 'new_place': 'у правого края коврика'})[place]}."]
    return one, more


def _tubes():
    from math import cos, radians, sin
    ends, found = {"usual": (247, 450), "near_wall": (238, 350), "new_place": (326, 450)}, []
    ids = {("left", False): ("usual", "near_wall", "new_place"), ("right", False): ("cap_right", "right_wall", "right_new"),
           ("left", True): ("tilted", "tilted_wall", "tilted_new"), ("right", True): ("right_tilted", "right_tilted_wall", "right_tilted_new")}
    for (cap, tilt), row in ids.items():
        for id, place in zip(row, ends):
            (x, y), angle = ends[place], radians((30 if place == "near_wall" else -30) if tilt else (-5.6 if place == "near_wall" else -3))
            at = [x, y] if cap == "left" else [round(x + 146 * cos(angle)), round(y + 146 * sin(angle))]
            found.append(_condition(id, *_tube(cap, tilt, place)) | {"at": at})
    return found


# The blue cap and the inside of the box, measured in the 70 episodes recorded until 28 December 2026.
CAP = {"low": [108, 110, 60], "high": [130, 255, 255], "area": [210, 330, 480, 480], "least": 40, "least_end": 180, "colour": "#1a2985"}
INSIDE = [150, 100, 450, 340]

_things = lambda *things, **more: SCENE | {"things": list(things)} | more
TEMPLATES = {
    "container": {"name": ["Put into a container", "Положить в ёмкость"], "about": ["Take an object and drop it into a box, a cup or a tray.", "Взять предмет и опустить в коробку, стакан или лоток."], "task": "Pick up the object and place it in the container",
                  "conditions": [USUAL_ONE, TURNED, MOVED, CLOSE], "scene": _things(BLOCK, TRAY)},
    "spot": {"name": ["Move to a place", "Переложить на место"], "about": ["Take an object and put it on a marked place of the table.", "Взять предмет и поставить на отмеченное место стола."], "task": "Pick up the object and place it on the mark",
             "conditions": [USUAL_ONE, TURNED, MOVED], "scene": _things(BLOCK, {"id": "mark", "name": ["Mark", "Метка"], "shape": "spot", "size": [90, 90, 1], "colour": "#f2c230", "mass": 10, "x": 210, "y": 180, "turn": 0, "fixed": True})},
    "stack": {"name": ["Stack", "Поставить друг на друга"], "about": ["Put one object on top of another one.", "Поставить один предмет на другой."], "task": "Put the first object on top of the second one",
              "conditions": [USUAL_ONE, TURNED, MOVED], "scene": _things(BLOCK, BLOCK | {"id": "lower", "name": ["Lower block", "Нижний кубик"], "size": [50, 50, 30], "colour": "#2f6fd0", "mass": 60, "x": 210, "y": 150})},
    "press": {"name": ["Press or push", "Нажать или толкнуть"], "about": ["Touch something: a button, a switch, a drawer.", "Коснуться чего-то: кнопки, выключателя, ящика."], "task": "Press the button",
              "conditions": [USUAL_ONE, MOVED, LIGHT], "scene": _things({"id": "button", "name": ["Button", "Кнопка"], "shape": "cylinder", "size": [50, 50, 30], "colour": "#c8322b", "mass": 100, "x": 230, "y": 60, "turn": 0, "fixed": True})},
    "own": {"name": ["Something else", "Другое"], "about": ["Start with an empty table and add everything yourself.", "Начать с пустого стола и добавить всё самому."], "task": "", "conditions": [USUAL_ONE], "scene": _things()},
    "tube": {"name": ["Tube into the box", "Пробирка в коробку"], "about": ["The first project with this arm: a tube with a blue cap and a cardboard box.", "Первый проект с этой рукой: пробирка с синим колпачком и картонная коробка."], "task": "Pick up the tube and place it in the box",
             "conditions": _tubes(), "look": CAP, "goal": INSIDE, "scene": _things(TUBE, TRAY | {"id": "box", "name": ["Box", "Коробка"], "size": [197, 150, 120], "colour": "#b8997a"}, mat=MAT | {"there": True}), "wanted": ["cap_right", "tilted", "near_wall", "new_place"]},
}
EMPTY = {"name": "", "made": "", "template": "own", "conditions": [USUAL_ONE], "reasons": [], "look": None, "goal": None, "view": None}


def describe(name, template, made=None):
    """The description of a new project."""
    found = TEMPLATES[template]
    return EMPTY | {"name": clean_text(name, 60), "made": made or datetime.now().isoformat(timespec="seconds"), "template": template, "conditions": [dict(one) for one in found["conditions"]], "look": found.get("look"), "goal": found.get("goal")}


def clean_text(text, most, needed=True):
    text = " ".join(str(text).split())[:most]
    if needed and not text:
        raise ValueError("an empty text")
    return text


def kept(text, old):
    """A ready text has two languages. Unchanged it keeps both, changed it is the one of the person."""
    return old if isinstance(old, list) and text in old else text


def clean_area(area):
    """A rectangle in the picture from above, left, top, right, bottom."""
    x0, y0, x1, y1 = (int(round(float(v))) for v in area)
    x0, x1, y0, y1 = max(0, min(x0, x1)), min(SIZE[0], max(x0, x1)), max(0, min(y0, y1)), min(SIZE[1], max(y0, y1))
    if x1 - x0 < 10 or y1 - y0 < 10:
        raise Refused("area_small")
    return [x0, y0, x1, y1]


def known(project):
    """Ids of the conditions in their order."""
    return [one["id"] for one in project["conditions"]]


class Task:
    """The commands of the screen that describes the project. Every change is saved at once."""

    def __init__(self, program):
        self.program, self.folder, self.storage = program, program.folder, program.storage

    @property
    def project(self):
        return self.storage.settings["project"]

    def receive(self, window, message):
        answer = getattr(self, f"_do_{message['cmd']}")(message, lambda result, refusal=None: self.program._answer(window, message, refusal or result))
        if answer is not LATER:
            self.program._answer(window, message, answer)

    def _save(self, **changes):
        self.storage.save(project=self.project | changes)
        self.program.changed()

    def _do_task_set(self, message, answer):
        """The name of the project."""
        self._save(name=clean_text(message["name"], 60))
        self.program.projects.changed()

    # Conditions

    def _free(self, taken, word):
        return next(id for id in (f"{word}-{number}" for number in range(1, 1000)) if id not in taken)

    def _used(self, id):
        """Records that are marked with this condition."""
        records = self.program.records.values()
        return sum((one.get("label") == id) + (one.get("condition") == id) + (id in one.get("conditions", [])) + any(e["label"] == id for e in (one.get("recipe") or {}).get("episodes", [])) + any(a.get("condition") == id for a in (one.get("facts") or {}).get("attempts", [])) for one in records) \
            + any(e["label"] == id for e in (self.program.data.draft or {"episodes": []})["episodes"])

    def _do_condition_save(self, message, answer):
        """Without a condition this is a new one, and it goes into the plan."""
        id, name, about = message.get("condition"), clean_text(message["name"], 60), clean_text(message.get("about", ""), 200, False)
        conditions = [dict(one) for one in self.project["conditions"]]
        if id:
            one = next(one for one in conditions if one["id"] == id)
            one |= {"name": kept(name, one["name"]), "about": kept(about, one["about"])}
        else:
            if len(conditions) >= MOST:
                raise Refused("conditions_many", count=MOST)
            id = self._free(known(self.project), "condition")
            conditions.append(_condition(id, name, about))
            plan = self.storage.settings["plan"]
            self.storage.settings["plan"] = plan | {"wanted": [*plan["wanted"], id]}
        self._save(conditions=conditions)
        return {"condition": id}

    def _do_condition_move(self, message, answer):
        """One place up or down in the lists."""
        conditions, at = list(self.project["conditions"]), known(self.project).index(message["condition"])
        to = max(0, min(len(conditions) - 1, at + (1 if message["down"] else -1)))
        conditions[at], conditions[to] = conditions[to], conditions[at]
        self._save(conditions=conditions)

    def _do_condition_delete(self, message, answer):
        id = message["condition"]
        if id == USUAL:                       # episodes without a description count for it
            raise Refused("condition_last")
        if count := self._used(id):
            raise Refused("condition_used", count=count)
        plan = self.storage.settings["plan"]
        self.storage.settings["plan"] = plan | {"wanted": [one for one in plan["wanted"] if one != id]}
        self._save(conditions=[one for one in self.project["conditions"] if one["id"] != id])

    def _do_condition_picture(self, message, answer):
        """The picture from above of this moment shows where the things have to lie."""
        id = message["condition"]
        if id not in known(self.project):
            raise ValueError(id)
        if not message["on"]:
            return self._set_condition(id, picture=None, at=None)
        name = f"places/{id}-{datetime.now():%Y%m%d%H%M%S}.png"

        def saved(found, refusal):
            if refusal:
                return answer(None, refusal)
            self._set_condition(id, picture=name, at=found["at"], virtual=found["virtual"])
            answer({"picture": name})
        self._shoot({"front": name}, saved)
        return LATER

    def _set_condition(self, id, **changes):
        self._save(conditions=[one | changes if one["id"] == id else one for one in self.project["conditions"]])

    def _shoot(self, files, then):
        """The process of the arm owns the cameras, so it saves the pictures."""
        for name in files.values():
            (self.folder / name).parent.mkdir(exist_ok=True)

        def shot(found):
            then(None, found) if "refused" in found else then(found, None)
        self.program._send_to_arm({"cmd": "snapshot", "files": {role: str(self.folder / name) for role, name in files.items()}, "look": self.project["look"]}, shot)

    # Reasons of failures

    def _do_reason_save(self, message, answer):
        reasons, id, name = [dict(one) for one in self.project["reasons"]], message.get("reason"), clean_text(message["name"], 60)
        if id:
            next(one for one in reasons if one["id"] == id)["name"] = name
        else:
            reasons.append({"id": self._free([one["id"] for one in reasons], "reason"), "name": name})
        self._save(reasons=reasons[:MOST])

    def _do_reason_delete(self, message, answer):
        """An old mark keeps its reason, so one that was used stays."""
        id = message["reason"]
        if any(mark.get("reason") == id for one in self.program.records.values() for attempt in one.get("attempts", []) for mark in attempt.get("marks", [])):
            raise Refused("reason_used")
        self._save(reasons=[one for one in self.project["reasons"] if one["id"] != id])

    # What the program looks for in the picture from above

    def _do_look_pick(self, message, answer):
        """A click on the object in the picture that the window shows now."""
        picture = self.program.pictures.get("front")
        if not picture:
            raise Refused("no_picture", device="front")

        def picked(look, refusal):
            if refusal or "refused" in look:
                return answer(None, refusal or look)
            self._new_look(look)
            answer({"at": look["seen"]})
        self.program.data._ask("pick", {"picture": picture, "x": float(message["x"]), "y": float(message["y"])}, picked)
        return LATER

    def _new_look(self, look):
        """Everything that was found before was found by another colour."""
        self._save(look=look, conditions=[one | {"at": None} for one in self.project["conditions"]])
        self.program.data.look_again()

    def _do_look_forget(self, message, answer):
        self._new_look(None)

    def _do_goal(self, message, answer):
        self._save(goal=clean_area(message["area"]) if message["area"] else None)

    # The right view of the cameras

    def _do_view_remember(self, message, answer):
        """The pictures of this moment become the ones that the check compares with."""
        def saved(found, refusal):
            if refusal:
                return answer(None, refusal)
            try:
                for role in ("front", "gripper"):
                    os.replace(self.folder / f"view/{role}.new.png", self.folder / f"view/{role}.png")
            except OSError as error:
                self.program._not_saved(error)
                return answer(None, {"refused": "not_saved"})
            self._save(view={"at": datetime.now().isoformat(timespec="seconds"), "ranges": found["ranges"], "virtual": found["virtual"]})
            self.program.show_reference()
            self.program.log("view_remembered", virtual=found["virtual"])
            answer({})
        self._shoot({role: f"view/{role}.new.png" for role in ("front", "gripper")}, saved)
        return LATER

