"""Recorded episodes and versions of datasets: the plan of recording, the draft of the next version and the work of the data process."""
import asyncio
import logging
import time
from datetime import datetime
from pathlib import Path

from . import recipes
from .child import Child
from .safety import Refused
from .guides import RATE
from .storage import LOCAL, move, read_json, remove, users_of, write_json
from .task import known

LATER = object()                    # the answer comes when the data process is ready
KIND = {"preview": "heavy", "build": "heavy", "bring": "heavy", "backup": "copy", "restore": "copy"}      # the heavy ones load LeRobot. Each kind has a process of its own and can be cancelled alone
IDLE = {"light": 120.0, "heavy": 60.0, "copy": 5.0}                # s without work, then the process ends and gives its memory back
TEMPORARY = LOCAL / "data"          # LeRobot adds 171 letters to it, and Windows allows 260. So it does not depend on the data folder
FREE = 300_000_000                  # bytes that must stay free after a new version, and before an episode is recorded


class Data:
    def __init__(self, program):
        self.program, self.folder, self.storage = program, program.folder, program.storage
        self.work, self.draft, self.looked, self.repeats = self.folder / "work", None, {}, {}
        self.starts = {}                           # {recording: place of the object at the start}, asked again after the project got another object
        self.building, self.bringing = None, None
        self._children, self._jobs, self._number, self._last, self._looking = {}, {}, 0, {}, set()
        self._tasks = set()
        self.work.mkdir(exist_ok=True)

    @property
    def records(self):
        return self.program.records

    # Start and end

    def open(self):
        """Finishes what the last start has left behind."""
        for place in sorted(self.work.iterdir()):
            if place.name.startswith("take-"):
                if (place / "info.json").exists():
                    self._keep_take(place)
                else:
                    self._throw_away(place, "take")
                    self.program.log("take_lost")
            elif not place.name.startswith("launch-"):     # those are kept by launches.py
                self._clear(place)                       # copies of an unfinished job
        for place in TEMPORARY.glob("*"):
            self._clear(place)
        try:
            self.draft = read_json(self.folder / "draft.json")
            self.draft["episodes"] = [recipes.clean_episode(one, 10 ** 9, self.conditions) for one in self.draft["episodes"]]
            self.draft["augmentation"] = recipes.clean_augmentation(self.draft["augmentation"])
        except (OSError, ValueError, KeyError, TypeError):
            self.draft = None
        try:
            self.starts = read_json(self.folder / "cache/starts.json")
        except (OSError, ValueError):
            self.starts = {}

    @staticmethod
    def _clear(place):
        try:
            remove(place)
        except OSError as error:                         # something still holds a file, the next start tries again
            logging.warning("%s: %s", place, error)

    def close(self):
        for child in self._children.values():
            child.kill()
        self._children, self._jobs = {}, {}

    def tick(self, now):
        for kind, child in list(self._children.items()):
            if not any(job[0] == kind for job in self._jobs.values()) and now - self._last[kind] > IDLE[kind]:
                self._later(self._end(kind))

    async def _end(self, kind):
        """Its memory is free again and it holds no files."""
        if child := self._children.pop(kind, None):
            await child.finish(5.0)
        self._give_up(kind, {"refused": "cancelled"})

    def _later(self, work):
        task = asyncio.create_task(work)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    # Jobs

    def _ask(self, job, content, then, on_progress=lambda part: None):
        """then(result, refusal): one of them is None."""
        kind = KIND.get(job, "light")
        if kind not in self._children:
            options = {"log": str(self.folder / f"logs/data-{kind}.log"), "cache": str(TEMPORARY / f"{kind}-{self._number}")}
            self._children[kind] = Child("data_process", options, lambda report: self._on_report(kind, *report), lambda: self._ended(kind))
        self._number += 1
        self._jobs[self._number] = (kind, then, on_progress)
        self._children[kind].send((self._number, job, content))
        self._last[kind] = time.monotonic()

    def _on_report(self, kind, what, number, content):
        self._last[kind] = time.monotonic()
        if number not in self._jobs:
            return
        if what == "progress":
            self._jobs[number][2](content)
        else:
            _, then, _ = self._jobs.pop(number)
            then(*((content, None) if what == "done" else (None, content)))

    def _ended(self, kind):
        """It died: not enough memory, or somebody has closed it."""
        self._children.pop(kind, None)
        self._give_up(kind, {"refused": "job_failed", "params": {"details": "the data process ended"}})

    def _give_up(self, kind, refusal):
        for number, (owner, then, _) in list(self._jobs.items()):
            if owner == kind:
                del self._jobs[number]
                then(None, refusal)

    def _cancel(self, kind):
        if child := self._children.pop(kind, None):
            child.kill()
        self._give_up(kind, {"refused": "cancelled"})

    def receive(self, window, message):
        answer = getattr(self, f"_do_{message['cmd']}")(message, lambda result, refusal=None: self.program._answer(window, message, refusal or result))
        if answer is not LATER:
            self.program._answer(window, message, answer)

    # Recording

    @property
    def project(self):
        return self.storage.settings["project"]

    @property
    def conditions(self):
        return known(self.project)

    @property
    def plan(self):
        return self.storage.settings["plan"]

    def _do_plan_change(self, message, answer):
        self.storage.save(plan=recipes.clean_plan(self.plan | message["plan"], self.conditions))
        self.program.changed()

    def _do_take(self, message, answer):
        """Begins an episode. The process of the arm records it, because the cameras belong to it."""
        label = message["label"]
        if label not in self.conditions:
            raise ValueError(label)
        if self.program._free() < FREE:
            raise Refused("disk_full")
        now = datetime.now()
        id = f"{now:%Y-%m-%d-%H%M%S}"
        while (self.folder / f"takes/{id}").exists() or (self.work / f"take-{id}").exists():
            id += "-2"
        info = {"id": f"takes/{id}", "made": now.isoformat(timespec="seconds"), "made_from": [self.program.calibration], "task": self.plan["task"], "label": label}
        self.program._send_to_arm({"cmd": "record", "folder": str(self.work / f"take-{id}"), "info": info, "longest": self.plan["longest"], "look": self.project["look"]}, answer)
        return LATER

    def on_take(self, content):
        """The process of the arm has closed an episode."""
        place = Path(content["folder"])
        if content["saved"]:
            return self._later(self._save_take(place))
        self._throw_away(place, "take")
        if "error" in content:
            self.program._problem("take_failed", {}, content["error"])
        self.program.push("take", {"id": None})
        self.program.changed()

    def arm_ended(self):
        """The process of the arm died. An episode that it was recording is not complete and will not be reported."""
        if places := [place for place in self.work.glob("take-*") if not (place / "info.json").exists()]:
            self._later(self._lose(places))

    async def _lose(self, places):
        for place in places:
            try:
                await asyncio.to_thread(self._throw_away, place, "take")
            except OSError as error:                     # the next start tries again
                logging.warning("%s: %s", place, error)
        self.program.log("take_lost")
        self.program.push("take", {"id": None})

    async def _save_take(self, place):
        try:
            id = await asyncio.to_thread(self._keep_take, place, False)
        except OSError as error:
            self.program.push("take", {"id": None})
            return self.program._not_saved(error)
        self.program.records = self.storage.records()
        facts = self.records[id]["facts"]
        self.program.log("take_saved", {"record": id, "seconds": round(facts["frames"] / RATE, 1)}, self.records[id]["virtual"])
        self.program._solved("take_failed")
        self.program.push("take", {"id": id})
        self.program.changed()

    def _keep_take(self, place, reload=True):
        id = read_json(place / "info.json")["id"]
        move(place, self.folder / id)
        if reload:
            self.program.records = self.storage.records()
            self.program.log("take_found", {"record": id}, self.records[id]["virtual"])
        return id

    def _throw_away(self, place, kind):
        """Returns its name in the trash."""
        if place.exists():
            name = f"{kind}-{place.name}-{datetime.now():%Y%m%d%H%M%S%f}"
            (self.folder / "trash").mkdir(exist_ok=True)
            move(place, self.folder / "trash" / name)
            return name

    def _take(self, id):
        if not id.startswith("takes/") or id not in self.records:
            raise ValueError(id)
        return self.records[id]

    def _change(self, id, **changes):
        write_json(self.folder / id / "info.json", self.records[id] | changes)
        self.program.records = self.storage.records()
        self.program.changed()

    def _do_take_keep(self, message, answer):
        self._take(message["take"])
        self._change(message["take"], kept=True)

    def _do_take_label(self, message, answer):
        self._take(message["take"])
        id, label = message["take"], message["label"]
        if label not in self.conditions:
            raise ValueError(label)
        self._change(id, label=label)
        if id in self._sources():                        # the condition belongs to the recording, so the draft must not say something else
            self._set_draft(self.draft | {"episodes": [one | {"label": label} if one["source"] == id else one for one in self.draft["episodes"]]})

    def _newest(self, but=None):
        """The newest dataset, "" without one."""
        return max((one for one in self.records if one.startswith("datasets/") and one != but), key=lambda one: self.records[one]["made"], default="")

    def _do_record_delete(self, message, answer):
        """An episode or a version goes to the trash. What something else was made from stays. draft: it leaves the draft too."""
        id = message["record"]
        if id.split("/")[0] not in ("takes", "datasets") or id not in self.records:
            raise ValueError(id)
        if users := users_of(id, self.records):
            raise Refused("record_used", record=users)
        if id in self._sources():
            if message.get("draft") is not True:
                raise Refused("in_draft")
            self._do_draft_drop({"records": [id]}, None)
        if id == self.storage.settings["dataset"]:
            self.storage.save(dataset=self._newest(id))
        if self.draft and self.draft["from"] == id:                # the draft itself stays, it is work that is not saved yet
            self._set_draft(self.draft | {"from": self.storage.settings["dataset"]})
        self.delete(id, answer)
        return LATER

    def delete(self, id, answer, also=()):
        """The caller has checked that nothing was made from it. also: records that go with it. The answer comes later."""
        info = self.records[id]
        self.program.records = {name: one for name, one in self.records.items() if name != id and name not in also}      # at once, so a second press finds nothing
        self._later(self._delete(id, info, answer, also))

    async def _delete(self, id, info, answer, also):
        """Something may still read the videos, then it takes up to two seconds."""
        gone = []
        try:
            for one in (id, *also):
                gone.append(await asyncio.to_thread(self._throw_away, self.folder / one, one.split("/")[0]))
        except OSError as error:
            self.program._not_saved(error)
            if not gone:
                return answer(None, {"refused": "not_saved"})
        finally:
            self.program.records = self.storage.records()
        self.program.log("moved_to_trash", {"name": id}, info.get("virtual", False))
        self.program.changed()
        answer({"trash": gone[0]} | ({"also": gone[1:]} if also else {}))

    # Repeating on the arm

    def _do_repeat(self, message, answer):
        """The real arm repeats only what was recorded with the calibration it uses now, and the first time not faster than half."""
        id, number, cut = message["source"], int(message["episode"]), [int(v) for v in message["cut"]]
        info, settings = self.records[id], self.storage.settings
        real = not (self.program.live and self.program.live["arm"] == "virtual")
        if real and self.program.calibration not in info.get("made_from", []):
            raise Refused("other_calibration")
        rate, key = 1.0 if message["rate"] == 1 else 0.5, self.program._key([id, number, cut])
        if real and key not in settings["tried"]:
            rate = 0.5
        self.program._send_to_arm({"cmd": "repeat", "folder": str(self.folder / id), "episode": number, "cut": cut, "rate": rate, "key": key, "name": id if id.startswith("takes/") else number}, answer)
        return LATER

    # Draft of the next version

    def _frames(self, source, episode):
        if source.startswith("takes/"):
            return self.records[source]["facts"]["frames"]
        return self.looked[source][episode]["frames"]

    def _sources(self):
        return {one["source"] for one in self.draft["episodes"]} if self.draft else set()

    def recipe(self, id):
        """How a version was made. A condition belongs to the recording, so its later correction counts here too. An empty id: before the first version."""
        if not id:
            return {"from": "", "episodes": [], "augmentation": dict(recipes.AUGMENTATION)}
        recipe = recipes.recipe_of(id, self.records[id])
        return recipe | {"episodes": [one | {"label": self.records[one["source"]].get("label", one["label"])} for one in self._here(recipe["episodes"])]}

    def _here(self, episodes):
        """Without recordings whose folder was moved by hand or whose description is damaged."""
        return [one for one in episodes if one["source"] in self.records]

    def seen(self, dataset):
        """What the training part of a version shows, for the checks of the cameras: ranges of light and sharpness, and the first pictures from above.
        Before the first version, and for one of the virtual arm, it is the view that the person has remembered. None without it."""
        view, old = self.project["view"], self.folder / "view/front.png"
        if dataset not in self.records or self.records[dataset]["facts"].get("virtual"):
            return {"dataset": "", "cameras": view["ranges"], "views": [str(old)]} if view and not view["virtual"] and old.exists() else None
        files = []
        for one in self.recipe(dataset)["episodes"]:
            if one["use"] and not one["validation"]:
                source = one["source"]
                own = self.folder / source / "top_reference.png"
                files.append(own if own.exists() else self.folder / source / "first.jpg" if source.startswith("takes/") else self.folder / "cache" / source.replace("/", "-") / f"{one['episode']}.jpg")
        views = [str(file) for file in dict.fromkeys(files) if file.exists()] or [str(old)] * old.exists()
        return {"dataset": dataset, "cameras": self.records[dataset]["facts"]["cameras"], "views": views} if views else None

    def look_again(self):
        """The project got another object to look for, so its places in all recordings are found anew. The recordings themselves stay as they are."""
        for file in (self.folder / "cache").glob("*/looked.json"):
            file.unlink()
        self.looked = {}
        takes = {id: str(self.folder / id) for id in self.records if id.startswith("takes/")}

        def then(found, refusal):
            if found is not None:
                self.starts = found
                (self.folder / "cache").mkdir(exist_ok=True)
                write_json(self.folder / "cache/starts.json", found)
                self.program.changed()
        self._ask("starts", {"folders": takes, "look": self.project["look"]}, then)
        if self.draft:
            self._look()

    def _set_draft(self, draft):
        self.draft = draft
        if draft is None:
            (self.folder / "draft.json").unlink(missing_ok=True)
        else:
            write_json(self.folder / "draft.json", draft)
        self.show()

    def show(self):
        self.program.push("data", self.state())

    def state(self):
        return {"draft": self.draft, "looked": self.looked, "repeats": self.repeats, "looking": sorted(self._looking), "part": self._part, "building": self.building and {k: v for k, v in self.building.items() if k != "at"},
                "bringing": self.bringing}

    _part = 0.0

    def _do_data(self, message, answer):
        """The screen "Data" was opened. The draft begins with the version that is in use."""
        used = self.storage.settings["dataset"]
        version = used if used in self.records else self._newest()
        draft = self.draft or self.recipe(version)
        draft = draft | {"from": draft["from"] if draft["from"] in self.records else version, "episodes": self._here(draft["episodes"])}
        if not draft["episodes"]:
            draft = self.recipe(version)
        if not draft["episodes"] and not draft["from"]:            # the first version begins with everything that was kept
            kept = [id for id, info in sorted(self.records.items()) if id.startswith("takes/") and info["kept"]]
            real = [id for id in kept if not self.records[id]["virtual"]]
            draft = draft | {"episodes": [recipes.entry(id, 0, self.records[id]["label"]) for id in real or kept]}
        if draft != self.draft:
            self._set_draft(draft)
        self._look()
        self.show()

    def _look(self):
        """Datasets are measured once, then the result is read from the cache. Takes were measured while they were recorded."""
        for source in sorted(self._sources() - self.looked.keys() - self._looking):
            if source.startswith("takes/"):
                continue
            cache = self.folder / "cache" / source.replace("/", "-")
            try:
                found = read_json(cache / "looked.json")
                if len(found) == self.records[source]["facts"]["episodes"]:
                    self.looked[source] = found
                    continue
            except (OSError, ValueError):
                pass

            def then(found, refusal, source=source):
                self._looking.discard(source)
                if found is None:
                    return self.program._problem("look_failed", {"record": source}, str(refusal.get("params", {}).get("details", "")))
                self.program._solved("look_failed")
                self.looked[source] = found
                self._compare()
                self.show()

            def progress(part):
                self._part = round(part, 2)
                self.show()
            self._looking.add(source)
            self._part = 0.0
            self._ask("look", {"folder": str(self.folder / source), "cache": str(cache), "look": self.project["look"]}, then, progress)
        self._compare()

    def _compare(self):
        """Looks for episodes that are almost the same."""
        if not self.draft or self._looking:
            return
        draft = self.draft

        def then(found, refusal):
            if found is not None and self.draft is draft:
                self.repeats = found
                self.show()
        self._ask("repeats", {"plan": self._plan(draft["episodes"], False)}, then)

    def _plan(self, episodes, cut=True):
        """The entries of a recipe with the places and checksums of their files."""
        return [{"folder": str(self.folder / one["source"]), "episode": one["episode"], "start": one["start"] if cut else 0, "end": one["end"] if cut else 0, "validation": one["validation"],
                 "task": self.records[one["source"]].get("task") or self.plan["task"], "files": {name: file["sha256"] for name, file in self.records[one["source"]]["files"].items()}} for one in episodes]

    def _do_draft(self, message, answer):
        """Some episodes of the draft were changed, or the augmentation."""
        episodes = list(self.draft["episodes"])
        for number, one in message.get("episodes", []):
            old = episodes[number]
            changed = {key: one[key] for key in ("start", "end", "label", "use", "validation") if key in one}
            episodes[number] = recipes.clean_episode(old | changed, self._frames(old["source"], old["episode"]), self.conditions)
        augmentation = recipes.clean_augmentation(message.get("augmentation") or self.draft["augmentation"])
        self._set_draft(self.draft | {"episodes": episodes, "augmentation": augmentation})

    def _do_draft_from(self, message, answer):
        id = message["record"]
        if not id.startswith("datasets/"):
            raise ValueError(id)
        self.repeats = {}
        self._set_draft(self.recipe(id))
        self._look()

    def _do_draft_add(self, message, answer):
        """Adds takes or the episodes of another dataset. Virtual ones only when the person has said so."""
        have, new = {(one["source"], one["episode"]) for one in self.draft["episodes"]}, []
        for id in message["records"]:
            info = self.records[id]
            entries = [recipes.entry(id, 0, info["label"])] if id.startswith("takes/") else self.recipe(id)["episodes"]
            new += [one for one in entries if (one["source"], one["episode"]) not in have]
        if message.get("sure") is not True and any(self.records[one["source"]].get("virtual") for one in new):
            raise Refused("virtual_episodes")
        if not new:
            raise Refused("nothing_new")
        first = len(self.draft["episodes"])
        self._set_draft(self.draft | {"episodes": [*self.draft["episodes"], *new]})
        self._look()
        return {"added": len(new), "first": first}

    def _do_draft_drop(self, message, answer):
        """Takes added episodes out of the draft again. The recordings stay."""
        gone = set(message["records"])
        episodes = [one for one in self.draft["episodes"] if one["source"] not in gone]
        if not episodes:
            raise Refused("nothing_left")
        self._set_draft(self.draft | {"episodes": episodes})
        self._compare()

    # Asking the data process

    def _known(self, message):
        id = message["source"]
        if id.split("/")[0] not in ("takes", "datasets", "launches") or id not in self.records:
            raise ValueError(id)
        return {"folder": str(self.folder / id), "episode": int(message.get("episode", 0))}

    def _do_episode(self, message, answer):
        self._ask("episode", self._known(message) | {"look": self.project["look"], "goal": self.project["goal"]}, answer)
        return LATER

    def _do_numbers(self, message, answer):
        """For the version the draft comes from and for the draft."""
        base = self.recipe(self.draft["from"])
        self._ask("numbers", {"plans": [self._plan(recipes.used(recipe)) for recipe in (base, self.draft)]}, answer)
        return LATER

    def _do_preview(self, message, answer):
        self._ask("preview", self._known(message) | {"second": float(message["second"]), "augmentation": recipes.clean_augmentation(message["augmentation"])}, answer)
        return LATER

    # Versions

    def _names(self):
        return [place.name for place in (self.folder / "datasets").iterdir()] + [place.name.split("-")[1] for place in (self.folder / "trash").glob("datasets-*")]

    def _do_dataset_save(self, message, answer):
        """Builds a new version from the draft. The old ones stay as they are."""
        if self.building or self.bringing:                # one process does both and ends afterwards
            raise Refused("building")
        draft = self.draft
        episodes = recipes.used(draft)
        if self._looking or not episodes or all(one["validation"] for one in episodes):
            raise Refused("nothing_left" if not self._looking else "not_ready")
        base, sources = draft["from"], sorted({one["source"] for one in episodes})
        before = {one["source"] for one in self.recipe(base)["episodes"]}
        name = recipes.next_name(self._names(), base.split("/")[-1], not set(sources) <= before)
        id, place = f"datasets/{name}", self.work / f"dataset-{name}"
        need = sum(file["bytes"] for source in sources for file in self.records[source]["files"].values())
        if self.program._free() < need + FREE:
            raise Refused("disk_full")
        self._clear(place)                                # left by a build that was cancelled
        self.building = {"name": name, "part": 0.0, "left": None, "at": time.monotonic()}

        def progress(part):
            seconds = time.monotonic() - self.building["at"]
            self.building |= {"part": round(part, 2), "left": round(seconds * (1 / part - 1)) if part > 0.05 else None}
            self.show()

        def then(found, refusal):
            if refusal:
                self.building = None
                self.show()
                return answer(None, refusal)
            self._later(self._save_version(id, place, draft, episodes, sources, found, answer))
        self._ask("build", {"target": str(place), "plan": self._plan(episodes), "robot": "so_follower"}, then, progress)
        self.show()
        return LATER

    async def _save_version(self, id, place, draft, episodes, sources, found, answer):
        """The data process still holds some files open, so it ends before the folder gets its final name."""
        await self._end("heavy")
        calibrations = sorted({name for source in sources for name in self.records[source].get("made_from", []) if name.startswith("calibrations/")})
        validation = sum(one["validation"] for one in episodes)
        facts = found["facts"] | {"training": len(episodes) - validation, "validation": validation, "virtual": sum(bool(self.records[one["source"]].get("virtual")) for one in episodes)}
        info = {"id": id, "made": datetime.now().isoformat(timespec="seconds"), "made_from": list(dict.fromkeys([*filter(None, [draft["from"]]), *sources, *calibrations])), "facts": facts,
                "recipe": {"episodes": draft["episodes"], "augmentation": draft["augmentation"]}, "files": found["files"]}
        try:
            write_json(place / "info.json", info)
            await asyncio.to_thread(move, place, self.folder / id)
        except OSError as error:
            self.program._not_saved(error)
            answer(None, {"refused": "not_saved"})
        else:
            self.program.records = self.storage.records()
            self.program.log("dataset_saved", {"record": id, "episodes": facts["episodes"], "frames": facts["frames"], "validation": validation})
            if self.draft is draft:
                self._set_draft(draft | {"from": id})
            if self.storage.settings["dataset"] not in self.records:            # the first version is used at once
                self.storage.save(dataset=id)
            answer({"id": id})
        finally:                                          # also after a mistake nobody expected, or the screen would wait forever
            self.building = None
            self.show()
            self.program.changed()

    def _do_job_cancel(self, message, answer):
        """Only a build or an import can be cancelled. Its unfinished folder is removed by the next one or by the next start."""
        self._cancel("heavy")

    def _do_dataset_use(self, message, answer):
        id = message["record"]
        if not id.startswith("datasets/") or id not in self.records:
            raise ValueError(id)
        self.storage.save(dataset=id)
        self.program.log("dataset_chosen", {"record": id})
        self.program.changed()

    # Datasets from outside

    def _do_import_check(self, message, answer):
        folder = Path(str(message["folder"]).strip().strip('"'))
        if not folder.is_absolute():
            return {"no": "import_no_dataset"}
        self._ask("check_import", {"folder": str(folder), "limits": self.program.live["calibration_limits"] if self.program.live else [(-180, 180)] * 5 + [(0, 100)]}, answer)
        return LATER

    def _do_import(self, message, answer):
        """The person has looked at the units. The check runs once more, because it decides where the arm would go."""
        def checked(found, refusal):
            if refusal or "no" in found or found["units"] != "maybe":
                return answer(None, refusal or {"refused": "import_units"})
            number = 1
            while (self.folder / f"datasets/import-{number}").exists():
                number += 1
            id, place = f"datasets/import-{number}", self.work / f"import-{number}"
            self._clear(place)
            self.bringing = {"part": 0.0}
            self._ask("bring", {"folder": found["folder"], "target": str(place)}, lambda done, refusal: self._later(self._brought(id, place, found, done, refusal, answer)), progress)

        def progress(part):
            self.bringing = {"part": round(part, 2)}
            self.show()
        if message.get("sure") is not True:
            raise Refused("import_units")
        if self.building or self.bringing:
            raise Refused("building")
        self._ask("check_import", {"folder": str(message["folder"]), "limits": self.program.live["calibration_limits"] if self.program.live else [(-180, 180)] * 5 + [(0, 100)]}, checked)
        return LATER

    async def _brought(self, id, place, found, done, refusal, answer):
        self.bringing = None
        if refusal:
            self.show()
            return answer(None, refusal)
        await self._end("heavy")
        try:
            write_json(place / "info.json", {"id": id, "made": datetime.now().isoformat(timespec="seconds"), "made_from": [], "source": found["folder"]} | done)
            await asyncio.to_thread(move, place, self.folder / id)
        except OSError as error:
            self.program._not_saved(error)
            return answer(None, {"refused": "not_saved"})
        self.program.records = self.storage.records()
        self.program.log("dataset_brought", {"record": id, "episodes": done["facts"]["episodes"]})
        self.program.changed()
        self.show()
        answer({"id": id})

    # Files for the window

    def file(self, path):
        """Videos and pictures of records and of the cache, nothing else."""
        kind, _, rest = path.partition("/")
        name, _, inside = rest.partition("/")
        if kind in ("view", "places"):
            wanted = {f"view/{one}.png" for one in ("front", "gripper")} | {one["picture"] for one in self.project["conditions"]}
            return self.folder / path if path in wanted else None
        if kind == "cache":
            known = name in {id.replace("/", "-") for id in self.records}
            return self.folder / "cache" / name / inside if known and inside.removesuffix(".jpg").isdigit() else None
        info = self.records.get(f"{kind}/{name}")
        return self.folder / kind / name / inside if info and inside in info["files"] and inside.endswith((".mp4", ".jpg")) else None
