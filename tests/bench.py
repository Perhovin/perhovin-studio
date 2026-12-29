"""A small stand for tests: the loop of the arm process with a virtual arm, without a window."""
import json
import os
import time
from pathlib import Path

import cv2
import numpy as np

from key import Key
from studio.arm_process import RATE, Loop
from studio.virtual import VirtualDevices

os.environ.setdefault("STUDIO_FIRST", str(Path(__file__).with_name("nothing")))      # no test looks into the data of the program before this one
REST = [0.0, -90.0, 90.0, 60.0, 0.0, 20.0]


def calibration(shift):
    return {name: {"id": i, "drive_mode": 0, "homing_offset": shift + i, "range_min": 800, "range_max": 3300}
            for i, name in enumerate(("shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll", "gripper"), 1)}


CALIBRATION = {"leader": calibration(100), "follower": calibration(-300)}
TRAINING = {
    "rest": REST, "speed_max": [80, 150, 200, 210, 95, 110],
    "cameras": {name: {"brightness": [80, 130], "sharpness": [20, 60]} for name in ("front", "gripper")},
}


def wait_for(condition, seconds):
    end = time.monotonic() + seconds
    while not condition():
        if time.monotonic() > end:
            raise AssertionError("did not happen in time")
        time.sleep(0.02)


class Outbox:
    def __init__(self):
        self.sent, self.state, self.closed = [], None, False

    def send(self, kind, content):
        self.sent.append((kind, content))

    def live(self, state, feeds):
        self.state = state

    def codes(self, kind):
        return [content["code"] for name, content in self.sent if name == kind]


def scene(name):
    """A picture with sharp edges, another one for each camera."""
    squares = np.random.default_rng(len(name)).integers(40, 160, (12, 16, 3)).astype(np.uint8)
    return cv2.resize(squares, (640, 480), interpolation=cv2.INTER_NEAREST)


def make_dataset(folder, frames=90):
    """Two short episodes in LeRobot's v3.0 layout: the arm goes there and back, the picture gets brighter with every frame."""
    import av
    import pyarrow as pa
    import pyarrow.parquet as parquet
    folder = Path(folder)
    up = np.linspace(0, 1, frames // 2)
    one = np.array([REST] * frames) + np.outer(np.concatenate([up, up[::-1]]), [30, 40, -30, 30, 30, 40])
    angles = np.concatenate([one, one + [1, 0, 0, 0, 0, 0]])
    rows = [{"episode_index": i, "length": frames, "dataset_from_index": i * frames, "data/chunk_index": 0, "data/file_index": 0}
            | {f"videos/observation.images.{camera}/{name}": value for camera in ("front", "gripper")
               for name, value in (("chunk_index", 0), ("file_index", 0), ("from_timestamp", i * frames / 30))} for i in range(2)]
    for name, table in (("meta/episodes", pa.Table.from_pylist(rows)),
                        ("data", pa.table({"episode_index": np.repeat([0, 1], frames), "timestamp": np.tile(np.arange(frames, dtype=np.float32) / 30, 2), "action": list(angles), "observation.state": list(angles - 1)}))):
        (folder / name / "chunk-000").mkdir(parents=True)
        parquet.write_table(table, folder / name / "chunk-000/file-000.parquet")
    for camera in ("front", "gripper"):
        file = folder / f"videos/observation.images.{camera}/chunk-000/file-000.mp4"
        file.parent.mkdir(parents=True)
        with av.open(str(file), "w") as video:
            stream = video.add_stream("libx264", rate=30)
            stream.width, stream.height, stream.pix_fmt, stream.gop_size = 640, 480, "yuv420p", 2
            for i in range(2 * frames):
                video.mux(stream.encode(av.VideoFrame.from_ndarray(scene(camera) + np.uint8(i % frames), format="rgb24")))
            video.mux(stream.encode())
    return folder


# A tiny model that learns on the processor, so that a training takes seconds and needs no graphics card.
SMALL = ["--policy.device=cpu", "--policy.pretrained_backbone_weights=null", "--policy.dim_model=32", "--policy.n_heads=2", "--policy.dim_feedforward=32", "--policy.n_encoder_layers=1",
         "--policy.n_vae_encoder_layers=1", "--policy.latent_dim=4", "--policy.chunk_size=40", "--policy.n_action_steps=40", "--num_workers=0"]


def small_model():
    """Makes the program train the tiny model, a few steps and with two checks."""
    from studio import launches, orders, training
    training.SMALL, launches.SMALL = SMALL, {"device": "cpu", "warm": 1}
    orders.LIMITS["steps"], orders.PROBE, usual = (4, 10000), {"steps": 4, "log": 2}, orders.pace
    orders.pace = lambda steps, save=0: usual(steps, save) if steps > 1000 else {"log": 1, "check": max(1, steps // 2), "save": max(1, steps // 2)}      # the start value of 10,000 steps shows what a person sees


def record(folder, id, made, made_from, **more):
    """Writes the description of a record whose files are already in its place."""
    from studio.storage import file_hash, write_json
    place = Path(folder) / id
    files = {file.relative_to(place).as_posix(): {"bytes": file.stat().st_size, "sha256": file_hash(file)} for file in sorted(place.rglob("*")) if file.is_file()}
    write_json(place / "info.json", {"id": id, "made": made, "made_from": made_from, **more, "files": files})


def make_calibration(folder, id="calibrations/2026-12-18", content=CALIBRATION):
    place = Path(folder) / id
    place.mkdir(parents=True)
    for role in ("leader", "follower"):
        (place / f"{role}.json").write_text(json.dumps(content[role]))
    record(folder, id, "2026-12-18T19:02:00", [])


def make_project(folder, model=False, settings=None):
    """A project with a calibration, a dataset, a model and two trials, only small. model: with one that can really be asked."""
    from studio import task
    from studio.data_process import dataset_facts
    from studio.storage import KINDS, SETTINGS, write_json
    folder = Path(folder)
    for kind in KINDS:
        (folder / kind).mkdir(parents=True, exist_ok=True)
    make_calibration(folder)
    make_dataset(folder / "datasets/1.0/lerobot")
    cv2.imwrite(str(folder / "datasets/1.0/top_reference.png"), cv2.cvtColor(scene("front"), cv2.COLOR_RGB2BGR))
    facts = dataset_facts(folder / "datasets/1.0/lerobot")
    record(folder, "datasets/1.0", "2026-12-23T20:58:43", ["calibrations/2026-12-18"], facts=facts)
    trained = folder / "models/model-1/pretrained_model"
    trained.mkdir(parents=True)
    if model:
        make_model(trained)
    else:
        (trained / "config.json").write_text("{}")
        (trained / "model.safetensors").write_text("weights" * 1000)
    record(folder, "models/model-1", "2026-12-23T22:10:27", ["datasets/1.0", "calibrations/2026-12-18"], facts={"type": "ACT", "steps": 10000, "batch": 8, "training_loss": 0.171})
    for number, made, marks in ((1, "2026-12-23T22:33:11", [("usual", True)] * 4), (2, "2026-12-23T23:32:45", [("usual", True)] * 7 + [("usual", False), ("tilted", False), ("cap_right", False), ("near_wall", False)])):
        (folder / f"trials/{number}").mkdir()
        (folder / f"trials/{number}/video.mp4").write_text(f"video {number}" * 1000)
        record(folder, f"trials/{number}", made, ["models/model-1", "calibrations/2026-12-18"], facts={"attempts": [{"from": 10.0 * i, "to": 10.0 * i + 9, "condition": condition, "success": success, "grasps": int(success)} for i, (condition, success) in enumerate(marks)]})
    (folder / "view").mkdir()
    (folder / "view/front.png").write_bytes((folder / "datasets/1.0/top_reference.png").read_bytes())
    template = task.TEMPLATES["tube"]
    write_json(folder / "settings.json", SETTINGS | {"project": task.describe("Tube into the box", "tube") | {"view": {"at": "2026-12-23T20:58:43", "ranges": facts["cameras"], "virtual": False}}, "scene": template["scene"],
                                                     "plan": SETTINGS["plan"] | {"task": template["task"], "wanted": template["wanted"]}, "facts": {key: facts[key] for key in ("rest", "speed_max")},
                                                     "calibration": "calibrations/2026-12-18", "dataset": "datasets/1.0", "model": "models/model-1"} | (settings or {}))
    return folder


class Bench:
    """Runs the loop in real time, 30 cycles per second."""

    def __init__(self, known=True, key=None, prepare=None, **options):
        self.devices = VirtualDevices(CALIBRATION, REST)
        if prepare:
            prepare(self.devices)
        self.outbox = Outbox()
        self.window, self.beats = "ok", True
        options = {"arm": "virtual", "calibration": CALIBRATION, "training": TRAINING, "known": {}} | options
        if not known:
            self.devices.kind = "real"          # so that nothing is known about it at the start
        self.loop = Loop(options, self.outbox, devices=self.devices, key=key or Key())

    def run(self, seconds, until=None):
        """Returns the seconds it took, or None when the wanted state did not come."""
        started = planned = time.perf_counter()
        while time.perf_counter() - started < seconds:
            now = time.perf_counter()
            if self.beats:
                self.loop.handle({"cmd": "beat", "window": self.window}, now)
            self.loop.cycle(now)
            if until and until():
                return time.perf_counter() - started
            planned += 1 / RATE
            time.sleep(max(0.0, planned - time.perf_counter()))
        return None if until else seconds

    def do(self, command, /, **params):
        """Sends a command and returns its answer."""
        self.loop.handle({"cmd": command, "id": 7} | params, time.perf_counter())
        return next(content[1] for kind, content in reversed(self.outbox.sent) if kind == "answer")

    def ready(self):
        return self.run(5, lambda: self.loop.arm.follower.state == "ok" and all(self.loop.arm.camera_state(c) == "ok" for c in ("front", "gripper")))

    @property
    def problems(self):
        return {p.id: p for p, *_ in self.loop._problems.values()}

    def close(self):
        self.loop.close()


def make_model(folder, seed=0, change=1.0):
    """A whole model of LeRobot, only tiny. It asks for angles close to the pose of rest."""
    import torch
    from lerobot.configs.types import FeatureType, PolicyFeature
    from lerobot.policies.act.configuration_act import ACTConfig
    from lerobot.policies.act.modeling_act import ACTPolicy
    from lerobot.policies.factory import make_pre_post_processors
    torch.manual_seed(seed)
    six, picture = (6,), (3, 480, 640)
    config = ACTConfig(device="cpu", push_to_hub=False, pretrained_backbone_weights=None, dim_model=32, n_heads=2, dim_feedforward=32, n_encoder_layers=1, n_vae_encoder_layers=1, latent_dim=4,
                       input_features={"observation.state": PolicyFeature(FeatureType.STATE, six)} | {f"observation.images.{camera}": PolicyFeature(FeatureType.VISUAL, picture) for camera in ("front", "gripper")},
                       output_features={"action": PolicyFeature(FeatureType.ACTION, six)})
    numbers = {"mean": torch.tensor(REST, dtype=torch.float32), "std": torch.full(six, change)}
    colours = {"mean": torch.full((3, 1, 1), .5), "std": torch.full((3, 1, 1), .25)}
    stats = {"action": numbers, "observation.state": numbers, "observation.images.front": colours, "observation.images.gripper": colours}
    ACTPolicy(config).save_pretrained(folder)
    for part in make_pre_post_processors(config, dataset_stats=stats):
        part.save_pretrained(folder)
    return folder
