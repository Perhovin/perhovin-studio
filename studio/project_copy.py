"""Copies a whole project in a process of its own, so that gigabytes disturb neither the window nor the arm. The original is opened only for reading, and every copy is compared with it."""
import json
import os
import shutil
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path

from . import task
from .copies import content_of
from .storage import FACTS, SETTINGS, copy_checked, read_json, write_json
from .table import clean_scene

HERE = {"weights", "cache"}       # can be made again: start values and measured pictures


def _journal(source, target):
    """The program of the original may write into it just now, so SQLite makes the copy."""
    with closing(sqlite3.connect(f"{source.as_uri()}?mode=ro", uri=True)) as old, closing(sqlite3.connect(target)) as new:
        old.backup(new)


def adapted(settings, folder, name):
    """The settings of the copy. A project of the program before this one gets the description that was fixed in that program."""
    if "project" in settings:
        return settings | {"project": settings["project"] | {"name": name}}
    template = task.TEMPLATES["tube"]
    project = task.describe(name, "tube", settings.get("made"))
    first, view = folder / "datasets/1.0", None
    facts = read_json(first / "info.json")["facts"] if (first / "info.json").exists() else None
    if facts and (first / "top_reference.png").exists():
        copy_checked(first / "top_reference.png", folder / "view/front.png", lock=False)
        view = {"at": read_json(first / "info.json")["made"], "ranges": facts["cameras"], "virtual": False}
    own = {key: value for key, value in settings.items() if key in SETTINGS}
    return SETTINGS | own | {"project": project | {"view": view}, "scene": clean_scene(settings.get("scene") or template["scene"]), "facts": {key: facts[key] for key in FACTS} if facts else FACTS}


def copy(options, report):
    source, work = Path(options["source"]), Path(options["work"])
    files = [file for file in content_of(source) if file.relative_to(source).parts[0] not in HERE]
    total, done = sum(file.stat().st_size for file in files) or 1, 0
    if shutil.disk_usage(work.parent).free < total + options["free"]:
        return {"refused": "disk_full"}

    def piece(size):
        nonlocal done
        done += size
        report(("part", min(1.0, done / total)))
    for file in files:
        name = file.relative_to(source)
        if name.name == "journal.sqlite":
            work.mkdir(parents=True, exist_ok=True)
            _journal(file, work / name)
        elif name.as_posix() != "settings.json":
            copy_checked(file, work / name, piece, lock=False)
    write_json(work / "settings.json", adapted(read_json(source / "settings.json"), work, options["name"]))
    os.rename(work, options["target"])
    return {"folder": options["target"], "files": len(files), "bytes": total}


def main(commands, reports, options):
    try:
        result = copy(options, reports.send)
    except OSError as error:
        result = {"refused": "disk_full"} if getattr(error, "errno", None) == 28 else {"refused": "job_failed", "params": {"details": f"{type(error).__name__}: {error}"}}
    except (ValueError, KeyError, sqlite3.Error, json.JSONDecodeError) as error:
        result = {"refused": "job_failed", "params": {"details": f"{type(error).__name__}: {error}"}}
    try:
        reports.send(("done", result))
        commands.recv()                       # waits until the program has read it and says goodbye
    except (EOFError, OSError):
        pass
