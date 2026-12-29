"""What is trained and how: settings of the screen, the same in the words of `lerobot-train`, and what the events of a run say. Pure calculations."""
import json
import math
from datetime import datetime

from . import recipes

START = {"dataset": "", "model": "act", "steps": 10000, "batch": 8, "rate": 1e-5, "seed": 1000, "save": 0}      # as Model 1 of the first project. An empty dataset is the version in use. save: steps between checkpoints, 0 leaves them to pace()
LIMITS = {"steps": (500, 100000), "batch": (1, 64), "seed": (0, 9999), "save": (500, 100000)}
RATES = (3e-6, 1e-5, 3e-5, 1e-4, 3e-4)
PROBE = {"steps": 100, "log": 20}       # the first part is left out of the speed: the card and the readers of pictures warm up
READERS = {False: 2, True: 4}           # processes that prepare the pictures. With changed pictures two were too slow and the card waited: 0.91 s for a step, with four 0.45 s
SAVE_EVERY = 2500                       # more often than that in short runs
CAMERAS = {"observation.images.front": "observation.images.camera1", "observation.images.gripper": "observation.images.camera2"}      # names that SmolVLA was taught with

# memory: GB with batch 8 from the hardware guide of LeRobot. here: this program may train it on its own computer.
MODELS = {
    "act": {"name": "ACT", "memory": [2, 6], "rate": 1e-5, "here": True, "extra": "", "arguments": ["--policy.type=act"], "rates": ["--policy.optimizer_lr={}", "--policy.optimizer_lr_backbone={}"]},
    "diffusion": {"name": "Diffusion", "memory": [8, 14], "rate": 1e-4, "here": False, "extra": "diffusion", "arguments": ["--policy.type=diffusion"], "rates": ["--policy.optimizer_lr={}"]},
    "smolvla": {"name": "SmolVLA", "memory": [10, 16], "rate": 1e-4, "here": False, "extra": "smolvla", "downloads": True,
                "arguments": ["--policy.path=lerobot/smolvla_base", f"--rename_map={json.dumps(CAMERAS)}", "--policy.empty_cameras=1"], "rates": ["--policy.optimizer_lr={}"]},
}


def clean(settings):
    model = settings["model"]
    if model not in MODELS or float(settings["rate"]) not in RATES:
        raise ValueError(settings)
    whole = {name: max(low, min(high, int(settings[name]))) for name, (low, high) in LIMITS.items()} | ({} if settings["save"] else {"save": 0})
    return {"dataset": str(settings["dataset"]), "model": model, "rate": float(settings["rate"]), **whole}


def held_back(episodes):
    """The part for LeRobot's check. It takes the last ceil(n * part) episodes of every task. episodes: [(task, validation)] with the validation ones at the end.

    None: no part gives exactly the chosen episodes, because the tasks have different shares of them.
    """
    tasks = {}
    for task, validation in episodes:
        tasks.setdefault(task, []).append(validation)
    if not any(validation for _, validation in episodes):
        return 0.0
    low, high = max((sum(one) - 1) / len(one) for one in tasks.values()), min(sum(one) / len(one) for one in tasks.values())
    if low >= high or any(sorted(one) != one for one in tasks.values()):
        return None
    return round((low + high) / 2, 6)


def pace(steps, save=0):
    """How often the numbers are written, the model is checked and saved. Every second check falls on a checkpoint, so each checkpoint has its error."""
    check = max(1, min(save or min(SAVE_EVERY, steps // 4), steps) // 2)
    return {"log": max(1, min(100, steps // 50)), "check": check, "save": 2 * check}


def saves_every(arguments):
    """Steps between the checkpoints of a run. They stand only in its arguments."""
    return next((int(word.split("=")[1]) for word in arguments if word.startswith("--save_freq=")), 0)


def arguments(settings, name, held, augmentation, device="cuda", probe=False):
    """The words after `lerobot-train`. {folder} is the folder of the run, {dataset} the one of the dataset."""
    model, every = MODELS[settings["model"]], pace(settings["steps"], settings["save"])
    steps, changes = settings["steps"], recipes.image_changes(augmentation)
    if probe:
        steps, every = PROBE["steps"], {"log": PROBE["log"], "check": PROBE["steps"], "save": PROBE["steps"]}
    found = ["--dataset.repo_id=local/" + settings["dataset"].replace("/", "-"), "--dataset.root={dataset}", f"--dataset.eval_split={held}", *model["arguments"], f"--policy.device={device}", "--policy.push_to_hub=false",
             *(part.format(settings["rate"]) for part in model["rates"]), "--output_dir={folder}/training", f"--job_name={name}", f"--seed={settings['seed']}", f"--batch_size={settings['batch']}", f"--num_workers={READERS[bool(changes)]}",
             f"--steps={steps}", f"--log_freq={every['log']}", f"--save_freq={every['save']}", f"--eval_steps={every['check'] if held else 0}",
             "--trackio.enable=false", "--trackio.push_to_hub=false", "--save_checkpoint_to_hub=false"]
    if changes:
        found += ["--dataset.image_transforms.enable=true", f"--dataset.image_transforms.max_num_transforms={len(changes)}", f"--dataset.image_transforms.tfs={json.dumps(changes)}"]
    return found


def follow(run, event):
    """Adds one event to what is known about a run. A run that was continued from a checkpoint forgets what came after it."""
    kind, step = event["kind"], event.get("step", 0)
    if kind == "start":
        for name in ("train", "check"):
            run[name] = [point for point in run[name] if point[0] <= step]
        run["checkpoints"] = [one for one in run["checkpoints"] if one["step"] <= step]
        run["starts"].append(step)
        run |= {"state": "running", "step": step, "versions": event.get("versions"), "pid": event.get("pid"), "began": event["at"], "problem": None}
    elif kind == "loss":
        run["train"].append([step, event["error"]])
        run["speeds"] = [*run["speeds"], event["seconds"]][-20:]
        run |= {"step": step, "loss": event["loss"]} | {name: max(run[name] or 0, event[name]) for name in ("memory", "reserved", "heat") if name in event}
    elif kind == "check":
        run["check"].append([step, event["error"]])
        run["check_seconds"] = event["seconds"]
    elif kind == "checkpoint":
        run["checkpoints"].append({"step": step, "bytes": event["bytes"], "at": event["at"]})
        run |= {"step": step, "save_seconds": event["seconds"]}
    elif kind == "end":
        run |= {"state": event["state"], "problem": {"code": event["code"], "details": event["details"]} if "code" in event else None}
    if run["began"] and "at" in event and kind != "start":
        run["worked"] = run["before"] + max(0, (datetime.fromisoformat(event["at"]) - datetime.fromisoformat(run["began"])).total_seconds())
    if kind == "end":
        run |= {"before": run["worked"], "began": None}
    elif kind == "start":
        run["before"] = run["worked"]             # the program may have died without an end
    return run


def nothing():
    return {"state": "stopped", "step": 0, "train": [], "check": [], "checkpoints": [], "starts": [], "speeds": [], "versions": None, "pid": None, "began": None, "before": 0, "worked": 0, "problem": None,
            "loss": None, "memory": None, "reserved": None, "heat": None, "check_seconds": None, "save_seconds": None}


def read(file):
    """All events of a run. The last line may be half written."""
    run = nothing()
    for line in file.read_text(encoding="utf-8").splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        follow(run, event)
    return run


def measured(run):
    """What a probe found out: seconds for a step, a check and a checkpoint, and the memory."""
    steady = run["speeds"][1:]
    return {"step": round(sum(steady) / len(steady), 4), "check": run["check_seconds"] or 0, "save": run["save_seconds"], "memory": run["memory"], "reserved": run["reserved"], "bytes": run["checkpoints"][-1]["bytes"]}


def remaining(settings, step, seconds, held):
    """Seconds until the end with the measured pace. seconds: {step, check, save}."""
    every, steps = pace(settings["steps"], settings["save"]), settings["steps"]
    ahead = lambda each: steps // each - step // each
    saves = ahead(every["save"]) + (steps % every["save"] > 0 and step < steps)
    return round((steps - step) * seconds["step"] + (ahead(every["check"]) * seconds["check"] if held else 0) + saves * seconds["save"])


def same_order(asked, config):
    """Whether the settings that LeRobot has written next to a model are the ones that were asked for."""
    policy, rate = config["policy"], asked["rate"]
    return (policy["type"], config["steps"], config["batch_size"], config["seed"]) == (asked["model"], asked["steps"], asked["batch"], asked["seed"]) and math.isclose(policy["optimizer_lr"], rate)
