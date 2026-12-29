"""Holds everything together: the open project, the journal, the process of the arm and what the window shows. It never touches the arm itself."""
import asyncio
import hashlib
import json
import logging
import logging.handlers
import math
import os
import sqlite3
import time
from collections import deque
from datetime import datetime
from pathlib import Path

from . import __version__, calibrating, kinematics, messages, safety, table
from .causes import Causes
from .child import Child
from .copies import Copies
from .data import Data
from .journal import Journal
from .launches import Launches
from .library import REST, Library, clean_name, clean_steps, rounded
from .projects import Projects
from .releases import Releases
from .safety import Refused
from .stop_key import KEYS
from .storage import KINDS, LOCAL, Storage, chosen_folder, file_hash, read_json, write_json
from .task import TEMPLATES, Task
from .training import Training
from .trials import Trials
from .voice import Voice

ARM_COMMANDS = {"stop", "resume", "power", "slide", "finish", "play", "fault", "swap_cameras", "check", "speed", "limits", "stop_key", "use",
                "follow", "calibrate", "calibration_write", "plan", "put_back", "view", "own_leader", "record_end", "take_over", "give_back"}
OWN_COMMANDS = {"language", "journal", "retry", "open_folder", "pose_save", "movement_save", "version", "delete", "rest", "calibration_use",
                "point_save", "place", "scene", "scene_save", "scene_use", "ruler", "zero_correct"}
DATA_COMMANDS = {"plan_change", "take", "take_keep", "take_label", "record_delete", "repeat", "data", "draft", "draft_from", "draft_add", "draft_drop", "episode", "numbers", "preview",
                 "dataset_save", "job_cancel", "dataset_use", "import_check", "import"}
TRAINING_COMMANDS = {"training", "train_set", "train_probe", "train_start", "train_stop", "train_continue", "run_delete", "model_save", "package", "open_packages", "result_take"}
DRIVE_COMMANDS = {"drive_open", "drive_set", "drive", "launch_delete"}
TRIAL_COMMANDS = {"trial_new", "trial_start", "trial_mark", "trial_void", "trial_end", "trial_delete", "mark_change"}
CAUSE_COMMANDS = {"cause", "replay", "case_save", "case_delete", "cases_check"}
RELEASE_COMMANDS = {"release", "publish_look", "publish"}
COPY_COMMANDS = {"backup_places", "backup", "restore", "copy_cancel", "trash", "trash_return", "trash_empty"}
VOICE_COMMANDS = {"voice_open", "voice_set", "voice_hold", "voice_save", "voice_again", "voice_talk", "voice_free", "voice_speaks"}
TASK_COMMANDS = {"task_set", "condition_save", "condition_move", "condition_delete", "condition_picture", "reason_save", "reason_delete", "look_pick", "look_forget", "goal", "view_remember"}
PROJECT_COMMANDS = {"projects", "project_new", "project_open", "project_rename", "project_delete", "project_return", "project_forget", "project_copy", "project_copy_stop", "projects_folder", "open_projects_folder"}
PARTS = {"projects": PROJECT_COMMANDS, "task": TASK_COMMANDS, "data": DATA_COMMANDS, "training": TRAINING_COMMANDS, "launches": DRIVE_COMMANDS, "trials": TRIAL_COMMANDS, "causes": CAUSE_COMMANDS, "releases": RELEASE_COMMANDS, "copies": COPY_COMMANDS, "voice": VOICE_COMMANDS}
OWNERS = {command: part for part, commands in PARTS.items() for command in commands}
SHELVES = {"pose": "poses", "movement": "movements", "scene": "scenes", "zero": "zeros"}
FOLLOWER = "follower"   # id of the zero that belongs to the arm
COMPARED = 50           # movements whose last run on both arms is kept

TURNED = 3.0            # °: a smaller turn says nothing about the direction
SAVED = {"speed": "speed", "limits": "limits", "stop_key": "stop_key", "use": "arm"}    # command: setting that remembers it
ARM_HUNG = 3.0          # s without a report
ARM_STARTS = 25.0       # s until the first report: a cold start of the libraries from a busy disk
NEEDED = 100_000_000    # bytes that small files, like poses and settings, can count on
FIRST_TIME = 0.5        # part of the speed for a movement the real arm has not done yet
RESTARTS = 3            # in one minute, then the program gives up
RULES = {"window": safety.WINDOW_SILENT, "program": safety.PROGRAM_SILENT, "arm": safety.ARM_SILENT, "camera": safety.CAMERA_SILENT, "goal": safety.GOAL_SILENT,
         "volts": safety.VOLTS["follower"], "heat_margin": safety.HEAT_MARGIN}       # shown on the screen "Settings"
WINDOW_GONE = 6.0       # s: a reload of the page is not the end
WINDOW_COMES = 60.0
ASKS_AFTER = 2.0        # s without a window: the question whether to release the motors
RELEASES = 3.0          # s for the motors to confirm it
FOLDED = 10.0           # ° around the pose of rest


READY = {id: {key: one[key] for key in ("name", "about", "task")} | {"conditions": [condition["name"] for condition in one["conditions"]]} for id, one in TEMPLATES.items()}      # what the window shows of the templates


def today():
    return f"{datetime.now():%Y-%m-%d}"


class Program:
    def __init__(self):
        self.folder = chosen_folder()
        self.storage = self.journal = self.arm = self.library = self.data = self.training = self.launches = self.trials = self.causes = self.releases = self.copies = self.voice = self.task = None
        self.projects = Projects(self)
        self.records, self.problems, self.checked = {}, {}, None
        self.live = None                       # the newest state of the arm
        self.pictures, self.reference = {}, None
        self.windows = {}                      # window: time of its last sign of life
        self.runs = {}                         # key of a movement: its last run on the virtual and on the real arm
        self.left_on = False                   # the motors of the real arm have power although the program is closed
        self.ask_to_release = None             # (raised, language) -> bool: the question of Windows after the window was closed
        self.answered = self._asking = None    # the answer of the person, and the open question
        self.finished = asyncio.Event()
        self._reported_at, self._first, self._deaths = 0.0, True, deque(maxlen=RESTARTS)
        self._answers, self._number, self._save_at = {}, 0, None      # number of an order to the arm: who waits for its answer
        self._comparison, self._tasks = (None, {}), set()
        self._window_at = time.monotonic() + WINDOW_COMES - WINDOW_GONE

    # Data folder

    def open(self):
        self.projects.open()
        self.open_project()

    def open_project(self):
        self.problems.clear()
        if self.folder is None:                # the window shows the list of the projects
            return self.changed()
        if self.folder.parent.exists() and not (self.folder / "settings.json").exists() and not (self.folder / "settings-damaged.json").exists():
            self.folder = None                 # it was moved or deleted while the program was closed
            return self.changed()
        try:
            self.storage = Storage(self.folder)
        except OSError as error:
            self._problem("folder_missing", {"folder": str(self.folder)}, f"{type(error).__name__}: {error}")
            return
        self._log_to(self.folder / "logs/program.log")
        self.library = Library(self.folder)
        try:
            self.runs = read_json(self.folder / "compare.json")
        except (OSError, ValueError):
            self.runs = {}
        if self.storage.damaged:
            self._problem("settings_damaged", {"file": str(self.folder / "settings-damaged.json")})
        if self._open_journal():
            if self.journal.last("program_started", "program_closed") == "program_started":
                self.log("not_closed")
            self.log("program_started", {"version": __version__})
        messages.CONDITIONS = lambda: self.storage.settings["project"]["conditions"] if self.storage else []
        self._read()
        try:
            self.data = Data(self)
            self.data.open()
            self.training = Training(self)
            self.training.open()
            self.launches, self.trials = Launches(self), Trials(self)
            self.causes, self.releases, self.copies = Causes(self), Releases(self), Copies(self)
            self.launches.open()
            self.task = Task(self)
            self.voice = Voice(self)
            self.voice.open()
        except OSError as error:
            self._not_saved(error)
        self._start_arm()
        self.changed()
        for window in self.windows:
            self._show_parts(window)

    async def close(self):
        self.left_on = self._held() and self.live["arm"] == "real"
        arm, self.arm = self.arm, None
        if arm:
            await arm.finish(4.0)
        if self.data:
            self.data.close()
        if self.training:
            self.training.close()
        if self.launches:
            self.launches.close()
        if self.releases:
            self.releases.close()
        if self.voice:
            self.voice.close()
        if self.storage:
            self._save_now()
        if self.journal:
            self.log("program_closed")
            self.journal.close()
        self.storage = self.journal = self.live = self.checked = self.library = self.data = self.training = self.launches = self.trials = self.causes = self.releases = self.copies = self.voice = self.task = None
        self.records, self.pictures, self.reference = {}, {}, None

    async def reopen(self):
        await self.close()
        self.open_project()

    def switch(self, folder):
        """Closes the open project and opens another one."""
        async def work():
            await self.leave_project()
            self.folder = folder
            self.open_project()
        self.later(work())

    async def leave_project(self):
        await self.close()
        self._log_to(LOCAL / "program.log")          # an open file would hold the folder of the project
        self.runs, self.folder = {}, None
        self._deaths.clear()
        for part in ("training", "trainer", "drive", "data", "copies", "voice"):
            self.push(part, None)              # the window must not show anything of the old project
        for camera in ("front", "gripper", "reference", "view", "recorded"):
            self.push("picture", (camera, b""))
        self.changed()

    def _log_to(self, file):
        file.parent.mkdir(parents=True, exist_ok=True)
        logger = logging.getLogger()
        for handler in logger.handlers[:]:
            logger.removeHandler(handler)
            handler.close()
        handler = logging.handlers.RotatingFileHandler(file, maxBytes=1_000_000, backupCount=2, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)

    def _open_journal(self):
        try:
            self.journal = Journal(self.folder / "journal.sqlite")
            return True
        except sqlite3.Error as error:
            self._journal_failed(error)

    def _read(self):
        """What is in the folder. A record that cannot be read would only be missing in every list, so it is named."""
        self.records = self.storage.records()
        if self.storage.unread:
            self._problem("record_unreadable", {"records": self.storage.unread, "folder": str(self.folder)})
        else:
            self._solved("record_unreadable")

    # Process of the arm

    @property
    def calibration(self):
        """Id of the calibration in use, None without one."""
        chosen = self.storage.settings["calibration"]
        return chosen if chosen in self.records else max((id for id in self.records if id.startswith("calibrations/")), default=None)

    def start_pose(self, model=None):
        """Where the episodes begin that a model learned from. Otherwise the pose of rest of this arm."""
        dataset = next((id for id in (self.records.get(model) or {}).get("made_from", []) if id.startswith("datasets/")), None)
        return (self.records.get(dataset) or {"facts": {}})["facts"].get("rest") or self.storage.settings["facts"]["rest"]

    def _start_arm(self, apply=False):
        """apply: the motors get the calibration of the file."""
        if self.arm:
            return
        if not self.calibration:
            return self._problem("no_calibration", {"folder": str(self.folder / "calibrations")})
        settings, calibration, facts = self.storage.settings, self.calibration, self.storage.settings["facts"]
        if REST not in self.library.things["poses"]:
            self.library.save("poses", REST, {"name": "Rest", "angles": facts["rest"], "calibration": calibration})
        if settings["rest"] not in self.library.things["poses"]:        # somebody took its file away
            self._keep(rest=REST)
        if FOLLOWER not in self.library.things["zeros"]:
            self.library.save("zeros", FOLLOWER, {"name": "zero", "calibration": calibration, "zero": table.ZERO, "source": "pictures"})
        reference, shown = self.folder / "view/front.png", self._shown_dataset()
        options = {
            "place": settings["place"], "scene": settings["scene"], "zero": self._zero(), "simulation": os.environ.get("STUDIO_NO_SIMULATION") != "1", "prepare": True,
            "arm": settings["arm"], "calibration": self._read_calibration(self.calibration), "apply": apply,
            "training": facts, "reference": str(reference) if reference.exists() else None, "dataset": str(self.folder / shown / "lerobot") if shown else None,
            "known": settings["known"], "limits": settings["limits"], "speed": settings["speed"], "stop_key": settings["stop_key"], "log": str(self.folder / "logs/arm.log"),
        }
        self.show_reference()
        self.live, self._first, self._reported_at = None, True, time.monotonic()
        self.arm = Child("arm_process", options, self._on_arm, self._arm_ended)

    def _shown_dataset(self):
        """The first dataset with episodes of the real arm. The virtual one repeats them, otherwise its invisible hand does the task with the things of the scene."""
        found = [(info["made"], id) for id, info in self.records.items() if id.startswith("datasets/") and not info["facts"].get("virtual") and (self.folder / id / "lerobot").exists()]
        return min(found)[1] if found else None

    def show_reference(self):
        """The view from above that the person has remembered, or the first picture of the last recording."""
        files = [self.folder / "view/front.png", *sorted((self.folder / "takes").glob("*/first.jpg"))[-1:]]
        file = next((file for file in files if file.exists()), None)
        self.reference = file.read_bytes() if file else None
        self.push("picture", ("reference", self.reference or b""))

    def _read_calibration(self, id):
        return {role: read_json(self.folder / id / f"{role}.json") for role in ("leader", "follower")}

    def _zero(self):
        """What has to be added to the angles of the calibration in use to get the angles of the model."""
        known = self.library.now("zeros", FOLLOWER)
        if known["calibration"] == self.calibration or known["calibration"] not in self.records:
            return known["zero"]
        old, new = (self._read_calibration(id)["follower"] for id in (known["calibration"], self.calibration))
        return [round(zero + calibrating.moved(old[name], new[name]), 2) for zero, name in zip(known["zero"], safety.JOINTS)]

    def _on_arm(self, report):
        kind, *content = report
        self._reported_at = time.monotonic()
        if self._first:
            self._first = False
            self._solved("arm_restarting")
            self.changed()
        if kind == "live":
            if self.live and self.live["arm"] != content[0]["arm"]:
                self.pictures = {}
            self.live = content[0]
            if self.voice:
                self.voice.follow(self.live)
            self.push("live", self.live)
        elif kind == "picture":
            self.pictures[content[0]] = content[1]
            self.push("picture", tuple(content))
        else:
            getattr(self, f"_on_arm_{kind}")(content[0])

    def _on_arm_answer(self, content):
        number, answer = content
        if waiting := self._answers.pop(number, None):
            waiting(answer)

    def _on_arm_take(self, content):
        self.data.on_take(content)

    def _on_arm_launch(self, content):
        self.launches.on_launch(content)

    def _on_arm_event(self, event):
        code, params = event["code"], event["params"]
        if code == "arm_chosen":
            self.checked = None
            self.changed()
            return self.log(f"arm_{params['kind']}")
        if places := params.pop("places", None):
            self._remember_run(params["key"], places, event["virtual"])
        if not event["virtual"]:
            settings = self.storage.settings
            if code == "motors_on":
                self._keep(reminded=today())
            elif code in ("movement_finished", "point_reached", "episode_finished", "model_finished") and params["key"] and params["key"] not in settings["tried"]:
                self._keep(tried=[*settings["tried"][-200:], params["key"]])
            elif code == "stop_measured":
                self._keep(stops=settings["stops"] | {params["way"]: params | {"at": datetime.now().isoformat(timespec="seconds")}})
        self.changed()
        self.log(code, params, event["virtual"])

    def _on_arm_calibrated(self, content):
        """A new calibration becomes a record. It is not used until a person chooses it."""
        role = content["role"]
        if content["virtual"]:
            return self.log("calibration_rehearsed", {"device": role}, True)
        old, day, number = self.calibration, datetime.now(), 1
        id = f"calibrations/{day:%Y-%m-%d}"
        while (self.folder / id).exists():
            number += 1
            id = f"calibrations/{day:%Y-%m-%d}-{number}"
        try:
            (self.folder / id).mkdir()
            files = {}
            for name, motors in (self._read_calibration(old) | {role: content["calibration"]}).items():
                file = self.folder / id / f"{name}.json"
                write_json(file, motors)
                files[file.name] = {"bytes": file.stat().st_size, "sha256": file_hash(file)}
            write_json(self.folder / id / "info.json", {"id": id, "made": day.isoformat(timespec="seconds"), "made_from": [old], "facts": {"role": role}, "files": files})
        except OSError as error:
            return self._not_saved(error)
        self.records = self.storage.records()
        self.log("calibrated", {"device": role, "record": id})
        self.changed()

    def _on_arm_problem(self, problem):
        self.log("problem", {"code": problem["code"], **problem["params"]}, problem["virtual"])
        logging.warning("%s %s %s", problem["code"], problem["params"], problem["details"])

    def _on_arm_solved(self, problem):
        params = {"code": problem["code"], **problem["params"], "seconds": problem["seconds"]}
        self.log("solved", params, problem["virtual"])
        self.push("solved", params)

    def _on_arm_learned(self, known):
        self._keep(known=self.storage.settings["known"] | known)
        self.log("device_known", {"devices": list(known)})

    def _on_arm_checked(self, content):
        self.checked = content | {"at": datetime.now().isoformat(timespec="milliseconds")}
        if content["results"]:
            states = [result["state"] for result in content["results"]]
            bad = [result["code"] for result in content["results"] if result["state"] in ("warn", "bad")]
            self.log("checked", {"codes": bad, "good": states.count("good"), "attention": states.count("warn") + states.count("bad"), "skipped": states.count("none")}, content["arm"] == "virtual")
        self.changed()

    def _arm_ended(self):
        """It died or was killed because it hung."""
        self.arm = None
        now = time.monotonic()
        self._deaths.append(now)
        self._refuse_waiting()
        if self.voice:                         # everything has been opened
            self.data.arm_ended()
            self.launches.arm_ended()
        if len(self._deaths) == RESTARTS and now - self._deaths[0] < 60:
            self._solved("arm_restarting", silently=True)
            self._problem("arm_down", {"log": str(self.folder / "logs/arm.log")})
        else:
            self._problem("arm_restarting", {})
            self._start_arm()
        self.changed()

    def _refuse_waiting(self):
        waiting, self._answers = self._answers, {}
        for answer in waiting.values():
            answer({"refused": "arm_not_running"})

    # Window

    def push(self, kind, content):
        for window in self.windows:
            window.push(kind, content)

    def window_opened(self, window):
        self.windows[window] = self._window_at = time.monotonic()
        window.push("program", None)
        self._show_parts(window)

    def _show_parts(self, window):
        """What the screens need besides the state of the program: for a new window, and for all of them when a project was opened."""
        if self.data and self.data.draft:
            window.push("data", self.data.state())
        if self.training:
            window.push("training", self.training.state())
            window.push("trainer", self.training.news())
        if self.launches:
            window.push("drive", self.launches.state())
        if self.copies:
            window.push("copies", self.copies.state())
        if self.voice:
            window.push("voice", self.voice.state())
        if self.live:
            window.push("live", self.live)
        for name, picture in {"reference": self.reference, **self.pictures}.items():
            if picture:
                window.push("picture", (name, picture))

    def window_closed(self, window):
        self.windows.pop(window, None)
        self._window_at = time.monotonic()
        if self.voice and not self.windows:
            self.voice.window_gone()
        self._tell_window_state()

    def receive(self, window, message):
        """One message of the window. Anything unexpected is refused."""
        command = message.get("cmd")
        if command == "beat":
            self.windows[window] = time.monotonic()
        elif command in ARM_COMMANDS:
            self._try(self._pass_on, window, message)
        elif command in ("go", "run", "point"):
            self._try(self._move, window, message)
        elif command in OWNERS and (owner := getattr(self, OWNERS[command])):
            self._try(owner.receive, window, message)
        elif command in OWN_COMMANDS and (self.storage or command in ("retry", "language")):
            self._try(lambda window, message: self._answer(window, message, getattr(self, f"_do_{command}")(message)), window, message)

    def _try(self, work, window, message):
        try:
            work(window, message)
        except Refused as error:
            self._answer(window, message, error.answer)
        except (KeyError, TypeError, ValueError, AttributeError, StopIteration) as error:
            logging.warning("command %s: %r", message["cmd"], error)
            self._answer(window, message, {"refused": "bad_command"})
        except OSError as error:
            self._not_saved(error)
            self._answer(window, message, {"refused": "not_saved"})

    @staticmethod
    def _answer(window, message, answer):
        if "id" in message:
            window.send({"type": "answer", "id": message["id"], "answer": answer})

    def _pass_on(self, window, message):
        def answered(answer):
            if answer is None and message["cmd"] in SAVED:
                self._remember(message)
            self._answer(window, message, answer)
        more = {}
        if message["cmd"] == "power" and self.storage.settings["reminded"] == today():
            more = {"ready": True}
        if message["cmd"] == "check":
            more = {"seen": self.data.seen(self.storage.settings["dataset"])}
        self._send_to_arm(message | more, answered)

    def _send_to_arm(self, command, answer):
        if not self.arm:
            raise Refused("arm_not_running")
        self._number += 1
        self._answers[self._number] = answer
        self.arm.send(command | {"id": self._number})

    def _move(self, window, message):
        """Looks up the poses of a movement and gives it to the arm."""
        if not self.arm:
            raise Refused("arm_not_running")
        real, settings = not (self.live and self.live["arm"] == "virtual"), self.storage.settings
        if message["cmd"] == "point":
            key = self._key([message["point"][name] for name in ("x", "y", "z", "tilt", "turn")])
            slow = FIRST_TIME if real and key not in settings["tried"] else 1
            return self._pass_on(window, {"cmd": "point", "plan": message["plan"], "speed": settings["speed"] * slow, "key": key} | ({"id": message["id"]} if "id" in message else {}))
        if message["cmd"] == "go" and "model" in message:              # where the episodes of the model begin
            if self.calibration not in self.records[message["model"]].get("made_from", []):
                raise Refused("model_calibration")
            order = {"cmd": "move", "name": self.library.now("poses", self.storage.settings["rest"])["name"], "key": None, "guarded": False, "steps": [{"angles": self.start_pose(message["model"]), "speed": settings["speed"], "pause": 0}]}
            return self._pass_on(window, order | ({"id": message["id"]} if "id" in message else {}))
        if message["cmd"] == "go":
            name, key, steps = self.library.now("poses", message["pose"])["name"], None, [{"pose": message["pose"], "speed": settings["speed"], "pause": 0}]
        else:
            movement = self.library.now("movements", message["movement"])
            name, key, steps = movement["name"], self.movement_key(movement), movement["steps"]
        poses = [self.library.now("poses", step["pose"]) for step in steps]
        if any(pose["calibration"] != self.calibration for pose in poses):
            raise Refused("other_calibration")
        slow = FIRST_TIME if key and real and key not in settings["tried"] else 1
        order = {"cmd": "move", "name": name, "key": key, "guarded": any(pose.get("point") for pose in poses), "steps": [{"angles": pose["angles"], "speed": step["speed"] * slow, "pause": step["pause"]} for pose, step in zip(poses, steps)]}
        self._pass_on(window, order | ({"id": message["id"]} if "id" in message else {}))

    def movement_key(self, movement):
        """The same poses, speeds and pauses give the same key. A changed pose makes the movement new again."""
        found = [[self.library.now("poses", s["pose"])["angles"], s["speed"], s["pause"]] for s in movement["steps"] if s["pose"] in self.library.things["poses"]]
        return self._key(found)

    def _key(self, content):
        return hashlib.sha256(json.dumps([content, self.calibration]).encode()).hexdigest()[:16]

    def _remember_run(self, key, places, virtual):
        """Where both arms stood after every step of the same movement, for their comparison."""
        if not key:
            return
        try:
            runs = read_json(self.folder / "compare.json")
        except (OSError, ValueError):
            runs = {}
        run = runs.pop(key, {}) | {"virtual" if virtual else "real": {"at": datetime.now().isoformat(timespec="seconds"), "places": places}}
        runs = dict([*runs.items()][1 - COMPARED:]) | {key: run}
        try:
            write_json(self.folder / "compare.json", runs)
        except OSError as error:
            self._not_saved(error)
        self.runs = runs

    def _compared_runs(self, key):
        """The largest difference between the real and the virtual arm, and whether all joints turned the same way."""
        run = self.runs.get(key, {})
        found = {kind: run[kind]["at"] for kind in ("virtual", "real") if kind in run}
        if len(found) == 2 and len(run["virtual"]["places"]) == len(run["real"]["places"]):
            virtual, real = run["virtual"]["places"], run["real"]["places"]
            most, i = max((abs(a - b), i) for v, r in zip(virtual[1:], real[1:]) for i, (a, b) in enumerate(zip(v[:5], r)))
            turns = [(b - a, d - c) for before, after, was, now in zip(virtual, virtual[1:], real, real[1:]) for a, b, c, d in zip(before[:5], after, was, now)]
            found |= {"most": round(most, 1), "joint": safety.JOINTS[i], "same_way": all(v * r > 0 for v, r in turns if min(abs(v), abs(r)) > TURNED)}
        return found

    def _do_pose_save(self, message):
        """Saves where the follower is now, as a new pose or as a new version of an old one."""
        follower = self.live["arms"]["follower"] if self.live else {}
        if not follower.get("position"):
            raise Refused("no_position", device="follower")
        old, virtual = message.get("pose"), self.live["arm"] == "virtual"
        name = self.library.now("poses", old)["name"] if old else self.library.free_name("poses", clean_name(message["name"]))
        # With power the ordered angles are kept, not the measured ones: a gripper that holds something must squeeze it again.
        angles = self.live["goal"] if self.live["power"] and self.live["goal"] else follower["position"]
        id = self.library.save("poses", old, {"name": name, "angles": rounded(angles), "calibration": self.calibration, "virtual": virtual})
        self.log("pose_saved", {"name": name}, virtual)
        return self._saved(id, name)

    def _do_point_save(self, message):
        """A point is a pose that knows its place, so movements can be made of points too."""
        point = {key: round(float(message["point"][key]), 1) for key in ("x", "y", "z", "tilt", "turn")}
        name, virtual = self.library.free_name("poses", clean_name(message["name"])), bool(self.live and self.live["arm"] == "virtual")
        id = self.library.save("poses", None, {"name": name, "angles": rounded(message["angles"], 2), "calibration": self.calibration, "virtual": virtual, "point": point})
        self.log("point_saved", {"name": name}, virtual)
        return self._saved(id, name)

    # Table and scene

    def _still(self):
        if self.live and self.live["source"]:
            raise Refused("moving")

    def _do_place(self, message):
        self._still()
        self.storage.save(place=table.clean_place(message["place"]))
        self._tell_place()
        self.log("place_changed")
        return self._saved()

    def _tell_place(self):
        if self.arm:
            self.arm.send({"cmd": "place", "place": self.storage.settings["place"], "zero": self._zero()})

    def _do_scene(self, message):
        """A slider sends many of them, so the file is written a little later."""
        self.storage.settings["scene"] = scene = table.clean_scene(message["scene"])
        self._save_at = self._save_at or time.monotonic() + 1.0
        if self.arm:
            self.arm.send({"cmd": "scene", "scene": scene})
        self.changed()

    def _do_scene_save(self, message):
        name = self.library.free_name("scenes", clean_name(message["name"]))
        id = self.library.save("scenes", None, {"name": name, "scene": self.storage.settings["scene"]})
        self.log("scene_saved", {"name": name}, True)
        return self._saved(id, name)

    def _do_scene_use(self, message):
        self._do_scene({"scene": TEMPLATES[self.storage.settings["project"]["template"]]["scene"] if message["what"] == "start" else self.library.now("scenes", message["what"])["scene"]})

    def _do_ruler(self, message):
        """One of five places measured with a ruler. asked and measured are in the frame of the arm."""
        number, live = int(message["number"]), self.live or {}
        if not 0 <= number < len(table.RULER):
            raise ValueError(number)
        self._still()
        angles, virtual, zero = live["arms"]["follower"]["position"] if live else None, live.get("arm") == "virtual", self._zero()
        if not angles:
            raise Refused("no_position", device="follower")
        asked, measured = {key: float(message["asked"][key]) for key in ("x", "y", "z", "tilt", "turn")}, [float(v) for v in message["measured"]]
        point = {"asked": asked, "angles": angles, "calculated": [live["gripper"][key] for key in "xyz"], "measured": measured, "mm": round(math.dist([asked[key] for key in "xyz"], measured), 1)}
        if len(measured) != 3 or not all(map(math.isfinite, (*asked.values(), *measured))):
            raise ValueError("a place is not a number")
        old = message.get("ruler")
        now = self.library.now("rulers", old) if old else None
        if not now or (now["calibration"], now["zero"], now["virtual"]) != (self.calibration, zero, virtual):
            old, now = None, {"name": f"{datetime.now():%Y-%m-%d %H:%M}", "calibration": self.calibration, "zero": zero, "virtual": virtual, "points": [None] * len(table.RULER)}
        points = list(now["points"])
        points[number] = point
        id = self.library.save("rulers", old, now | {"points": points})
        self.log("ruler_point", {"number": number + 1, "mm": point["mm"]}, virtual)
        return self._saved(id, now["name"])

    def _do_zero_correct(self, message):
        """The measured places show how far the zero of each joint is from the one of the model."""
        self._still()
        ruler = self.library.now("rulers", message["ruler"])
        points = [point for point in ruler["points"] if point]
        if len(points) < 3 or ruler["virtual"] or ruler["calibration"] != self.calibration:
            raise Refused("ruler_few")
        geometry = kinematics.Geometry([(-180, 180)] * 5 + [(0, 100)], ruler["zero"], calibrating.path(self._read_calibration(self.calibration)["follower"]["gripper"]))
        zero = kinematics.corrected(ruler["zero"], points, geometry)
        self.library.save("zeros", FOLLOWER, {"name": "zero", "calibration": self.calibration, "zero": zero, "source": "ruler", "ruler": message["ruler"]})
        self._tell_place()
        self.log("zero_corrected")
        return self._saved()

    def _do_movement_save(self, message):
        old = message.get("movement")
        name = self.library.now("movements", old)["name"] if old else self.library.free_name("movements", clean_name(message["name"]))
        id = self.library.save("movements", old, {"name": name, "steps": clean_steps(message["steps"], self.library.things["poses"])})
        self.log("movement_saved", {"name": name})
        return self._saved(id, name)

    def _saved(self, id=None, name=None):
        self.changed()
        return {"id": id, "name": name} if id else None

    def _do_version(self, message):
        kind = SHELVES[message["kind"]]
        if kind == "zeros":
            self._still()
        self.library.return_version(kind, message["what"], int(message["version"]))
        if kind == "zeros":
            self._tell_place()
        self.log("zero_returned" if kind == "zeros" else f"{message['kind']}_saved", {"name": self.library.now(kind, message["what"])["name"]})
        return self._saved()

    def _do_delete(self, message):
        kind, what = {**SHELVES, "ruler": "rulers"}[message["kind"]], message["what"]
        if kind == "zeros":
            raise ValueError("the arm needs its zero")
        name = self.library.now(kind, what)["name"]
        if kind == "poses" and (what in (REST, self.storage.settings["rest"]) or self.library.used(what)):
            raise Refused("pose_used")
        self.library.delete(kind, what)
        self.log("moved_to_trash", {"name": name})
        return self._saved()

    def _do_rest(self, message):
        name = self.library.now("poses", message["pose"])["name"]
        self.storage.save(rest=message["pose"])
        self.log("rest_chosen", {"name": name})
        return self._saved()

    def _held(self):
        """The motors have power. Maybe since last time, or their cable is out now."""
        return bool(self.live and (self.live["power"] or any(any(arm.get("torque", [])) for arm in self.live["arms"].values())))

    def _holds_up(self):
        return bool(self.live and self.live["arm"] == "real" and (self.live["power"] or any(self.live["arms"]["follower"].get("torque", []))))

    def _raised(self):
        """Without power the arm would fall. The base and the roll of the wrist do not matter, only the joints that carry weight."""
        pose, angles = self.library.now("poses", self.storage.settings["rest"]), self.live["arms"]["follower"].get("position")
        return not (angles and pose["calibration"] == self.calibration and all(abs(pose["angles"][i] - angles[i]) < FOLDED for i in (1, 2, 3)))

    async def _ask_to_release(self):
        """The process of the arm goes on meanwhile and holds the pose. Only a "yes" takes the power away."""
        try:
            answered = await asyncio.to_thread(self.ask_to_release, self._raised(), self.storage.settings["language"])
            if answered and self.arm:
                self._send_to_arm({"cmd": "power", "on": False}, lambda answer: answer and logging.warning("the motors were not released: %s", answer))
                until = time.monotonic() + RELEASES
                while self._holds_up() and time.monotonic() < until:
                    await asyncio.sleep(0.05)
            self.answered = bool(answered)
        except Exception:
            logging.exception("the question about the motors")
            self.answered = "failed"          # then the message says that the motors still hold the arm
        finally:
            self._asking = None

    def _do_calibration_use(self, message):
        """Another calibration changes the meaning of every angle, so the process of the arm starts anew with it and writes it into the motors."""
        id = message["calibration"]
        if not id.startswith("calibrations/") or id not in self.records:
            raise ValueError(id)
        if self.live and self.live["calibrating"]:
            raise Refused("calibrating")
        if self._held():
            raise Refused("motors_on")
        if id != self.calibration:
            self.storage.save(calibration=id, limits=None)
            self.log("calibration_chosen", {"record": id})
            self._later(self._restart_arm())

    async def _restart_arm(self):
        arm, self.arm, self.live, self.checked = self.arm, None, None, None
        self._refuse_waiting()
        self.changed()
        if arm:
            await arm.finish(4.0)
        if self.storage:                       # the program may have been closed meanwhile
            self._start_arm(apply=True)

    def _remember(self, command):
        """The arm accepted a setting, so it is kept for the next start."""
        name, settings = SAVED[command["cmd"]], self.storage.settings
        value = command["arm"] if name == "arm" else command["value"]
        if settings[name] == value:
            return
        if name == "stop_key":
            self.log("stop_key_changed", {"old": settings[name], "new": value})
        if name == "limits" and self._save_at is None:
            self.log("limits_changed")
        settings[name] = value
        self._save_at = time.monotonic() + 1.0      # a slider sends many values
        self.changed()

    def save_now(self):
        if self.storage:
            self._save_now()

    def _save_now(self):
        self._save_at = None
        self._keep()

    def _keep(self, **changes):
        try:
            self.storage.save(**changes)
        except OSError as error:
            self._not_saved(error)

    def _not_saved(self, error):
        free, details = self._free(), f"{type(error).__name__}: {error}"
        if free < NEEDED:
            self._problem("disk_full", {"folder": str(self.folder), "need": NEEDED / 1e9, "free": round(free / 1e9, 1)}, details)
        else:
            self._problem("save_failed", {"folder": str(self.folder)}, details)

    def _do_language(self, message):
        if self.storage and message["value"] in ("en", "ru"):
            self.storage.save(language=message["value"])
            self.changed()

    def _do_journal(self, message):
        if not self.journal:
            return {"events": [], "kinds": [], "more": False}
        kind, before = message.get("kind"), message.get("before")
        events = self.journal.list(kind and str(kind), before and (str(before[0]), int(before[1])), 101)
        return {"events": events[:100], "kinds": self.journal.kinds(), "more": len(events) > 100}

    def _do_retry(self, message):
        """Repairs only what is broken, so a training and the arm go on."""
        if not self.voice:                     # the folder was not there, so nothing has been opened
            return self._later(self.reopen())
        if "journal_broken" in self.problems and self._open_journal():
            self._solved("journal_broken")
        if self._writes():
            for code in ("disk_full", "save_failed", "take_failed"):
                self._solved(code)
        self._read()
        if "arm_down" in self.problems:
            self._deaths.clear()
            self._solved("arm_down", silently=True)
            self._start_arm()
        self.changed()
        if self.problems.keys() & {"journal_broken", "disk_full", "save_failed", "take_failed", "record_unreadable"}:
            return {"refused": "still_broken"}

    def _writes(self):
        """Whether the folder takes files."""
        try:
            self.storage.save()
        except OSError:
            return False
        return self._free() >= NEEDED

    def quiet(self):
        """Another project ends everything that runs, so nothing may run. The arm must not hold something up either: the other project may have another calibration."""
        if not self.storage:
            return
        self._still()
        if self._held():
            raise Refused("motors_on")
        if self.live and (self.live["calibrating"] or self.live["recording"]):
            raise Refused("calibrating" if self.live["calibrating"] else "recording")
        if self.voice and (self.training.running or self.training.busy):
            raise Refused("training_runs")
        if self.voice and (self.data.building or self.data.bringing):
            raise Refused("building")
        if self.voice and self.copies.running:
            raise Refused("copying_now")

    def _do_open_folder(self, message):
        if self.storage:
            os.startfile(self.folder)

    def later(self, work):
        self._later(work)

    def _later(self, work):
        task = asyncio.create_task(work)
        self._tasks.add(task)                       # a forgotten task may be thrown away
        task.add_done_callback(self._tasks.discard)

    # State

    def log(self, code, params=None, virtual=False, versions=None, at=None):
        if not self.journal:
            return
        if versions is None and self.calibration:
            versions = {"calibration": self.calibration}
        try:
            self.push("event", self.journal.add(code, params, versions, virtual, at))
        except sqlite3.Error as error:
            self._journal_failed(error)

    def _journal_failed(self, error):
        self.journal = None
        self._problem("journal_broken", {}, f"{type(error).__name__}: {error}")

    def _problem(self, code, params, details=""):
        if code not in self.problems:
            self.problems[code] = {"id": code, "code": code, "params": params, "details": details, "since": time.monotonic()}
            logging.warning("%s %s %s", code, params, details)
            self.log("problem", {"code": code, **params})
        self.changed()

    def _solved(self, code, silently=False):
        problem = self.problems.pop(code, None)
        if problem and not silently:
            params = {"code": code, **problem["params"], "seconds": round(time.monotonic() - problem["since"], 1)}
            self.log("solved", params)
            self.push("solved", params)

    def _free(self):
        try:
            return self.storage.space()
        except OSError:
            return 0

    def changed(self):
        self.push("program", None)

    def state(self):
        return {
            "version": __version__, "folder": str(self.folder) if self.folder else None, "projects": self.projects.state(), "templates": READY, "settings": self.storage.settings if self.storage else None,
            "library": self._shelf(), "calibration": self.calibration if self.storage else None, "calibrations": self._compared(), "keys": list(KEYS), "table": self._table(), "rules": RULES, "free": self._free() if self.storage else None, "kinds": KINDS,
            "records": {name: self._shown(name, info) for name, info in self.records.items()},
            "problems": list(self.problems.values()), "checked": self.checked, "releases": self.releases.state() if self.releases else None, "checking": self.causes.state() if self.causes else None, "arm_running": bool(self.arm and not self._first),
        }

    def _shown(self, name, info):
        found = {key: value for key, value in info.items() if key != "files"} | {"bytes": sum(file["bytes"] for file in info["files"].values())}
        starts = self.data.starts if self.data else {}
        return found | {"facts": found["facts"] | {"cap": starts[name]}} if name in starts else found

    def _table(self):
        """What the screens need to draw the table and the arm on it."""
        calibration = self._compared().get(self.calibration) if self.storage and self.records else None
        if not calibration or FOLLOWER not in self.library.things["zeros"]:
            return None
        place, scene, zero, paths = self.storage.settings["place"], self.storage.settings["scene"], self._zero(), [joint["path"] for joint in calibration["follower"]]
        thing = table.taken(scene) or next(iter(scene["things"]), None)
        geometry = kinematics.Geometry([(-path / 2, path / 2) for path in paths[:5]] + [(0, 100)], zero, paths[5])
        return {"zero": zero, "jaw": paths[5], "tilts": kinematics.TILTS, "ruler": table.ruler_points(place), "above": thing and table.above(geometry, thing, place), "thing": thing and thing["name"],
                "limits": {"scene": table.SCENE_LIMITS, "thing": table.THING_LIMITS, "things": table.THINGS, "zone": table.ZONE_LIMITS, "table": table.TABLE_LIMITS}, "start": {"scene": table.SCENE, "place": table.PLACE, "things": {"box": table.BLOCK, "tray": table.TRAY, "tube": table.TUBE}}}

    def _shelf(self):
        if not self.library:
            return None
        shelf = {kind: {id: versions[-1] | {"versions": [{"version": v["version"], "made": v["made"]} for v in versions]} for id, versions in things.items()} for kind, things in self.library.things.items()}
        for movement in shelf["movements"].values():
            key = self.movement_key(movement)
            movement["tried"], movement["compared"] = key in self.storage.settings["tried"], self._compared_runs(key)
        return shelf

    def _compared(self):
        """Path of every joint in each calibration, and how far its 0° is from the one in use."""
        ids = [id for id in self.records if id.startswith("calibrations/")]
        if self._comparison[0] == (ids, ids and self.calibration):
            return self._comparison[1]
        found = {}
        for id in ids:
            try:
                now, used = self._read_calibration(id), self._read_calibration(self.calibration)
                found[id] = {role: [{"path": round(calibrating.path(now[role][name]), 1), "moved": round(calibrating.moved(used[role][name], now[role][name]), 1)} for name in safety.JOINTS] for role in now}
            except (OSError, ValueError, KeyError) as error:
                logging.warning("%s: %s", id, error)
        self._comparison = (ids, ids and self.calibration), found
        return found

    # Heartbeat

    def _tell_window_state(self):
        now = time.monotonic()
        state = "closed" if not self.windows else "ok" if now - max(self.windows.values()) < safety.WINDOW_SILENT else "frozen"
        if self.arm:
            self.arm.send({"cmd": "beat", "window": state})

    async def run(self):
        """Ten times a second: tells the arm that somebody is here, and looks whether the arm is."""
        last = time.monotonic()
        while not self.finished.is_set():
            now = time.monotonic()
            if now - last > 1:              # the laptop slept, so the arm could not report either
                self._reported_at = now
            last = now
            self._tell_window_state()
            if self.arm and now - self._reported_at > (ARM_STARTS if self._first else ARM_HUNG):
                logging.error("the process of the arm hung")
                self.arm.kill()
                self._arm_ended()
            if self._save_at and now > self._save_at:
                self._save_now()
            if self.data:
                self.data.tick(now)
            if self.training:
                self.training.tick(now)
            if self.launches:
                self.launches.tick(now)
            if self.voice:
                self.voice.tick(now)
            if self.windows and not self._asking:
                self.answered = None
            if not self.windows and now - self._window_at > ASKS_AFTER and self.ask_to_release and self.answered is None and not self._asking and self._holds_up():
                self._asking = asyncio.create_task(self._ask_to_release())
            if not self.windows and not self._asking and now - self._window_at > WINDOW_GONE:
                self.finished.set()
            await asyncio.sleep(0.1)
        self.projects.close()
        await self.close()
