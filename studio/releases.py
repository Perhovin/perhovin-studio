"""Which model works, why it was chosen, and sending a model to the internet after a person has seen what goes there."""
import os
import re
from datetime import datetime
from pathlib import Path

from . import privacy
from .child import Child
from .launches import LATER
from .orders import MODELS
from .safety import Refused
from .storage import copy_checked, remove
from .trials import attempts_of, count

PAGE = re.compile(r"^[A-Za-z0-9][\w.-]{0,95}/[A-Za-z0-9][\w.-]{0,95}$")
INSIDE = "pretrained_model/"           # only these files of a model are ever offered
CARD = "README.md"


# In the process of the data

def inspect(content, report):
    """{file: what was found in it}."""
    return {name: privacy.look(Path(content["folder"]) / name) for name in content["files"]}


def stage(content, report):
    """Puts exactly the chosen files into a folder of their own and looks at them once more. Returns what must not be sent."""
    target = Path(content["target"])
    remove(target)
    target.mkdir(parents=True)
    for name in content["files"]:
        copy_checked(Path(content["folder"]) / name, target / Path(name).name, lock=False)
    (target / CARD).write_text(content["card"], encoding="utf-8", newline="\n")
    return [file.name for file in sorted(target.iterdir()) if privacy.has_key(file)]


def card(id, records):
    """The page of a model. Everything in it comes from the records."""
    info, name = records[id], id.split("/")[1].replace("model-", "Model ")
    facts, dataset = info["facts"], next((one for one in info["made_from"] if one.startswith("datasets/")), None)
    learned = records[dataset]["facts"] if dataset in records else {}
    frames = learned.get("numbers", learned).get("frames")                    # of the training part
    rows = []
    for trial, one in records.items():
        if trial.startswith("trials/") and one.get("state") != "open" and id in one["made_from"]:
            for condition in dict.fromkeys(attempt["condition"] for attempt in attempts_of(one)):
                good, all = count(one, id, condition)
                if all:
                    rows.append(f"| {trial.split('/')[1]}{' (virtual arm)' if one.get('virtual') else ''} | {condition.replace('_', ' ')} | {good} of {all} |")
    lines = ["---", "library_name: lerobot", "pipeline_tag: robotics", "tags:", "- robotics", f"- {facts['type'].lower()}", "- so101", "---", "", f"# {name}", "",
             f"{facts['type']} for the robot arm SO-ARM101. It takes two camera pictures of 640x480 (`front` from above, `gripper` from the gripper) and six joint angles, and gives the next joint angles, 30 per second.", "",
             "## Training", "", f"- Steps: {facts['steps']}, batch {facts['batch']}", *([f"- Episodes: {learned.get('training', learned['episodes'])}, {frames} frames, {frames / 30 / 60:.1f} minutes"] if learned else []),
             *([f"- Episodes for validation, not learned from: {learned['validation']}"] if learned.get("validation") else []), "",
             "## Trials", "", *(["| Trial | Condition | Success |", "|---|---|---|", *rows] if rows else ["There were no trials yet."]), "",
             "## Limits", "", "The angles depend on the calibration of the arm. On another arm, or after another calibration, the same numbers mean other poses.", ""]
    return "\n".join(lines)


class Releases:
    def __init__(self, program):
        self.program, self.folder, self.storage = program, program.folder, program.storage
        self.sending, self._child = None, None             # {"model", "page"} while a model is being sent
        self.decisions = []
        self.read()

    def read(self):
        """The decisions stand in the journal, the newest first."""
        events = self.program.journal.of("model_released", "model_returned") if self.program.journal else []
        self.decisions = [{"at": one["at"], "returned": one["code"] == "model_returned", **one["params"]} for one in events]

    def close(self):
        if self._child:
            self._child.kill()
        self._child = self.sending = None

    def state(self):
        return {"decisions": self.decisions, "previous": self.previous(), "sending": self.sending}

    def previous(self):
        """The model that worked before the one that works now was released."""
        now = self.storage.settings["model"]
        old = next((one["old"] for one in self.decisions if one["record"] == now and not one["returned"]), None)
        return old if old in self.program.records else None

    def receive(self, window, message):
        answer = getattr(self, f"_do_{message['cmd']}")(message, lambda result, refusal=None: self.program._answer(window, message, refusal or result))
        if answer is not LATER:
            self.program._answer(window, message, answer)

    def _model(self, id):
        if not id.startswith("models/") or id not in self.program.records:
            raise Refused("no_model")
        return self.program.records[id]

    # Which model works

    def _do_release(self, message, answer):
        id, old = message["model"], self.storage.settings["model"]
        info = self._model(id)
        if info["facts"].get("type") != MODELS["act"]["name"]:
            raise Refused("model_elsewhere")
        if self.program.launches.running:
            raise Refused("moving")
        if id == old:
            raise ValueError("it works already")
        returned = id == self.previous()
        worked = {one["record"] for one in self.decisions} | {one["old"] for one in self.decisions}
        if id not in worked and self.program.causes.unseen(id):
            raise Refused("cases_first")
        self.storage.save(model=id)
        self.program.log("model_returned" if returned else "model_released", {"record": id, "old": old, "reason_text": " ".join(str(message.get("why", "")).split())[:300]})
        self.read()
        self.program.changed()

    # Sending a model to the internet

    def _files(self, id):
        return [name for name in self._model(id)["files"] if name.startswith(INSIDE)]

    def _do_publish_look(self, message, answer):
        """What would be sent. Nothing leaves the computer here."""
        id = message["model"]
        files, described, text = self._files(id), self._model(id)["files"], card(id, self.program.records)

        def looked(found, refusal):
            answer(found and {"files": [{"file": name, "bytes": described[name]["bytes"], "found": found[name]} for name in files], "card": text, "page": self.storage.settings["page"], "key": key_saved()}, refusal)
        self.program.data._ask("inspect", {"folder": str(self.folder / id), "files": files}, looked)
        return LATER

    def _do_publish(self, message, answer):
        """Only after a person has pressed the button under the list. The key is given to the other process and kept nowhere."""
        id, page, chosen = message["model"], str(message["page"]).strip(), list(message["files"])
        if self.sending:
            raise Refused("sending_now")
        if not PAGE.match(page):
            raise Refused("bad_page")
        if not chosen or not set(chosen) <= set(self._files(id)):
            raise ValueError(chosen)
        key, target = str(message.get("key") or "").strip() or None, self.folder / "work" / f"publish-{datetime.now():%Y%m%d%H%M%S%f}"
        if not key and not key_saved():
            raise Refused("no_key")
        self.sending = {"model": id, "page": page}
        self.program.changed()

        def staged(bad, refusal):
            if refusal or bad:
                return self._sent(target, answer, None, refusal or {"refused": "key_found", "params": {"files": bad}})
            self.storage.save(page=page)
            options = {"folder": str(target), "page": page, "private": message.get("private") is not False, "key": key, "message": f"{id.split('/')[1].replace('model-', 'Model ')}", "log": str(self.folder / "logs/publish.log")}
            self._child = Child("publisher", options, lambda report: self._on_report(target, answer, *report), lambda: self._sent(target, answer, None, {"refused": "publish_failed", "params": {"details": "the process ended"}}))
        self.program.data._ask("stage", {"folder": str(self.folder / id), "files": chosen, "target": str(target), "card": card(id, self.program.records)}, staged)
        return LATER

    def _on_report(self, target, answer, kind, content):
        self._child.forget()
        self._child = None
        if kind == "sent":
            self.program.log("model_published", {"record": self.sending["model"], "page": content["page"]})
            return self._sent(target, answer, content, None)
        self._sent(target, answer, None, {"refused": content["code"], "params": {"details": content["details"]}})

    def _sent(self, target, answer, result, refusal):
        self._child = self.sending = None
        self.program.data._clear(target)
        self.program.changed()
        answer(result, refusal)


def key_saved():
    """Whether the library of Hugging Face has a key on this computer. It is not read here."""
    home = Path(os.environ.get("HF_HOME") or Path(os.environ.get("USERPROFILE", "")) / ".cache/huggingface")
    return bool(os.environ.get("HF_TOKEN")) or (home / "token").is_file()
