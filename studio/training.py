"""Training: runs with their numbers, the process that trains, models made of checkpoints, and packages for another computer."""
import asyncio
import json
import logging
import os
import re
import secrets
import shutil
import subprocess
import sys
import threading
import zipfile
from datetime import datetime
from pathlib import Path

import psutil

from . import orders, recipes, trainer
from .safety import Refused
from .projects import first_program
from .storage import LOCAL, copy_checked, file_hash, move, read_json, remove, users_of, write_json

LATER = object()                       # the answer comes later
CACHE = LOCAL / "training"             # short, because the libraries add long names to it
WEIGHTS = "hub/checkpoints/resnet18-f37072fd.pth"      # start values of the eyes of ACT, taught on ImageNet. The name holds the first letters of the checksum
CHECKPOINT = 620_000_000               # bytes, measured with ACT. Used until a probe has measured it
FREE = 2_000_000_000                   # bytes that must stay free on the disk
LOOK = 2.0                             # s between two looks at the graphics card
FLAGS = subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS       # the arm goes first
SMALL = []             # words of a tiny model, only the tests put them here
TAKEN_BACK = re.compile(r"result\.json|events\.jsonl|training/checkpoints/\d+/(done\.json|pretrained_model/[\w.-]+\.(json|safetensors))")


class Trainer:
    """trainer.py in a process of its own. When this program dies, it still saves a checkpoint and leaves."""

    def __init__(self, folder, on_report, on_end):
        self._loop, self._on_report, self._on_end = asyncio.get_running_loop(), on_report, on_end
        python = Path(sys.executable).with_name("python.exe")          # not pythonw.exe: that one has no output
        self._process = subprocess.Popen([str(python), trainer.__file__, str(folder), "--program"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=FLAGS)
        threading.Thread(target=self._read, daemon=True, name="trainer").start()

    def _read(self):
        for line in self._process.stdout:
            try:
                report = json.loads(line)
            except ValueError:
                continue
            self._tell(lambda report=report: self._on_report(report))
        self._process.wait()
        self._tell(lambda: self._on_end())

    def _tell(self, function):
        try:
            self._loop.call_soon_threadsafe(function)
        except RuntimeError:
            pass                      # this program is closing

    def stop(self):
        try:
            self._process.stdin.write(b"stop\n")
            self._process.stdin.flush()
        except OSError:
            pass                      # it has just ended

    def leave(self):
        """The end of its input means "stop" too. Nobody waits for it."""
        self._on_report, self._on_end = (lambda report: None), (lambda: None)
        try:
            self._process.stdin.close()
        except OSError:
            pass

    def kill(self):
        self.leave()
        self._process.kill()


def code_version():
    """Which code trains: the commit, and whether something was changed after it."""
    def git(*words):
        return subprocess.run(["git", "-C", str(Path(__file__).parent), *words], capture_output=True, text=True, timeout=10, creationflags=subprocess.CREATE_NO_WINDOW, check=True).stdout.strip()
    try:
        return {"commit": git("rev-parse", "--short", "HEAD"), "changed": bool(git("status", "--porcelain", "."))}
    except (OSError, subprocess.SubprocessError):
        return {"commit": None, "changed": None}


class Training:
    def __init__(self, program):
        self.program, self.folder, self.storage = program, program.folder, program.storage
        self.runs, self.probes = {}, {}        # run: its numbers. key of the settings: what a probe has measured
        self.running, self.trainer = None, None      # id of the run, or "probe"
        self.probing = None                    # {"settings", "run", "problem"}
        self.live, self.card, self.busy, self.code = None, None, None, None
        self._card, self._looked, self._tasks, self._left_behind = trainer.Card(), 0.0, set(), {}

    @property
    def records(self):
        return self.program.records

    # Start and end

    def open(self):
        (self.folder / "work").mkdir(exist_ok=True)
        for place in [*(self.folder / "work").glob("run-*"), *(self.folder / "work").glob("model-*")]:
            self._clear(place)                 # copies of unfinished work
        try:
            self.probes = read_json(self.folder / "cache/probes.json")
        except (OSError, ValueError):
            self.probes = {}
        self.records_changed()
        for id in [name for name in self.records if name.startswith("runs/")]:
            self._read(id)
        self._later(self._ask_code())

    async def _ask_code(self):
        self.code = await asyncio.to_thread(code_version)

    def records_changed(self):
        self.show()

    def returned(self, id):
        """A record came back from the trash."""
        if id.startswith("runs/"):
            self._read(id)
        self.show()

    def _read(self, id):
        try:
            run = orders.read(self.folder / id / trainer.EVENTS)
        except OSError:
            run = orders.nothing()
        self.runs[id] = run
        if run["state"] == "running":          # the program ended before the run did
            if self._alive(run["pid"]):
                self._left_behind[id] = run["pid"]           # it is still saving
            else:
                self._interrupted(id)

    @staticmethod
    def _alive(pid):
        try:
            return "trainer.py" in " ".join(psutil.Process(pid).cmdline())
        except (psutil.Error, ValueError, TypeError):
            return False

    def _interrupted(self, id):
        """Nobody wrote its end: the computer was switched off, or the process was closed by force."""
        events = self.folder / id / trainer.EVENTS
        at = datetime.fromtimestamp(events.stat().st_mtime).isoformat(timespec="seconds")
        with open(events, "a", encoding="utf-8", newline="\n") as file:
            file.write("\n" + json.dumps({"kind": "end", "at": at, "state": "failed", "step": self.runs[id]["step"], "code": "training_interrupted", "details": ""}) + "\n")
        self.runs[id] = orders.read(events)
        self.program.log("training_failed", {"record": id, "step": self.runs[id]["step"], "cause": "training_interrupted"})

    def close(self):
        if self.trainer:
            self.trainer.leave()
        self.trainer = self.running = None

    @staticmethod
    def _clear(place):
        try:
            remove(place)
        except OSError as error:
            logging.warning("%s: %s", place, error)

    def _later(self, work):
        task = asyncio.create_task(work)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    def tick(self, now):
        if now - self._looked < LOOK or not self.program.windows:
            return
        self._looked = now
        for id, pid in list(self._left_behind.items()):
            if not self._alive(pid):
                del self._left_behind[id]
                self._read(id)
                self.show()
        if not self.trainer:
            battery, card = psutil.sensors_battery(), self._card.look()
            seen = {"card": card, "plugged": battery.power_plugged if battery else True}
            if self.card != seen:
                self.card = seen
                self.program.push("trainer", self.news())

    # What the window sees

    def show(self):
        self.program.push("training", self.state())
        self.program.push("trainer", self.news())

    def news(self):
        """The part that changes all the time."""
        return (self.card or {"card": None, "plugged": True}) | {"running": self.running, "live": self.live}

    @property
    def settings(self):
        """The dataset in use is taken as long as the person has not chosen another one."""
        chosen = orders.START | self.storage.settings["training"]
        return chosen if chosen["dataset"] in self.records else chosen | {"dataset": self.storage.settings["dataset"]}

    def _episodes(self, dataset):
        """(task, validation) of every episode in the order of the version."""
        info = self.records[dataset]
        if "recipe" not in info:
            return [(None, False)] * info["facts"]["episodes"]
        return [(self.records.get(one["source"], {}).get("task") or self.storage.settings["plan"]["task"], one["validation"]) for one in recipes.used(info["recipe"])]

    @staticmethod
    def _key(settings):
        return f"{settings['dataset']} {settings['model']} {settings['batch']}"

    def _forecast(self):
        """What will come out of the settings on the screen."""
        settings = self.settings
        facts, episodes = self.records[settings["dataset"]]["facts"], self._episodes(settings["dataset"])
        held, probe = orders.held_back(episodes), self.probes.get(self._key(settings))
        frames = facts["numbers"]["frames"] if "numbers" in facts else facts["frames"]
        every, steps = orders.pace(settings["steps"], settings["save"]), settings["steps"]
        saves = steps // every["save"] + (steps % every["save"] > 0)
        return {"frames": frames, "epochs": steps * settings["batch"] / frames, "enough": -(-5 * frames // settings["batch"] // 500) * 500, "validation": sum(one for _, one in episodes), "split": held is not None,
                "seconds": probe and orders.remaining(settings, 0, probe, held), "probe": probe, "saves": saves, "every": every["save"], "bytes": saves * (probe or {}).get("bytes", CHECKPOINT)}

    def state(self):
        ready = self.settings["dataset"] in self.records
        return {"settings": self.settings if ready else None, "forecast": self._forecast() if ready else None, "runs": self.runs, "probing": self.probing, "busy": self.busy,
                "models": {name: {key: model[key] for key in ("name", "memory", "rate", "here")} for name, model in orders.MODELS.items()}, "limits": orders.LIMITS, "rates": orders.RATES, "start": orders.START}

    def receive(self, window, message):
        answer = getattr(self, f"_do_{message['cmd']}")(message, lambda result, refusal=None: self.program._answer(window, message, refusal or result))
        if answer is not LATER:
            self.program._answer(window, message, answer)

    def _do_training(self, message, answer):
        """The screen "Train" was opened."""
        self.show()

    def _do_train_set(self, message, answer):
        settings = orders.clean(self.settings | message["settings"])
        if not settings["dataset"].startswith("datasets/") or settings["dataset"] not in self.records:
            raise ValueError(settings)
        self.storage.save(training=settings)
        if self.probing and self.probing["problem"]:
            self.probing = None
        self.show()

    # Orders

    def _ready(self, model, need):
        """Refuses what would fail later."""
        if self.trainer or self.busy or self._left_behind:
            raise Refused("training_runs")
        if self.program.launches:
            self.program.launches.leave()
        if not orders.MODELS[model]["here"]:
            raise Refused("model_elsewhere")
        if not SMALL and not (self._card.look()):
            raise Refused("no_card")
        if self.program._free() < need + FREE:
            raise Refused("disk_full")

    def _weights(self):
        """The start values are kept with the data, so that a training never needs the internet."""
        kept, usual = self.folder / "weights" / WEIGHTS, Path.home() / ".cache/torch" / WEIGHTS
        if SMALL or kept.exists():
            return
        places = [usual, *(place / "weights" / WEIGHTS for place in (*self.program.projects.root.glob("*"), first_program()))]
        known = next((file for file in places if file.exists() and file_hash(file).startswith(WEIGHTS[-12:-4])), None)
        if not known:
            raise Refused("no_weights", file=str(usual))
        copy_checked(known, kept)

    def _order(self, folder, settings, probe=False):
        """Writes what the trainer has to do. {dataset} is the place of the version on this computer."""
        held = orders.held_back(self._episodes(settings["dataset"]))
        if held is None:
            raise Refused("split_impossible")
        info = self.records[settings["dataset"]]
        words = orders.arguments(settings, folder.name, held, info["recipe"]["augmentation"] if "recipe" in info else recipes.AUGMENTATION | {"on": False}, probe=probe)
        write_json(folder / trainer.ORDER, {"arguments": [word.replace("{dataset}", (self.folder / settings["dataset"] / "lerobot").as_posix()) for word in words] + SMALL,
                                           "weights": str(self.folder / "weights"), "cache": str(CACHE)})
        return words, held

    def _name(self, kind, word):
        """The next free number. Numbers in the trash are not given again."""
        names = [place.name for place in (self.folder / kind).iterdir()] + [place.name for place in (self.folder / "trash").glob(f"{kind}-*")]
        numbers = [int(found[1]) for name in names if (found := re.search(rf"{word}-(\d+)", name))]
        return f"{word}-{max(numbers, default=0) + 1}"

    def _new_run(self, settings, away=None):
        id = f"runs/{self._name('runs', 'run')}"
        place, folder = self.folder / "work" / id.split("/")[1], self.folder / id
        self._clear(place)
        place.mkdir(parents=True)
        words, held = self._order(place, settings)
        settings = {name: value for name, value in settings.items() if name != "save"}           # it does not change what is learned, and the arguments have it
        info = {"id": id, "made": datetime.now().isoformat(timespec="seconds"), "made_from": [settings["dataset"]], "settings": settings, "held": held, "arguments": words, "code": self.code} | ({"away": away} if away else {})
        write_json(place / "info.json", info | {"files": {}})
        move(place, folder)
        self.program.records = self.storage.records()
        self.runs[id] = orders.nothing()
        return id

    # A probe

    def _do_train_probe(self, message, answer):
        """A hundred steps, one check and one checkpoint with the chosen settings. Its folder is thrown away, its numbers stay."""
        settings, place = self.settings, self.folder / "work/run-probe"
        self._ready(settings["model"], CHECKPOINT)
        self._weights()
        self._clear(place)
        place.mkdir(parents=True)
        self._order(place, settings, probe=True)
        self.probing = {"settings": settings, "problem": None}
        run = orders.nothing()

        def report(event):
            if event["kind"] == "live":
                return self._on_live(event, orders.PROBE["steps"], None)
            orders.follow(run, event)

        def end():
            self.trainer = self.running = self.live = None
            stopped = self.probing["stopping"] if "stopping" in self.probing else False
            if run["state"] == "finished" and len(run["speeds"]) > 1:
                self.probes[self._key(settings)] = orders.measured(run)
                self._keep_probes()
                self.probing = None
                self.program.log("probe_finished", {"seconds": round(self.probes[self._key(settings)]["step"], 3), "memory": self.probes[self._key(settings)]["memory"] or 0, "batch": settings["batch"]})
            elif stopped:
                self.probing = None
            else:
                self.probing |= {"problem": run["problem"] or {"code": "training_failed", "details": f"{run['state']}, {run['step']}"}}
            self._later(self._clear_later(place))
            self.show()
        self._begin("probe", place, report, end)

    async def _clear_later(self, place):
        """The readers of pictures notice the end of their master after some seconds and only then let the files go."""
        for _ in range(20):
            if not self.trainer:
                await asyncio.to_thread(self._clear, place)
            if not place.exists():
                return
            await asyncio.sleep(1)

    def _keep_probes(self):
        try:
            (self.folder / "cache").mkdir(exist_ok=True)
            write_json(self.folder / "cache/probes.json", self.probes)
        except OSError as error:
            self.program._not_saved(error)

    # A run

    def _begin(self, running, folder, report, end):
        self._clear(CACHE)
        self.running, self.live = running, {"step": 0, "steps": 0, "phase": "starting", "stopping": False, "left": None, "seconds": None}
        self.trainer = Trainer(folder, report, end)
        self.show()

    def _on_live(self, event, steps, left):
        self.live = {"step": event["step"], "steps": steps, "phase": event["phase"], "stopping": event["stopping"], "left": left, "seconds": event["seconds"]}
        self.card = {"card": event["card"], "plugged": (self.card or {}).get("plugged", True)}
        if (battery := psutil.sensors_battery()) is not None:
            self.card["plugged"] = battery.power_plugged
        self.program.push("trainer", self.news())

    def _settings_of(self, id):
        """Of a run, in the form of the settings on the screen."""
        info = self.records[id]
        return info["settings"] | {"save": orders.saves_every(info["arguments"])}

    def _train(self, id):
        run, settings, held = self.runs[id], self._settings_of(id), self.records[id]["held"]

        def report(event):
            if event["kind"] == "live":
                pace = self._pace(id, event["seconds"])
                return self._on_live(event, settings["steps"], pace and orders.remaining(settings, event["step"], pace, held))
            orders.follow(run, event)
            if event["kind"] == "start" and event["step"]:
                self.program.log("training_continued", {"record": id, "step": event["step"]})
            self.show()

        def end():
            self.trainer = self.running = self.live = None
            if run["state"] == "running":             # it died without a word
                self._interrupted(id)
            else:
                self._ended(id)
            self.show()
        self._begin(id, self.folder / id, report, end)

    def _pace(self, id, seconds):
        """Seconds for a step, a check and a checkpoint: from this run, and before they are known from the probe."""
        run, probe = self.runs[id], self.probes.get(self._key(self.records[id]["settings"])) or {}
        pace = {"step": seconds or probe.get("step"), "check": run["check_seconds"] or probe.get("check"), "save": run["save_seconds"] or probe.get("save")}
        return pace if pace["step"] else None if None in pace.values() else pace

    def _ended(self, id):
        run, settings = self.runs[id], self.records[id]["settings"]
        if run["state"] == "finished":
            if len(run["speeds"]) > 1 and run["check_seconds"] is not None:
                self.probes[self._key(settings)] = orders.measured(run)         # longer than any probe, and with a hot card
                self._keep_probes()
            self.program.log("training_finished", {"record": id, "step": run["step"], "minutes": round(run["worked"] / 60), "error": round(run["train"][-1][1], 3) if run["train"] else "–", "check": round(run["check"][-1][1], 3) if run["check"] else "–"})
        elif run["state"] == "stopped":
            self.program.log("training_stopped", {"record": id, "step": run["step"]})
        else:
            self.program.log("training_failed", {"record": id, "step": run["step"], "cause": run["problem"]["code"]})

    def _do_train_start(self, message, answer):
        settings = self.settings
        self._ready(settings["model"], self._forecast()["bytes"])
        self._weights()
        id = self._new_run(settings)
        self.probing = None
        self.program.log("training_started", {"record": id, "dataset": settings["dataset"], "steps": settings["steps"], "batch": settings["batch"]})
        self._train(id)
        self.program.changed()
        return {"id": id}

    def _run(self, message):
        id = message["run"]
        if not id.startswith("runs/") or id not in self.records:
            raise ValueError(id)
        return id

    def _do_train_stop(self, message, answer):
        if self.trainer:
            if self.running == "probe":
                self.probing["stopping"] = True
            self.trainer.stop()

    def _do_train_continue(self, message, answer):
        """Goes on from the last whole checkpoint. Without one the run begins again."""
        id = self._run(message)
        info, run = self.records[id], self.runs[id]
        if run["state"] == "finished" or "away" in info or "model" in info:
            raise ValueError(id)
        settings = self._settings_of(id)
        self._ready(settings["model"], (1 + (settings["steps"] - run["step"]) // orders.pace(settings["steps"], settings["save"])["save"]) * CHECKPOINT)
        self._weights()
        if settings["dataset"] not in self.records:
            raise Refused("record_gone", record=settings["dataset"])
        self._order(self.folder / id, settings)              # the data folder may have another place now
        if not trainer.checkpoints(self.folder / id):
            self._clear(self.folder / id / trainer.TRAINING)
        self._train(id)

    def _do_run_delete(self, message, answer):
        id = self._run(message)
        if id == self.running or id in self._left_behind:
            raise Refused("training_runs")
        if users := users_of(id, self.records) or ([self.records[id]["model"]] if "model" in self.records[id] else []):
            raise Refused("record_used", record=users)
        (self.folder / "trash").mkdir(exist_ok=True)
        try:
            move(self.folder / id, self.folder / "trash" / f"runs-{id.split('/')[1]}-{datetime.now():%Y%m%d%H%M%S%f}")
        except PermissionError:                                     # a reader of pictures has not left yet
            raise Refused("training_runs") from None
        self.runs.pop(id)
        self.program.records = self.storage.records()
        self.program.log("moved_to_trash", {"name": id})
        self.program.changed()
        self.show()

    # Models

    def _do_model_save(self, message, answer):
        """A checkpoint becomes a model that can be tried on the arm."""
        id, step = self._run(message), int(message["step"])
        place = trainer.checkpoints(self.folder / id).get(step)
        if place is None or id == self.running:
            raise ValueError(step)
        if self.busy:
            raise Refused("training_runs")
        if any(id in info.get("made_from", []) and info["facts"].get("steps") == step for name, info in self.records.items() if name.startswith("models/")):
            raise Refused("model_known")
        if self.program._free() < CHECKPOINT + FREE:
            raise Refused("disk_full")
        self._later(self._save_model(id, step, place, answer))
        self.busy = "model"
        self.show()
        return LATER

    async def _save_model(self, id, step, place, answer):
        name, settings, run = self._name("models", "model"), self.records[id]["settings"], self.runs[id]
        model, work = f"models/{name}", self.folder / "work" / name

        def copy():
            self._clear(work)
            files = {}
            for file in sorted((place / "pretrained_model").iterdir()):
                target = work / "pretrained_model" / file.name
                digest = copy_checked(file, target)
                files[f"pretrained_model/{file.name}"] = {"bytes": target.stat().st_size, "sha256": digest}
            near = lambda points: next((round(value, 4) for at, value in reversed(points) if at <= step), None)
            facts = {"type": orders.MODELS[settings["model"]]["name"], "steps": step, "batch": settings["batch"], "error": near(run["train"]), "check": next((round(value, 4) for at, value in run["check"] if at == step), None)}
            calibrations = [one for one in self.records.get(settings["dataset"], {}).get("made_from", []) if one.startswith("calibrations/")]
            write_json(work / "info.json", {"id": model, "made": datetime.now().isoformat(timespec="seconds"), "made_from": [id, settings["dataset"], *calibrations], "facts": facts, "files": files})
            move(work, self.folder / model)
        try:
            await asyncio.to_thread(copy)
        except OSError as error:
            self.program._not_saved(error)
            answer(None, {"refused": "not_saved"})
        else:
            self.program.records = self.storage.records()
            self.program.log("model_saved", {"record": model, "run": id, "step": step})
            self.program.changed()
            answer({"id": model})
        finally:                                          # also after a mistake nobody expected, or every later order would be refused
            self._free_again()
        if model in self.records:
            self.program.causes.new_model(model)

    def _free_again(self):
        self.busy = None
        self.program.changed()
        self.show()

    # Another computer

    def _do_package(self, message, answer):
        """One file with the dataset, the settings, the code and an explanation. It becomes a run that waits for its result."""
        if self.busy:
            raise Refused("training_runs")
        settings = self.settings
        info = self.records[settings["dataset"]]
        size = sum(file["bytes"] for file in info["files"].values())
        if self.program._free() < 2 * size + FREE:
            raise Refused("disk_full")
        if settings["model"] == "act":
            self._weights()
        mark = secrets.token_hex(8)
        id = self._new_run(settings, away=mark)
        self._later(self._pack(id, mark, answer))
        self.busy = "package"
        self.show()
        return LATER

    async def _pack(self, id, mark, answer):
        from .messages import TEXTS
        info, name = self.records[id], id.split("/")[1]
        settings, model = info["settings"], orders.MODELS[info["settings"]["model"]]
        dataset, target = self.folder / settings["dataset"], self.folder / f"packages/{name}.zip"
        files = {f"dataset/{path.removeprefix('lerobot/')}": (dataset / path, known["sha256"]) for path, known in self.records[settings["dataset"]]["files"].items() if path.startswith("lerobot/")}
        if settings["model"] == "act" and not SMALL:
            files[f"weights/{WEIGHTS}"] = (self.folder / "weights" / WEIGHTS, file_hash(self.folder / "weights" / WEIGHTS))
        order = {"run": id, "mark": mark, "arguments": [word.replace("{dataset}", "{folder}/dataset") for word in info["arguments"]] + SMALL, "weights": "weights", "downloads": bool(model.get("downloads")), "files": {path: digest for path, (_, digest) in files.items()}}

        def pack():
            from importlib.metadata import version
            known = {"extra": ",".join(filter(None, ("training", model["extra"]))), "name": name, "model": model["name"], "low": model["memory"][0], "high": model["memory"][1], **{part: version(part).split("+")[0] for part in ("lerobot", "torch", "torchvision")}, "cuda": (version("torch").split("+") + ["cu130"])[1]}
            target.parent.mkdir(exist_ok=True)
            part = target.with_suffix(".part")
            with zipfile.ZipFile(part, "w", zipfile.ZIP_STORED) as archive:
                archive.writestr(f"{name}/START.txt", "\n\n\n".join(text.format(**known) for text in TEXTS["package"]).replace("\n", "\r\n"))
                archive.writestr(f"{name}/{trainer.ORDER}", json.dumps(order, indent=1))
                archive.write(trainer.__file__, f"{name}/train.py")
                for path, (file, _) in files.items():
                    archive.write(file, f"{name}/{path}")
            os.replace(part, target)
        try:
            await asyncio.to_thread(pack)
        except OSError as error:
            self.program._not_saved(error)
            answer(None, {"refused": "not_saved"})
        else:
            self.program.log("package_made", {"record": id, "file": str(target)})
            answer({"id": id, "file": str(target)})
        finally:
            self._free_again()

    def _do_open_packages(self, message, answer):
        (self.folder / "packages").mkdir(exist_ok=True)
        os.startfile(self.folder / "packages")

    def _do_result_take(self, message, answer):
        file = Path(str(message["file"]).strip().strip('"'))
        if self.busy or self.trainer:
            raise Refused("training_runs")
        if not file.is_absolute() or not file.is_file():
            raise Refused("result_missing")
        if self.program._free() < file.stat().st_size + FREE:
            raise Refused("disk_full")
        self._later(self._take_result(file, answer))
        self.busy = "result"
        self.show()
        return LATER

    async def _take_result(self, file, answer):
        waiting = {info["away"]: id for id, info in self.records.items() if id.startswith("runs/") and "away" in info}
        try:
            id = await asyncio.to_thread(self._look_into, file, waiting)
        except Refused as refused:
            answer(None, refused.answer)
        except (zipfile.BadZipFile, KeyError, ValueError, TypeError) as error:
            logging.warning("%s: %r", file, error)
            answer(None, {"refused": "result_damaged"})
        except OSError as error:
            self.program._not_saved(error)
            answer(None, {"refused": "not_saved"})
        else:
            self._read(id)
            self.program.log("result_taken", {"record": id, "step": self.runs[id]["step"], "device": (self.runs[id]["versions"] or {}).get("device", "–")})
            answer({"id": id})
        finally:
            self._free_again()

    def _look_into(self, file, waiting):
        """Nothing gets into the run before everything was compared. Only numbers and weights are taken, never code."""
        with zipfile.ZipFile(file) as archive:
            names = set(archive.namelist())
            if "result.json" not in names or not all(TAKEN_BACK.fullmatch(name) for name in names):
                raise Refused("result_damaged")
            about = json.loads(archive.read("result.json"))
            id = waiting.get(about["mark"])
            if id is None or about["run"] != id:
                raise Refused("result_other")
            if set(about["files"]) != names - {"result.json"}:
                raise Refused("result_damaged")
            place, settings = self.folder / "work" / f"run-back-{id.split('/')[1]}", self.records[id]["settings"]
            self._clear(place)
            try:
                for name, digest in about["files"].items():
                    target = place / name
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with archive.open(name) as source, open(target, "wb") as copy:
                        shutil.copyfileobj(source, copy, 4 * 1024 * 1024)
                    if file_hash(target) != digest:
                        raise Refused("result_damaged")
                whole = trainer.checkpoints(place)
                if not whole:
                    raise Refused("result_damaged")
                if not all(orders.same_order(settings, read_json(folder / "pretrained_model/train_config.json")) for folder in whole.values()):
                    raise Refused("result_settings")
                target = self.folder / id
                self._clear(target / trainer.TRAINING)          # an earlier result of the same package
                os.rename(place / trainer.TRAINING, target / trainer.TRAINING)
                os.replace(place / trainer.EVENTS, target / trainer.EVENTS)
            finally:
                self._clear(place)
        return id
