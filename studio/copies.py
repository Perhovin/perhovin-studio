"""Backups of the data folder, their return into an empty folder, and the trash."""
import asyncio
import ctypes
import re
import shutil
import sqlite3
import time
from contextlib import closing
from datetime import datetime
from pathlib import Path

from . import __version__, privacy
from .launches import LATER
from .library import GOOD, Library
from .safety import Refused
from .storage import KINDS, copy_checked, file_hash, move, read_json, remove, write_json

OUTSIDE = {"work", "trash", "logs"}            # unfinished, deleted and technical things do not go into a backup
LIST = "backup.json"                           # comes last: with it the backup is whole
PREFIX = "PerhovinStudio-backup-"
FREE = 1_000_000_000                           # bytes that stay free on the disk of the copy
STAMP = re.compile(r"^(?P<kind>[a-z]+)-(?P<name>.+)-(?P<at>\d{20})$")


def content_of(folder):
    """Everything that belongs into a backup."""
    folder = Path(folder)
    return [file for file in sorted(folder.rglob("*")) if file.is_file() and file.relative_to(folder).parts[0] not in OUTSIDE and not file.name.endswith((".part", "-journal", "-wal", "-shm"))]


# In the process of the data

def _copy(files, target, report):
    """files: [(source, name, checksum or None)]. Returns {name: size and checksum}."""
    from .datasets import Wrong
    total, done, described = sum(source.stat().st_size for source, *_ in files) or 1, 0, {}

    def piece(size):
        nonlocal done
        done += size
        report(min(1.0, done / total))
    for source, name, wanted in files:
        digest = copy_checked(source, target / name, piece, lock=False)
        if wanted and digest != wanted:
            raise Wrong("backup_damaged", file=name)
        described[name] = {"bytes": (target / name).stat().st_size, "sha256": digest}
    return described


def backup(content, report):
    from .datasets import Wrong
    folder, target = Path(content["folder"]), Path(content["target"])
    files = content_of(folder)
    for file in files:
        if file.suffix not in (".mp4", ".safetensors", ".parquet", ".jpg", ".png") and privacy.has_key(file):
            raise Wrong("backup_key", file=file.relative_to(folder).as_posix())
    target.mkdir()
    journal = folder / "journal.sqlite"
    described = _copy([(file, file.relative_to(folder).as_posix(), None) for file in files if file != journal], target, report)
    if journal in files:                       # another process writes into it, so SQLite makes the copy
        with closing(sqlite3.connect(f"{journal.as_uri()}?mode=ro", uri=True)) as source, closing(sqlite3.connect(target / journal.name)) as copy:
            source.backup(copy)
        described[journal.name] = {"bytes": (target / journal.name).stat().st_size, "sha256": file_hash(target / journal.name)}
    write_json(target / LIST, {"made": datetime.now().isoformat(timespec="seconds"), "program": __version__, "files": described})
    return {"files": len(described), "bytes": sum(one["bytes"] for one in described.values())}


def restore(content, report):
    """Every file is compared with the checksum that was written when the backup was made."""
    source, target = Path(content["source"]), Path(content["target"])
    files = read_json(source / LIST)["files"]
    target.mkdir(parents=True, exist_ok=True)
    _copy([(source / name, name, one["sha256"]) for name, one in files.items()], target, report)
    return {"files": len(files), "bytes": sum(one["bytes"] for one in files.values())}


# Disks

def _device(letter):
    """Number of the physical disk under a letter, None when Windows does not tell."""
    kernel, number, size = ctypes.WinDLL("kernel32", use_last_error=True), (ctypes.c_uint32 * 3)(), ctypes.c_uint32()
    kernel.CreateFileW.restype = ctypes.c_void_p
    handle = kernel.CreateFileW(f"\\\\.\\{letter}:", 0, 3, None, 3, 0, None)
    if handle in (None, ctypes.c_void_p(-1).value):
        return None
    try:
        good = kernel.DeviceIoControl(ctypes.c_void_p(handle), 0x2D1080, None, 0, number, 12, ctypes.byref(size), None)
        return (number[0], number[1]) if good else None
    finally:
        kernel.CloseHandle(ctypes.c_void_p(handle))


def disks(folder):
    """Disks that a backup can go to. same: a letter of the physical disk that already has the data."""
    kernel, found, home = ctypes.windll.kernel32, [], Path(folder).anchor[:1].upper()
    kernel.SetErrorMode(1)                     # an empty card reader must not open a message of Windows
    mine, letters = _device(home), kernel.GetLogicalDrives()
    for letter in (chr(65 + i) for i in range(26) if letters >> i & 1):
        root, name = f"{letter}:\\", ctypes.create_unicode_buffer(261)
        if kernel.GetDriveTypeW(root) not in (2, 3) or not kernel.GetVolumeInformationW(root, name, 261, None, None, None, None, 0):
            continue                           # a network, a DVD, or a reader without a card
        device = _device(letter)
        found.append({"disk": root, "name": name.value, "free": shutil.disk_usage(root).free, "same": letter == home or (device == mine if device and mine else None)})
    return found


def described(place):
    """What a folder with a backup says about itself, None when it is not a whole one."""
    try:
        known = read_json(Path(place) / LIST)
        name = read_json(Path(place) / "settings.json")["project"]["name"]
        return {"folder": str(place), "name": name, "made": known["made"], "files": len(known["files"]), "bytes": sum(one["bytes"] for one in known["files"].values())}
    except (OSError, ValueError, KeyError, TypeError):
        return None


class Copies:
    def __init__(self, program):
        self.program, self.folder, self.storage = program, program.folder, program.storage
        self.running, self._target, self._began, self._shown = None, None, 0.0, 0.0

    def receive(self, window, message):
        answer = getattr(self, f"_do_{message['cmd']}")(message, lambda result, refusal=None: self.program._answer(window, message, refusal or result))
        if answer is not LATER:
            self.program._answer(window, message, answer)

    def show(self):
        self.program.push("copies", self.state())

    def state(self):
        return {"running": self.running}

    # Backup and return

    def _do_backup_places(self, message, answer):
        """Where a backup can go, and which backups are already there."""
        found, places = disks(self.folder), []
        for one in found:
            places += sorted(Path(one["disk"]).glob(f"{PREFIX}*/{LIST}"))
        if last := self.storage.settings["backup"]:
            places.append(Path(last["folder"]) / LIST)
        return {"disks": found, "bytes": sum(file.stat().st_size for file in content_of(self.folder)), "backups": sorted((one for place in dict.fromkeys(places) if (one := described(place.parent))), key=lambda one: one["made"], reverse=True),
                "target": str(self.program.projects.root)}

    @staticmethod
    def _empty(place):
        """The first folder of this name that is not there yet."""
        return next(found for found in (place, *(place.with_name(f"{place.name}-{number}") for number in range(2, 1000))) if not found.exists())

    def _begin(self, what, job, content, target, then, answer):
        self.running, self._target, self._began = {"what": what, "part": 0.0, "left": None, "folder": str(target)}, target, time.monotonic()

        def ended(result, refusal):
            self.running, self._target = None, None
            if refusal:
                self.program.data._clear(target)                # half a copy is of no use
            else:
                then(result)
            self.show()
            answer(result and result | {"folder": str(target)}, refusal)
        self.program.data._ask(job, content, ended, self._progress)
        self.show()
        return LATER

    def _progress(self, part):
        now = time.monotonic()
        spent = now - self._began
        self.running |= {"part": round(part, 3), "left": round(spent / part * (1 - part)) if part > 0.02 and spent > 2 else None}
        if now - self._shown > 0.2:
            self._shown = now
            self.show()

    @staticmethod
    def _place(text):
        place = Path(str(text).strip().strip('"'))
        if not place.is_absolute() or not Path(place.anchor).exists():
            raise Refused("bad_folder")
        return place

    def _do_backup(self, message, answer):
        place = self._place(message["folder"])
        if self.running:
            raise Refused("copying_now")
        if place.resolve().is_relative_to(self.folder.resolve()):
            raise Refused("backup_inside")
        try:
            place.mkdir(parents=True, exist_ok=True)
        except OSError:
            raise Refused("bad_folder") from None
        need = sum(file.stat().st_size for file in content_of(self.folder))
        if shutil.disk_usage(place).free < need + FREE:
            raise Refused("disk_full")
        target = self._empty(place / f"{PREFIX}{datetime.now():%Y-%m-%d-%H%M}")

        def done(result):
            self.storage.save(backup={"at": datetime.now().isoformat(timespec="seconds"), "folder": str(target)})
            self.program.log("backup_made", {"folder": str(target), "count": result["files"]})
            self.program.changed()
        return self._begin("backup", "backup", {"folder": str(self.folder), "target": str(target)}, target, done, answer)

    def _do_restore(self, message, answer):
        """Into a new folder beside the other projects. The open project stays as it is."""
        source = self._place(message["source"])
        if self.running:
            raise Refused("copying_now")
        known = described(source)
        if not known:
            raise Refused("no_backup")
        target = self.program.projects.place(known["name"])
        if shutil.disk_usage(target.anchor).free < known["bytes"] + FREE:
            raise Refused("disk_full")
        
        def done(result):
            self.program.projects.mark(target, f"{known['name']} ({known['made'][:10]})")          # two projects with one name could not be told apart
            self.program.log("backup_restored", {"folder": str(target), "count": result["files"]})
        return self._begin("restore", "restore", {"source": str(source), "target": str(target)}, target, done, answer)

    def _do_copy_cancel(self, message, answer):
        if self.running:
            self.program.data._cancel("copy")

    # Trash

    def _trash(self):
        """[(folder, kind, name, time)] of what was thrown away, the newest first."""
        place, found = self.folder / "trash", []
        for one in place.iterdir() if place.exists() else ():
            if parts := STAMP.match(one.name):
                found.append((one, parts["kind"], parts["name"], datetime.strptime(parts["at"], "%Y%m%d%H%M%S%f")))
        return sorted(found, key=lambda one: one[3], reverse=True)

    def _do_trash(self, message, answer):
        def size(place):
            return sum(file.stat().st_size for file in place.rglob("*") if file.is_file()) if place.is_dir() else place.stat().st_size

        def name(place, kind, id):
            """Poses and movements have a name for people inside."""
            versions = sorted(place.glob("*.json"), key=lambda file: file.name) if kind in GOOD else ()
            try:
                return read_json(versions[-1])["name"] if versions else None
            except (OSError, ValueError, KeyError):
                return None
        return [{"file": place.name, "kind": kind, "id": f"{kind}/{id}", "name": name(place, kind, id), "at": at.isoformat(timespec="seconds"), "bytes": size(place), "returns": kind in KINDS or kind in GOOD} for place, kind, id, at in self._trash()]

    def _do_trash_return(self, message, answer):
        place, kind, name, _ = next(one for one in self._trash() if one[0].name == message["file"])
        if kind not in KINDS and kind not in GOOD:
            raise ValueError(kind)
        target = self.folder / kind / name
        if target.exists():
            raise Refused("place_taken")
        self.program._later(self._return(place, target, kind, name, answer))
        return LATER

    async def _return(self, place, target, kind, name, answer):
        """Something may still read the files, then it takes up to two seconds."""
        try:
            await asyncio.to_thread(move, place, target)
        except OSError as error:
            self.program._not_saved(error)
            return answer(None, {"refused": "not_saved"})
        self.program.records = self.storage.records()
        if kind in GOOD:
            self.program.library = Library(self.folder)
        self.program.training.returned(f"{kind}/{name}")
        self.program.log("returned_from_trash", {"name": self.program.library.now(kind, name)["name"] if kind in GOOD else f"{kind}/{name}"})
        self.program.changed()
        answer(None)

    def _do_trash_empty(self, message, answer):
        """The only place where something is deleted for good."""
        self.program._still()                                      # it can take long, and a moving arm stops when the program is silent
        count = 0
        for place, *_ in self._trash():
            remove(place) if place.is_dir() else place.unlink()
            count += 1
        self.program.log("trash_emptied", {"count": count})
