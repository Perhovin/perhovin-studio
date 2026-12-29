"""Trials: a plan that is fixed before the start, attempts of one or two models in mixed order, marks with their history."""
import random
from datetime import datetime

from .launches import LATER, clean
from .safety import Refused
from .storage import users_of, write_json
from .task import REASONS, known

LIMITS = {"per": (1, 20), "threshold": (50, 100)}


def mixed(conditions, per, models, random):
    """Every condition and model as often as planned, in random order."""
    plan = [{"condition": condition, "model": model} for condition in conditions for _ in range(per) for model in models]
    random.shuffle(plan)
    return plan


def mark_of(attempt):
    """The newest mark of an attempt, None before the first one. Attempts from outside have one mark."""
    if attempt.get("marks"):
        return attempt["marks"][-1]
    return {"success": attempt["success"], "reason": None} if "success" in attempt else None


def attempts_of(info):
    return info["attempts"] if "attempts" in info else info["facts"]["attempts"]


def count(info, model=None, condition=None):
    """(successes, attempts) of what was marked."""
    marks = [mark_of(one) for one in attempts_of(info) if (model is None or one.get("model", model) == model) and (condition is None or one["condition"] == condition)]
    return sum(bool(mark and mark["success"]) for mark in marks), sum(mark is not None for mark in marks)


class Trials:
    def __init__(self, program):
        self.program, self.folder, self.storage = program, program.folder, program.storage

    @property
    def records(self):
        return self.program.records

    def receive(self, window, message):
        answer = getattr(self, f"_do_{message['cmd']}")(message, lambda result, refusal=None: self.program._answer(window, message, refusal or result))
        if answer is not LATER:
            self.program._answer(window, message, answer)

    def _save(self, id, info):
        write_json(self.folder / id / "info.json", info)
        self.program.records = self.storage.records()
        self.program.changed()

    def open_one(self):
        """The trial that is not over, or None."""
        return next((id for id, info in self.records.items() if id.startswith("trials/") and info.get("state") == "open"), None)

    def _do_trial_new(self, message, answer):
        """Fixes the plan. Nothing of it can be changed afterwards."""
        if self.open_one():
            raise Refused("trial_open")
        conditions, models = [c for c in known(self.storage.settings["project"]) if c in message["conditions"]], list(dict.fromkeys(message["models"]))
        per, threshold = (max(low, min(high, int(message[name]))) for name, (low, high) in LIMITS.items())
        if not conditions or not 1 <= len(models) <= 2 or any(id not in self.records or not id.startswith("models/") for id in models):
            raise ValueError(message)
        calibration = self.program.calibration
        if any(calibration not in self.records[id].get("made_from", []) for id in models):
            raise Refused("model_calibration")
        self.program.launches.need(*models)
        trash, taken = self.folder / "trash", {place.name for place in (self.folder / "trials").iterdir()}
        taken |= {place.name.split("-")[1] for place in trash.glob("trials-*")} if trash.exists() else set()
        id = f"trials/{max((int(name) for name in taken if name.isdigit()), default=0) + 1}"
        (self.folder / id).mkdir()
        virtual = bool(self.program.live and self.program.live["arm"] == "virtual")
        self._save(id, {"id": id, "made": datetime.now().isoformat(timespec="seconds"), "made_from": [*models, calibration], "state": "open", "virtual": virtual, "conditions": conditions, "per": per, "threshold": threshold, "models": models,
                        "settings": clean(self.storage.settings["drive"] | message.get("settings", {})), "plan": mixed(conditions, per, models, random.SystemRandom()), "attempts": [], "void": [], "facts": {}, "files": {}})
        self.program.log("trial_started", {"record": id, "count": len(conditions) * per * len(models)}, virtual)
        return {"id": id}

    def _open(self, message):
        id = message["trial"]
        if id != self.open_one():
            raise ValueError(id)
        return id, self.records[id]

    def _waits_for_mark(self, info):
        return bool(info["attempts"]) and mark_of(info["attempts"][-1]) is None

    def _do_trial_start(self, message, answer):
        """The next attempt. The window does not learn which model leads."""
        id, info = self._open(message)
        if self._waits_for_mark(info):
            raise Refused("mark_first")
        if info["virtual"] != bool(self.program.live and self.program.live["arm"] == "virtual"):
            raise Refused("trial_other_arm")
        if self.program.calibration not in info["made_from"]:
            raise Refused("model_calibration")
        number = len(info["attempts"])
        step = info["plan"][number]
        self.program.launches.start(step["model"], info["settings"], answer, {"id": id, "number": number}, step["condition"])
        return LATER

    def on_launch(self, launch, saved):
        """The record of a launch is there. When it belongs to an attempt, the attempt waits for its mark."""
        trial = self.records.get(launch, {}).get("trial") if saved else None
        if not trial or trial["id"] != self.open_one():
            return
        info = self.records[trial["id"]]
        if trial["number"] == len(info["attempts"]):
            self._save(trial["id"], info | {"attempts": [*info["attempts"], info["plan"][trial["number"]] | {"launch": launch, "marks": []}], "made_from": [*info["made_from"], launch]})

    def _mark(self, message):
        if not isinstance(message["success"], bool) or message.get("reason") not in (None, *REASONS, *(one["id"] for one in self.storage.settings["project"]["reasons"])):
            raise ValueError(message)
        return {"at": datetime.now().isoformat(timespec="seconds"), "success": message["success"], "reason": None if message["success"] else message.get("reason")}

    def _do_trial_mark(self, message, answer):
        id, info = self._open(message)
        if not self._waits_for_mark(info):
            raise ValueError("nothing to mark")
        attempts = [*info["attempts"][:-1], info["attempts"][-1] | {"marks": [self._mark(message)]}]
        over = len(attempts) == len(info["plan"])
        self._save(id, info | {"attempts": attempts} | ({"state": "finished"} if over else {}))
        if over:
            self._finished(id)

    def _do_trial_void(self, message, answer):
        """Something went wrong that the model is not to blame for. The newest attempt, marked or not, stays in the record and is made again."""
        id, info = self._open(message)
        if self.program.launches.running:
            raise Refused("moving")
        if message.get("number", len(info["attempts"]) - 1) != len(info["attempts"]) - 1 or not info["attempts"]:
            raise ValueError("only the newest attempt can be repeated")
        if cases := [name for name, one in self.records.items() if name.startswith("cases/") and (one.get("trial"), one.get("number")) == (id, len(info["attempts"]) - 1)]:
            raise Refused("record_used", record=cases)
        self._save(id, info | {"attempts": info["attempts"][:-1], "void": [*info["void"], info["attempts"][-1]]})
        self.program.log("attempt_void", {"record": id, "number": len(info["attempts"])}, info["virtual"])

    def _do_trial_end(self, message, answer):
        """Ends the trial before its plan is done. What was marked stays, and the result says that it is not whole."""
        id, info = self._open(message)
        if self._waits_for_mark(info):
            raise Refused("mark_first")
        self._save(id, info | {"state": "ended"})
        self._finished(id)

    def _do_trial_delete(self, message, answer):
        """The trial goes to the trash together with its launches. What a saved failure or an episode was made from stays."""
        id = message["trial"]
        info = self.records[id]
        if not id.startswith("trials/"):
            raise ValueError(id)
        if self.program.launches.running:
            raise Refused("moving")
        if users := users_of(id, self.records):
            raise Refused("record_used", record=users)
        if info.get("state") == "open":                       # when it comes back from the trash, another one may be open
            waits = info["attempts"][-1:] if self._waits_for_mark(info) else []
            self._save(id, info | {"state": "ended", "attempts": info["attempts"][:len(info["attempts"]) - len(waits)], "void": [*info["void"], *waits]})
        launches = [one["launch"] for one in (*attempts_of(info), *info.get("void", [])) if one.get("launch") in self.records]
        self.program.data.delete(id, answer, [one for one in launches if users_of(one, self.records) == [id]])
        return LATER

    def _finished(self, id):
        info = self.records[id]
        good, all = count(info)
        self.program.log("trial_finished", {"record": id, "good": good, "count": all}, info["virtual"])

    def _do_mark_change(self, message, answer):
        """The old mark stays in the history."""
        id, number = message["trial"], int(message["number"])
        info = self.records[id]
        attempts = [dict(one) for one in attempts_of(info)]
        attempt = attempts[number]
        old = mark_of(attempt)
        if not id.startswith("trials/") or number < 0 or old is None:
            raise ValueError(message)
        attempt["marks"] = [*(attempt.get("marks") or [old | {"at": info["made"]}]), self._mark(message)]
        self._save(id, info | ({"attempts": attempts} if "attempts" in info else {"facts": info["facts"] | {"attempts": attempts}}))
        if old["success"] != message["success"]:
            self.program.log("mark_changed", {"record": id, "number": number + 1}, info.get("virtual", False))
