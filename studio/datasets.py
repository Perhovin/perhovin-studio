"""Versions of a dataset. A version is a recipe over the original recordings plus the complete LeRobot folder made from it.

The videos stay as they were recorded: LeRobot looks for a picture at the time where the episode begins in its file,
so a cut only moves that time. LeRobot is loaded only here and only in the data process, because it takes 700 MB of memory.
"""
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from .episodes import CAMERAS, Pictures, open_recording
from .guides import RATE
from .safety import JOINTS
from .storage import copy_checked

WORKERS = 4           # episodes whose pictures are counted at the same time
KEYS = {camera: f"observation.images.{camera}" for camera in CAMERAS}
SIGNALS = {"action": 0, "observation.state": 1}


class Wrong(Exception):
    """This recording cannot be used. The code has a text in messages.json."""

    def __init__(self, code, **params):
        super().__init__(code)
        self.code, self.params = code, params


def _picture_stats(compute, file, start, frames):
    """The same as LeRobot does while recording: a sample of the pictures, made smaller, per colour."""
    pictures = Pictures(file)
    sample = np.stack([compute.auto_downsample_height_width(pictures.at(start + i / RATE).transpose(2, 0, 1)) for i in compute.sample_indices(frames)])
    pictures.close()
    found = compute.get_feature_stats(sample, axis=(0, 2, 3), keepdims=True)
    return {key: np.array([frames]) if key == "count" else np.squeeze(value / 255.0, axis=0) for key, value in found.items()}


# Building

def build(target, plan, robot, report=lambda part: None):
    """Writes a new LeRobot folder. plan: [{folder, episode, start, end, task, validation, files}] with frames to cut at both ends.

    files: {name: sha256} of the recording. The plan has to have the episodes for validation at its end: LeRobot takes the last ones for its own check while training.
    """
    import datasets as tables
    from lerobot.datasets import compute_stats as compute
    from lerobot.datasets.dataset_metadata import LeRobotDatasetMetadata
    from lerobot.datasets.feature_utils import get_hf_features_from_features
    from lerobot.datasets.io_utils import write_stats, write_table_one_row_group_per_episode
    from lerobot.datasets.video_utils import get_video_info
    opened, numbers = _open(plan), {camera: {} for camera in CAMERAS}
    features = {name: {"dtype": "float32", "shape": (len(JOINTS),), "names": [f"{joint}.pos" for joint in JOINTS]} for name in SIGNALS}
    for camera, key in KEYS.items():
        for one in plan:
            file, _ = opened[one["folder"]].video(one["episode"], camera)
            numbers[camera].setdefault(file, (len(numbers[camera]), one["files"][file.relative_to(one["folder"]).as_posix()]))
        first, *others = [get_video_info(file) for file in numbers[camera]]
        info = {name: value for name, value in first.items() if all(other.get(name) == value for other in others)}
        if not {"video.height", "video.width", "video.fps"} <= info.keys():
            raise Wrong("pictures_differ", camera=camera)
        features[key] = {"dtype": "video", "shape": (info["video.height"], info["video.width"], 3), "names": ["height", "width", "channels"], "info": info}
    meta = LeRobotDatasetMetadata.create("local/studio", RATE, features, robot, target)
    for camera, key in KEYS.items():
        for file, (number, digest) in numbers[camera].items():
            if copy_checked(file, target / f"videos/{key}/chunk-000/file-{number:03d}.mp4") != digest:
                raise Wrong("original_changed", file=str(file))
    meta.save_episode_tasks(list(dict.fromkeys(one["task"] for one in plan)))
    with ThreadPoolExecutor(WORKERS) as pool:
        spans = [(one, camera, *opened[one["folder"]].video(one["episode"], camera)) for one in plan for camera in CAMERAS]
        lengths = [len(opened[one["folder"]].signals(one["episode"])[0]) - one["start"] - one["end"] for one in plan]
        seen = []
        for found in pool.map(lambda i: _picture_stats(compute, spans[i][2], spans[i][3] + spans[i][0]["start"] / RATE, lengths[i // len(CAMERAS)]), range(len(spans))):
            seen.append(found)
            report(len(seen) / len(spans))
    columns, total, training = {name: [] for name in (*SIGNALS, "timestamp", "frame_index", "episode_index", "index", "task_index")}, 0, []
    for number, one in enumerate(plan):
        recording = opened[one["folder"]]
        signals = [values[one["start"]:len(values) - one["end"]].astype(np.float32) for values in recording.signals(one["episode"])]
        length = len(signals[0])
        rows = {"timestamp": (np.arange(length) / RATE).astype(np.float32), "frame_index": np.arange(length), "episode_index": np.full(length, number),
                "index": np.arange(total, total + length), "task_index": np.full(length, meta.get_task_index(one["task"])), **{name: signals[i] for name, i in SIGNALS.items()}}
        stats = compute.compute_episode_stats(rows, meta.features)
        place = {"data/chunk_index": 0, "data/file_index": 0, "dataset_from_index": total, "dataset_to_index": total + length}
        for camera, key in KEYS.items():
            file, begin = recording.video(one["episode"], camera)
            begin += one["start"] / RATE
            place |= {f"videos/{key}/chunk_index": 0, f"videos/{key}/file_index": numbers[camera][file][0], f"videos/{key}/from_timestamp": begin, f"videos/{key}/to_timestamp": begin + length / RATE}
            stats[key] = seen[number * len(CAMERAS) + CAMERAS.index(camera)]
        meta.save_episode(number, length, [one["task"]], stats, place)
        if not one["validation"]:
            training.append(stats)
        for name, values in rows.items():
            columns[name].extend(values.tolist())
        total += length
    meta.finalize()
    write_stats(compute.aggregate_stats(training), target)      # normalization comes from the training part only
    table = tables.Dataset.from_dict(columns, features=get_hf_features_from_features(meta.features)).with_format("arrow")[:]
    (target / "data/chunk-000").mkdir(parents=True)
    write_table_one_row_group_per_episode(table, target / "data/chunk-000/file-000.parquet")


def _open(plan):
    return {folder: open_recording(folder) for folder in {one["folder"] for one in plan}}


def prove(target, plan, report=lambda part: None):
    """LeRobot opens the new folder, and the first and the last frame of every episode are the ones of the recording."""
    from lerobot.datasets.lerobot_dataset import LeRobotDataset
    dataset, opened, first = LeRobotDataset("local/studio", root=target), _open(plan), 0
    if dataset.num_episodes != len(plan):
        raise Wrong("version_differs", episode=dataset.num_episodes)
    for number, one in enumerate(plan):
        recording = opened[one["folder"]]
        action, state = (values[one["start"]:len(values) - one["end"]] for values in recording.signals(one["episode"]))
        rows = (0, len(state) - 1)
        items = [dataset[first + row] for row in rows]
        same = all(int(item["episode_index"]) == number and np.allclose(item["action"], action[row], atol=1e-3) and np.allclose(item["observation.state"], state[row], atol=1e-3) for item, row in zip(items, rows))
        for camera, key in KEYS.items():
            file, begin = recording.video(one["episode"], camera)
            pictures = Pictures(file)
            for item, row in zip(items, rows):
                expected = pictures.at(begin + (one["start"] + row) / RATE) / 255
                same = same and np.abs(item[key].numpy().transpose(1, 2, 0) - expected).mean() < 0.01
            pictures.close()
        if not same:
            raise Wrong("version_differs", episode=number)
        first += len(state)
        report((number + 1) / len(plan))
    if dataset.num_frames != first:
        raise Wrong("version_differs", episode=len(plan) - 1)
    return {"episodes": len(plan), "frames": first}
