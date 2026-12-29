"""The data folder: settings, records with their origin, and copies that are compared with their originals."""
import hashlib
import json
import os
import shutil
import stat
import time
from pathlib import Path

from .orders import START
from .phrases import COMMANDS
from .recipes import PLAN
from .table import PLACE, SCENE
from .task import EMPTY

# Only what belongs to this computer: which project is open, where the projects lie and the profile of the window. Tests use a place of their own.
LOCAL = Path(os.environ.get("STUDIO_LOCAL") or Path(os.environ["LOCALAPPDATA"]) / "PerhovinStudio")
# Measured in the first 30 episodes of this arm: the pose they begin with and the fastest movement of each joint, °/s. No project gets a faster arm.
FACTS = {"rest": [4.5, -103.8, 96.2, -101.1, -2.1, 1.2], "speed_max": [76.5, 153.0, 197.8, 213.6, 94.9, 112.8]}
DRIVE = {"speed": 50, "every": 100, "seconds": 30}      # %, actions, s
KINDS = ("calibrations", "takes", "datasets", "runs", "models", "launches", "trials", "cases")
SETTINGS = {"language": "en", "arm": "real", "stop_key": "Esc", "speed": 30, "limits": None, "known": {},
            "project": EMPTY, "facts": FACTS, "calibration": "", "rest": "rest", "reminded": "", "tried": [], "stops": {},
            "place": PLACE, "scene": SCENE, "plan": PLAN, "dataset": "", "training": START,
            "model": "", "drive": DRIVE, "backup": None, "page": "",
            "voice": {"on": False, "aloud": True, "language": None, "microphone": "", "commands": COMMANDS, "checked": {}, "talked": {}}}
PIECE = 4 * 1024 * 1024


def chosen_folder():
    """The project that was open the last time, None without one."""
    try:
        text = (LOCAL / "folder.txt").read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return None
    return Path(text) if text else None


def choose_folder(folder):
    LOCAL.mkdir(parents=True, exist_ok=True)
    (LOCAL / "folder.txt").write_text(str(folder or ""), encoding="utf-8")


def projects_folder():
    """All projects lie side by side in it. The second disk is taken when there is one, because videos and models need gigabytes."""
    try:
        return Path((LOCAL / "projects.txt").read_text(encoding="utf-8").strip())
    except FileNotFoundError:
        return (Path("E:/") if Path("E:/").exists() else Path.home()) / "PerhovinProjects"


def choose_projects_folder(folder):
    LOCAL.mkdir(parents=True, exist_ok=True)
    (LOCAL / "projects.txt").write_text(str(folder), encoding="utf-8")


def read_json(file):
    return json.loads(Path(file).read_text(encoding="utf-8"))


def write_json(file, data, indent=2):
    """The old file stays whole until the new one is completely on the disk."""
    part = Path(f"{file}.part")
    with open(part, "w", encoding="utf-8", newline="\n") as out:
        json.dump(data, out, ensure_ascii=False, indent=indent)
        out.flush()
        os.fsync(out.fileno())
    move(part, file, os.replace, 6)


def file_hash(file):
    with open(file, "rb") as opened:
        return hashlib.file_digest(opened, "sha256").hexdigest()


def copy_checked(source, target, on_piece=lambda size: None, lock=True):
    """Copies a file, reads the copy again and compares. Only a good copy gets the final name. lock: it becomes read-only."""
    target.parent.mkdir(parents=True, exist_ok=True)
    part, digest = Path(f"{target}.part"), hashlib.sha256()
    with open(source, "rb") as original, open(part, "wb") as copy:
        while piece := original.read(PIECE):
            digest.update(piece)
            copy.write(piece)
            on_piece(len(piece))
        copy.flush()
        os.fsync(copy.fileno())
    if file_hash(part) != digest.hexdigest():
        raise OSError(f"the copy of {source.name} differs from the original")
    shutil.copystat(source, part)
    os.replace(part, target)
    if lock:
        target.chmod(stat.S_IREAD)
    return digest.hexdigest()


def move(source, target, act=os.rename, times=40):
    """A virus scanner or a backup may still look into the files, so it is tried again every 0.05 s."""
    for attempt in range(times):
        try:
            return act(source, target)
        except PermissionError:
            if attempt == times - 1:
                raise
            time.sleep(0.05)


def remove(folder):
    """Deletes a folder of copies or of an unfinished job, also its read-only files."""
    def writable(function, path, error):
        os.chmod(path, stat.S_IWRITE)
        function(path)
    if Path(folder).exists():
        shutil.rmtree(folder, onexc=writable)


def with_answers(voice):
    """Settings from before the program spoke: the two answers to its question are added once. Who removes them later does not get them back."""
    if "aloud" in voice:
        return voice
    known = {one["action"] for one in voice["commands"]}
    return voice | {"aloud": True, "commands": [*voice["commands"], *(one for one in COMMANDS if one["action"] in ("keep", "again") and one["action"] not in known)]}


def without_stop(voice):
    """For an hour the end of an episode was called "stop recording". The word "stop" belongs to the arm alone."""
    return voice | {"commands": [one | {"en": "finish recording"} if one["en"] == "stop recording" else one for one in voice["commands"]]}


def text_of(file):
    try:
        return Path(file).read_bytes()
    except OSError:
        return None


def description(text):
    """The content of an info.json, or None when it is damaged."""
    try:
        info = json.loads(text or b"")
    except ValueError:
        return None
    return info if isinstance(info, dict) and isinstance(info.get("files"), dict) else None


def users_of(id, records):
    """What was made from a record."""
    return [name for name, info in records.items() if name != id and id in info.get("made_from", [])]


class Storage:
    def __init__(self, folder):
        self.folder, self.damaged, self.unread, self._texts = Path(folder), False, [], {}
        if not self.folder.is_absolute():
            raise OSError("the path of the data folder is not complete")
        for name in (*KINDS, "logs"):
            (self.folder / name).mkdir(parents=True, exist_ok=True)
        try:
            saved = read_json(self.folder / "settings.json")
            self.settings = SETTINGS | {key: saved[key] for key in SETTINGS if key in saved}
            self.settings["voice"] = without_stop(with_answers(self.settings["voice"]))
        except FileNotFoundError:
            self.settings = dict(SETTINGS)
        except (ValueError, TypeError):
            os.replace(self.folder / "settings.json", self.folder / "settings-damaged.json")
            self.settings, self.damaged = dict(SETTINGS), True
        self.save()

    def save(self, **changes):
        self.settings.update(changes)
        write_json(self.folder / "settings.json", self.settings)

    def records(self):
        """{id: info.json} of everything that is completely saved. unread: ids of what cannot be read.
        It is asked for after every episode, while the arm follows the leader and waits half a second at most for the program. So only files that have changed are opened."""
        before, texts = self._texts, {}
        for kind in KINDS:
            for place in sorted((self.folder / kind).glob("*")):
                file = place / "info.json"
                try:
                    now = file.stat()
                except OSError:                                    # not finished
                    continue
                id, mark = f"{kind}/{place.name}", (now.st_mtime_ns, now.st_size, now.st_ino)
                known = before.get(id)
                texts[id] = known if known and known[0] == mark and known[1] else (mark, text_of(file))
        self._texts = texts
        found = {id: description(text) for id, (_, text) in texts.items()}
        self.unread = [id for id, info in found.items() if info is None]
        return {id: info for id, info in found.items() if info is not None}

    def space(self):
        return shutil.disk_usage(self.folder).free
