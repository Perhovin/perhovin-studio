"""Looks for the cause of a failure in the records, repeats a launch without the arm, and keeps failures as cases for every new model."""
import asyncio
import logging
from datetime import datetime

from .launches import LATER
from .safety import Refused
from .storage import move, write_json
from .task import known
from .trials import attempts_of, mark_of


class Causes:
    def __init__(self, program):
        self.program, self.folder, self.storage = program, program.folder, program.storage
        self.checking, self._tasks = None, set()                 # {"model", "done", "count"} while a model goes through the cases

    @property
    def records(self):
        return self.program.records

    def state(self):
        return self.checking

    def receive(self, window, message):
        answer = getattr(self, f"_do_{message['cmd']}")(message, lambda result, refusal=None: self.program._answer(window, message, refusal or result))
        if answer is not LATER:
            self.program._answer(window, message, answer)

    def _later(self, work, answer=None):
        async def run():
            try:
                result, refusal = await work, None
            except Refused as error:
                result, refusal = None, error.answer
            except OSError as error:
                self.program._not_saved(error)
                result, refusal = None, {"refused": "not_saved"}
            if answer:
                answer(result, refusal)
        task = asyncio.create_task(run())
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _asked(self, job, content):
        answered = asyncio.get_running_loop().create_future()
        self.program.data._ask(job, content, lambda result, refusal: answered.done() or answered.set_result((result, refusal)))
        result, refusal = await answered
        if refusal:
            raise Refused(refusal["refused"], **refusal.get("params", {}))
        return result

    def _learned(self, model):
        """The dataset a model was made from."""
        dataset = next((one for one in self.records[model]["made_from"] if one.startswith("datasets/")), None)
        if dataset not in self.records:
            raise Refused("record_gone", record=dataset or model)
        return dataset

    def _launch(self, id):
        if not id.startswith("launches/") or id not in self.records:
            raise Refused("record_gone", record=id)
        return self.records[id]

    # One failure

    def _do_cause(self, message, answer):
        info = self._launch(message["launch"])
        dataset = self._learned(info["model"])
        self._later(self._asked("launch", {"launch": str(self.folder / info["id"]), "dataset": str(self.folder / dataset), "seen": self.program.data.seen(dataset),
                                           "rest": self.program.start_pose(info["model"]), "virtual": info["virtual"]}), answer)
        return LATER

    def _do_replay(self, message, answer):
        """The model answers once more to a launch or to an episode, without the arm."""
        source, episode, model = message["source"], int(message.get("episode", 0)), message["model"]
        if source not in self.records or source.split("/")[0] not in ("launches", "takes", "datasets") or model not in self.records:
            raise Refused("record_gone", record=source)
        self._later(self._replay(model, source, episode), answer)
        return LATER

    async def _replay(self, model, source, episode=0):
        folder = self.folder / source
        found = await self.program.launches.replay(model, folder, episode)
        compared = await self._asked("replayed", {"folder": str(folder), "episode": episode, "rows": found["rows"], "answers": found["answers"], "packed": found["packed"], "dataset": str(self.folder / self._learned(model))})
        return compared | {"model": model, "answers": found["answers"], "rows": found["rows"]}

    # Cases: failures that every new model has to go through

    def cases(self):
        return {id: info for id, info in self.records.items() if id.startswith("cases/")}

    def unseen(self, model):
        """Cases with a recording that this model has not answered yet."""
        return [id for id, info in self.cases().items() if info["launch"] in self.records and model not in info["checks"]]

    def _do_case_save(self, message, answer):
        """An attempt of a trial or a launch becomes a case."""
        trial, launch, number = message.get("trial"), message.get("launch"), message.get("number")
        if trial:
            attempt = attempts_of(self.records[trial])[int(number)]
            mark, launch, condition, virtual = mark_of(attempt), attempt.get("launch"), attempt["condition"], bool(self.records[trial].get("virtual"))
            if number < 0 or not mark or mark["success"]:
                raise ValueError("this attempt did not fail")
        else:
            info = self._launch(launch)
            condition, virtual, number = info["label"], info["virtual"], None
        if condition not in known(self.storage.settings["project"]):
            raise ValueError(condition)
        if any((one["trial"], one["number"], one["launch"]) == (trial, number, launch) for one in self.cases().values()):
            raise Refused("case_known")
        launch = launch if launch in self.records else None
        trash = self.folder / "trash"
        taken = {place.name for place in (self.folder / "cases").iterdir()} | ({place.name.split("-")[1] for place in trash.glob("cases-*")} if trash.exists() else set())
        id = f"cases/{max((int(name) for name in taken if name.isdigit()), default=0) + 1}"
        (self.folder / id).mkdir()
        self._save(id, {"id": id, "made": datetime.now().isoformat(timespec="seconds"), "made_from": [one for one in (trial, launch) if one], "trial": trial, "number": number, "launch": launch, "condition": condition,
                        "virtual": virtual, "checks": {}, "facts": {}, "files": {}})
        self.program.log("case_saved", {"record": id, "condition": condition}, virtual)
        self.program.changed()
        return {"id": id}

    def _save(self, id, info):
        write_json(self.folder / id / "info.json", info)
        self.program.records = self.storage.records()

    def _do_case_delete(self, message, answer):
        id = message["case"]
        if id not in self.cases():
            raise ValueError(id)
        (self.folder / "trash").mkdir(exist_ok=True)
        move(self.folder / id, self.folder / "trash" / f"{id.replace('/', '-')}-{datetime.now():%Y%m%d%H%M%S%f}")
        self.program.records = self.storage.records()
        self.program.log("moved_to_trash", {"name": id})
        self.program.changed()

    def _do_cases_check(self, message, answer):
        if message["model"] not in self.records:
            raise Refused("no_model")
        if self.checking:
            raise Refused("replay_runs")
        self._later(self.check(message["model"]), answer)
        return LATER

    def new_model(self, model):
        """A new model goes through all cases by itself."""
        if self.unseen(model) and not self.checking:
            self._later(self.check(model))

    async def check(self, model):
        waiting = self.unseen(model)
        self.checking = {"model": model, "done": 0, "count": len(waiting)}
        self.program.changed()
        try:
            for number, id in enumerate(waiting):
                found = await self._replay(model, self.records[id]["launch"])
                if id in self.records:
                    info = self.records[id]
                    self._save(id, info | {"checks": info["checks"] | {model: {"at": datetime.now().isoformat(timespec="seconds"), "moments": found["moments"], "usual": found["usual"]}}})
                self.checking = {"model": model, "done": number + 1, "count": len(waiting)}
                self.program.changed()
            if waiting:
                self.program.log("cases_checked", {"model": model, "count": len(waiting)})
        except Refused as error:
            logging.warning("cases: %s", error.answer)
            raise
        finally:
            self.checking = None
            self.program.changed()
