"""The main process: loads models into their process, lets them lead the arm and keeps what was recorded."""
import asyncio
import logging
import secrets
import time
from datetime import datetime
from pathlib import Path

from .child import Child
from .guides import KNOWN
from .orders import MODELS
from .safety import Refused
from .storage import users_of

LATER = object()                      # the answer comes later
LIMITS = {"speed": (10, 100), "every": (10, 100), "seconds": (5, 120)}      # seconds are counted at 100 %: a slower arm needs more time for the same movement
FIRST_SPEED = 50                      # %: a model that has not led the real arm yet
FREE = 1_000_000_000                  # bytes that must stay free
IDLE = 600.0                          # s without a launch: the models leave the memory
LOADS = 90.0                          # s until a model must be there
AT_START = 10.0                       # °: this close to the pose of rest an attempt begins
UNMEASURED = 250.0                    # ms: taken for the slowest answer until it is measured
SMALL = {}                            # filled only by tests: a model on the processor that is warm at once


def clean(settings):
    return {name: max(low, min(high, int(settings[name]))) for name, (low, high) in LIMITS.items()}


class Launches:
    def __init__(self, program):
        self.program, self.folder, self.storage = program, program.folder, program.storage
        self.child, self.address, self.secret = None, None, None
        self.loaded, self.loading, self.problem = {}, [], None        # loaded: {id: {"device", "length", "answers"}}
        self.running, self.last, self.now = None, None, None         # ids of launches. now: the model and the settings of the one that runs
        self._used_at, self._asked_at, self._tasks = 0.0, 0.0, set()
        self._replays, self._number = {}, 0                          # number of a replay: who waits for it

    @property
    def records(self):
        return self.program.records

    def open(self):
        """Launches that were being recorded when the program died: whole ones are kept, the others go to the trash."""
        for place in (self.folder / "work").glob("launch-*"):
            try:
                self.program.data._keep_take(place, False) if (place / "info.json").exists() else self.program.data._throw_away(place, "work")
            except OSError as error:
                logging.warning("%s: %s", place, error)
        self.program.records = self.storage.records()

    def close(self):
        if self.child:
            self.child.kill()
        self.child, self.address, self.loaded, self.loading = None, None, {}, []
        self._forget_replays()

    def leave(self):
        """A training needs the whole memory of the card."""
        if self.running:
            raise Refused("moving")
        self.close()
        self.show()

    def tick(self, now):
        if self.loading and now - self._asked_at > LOADS:
            self._on_failed({"id": self.loading[0], "code": "model_broken", "details": f"no answer for {LOADS:.0f} s"})
            self.close()
            self.show()
        elif self.child and not self.running and not self.loading and not self._replays and now - self._used_at > IDLE:
            self.close()
            self.show()

    def _later(self, work):
        task = asyncio.create_task(work)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    # What the window sees

    def show(self):
        self.program.push("drive", self.state())

    def state(self):
        return {"loaded": self.loaded, "loading": self.loading, "problem": self.problem, "running": self.running, "now": self.now if self.running else None, "last": self.last, "settings": self.storage.settings["drive"], "limits": LIMITS, "counts": KNOWN, "start": {"poses": {id: self.program.start_pose(id) for id in self.records if id.startswith("models/")}, "within": AT_START},
                "known": [id for id in self.records if id.startswith("models/") and self._key(id) in self.storage.settings["tried"]]}

    def _key(self, model):
        return self.program._key(["model", model])

    # The process of the models

    def need(self, *models):
        """Loads what is not in the memory yet."""
        if self.program.training and self.program.training.running:
            raise Refused("training_card")
        self._used_at = now = time.monotonic()
        if self.running and self.loaded and any(id not in self.loaded for id in models):         # the model that leads would wait for the card and answer too late
            raise Refused("moving")
        for id in models:
            info = self.records.get(id)
            if not id.startswith("models/") or not info:
                raise Refused("no_model")
            if info["facts"].get("type") != MODELS["act"]["name"]:
                raise Refused("model_elsewhere")
            if id in self.loaded or id in self.loading:
                continue
            if self.child is None:
                self.secret = secrets.token_bytes(32)
                self.child = Child("model_process", {"log": str(self.folder / "logs/model.log"), "key": self.secret} | SMALL, lambda report: self._on_report(*report), self._on_end)
            self.problem, self._asked_at = None, now
            self.loading = [*self.loading, id]
            self.child.send({"cmd": "load", "id": id, "folder": str(self.folder / id / "pretrained_model")})
        self.show()

    def _on_report(self, kind, content):
        if kind == "address":
            self.address = content
        else:
            getattr(self, f"_on_{kind}")(content)
        self.show()

    def _on_loaded(self, content):
        id = content.pop("id")
        self.loading = [one for one in self.loading if one != id]
        self.loaded = self.loaded | {id: content}
        self._used_at = self._asked_at = time.monotonic()

    def _on_measured(self, content):
        if content["id"] in self.loaded:
            self.loaded = self.loaded | {content["id"]: self.loaded[content["id"]] | {"answers": {key: content[key] for key in ("usual", "worst", "count")}}}

    def _on_failed(self, content):
        self.loading = [one for one in self.loading if one != content["id"]]
        self.problem = content
        self.program.log("model_failed", {"model": content["id"], "cause": content["code"]})

    def _on_end(self):
        """The process died. The arm notices it by itself and stops."""
        lost, self.child = self.loading or [*self.loaded], None
        self.address, self.loaded, self.loading = None, {}, []
        self._forget_replays()
        if lost:
            self._on_failed({"id": lost[0], "code": "model_broken", "details": "the process of the model ended"})
        self.show()

    # Asking a model again without the arm

    async def replay(self, model, folder, episode=0):
        """{"rows", "answers", "packed"}: what the model answers to recorded pictures."""
        if self.running:
            raise Refused("moving")
        self.need(model)
        while model in self.loading:
            await asyncio.sleep(0.1)
        if model not in self.loaded:
            raise Refused("replay_failed", details=(self.problem or {}).get("details", ""))
        self._number, answered = self._number + 1, asyncio.get_running_loop().create_future()
        self._replays[self._number] = answered
        self.child.send({"cmd": "replay", "number": self._number, "id": model, "folder": str(folder), "episode": episode})
        found = await answered
        self._used_at = time.monotonic()
        if "answers" not in found:
            raise Refused("replay_failed", details=found["details"])
        return found

    def _on_replayed(self, content):
        if answered := self._replays.pop(content["number"], None):
            answered.done() or answered.set_result(content)

    def _forget_replays(self):
        waiting, self._replays = self._replays, {}
        for answered in waiting.values():
            answered.done() or answered.set_result({"details": "the process of the model ended"})

    # Commands

    def receive(self, window, message):
        answer = getattr(self, f"_do_{message['cmd']}")(message, lambda result, refusal=None: self.program._answer(window, message, refusal or result))
        if answer is not LATER:
            self.program._answer(window, message, answer)

    def _do_drive_open(self, message, answer):
        """A screen that needs these models was opened."""
        self.need(*message["models"][:2])

    def _do_drive_set(self, message, answer):
        self.storage.save(drive=clean(self.storage.settings["drive"] | message["settings"]))
        self.show()

    def _do_drive(self, message, answer):
        self.start(message["model"], self.storage.settings["drive"], answer)
        return LATER

    def _do_launch_delete(self, message, answer):
        id = message["launch"]
        if not id.startswith("launches/") or id not in self.records:
            raise ValueError(id)
        if users := users_of(id, self.records):
            raise Refused("record_used", record=users)
        self.program.data.delete(id, answer)
        return LATER

    def ready(self, model, settings, trial=None):
        """Everything that can be known before the arm is asked. Returns the speed in percent."""
        live, real = self.program.live, not (self.program.live and self.program.live["arm"] == "virtual")
        self.need(model)
        if model not in self.loaded or self.loading or not self.address:          # also while another one is loaded: both want the card
            raise Refused("model_loads")
        if self.running:
            raise Refused("moving")
        if self._replays:                                            # both would wait for the same card
            raise Refused("replay_runs")
        if self.program.calibration not in self.records[model].get("made_from", []):
            raise Refused("model_calibration")
        if self.program._free() < FREE:
            raise Refused("disk_full")
        new = real and self._key(model) not in self.storage.settings["tried"]
        if trial and new:
            raise Refused("model_new")
        if trial and live and not self.at_start(model):
            raise Refused("not_at_start")
        return min(settings["speed"], FIRST_SPEED) if new else settings["speed"]

    def at_start(self, model):
        """Whether the arm stands where the episodes begin that the model learned from."""
        position, start = self.program.live["arms"]["follower"].get("position"), self.program.start_pose(model)
        return bool(position) and max(abs(a - b) for a, b in zip(position[:5], start)) < AT_START

    def start(self, model, settings, answer, trial=None, label="usual"):
        """trial: {"id", "number"} of the attempt, so that the launch knows where it belongs."""
        speed, now = self.ready(model, settings, trial), datetime.now()
        stamp = f"{now:%Y-%m-%d-%H%M%S}"
        while any((self.folder / f"{kind}/{stamp}").exists() for kind in ("launches", "takes")) or (self.folder / f"work/launch-{stamp}").exists():
            stamp += "-2"
        id, made, calibration, task = f"launches/{stamp}", now.isoformat(timespec="seconds"), self.program.calibration, self.storage.settings["plan"]["task"]
        info = {"id": id, "made": made, "made_from": [model, calibration], "model": model, "settings": settings | {"speed": speed}, "label": label, "code": self.program.training and self.program.training.code} | ({"trial": trial} if trial else {})
        take = {"id": f"takes/{stamp}", "folder": str(self.folder / f"work/take-{stamp}"), "made": made, "made_from": [calibration, id], "task": task, "label": label}

        def answered(refusal):
            if refusal:
                self.running = None
                self.show()
                return answer(None, refusal)
            answer({"id": id})
        self.program._send_to_arm({"cmd": "drive", "address": self.address, "secret": self.secret, "model": model, "trial": trial, "key": self._key(model), "rate": speed / 100, "every": settings["every"], "longest": settings["seconds"] * 100 / speed, "slowest": self.loaded[model].get("answers", {}).get("worst", UNMEASURED),
                                   "folder": str(self.folder / f"work/launch-{stamp}"), "info": info, "corrected": take, "look": self.storage.settings["project"]["look"]}, answered)
        self.running, self.last, self._used_at = id, None, time.monotonic()
        self.now = {"model": model} | info["settings"]
        self.show()
        return id

    # What was recorded

    def on_launch(self, content):
        """The process of the arm has closed the record of a launch."""
        self._later(self._save(content))

    def arm_ended(self):
        """The process of the arm died, so it will not report the end of its launch any more."""
        if self.running and not self._tasks:                         # a record that is already being saved goes on
            self._later(self._save({"folder": str(self.folder / f"work/launch-{self.running.split('/')[1]}"), "saved": False, "takes": []}))

    async def _save(self, content):
        place, id = Path(content["folder"]), f"launches/{Path(content['folder']).name.removeprefix('launch-')}"
        saved = content["saved"]
        try:
            if saved:
                await asyncio.to_thread(self.program.data._keep_take, place, False)
                for folder in content["takes"]:
                    await asyncio.to_thread(self.program.data._keep_take, Path(folder), False)
            else:
                await asyncio.to_thread(self.program.data._throw_away, place, "work")
        except OSError as error:
            self.program._not_saved(error)
            saved = False
        if "error" in content:
            self.program._problem("take_failed", {}, content["error"])
        self.program.records = self.storage.records()
        self.running, self.last, self._used_at = None, id if saved else None, time.monotonic()
        if saved:
            facts = self.records[id]["facts"]
            self.program.log("launch_saved", {"record": id, "seconds": round(facts["frames"] / 30, 1), "episodes": len(content["takes"])}, content["virtual"])
        if self.program.trials:
            self.program.trials.on_launch(id, saved)
        self.show()
        self.program.changed()
