"""All projects of this arm. Each one is a folder with its own recordings, datasets, models and trials, so they never mix. The arm itself is the same everywhere: its calibration, zero and limits go from project to project."""
import asyncio
import base64
import json
import logging
import os
import re
import shutil
import sqlite3
import time
from contextlib import closing
from datetime import datetime
from pathlib import Path

from . import task
from .child import Child
from .journal import Journal
from .safety import Refused
from .storage import FACTS, KINDS, LOCAL, SETTINGS, choose_folder, choose_projects_folder, copy_checked, file_hash, projects_folder, read_json, remove, write_json
from .table import SCENE, clean_place, clean_scene

LATER = object()                              # the answer comes later
TRASH, NEW = "deleted projects", ".new-"      # folders beside the projects
PROGRAM = ("language", "arm", "stop_key", "voice", "known", "reminded")       # settings that belong to the program and the hardware, not to one task
LONGEST = 90                                  # letters of the path of a project: the files inside add 120 more, the trash 17, and Windows allows 260
FREE = 2_000_000_000                          # bytes that stay free on the disk after a copy
SENSECRAFT = Path("AppData/Roaming/SenseCraft Robotics/backend-storage/calibration/lerobot")      # in the home folder: the calibration made there
LETTERS = dict(zip("абвгдеёжзийклмнопрстуфхцчшщъыьэюяіїєґ", "a b v g d e e zh z i y k l m n o p r s t u f h ts ch sh sch  y  e yu ya i yi ye g".split(" ")))


def folder_name(name):
    """Short, and with Latin letters only: some libraries cannot open other paths."""
    text = "".join(LETTERS.get(letter, letter) for letter in name.lower())
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-")[:24].strip("-") or "project"


def first_program():
    """The data folder of the program that this arm had before, None without it. It is only read."""
    if known := os.environ.get("STUDIO_FIRST"):
        return Path(known)
    try:
        text = (Path(os.environ["LOCALAPPDATA"]) / "Perhovin/folder.txt").read_text(encoding="utf-8").strip()
    except OSError:
        text = ""
    return Path(text or "E:/PerhovinData")


def settings_of(folder):
    """None when there is no project in the folder."""
    try:
        found = read_json(Path(folder) / "settings.json")
        return found if isinstance(found, dict) else None
    except (OSError, ValueError):
        return None


def calibration_of(folder, settings):
    """Id of the calibration that a project uses, None without one."""
    id = settings.get("calibration") or ""
    return id if id and (Path(folder) / id / "info.json").exists() else None


def newest(folder, kind, id):
    """The last version of a small thing of the library, see library.py."""
    files = sorted((file for file in (Path(folder) / kind / id).glob("*.json") if file.stem.isdigit()), key=lambda file: int(file.stem))
    for file in reversed(files):
        try:
            return read_json(file)
        except (OSError, ValueError):
            continue
    return None


def put(folder, kind, id, content):
    place = Path(folder) / kind / id
    place.mkdir(parents=True, exist_ok=True)
    number = 1 + max((int(file.stem) for file in place.glob("*.json") if file.stem.isdigit()), default=0)
    write_json(place / f"{number}.json", content | {"version": number})


def bring_calibration(source, target, id):
    """Copies a calibration into another project. Returns its id there: another one may have the name already."""
    same = lambda a, b: all((a / f"{role}.json").read_bytes() == (b / f"{role}.json").read_bytes() for role in ("leader", "follower"))
    for known in sorted((Path(target) / "calibrations").glob("*")):
        if (known / "info.json").exists() and same(Path(source) / id, known):
            return f"calibrations/{known.name}"
    day, number, name = id.split("/")[1][:10], 1, id.split("/")[1]
    while (Path(target) / "calibrations" / name).exists():
        number += 1
        name = f"{day}-{number}"
    place = Path(target) / "calibrations" / name
    place.mkdir(parents=True)
    for role in ("leader", "follower"):
        copy_checked(Path(source) / id / f"{role}.json", place / f"{role}.json")
    info = read_json(Path(source) / id / "info.json")
    write_json(place / "info.json", info | {"id": f"calibrations/{name}", "made_from": []})
    return f"calibrations/{name}"


def bring_arm(source, target):
    """What belongs to the arm and to the program goes from one project to another. A project with recordings keeps its calibration, because the angles in them have their meaning only with it. The new one is there to be chosen."""
    here, there = settings_of(source), settings_of(target)
    if not here or not there:
        return
    there |= {key: here[key] for key in PROGRAM if key in here}
    used = calibration_of(source, here)
    if used:
        id = bring_calibration(source, target, used)
        started = any(next((Path(target) / kind).glob("*/info.json"), None) for kind in ("takes", "datasets", "models"))
        if not started or not calibration_of(target, there):
            there["calibration"], there["limits"] = id, here.get("limits")
        zero, own = newest(source, "zeros", "follower"), newest(target, "zeros", "follower")
        if zero and zero["calibration"] == used and (not own or own["made"] < zero["made"]) and (not own or own["calibration"] == id):
            put(target, "zeros", "follower", zero | {"calibration": id})
        rest = newest(source, "poses", here.get("rest", "rest"))
        if rest and rest["calibration"] == used and not newest(target, "poses", "rest"):
            put(target, "poses", "rest", rest | {"name": "Rest", "calibration": id})
            there["rest"] = "rest"
    write_json(Path(target) / "settings.json", there)


def calibration_from_sensecraft(target):
    """For the very first project of an arm that was calibrated there."""
    files = {"follower": Path.home() / SENSECRAFT / "robots/so_follower/so100_follower.json", "leader": Path.home() / SENSECRAFT / "teleoperators/so_leader/so100_leader.json"}
    if not all(file.exists() for file in files.values()):
        raise Refused("no_calibration")
    made = datetime.fromtimestamp(max(file.stat().st_mtime for file in files.values()))
    id = f"calibrations/{made:%Y-%m-%d}"
    described = {}
    for role, file in files.items():
        described[f"{role}.json"] = {"sha256": copy_checked(file, Path(target) / id / f"{role}.json"), "bytes": file.stat().st_size}
    write_json(Path(target) / id / "info.json", {"id": id, "made": made.isoformat(timespec="seconds"), "made_from": [], "facts": {}, "files": described})
    settings = settings_of(target)
    write_json(Path(target) / "settings.json", settings | {"calibration": id})


def summary(folder):
    """What the list shows of a project. Only names of folders are counted, so it is quick with gigabytes too."""
    settings = settings_of(folder)
    if settings is None or "project" not in settings:
        return None
    count = lambda kind: sum((place / "info.json").exists() for place in (folder / kind).glob("*"))
    recorded = [read_or(place / "info.json") for place in (folder / "datasets").glob("*")]
    project = settings["project"]
    return {"folder": str(folder), "name": project["name"], "task": settings["plan"]["task"], "made": project["made"], "used": datetime.fromtimestamp((folder / "settings.json").stat().st_mtime).isoformat(timespec="seconds"),
            "takes": count("takes"), "brought": sum(one["facts"]["episodes"] for one in recorded if one and "recipe" not in one), "conditions": len(project["conditions"]), "template": project["template"], "picture": picture_of(folder, project),
            **{kind: count(kind) for kind in ("datasets", "runs", "models", "trials", "launches")}}


def read_or(file):
    try:
        return read_json(file)
    except (OSError, ValueError):
        return None


def picture_of(folder, project):
    """A small picture of the table, so that a project is recognised at once."""
    files = [folder / one["picture"] for one in project["conditions"] if one["picture"]] + [folder / "view/front.png"] + sorted((folder / "takes").glob("*/first.jpg"))[-1:]
    file = next((file for file in files if file.exists()), None)
    if not file or file.stat().st_size > 2_000_000:
        return None
    kind = "png" if file.suffix == ".png" else "jpeg"
    return f"data:image/{kind};base64,{base64.b64encode(file.read_bytes()).decode()}"


class Projects:
    """Works also when no project is open."""

    def __init__(self, program):
        self.program, self.copying, self._child, self._began, self._shown, self._version, self._target = program, None, None, 0.0, 0.0, 0, None
        self._language = None

    @property
    def root(self):
        return projects_folder()

    def state(self):
        """version: grows with every change, then the window asks for the list again."""
        first = first_program()
        if self.program.storage:
            self._language = self.program.storage.settings["language"]
        elif self._language is None:                # of the last project, so that the list speaks it too
            source = self._source()
            self._language = (settings_of(source) or {}).get("language", "en") if source else "en"
        return {"language": self._language, "root": str(self.root), "version": self._version, "copying": self.copying, "first": str(first) if (first / "settings.json").exists() else None}

    def changed(self):
        self._version += 1
        self.program.changed()

    def open(self):
        """Removes copies that were not finished."""
        for place in self.root.glob(f"{NEW}*"):
            self._clear(place)

    def close(self):
        if self._child:
            self._child.kill()
        self._child = self.copying = None

    @staticmethod
    def _clear(place):
        try:
            remove(place)
        except OSError as error:                    # something still holds a file, the next start tries again
            logging.warning("%s: %s", place, error)

    def receive(self, window, message):
        answer = getattr(self, f"_do_{message['cmd']}")(message, lambda result, refusal=None: self.program._answer(window, message, refusal or result))
        if answer is not LATER:
            self.program._answer(window, message, answer)

    def _all(self, folder=None):
        folder = folder or self.root
        return [place for place in sorted(folder.iterdir()) if place.is_dir() and not place.name.startswith(NEW) and place.name != TRASH and (place / "settings.json").exists()] if folder.exists() else []

    def _known(self, folder, places=None):
        """A folder that the list has shown."""
        found = Path(str(folder))
        if found not in (self._all() if places is None else places):
            raise Refused("project_gone")
        return found

    def _do_projects(self, message, answer):
        found = [one for place in self._all() if (one := summary(place))]
        gone = [one for place in self._all(self.root / TRASH) if (one := summary(place))]
        open_now = str(self.program.folder) if self.program.storage else None
        return {"projects": sorted(found, key=lambda one: (one["folder"] == open_now, one["used"]), reverse=True), "gone": gone, "open": open_now}

    def _source(self):
        """The project the arm was used in the last time, or the program before this one."""
        if self.program.storage and calibration_of(self.program.folder, self.program.storage.settings):
            return self.program.folder
        known = sorted(self._all(), key=lambda place: (place / "settings.json").stat().st_mtime, reverse=True)
        return next((place for place in [*known, first_program()] if (found := settings_of(place)) and calibration_of(place, found)), None)

    def place(self, name):
        """A free folder for a new project."""
        root = self.root
        try:
            root.mkdir(parents=True, exist_ok=True)
        except OSError:
            raise Refused("bad_folder") from None
        name, taken = folder_name(name), {place.name for place in root.iterdir()} | {place.name for place in (root / TRASH).glob("*")}
        name = next(one for one in (name, *(f"{name}-{number}" for number in range(2, 1000))) if one not in taken)
        if len(str(root / name)) > LONGEST:
            raise Refused("path_long", count=LONGEST)
        return root / name

    def _ready(self):
        if self.copying:
            raise Refused("copying_now")
        self.program.quiet()

    def _do_project_new(self, message, answer):
        """name and task are enough. template: which ready conditions and things it begins with. like: a project whose task is taken over without its recordings."""
        self._ready()
        name, like = task.clean_text(message["name"], 60), message.get("like")
        source, target = self._source(), self.place(name)
        plan = SETTINGS["plan"] | {"task": task.clean_text(message["task"], 200)}
        if like:
            old = settings_of(self._known(like))
            project, scene = old["project"] | {"name": name, "made": datetime.now().isoformat(timespec="seconds"), "view": None}, old["scene"]
            plan, place = old["plan"] | {"task": plan["task"]}, old["place"]
        else:
            template = task.TEMPLATES[message.get("template") or "own"]
            project, scene = task.describe(name, message.get("template") or "own"), template["scene"]
            plan |= {"wanted": template.get("wanted") or [one["id"] for one in project["conditions"]]}
            place = (settings_of(source) or {}).get("place", SETTINGS["place"]) if source else SETTINGS["place"]
        facts = self._facts(source)
        for kind in KINDS:
            (target / kind).mkdir(parents=True)
        try:
            settings = SETTINGS | {"project": project, "scene": clean_scene(scene), "place": clean_place(place), "plan": plan, "facts": facts}
            write_json(target / "settings.json", settings)
            if like:
                for one in project["conditions"]:
                    if one["picture"] and (Path(like) / one["picture"]).exists():
                        copy_checked(Path(like) / one["picture"], target / one["picture"], lock=False)
            self.program.save_now()
            bring_arm(source, target) if source else calibration_from_sensecraft(target)
            if message.get("language") in ("en", "ru"):
                write_json(target / "settings.json", settings_of(target) | {"language": message["language"]})
        except (Refused, OSError):
            self._clear(target)
            raise
        self._note(target, "project_made")
        self._open(target)
        return {"folder": str(target)}

    @staticmethod
    def _facts(source):
        """The pose of rest and the fastest movements that this arm has shown. A new project never gets a faster arm."""
        found = settings_of(source) if source else None
        if found and "facts" in found:
            return found["facts"]
        first = read_or(source / "datasets/1.0/info.json") if source else None
        return {key: first["facts"][key] for key in FACTS} if first else FACTS

    def _note(self, folder, code):
        try:
            journal = Journal(folder / "journal.sqlite")
            journal.add(code, {"name": settings_of(folder)["project"]["name"]})
            journal.close()
        except sqlite3.Error as error:
            logging.warning("%s: %s", folder, error)

    def _do_project_open(self, message, answer):
        self._ready()
        folder = self._known(message["folder"])
        if self.program.storage and folder == self.program.folder:
            return None
        settings = settings_of(folder)
        if not settings or "project" not in settings:
            raise Refused("project_damaged")
        self.program.save_now()
        if self.program.storage:
            bring_arm(self.program.folder, folder)
        self._open(folder)

    def _open(self, folder):
        choose_folder(folder)
        self._version += 1
        self.program.switch(folder)

    def _do_project_rename(self, message, answer):
        folder, name = self._known(message["folder"]), task.clean_text(message["name"], 60)
        if self.program.storage and folder == self.program.folder:
            self.program.storage.save(project=self.program.storage.settings["project"] | {"name": name})
        else:
            self.mark(folder, name)
        self.changed()

    def mark(self, folder, name):
        """Writes the name of a project that is not open."""
        settings = settings_of(folder)
        write_json(folder / "settings.json", settings | {"project": settings["project"] | {"name": name[:60]}})
        self.changed()

    def _do_project_delete(self, message, answer):
        """The whole folder goes to the trash beside the projects. Nothing is erased."""
        folder = self._known(message["folder"])
        self._ready()
        if self.program.storage and folder == self.program.folder:
            choose_folder(None)
            self.program.later(self._delete_open(folder, answer))
            return LATER
        self._move(folder, self.root / TRASH / folder.name)
        self.changed()

    async def _delete_open(self, folder, answer):
        """Its files are held by the program until it is closed."""
        await self.program.leave_project()
        refusal = None
        try:
            await asyncio.to_thread(self._move, folder, self.root / TRASH / folder.name)
        except Refused as error:
            refusal = error.answer
            choose_folder(folder)
            self.program.switch(folder)
        self.changed()
        answer(None, refusal)

    @staticmethod
    def _move(source, target):
        target.parent.mkdir(exist_ok=True)
        for attempt in range(60):                    # a video may still be open in the player, a virus scanner may look into the files
            try:
                return os.rename(source, target)
            except OSError as error:
                last = error
                time.sleep(0.05)
        logging.warning("%s: %s", source, last)
        raise Refused("project_busy")

    def _do_project_return(self, message, answer):
        folder = self._known(message["folder"], self._all(self.root / TRASH))
        self._move(folder, self.place(folder.name))
        self.changed()

    def _do_project_forget(self, message, answer):
        """Deletes a project of the trash for ever."""
        folder = self._known(message["folder"], self._all(self.root / TRASH))
        if message.get("sure") is not True:
            raise ValueError("not sure")
        remove(folder)
        self.changed()

    def _do_projects_folder(self, message, answer):
        """The projects stay where they are, only new ones and the list use another folder."""
        self._ready()
        folder = Path(str(message["value"]).strip().strip('"'))
        if not folder.is_absolute() or not Path(folder.anchor).exists() or len(str(folder)) > LONGEST - 10:
            raise Refused("bad_folder")
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError:
            raise Refused("bad_folder") from None
        choose_projects_folder(folder)
        self.changed()

    def _do_open_projects_folder(self, message, answer):
        self.root.mkdir(parents=True, exist_ok=True)
        os.startfile(self.root)

    # A copy of a whole project

    def _do_project_copy(self, message, answer):
        """Copies a folder with everything in it. The original is only read and stays as it is. Without a folder it is the data of the program before this one."""
        if self.copying:
            raise Refused("copying_now")
        source = first_program() if not message.get("folder") else self._known(message["folder"])
        settings = settings_of(source)
        if settings is None:
            raise Refused("project_damaged")
        name = task.clean_text(message["name"], 60)
        target = self.place(name)
        self._target, self._began = target.with_name(NEW + target.name), time.monotonic()
        self._clear(self._target)
        self.copying = {"name": name, "part": 0.0, "left": None}
        self._child = Child("project_copy", {"source": str(source), "work": str(self._target), "target": str(target), "name": name, "free": FREE}, lambda report: self._on_copy(report, answer), lambda: self._copied({"refused": "job_failed", "params": {"details": "the copying ended"}}, answer))
        self.program.changed()
        return LATER

    def _on_copy(self, report, answer):
        kind, content = report
        if kind == "done":
            return self._copied(content, answer)
        if not self.copying:
            return
        now, spent = time.monotonic(), time.monotonic() - self._began
        self.copying |= {"part": round(content, 3), "left": round(spent / content * (1 - content)) if content > 0.02 and spent > 2 else None}
        if now - self._shown > 0.2:
            self._shown = now
            self.program.changed()

    def _copied(self, result, answer):
        if not self.copying:
            return
        child, self._child, self.copying = self._child, None, None
        if child:
            child.forget()
        if "refused" in result:
            self._clear(self._target)
        self.changed()
        answer(result)

    def _do_project_copy_stop(self, message, answer):
        if self._child:
            self._child.kill()
            self._child = self.copying = None
            self._clear(self._target)
            self.changed()
