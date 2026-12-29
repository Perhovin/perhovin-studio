"""The process of the data: reads recordings, builds versions and shows changed pictures. The arm and the window never wait for it.

It gets (number, job, content) and answers with ("progress", number, part), ("done", number, result) or ("failed", number, refusal).
"""
import base64
import logging
import logging.handlers
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import psutil

from . import copies, evidence, examine, recipes, releases
from .episodes import CAMERAS, Pictures, open_recording
from .safety import JOINTS
from .storage import copy_checked, file_hash, write_json

THIN = 3             # every third row goes to the graphs of the window
WORKERS = 4


def look(content, report):
    """Measures every episode of a dataset once. The result is kept, because the pictures of 30 episodes take half a minute."""
    import cv2
    recording, cache = open_recording(content["folder"]), Path(content["cache"])
    cache.mkdir(parents=True, exist_ok=True)
    signals, done = [recording.signals(i) for i in range(len(recording))], 0

    def pictures(job):
        episode, camera = job
        return examine.look_at_pictures(*recording.video(episode, camera), len(signals[episode][0]))
    jobs, found = [(i, camera) for i in range(len(recording)) for camera in CAMERAS], []
    with ThreadPoolExecutor(WORKERS) as pool:
        for (episode, camera), (longest, first) in zip(jobs, pool.map(pictures, jobs)):
            if camera == "front":
                found.append(examine.look(*signals[episode], recording.times(episode)) | {"same": {}, "cap": examine.find(first, content["look"]), "picture": f"{episode}.jpg"})
                cv2.imwrite(str(cache / f"{episode}.jpg"), cv2.cvtColor(cv2.resize(first, (320, 240), interpolation=cv2.INTER_AREA), cv2.COLOR_RGB2BGR))
            found[episode]["same"][camera] = longest
            done += 1
            report(done / len(jobs))
    write_json(cache / "looked.json", found, None)
    return found


def _states(plan):
    """Measured angles of the episodes of a plan after their cuts."""
    opened = {folder: open_recording(folder) for folder in {one["folder"] for one in plan}}
    return [(lambda state: state[one["start"]:len(state) - one["end"]])(opened[one["folder"]].signals(one["episode"])[1]) for one in plan]


def repeats(content, report):
    return examine.repeats(_states(content["plan"]))


def numbers(content, report):
    """Mean and spread of the joints for the training part of each plan."""
    return [examine.middle_and_spread(_states([one for one in plan if not one["validation"]])) for plan in content["plans"]]


def episode(content, report):
    recording = open_recording(content["folder"])
    action, state = recording.signals(content["episode"])
    thin = lambda values: np.round(values[::THIN] * 10).astype(int).T.tolist()
    videos = {camera: recording.video(content["episode"], camera) for camera in CAMERAS}
    file, start = videos["front"]
    video = Pictures(file)
    last = video.at(start + (len(state) - 1) / examine.RATE)
    video.close()
    return {"frames": len(state), "action": thin(action), "state": thin(state), "end": examine.at_end(last, content["look"], content["goal"]),
            "videos": {camera: {"file": file.relative_to(content["folder"]).as_posix(), "from": start} for camera, (file, start) in videos.items()}}


def transforms(augmentation):
    """The setting of the screen as LeRobot takes it. Training gets the same numbers."""
    from lerobot.transforms import ImageTransformConfig, ImageTransformsConfig
    found = recipes.image_changes(augmentation)
    return ImageTransformsConfig(enable=bool(found), max_num_transforms=max(1, len(found)), tfs={name: ImageTransformConfig(**one) for name, one in found.items()})


def preview(content, report):
    """One picture and what the model could see instead of it."""
    import cv2
    import torch
    from lerobot.transforms import ImageTransforms

    file, start = open_recording(content["folder"]).video(content["episode"], "front")
    video = Pictures(file)
    picture = cv2.resize(video.at(start + content["second"]), (320, 240), interpolation=cv2.INTER_AREA)
    video.close()
    change, shown = ImageTransforms(transforms(content["augmentation"])), []
    for seed in range(6):
        changed = picture if seed == 0 else change(torch.from_numpy(picture).permute(2, 0, 1), torch.Generator().manual_seed(seed)).permute(1, 2, 0).numpy()
        shown.append("data:image/jpeg;base64," + base64.b64encode(cv2.imencode(".jpg", cv2.cvtColor(changed, cv2.COLOR_RGB2BGR))[1]).decode())
    return shown


def starts(content, report):
    """{recording: where the object is in its first picture}. Asked when the project got another object to look for."""
    found = {}
    for done, (id, folder) in enumerate(content["folders"].items(), 1):
        file, start = open_recording(folder).video(0, "front")
        video = Pictures(file)
        found[id] = examine.find(video.at(start), content["look"])
        video.close()
        report(done / len(content["folders"]))
    return found


def dataset_facts(folder):
    """What the checks need to know about all episodes of a dataset."""
    from .checks import brightness, sharpness
    from .episodes import Episodes
    episodes = Episodes(folder)
    states = [episodes.signals(i)[1] for i in range(len(episodes))]
    first = {}
    for camera in CAMERAS:
        videos = {}
        first[camera] = []
        for i in range(len(episodes)):
            file, start = episodes.video(i, camera)
            if file not in videos:
                videos[file] = Pictures(file)
            first[camera].append(videos[file].at(start))
        for video in videos.values():
            video.close()
    ends = lambda values: [round(min(values), 1), round(max(values), 1)]
    return {
        "episodes": len(episodes), "frames": sum(map(len, states)),
        "rest": np.median([s[0] for s in states], axis=0).round(1).tolist(),
        "speed_max": (np.max([np.abs(np.diff(s, axis=0)).max(0) for s in states], axis=0) * 30).round(1).tolist(),
        "cameras": {camera: {"brightness": ends([brightness(p) for p in pictures]), "sharpness": ends([sharpness(p) for p in pictures])} for camera, pictures in first.items()},
    }


def _described(folder):
    return {file.relative_to(folder).as_posix(): {"bytes": file.stat().st_size, "sha256": file_hash(file)} for file in sorted(folder.rglob("*")) if file.is_file()}


def build(content, report):
    """Makes the folder of a new version and proves it. The recordings are compared with their checksums after the work."""
    from . import datasets
    target = Path(content["target"])
    datasets.build(target / "lerobot", content["plan"], content["robot"], lambda part: report(part * 0.8))
    proved = datasets.prove(target / "lerobot", content["plan"], lambda part: report(0.8 + part * 0.1))
    for folder in {one["folder"] for one in content["plan"]}:
        for name, digest in next(one["files"] for one in content["plan"] if one["folder"] == folder).items():
            if file_hash(Path(folder) / name) != digest:
                raise datasets.Wrong("original_changed", file=name)
    report(0.95)
    states = _states(content["plan"])
    still = sum(examine.look(state, state)["tail"] for state in states)
    facts = dataset_facts(target / "lerobot") | proved | {"still": still, "numbers": numbers({"plans": [content["plan"]]}, report)[0]}
    return {"facts": facts, "files": _described(target)}


def check_import(content, report):
    """What another dataset is. Angles have no unit in a file, so the numbers themselves are looked at."""
    import json
    folder = Path(content["folder"])
    folder = folder if (folder / "meta/info.json").is_file() else folder / "lerobot"
    try:
        info = json.loads((folder / "meta/info.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"no": "import_no_dataset"}
    features = info.get("features", {})
    if info.get("codebase_version") != "v3.0":
        return {"no": "import_version", "params": {"version": str(info.get("codebase_version"))}}
    if info.get("fps") != examine.RATE:
        return {"no": "import_rate", "params": {"rate": info.get("fps")}}
    names = [f"{joint}.pos" for joint in JOINTS]
    if any(features.get(name, {}).get("names") != names for name in ("action", "observation.state")):
        return {"no": "import_joints"}
    if any(features.get(f"observation.images.{camera}", {}).get("dtype") != "video" for camera in CAMERAS):
        return {"no": "import_cameras"}
    from .episodes import Episodes
    recording = Episodes(folder)
    values = np.concatenate([recording.signals(i)[1] for i in range(len(recording))])
    low, high = values.min(0), values.max(0)
    body = max(abs(low[:5]).max(), abs(high[:5]).max())
    outside = [JOINTS[i] for i, (a, b) in enumerate(content["limits"]) if low[i] < a - 10 or high[i] > b + 10]
    units = "radians" if body < 4 else "other" if outside or high[5] < 1.5 else "maybe"
    return {"folder": str(folder), "episodes": len(recording), "frames": len(values), "units": units, "outside": outside, "robot": info.get("robot_type"),
            "ranges": [[round(float(a), 1), round(float(b), 1)] for a, b in zip(low, high)]}


def bring(content, report):
    """Copies a dataset from outside. The copy becomes read-only, the source is only read."""
    source, target = Path(content["folder"]), Path(content["target"])
    files = [file for kind in ("meta", "data", "videos") for file in sorted((source / kind).rglob("*")) if file.is_file()]
    for number, file in enumerate(files):
        copy_checked(file, target / "lerobot" / file.relative_to(source))
        report((number + 1) / len(files) * 0.9)
    return {"facts": dataset_facts(target / "lerobot"), "files": _described(target)}


JOBS = {job.__name__: job for job in (look, repeats, numbers, episode, starts, examine.pick, preview, build, check_import, bring, copies.backup, copies.restore, evidence.launch, evidence.replayed, releases.inspect, releases.stage)}


def refusal(error):
    """What the window says instead of an exception of a library."""
    if isinstance(error, FileNotFoundError) and error.filename:
        return {"refused": "file_missing", "params": {"file": str(error.filename)}}
    return {"refused": "disk_full" if getattr(error, "errno", None) == 28 else "job_failed", "params": {"details": f"{type(error).__name__}: {error}"}}


def main(commands, reports, options):
    handler = logging.handlers.RotatingFileHandler(options["log"], maxBytes=1_000_000, backupCount=2, encoding="utf-8")
    logging.basicConfig(level=logging.INFO, handlers=[handler], format="%(asctime)s %(levelname)s %(threadName)s %(message)s")
    psutil.Process().nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)          # the arm comes first
    # LeRobot must not look for anything in the internet.
    # The library puts the path of this place into the names of its files twice. Without "." they become too long for Windows.
    Path(options["cache"]).mkdir(parents=True, exist_ok=True)
    os.chdir(options["cache"])
    os.environ |= {"HF_HUB_OFFLINE": "1", "HF_DATASETS_OFFLINE": "1", "HF_HOME": ".", "HF_LEROBOT_HOME": str(Path(options["cache"]) / "lerobot")}

    def run(number, job, content):
        from .datasets import Wrong
        try:
            reports.send(("done", number, JOBS[job](content, lambda part: reports.send(("progress", number, part)))))
        except Wrong as wrong:
            reports.send(("failed", number, {"refused": wrong.code, "params": wrong.params}))
        except Exception as error:
            logging.exception(job)
            reports.send(("failed", number, refusal(error)))
    with ThreadPoolExecutor(1) as pool:
        try:
            while True:
                pool.submit(run, *commands.recv())
        except (EOFError, OSError):
            os._exit(0)                        # nobody waits for the rest. The next start of the program clears the temporary files
