"""Trains a model with `lerobot-train`. It needs nothing else of the program, so the same file works on another computer.

Usage: python trainer.py FOLDER [--program]
FOLDER/order.json says what to train. Everything that happens is added to FOLDER/events.jsonl, the text of LeRobot goes to FOLDER/train.log.
Started again, it goes on from the last whole checkpoint. Enter means: save a checkpoint and stop.
--program: reports go to the standard output as JSON lines, and anything on the standard input or its end means "stop".
"""
import ctypes
import hashlib
import json
import math
import os
import re
import sys
import threading
import time
import traceback
import zipfile
from collections import deque
from datetime import datetime
from pathlib import Path

ORDER, EVENTS, DONE, TRAINING = "order.json", "events.jsonl", "done.json", "training"
GB = 1024 ** 3
# Python looks for modules next to this file first, and "datasets" there would hide the library of the same name.
sys.path[:] = [place for place in sys.path if Path(place or ".").resolve() != Path(__file__).resolve().parent]


class Stop(Exception):
    """The checkpoint is saved, training can end here."""


class Broken(Exception):
    """The error is not a number any more, more steps cannot repair it."""


def read(file):
    return json.loads(Path(file).read_text(encoding="utf-8"))


def digest(file):
    with open(file, "rb") as opened:
        return hashlib.file_digest(opened, "sha256").hexdigest()


def checkpoints(folder):
    """Whole checkpoints: {step: folder}. The mark is written last, so a half one has none."""
    return {read(mark)["step"]: mark.parent for mark in sorted(Path(folder, TRAINING, "checkpoints").glob(f"*/{DONE}"))}


class Card:
    """What the driver says about the graphics card."""

    def __init__(self):
        try:
            import pynvml
            pynvml.nvmlInit()
            self._nvml, self._card = pynvml, pynvml.nvmlDeviceGetHandleByIndex(0)
        except Exception:                 # no card of NVIDIA or no driver
            self._nvml = None

    def look(self):
        if not self._nvml:
            return None
        try:
            memory, name = self._nvml.nvmlDeviceGetMemoryInfo(self._card), self._nvml.nvmlDeviceGetName(self._card)
            heat = self._nvml.nvmlDeviceGetTemperature(self._card, self._nvml.NVML_TEMPERATURE_GPU)
        except self._nvml.NVMLError:
            return None
        try:
            slows = self._nvml.nvmlDeviceGetTemperatureThreshold(self._card, self._nvml.NVML_TEMPERATURE_THRESHOLD_SLOWDOWN)
        except self._nvml.NVMLError:
            slows = None
        return {"name": name, "used": round(memory.used / GB, 2), "total": round(memory.total / GB, 2), "heat": heat, "slows": slows}


class Reports:
    """The events of a run. The program and a person read the same ones."""

    def __init__(self, folder, for_program):
        self._file, self._out, self._for_program = open(folder / EVENTS, "a", encoding="utf-8", newline="\n"), os.fdopen(os.dup(1), "w", encoding="utf-8"), for_program
        self._lock = threading.Lock()

    def tell(self, kind, **content):
        """Passing news, only for who looks now."""
        with self._lock:
            try:
                if self._for_program:
                    print(json.dumps({"kind": kind, **content}), file=self._out, flush=True)
                elif kind != "live":
                    print(f"{datetime.now():%H:%M:%S}  {kind}  " + "  ".join(f"{name}: {value}" for name, value in content.items() if name != "at"), file=self._out, flush=True)
            except OSError:
                pass                      # the program is closed, training is about to stop

    def keep(self, kind, **content):
        content = {"at": datetime.now().isoformat(timespec="seconds"), **content}
        with self._lock:
            self._file.write(json.dumps({"kind": kind, **content}) + "\n")
            self._file.flush()
        self.tell(kind, **content)


class Training:
    """Stands between LeRobot and the run. LeRobot asks after every step whether to save, and gives its numbers to a logger. Nothing in its calculations is touched."""

    def __init__(self, folder, reports, card):
        self.folder, self.reports, self.card = folder, reports, card
        self.stopping, self.step, self.steps, self.phase = False, 0, 0, "starting"
        self._began = self._told = self._last = 0.0
        self._paused, self._times = True, deque(maxlen=100)
        self._every_check = 0

    # Called by LeRobot

    def logger(self, config):
        self._every_check = config.eval_steps
        return self

    def should_save(self, step, every, total):
        now = time.perf_counter()
        if not self._paused:
            self._times.append(now - self._last)
        self.step, self.steps, self._last, self._paused = step, total, now, False
        saves = self.stopping or self._should_save(step, every, total)
        checks = self._every_check > 0 and step % self._every_check == 0
        self.phase, self._began = "checking" if checks else "saving" if saves else "training", now
        if saves or checks or now - self._told > 0.5:
            self.news()
        return saves

    def log_dict(self, numbers, step=None, mode="train", custom_step_key=None):
        import torch
        self._paused = True                      # writing it is not a part of a step
        if mode == "eval":
            self.reports.keep("check", step=step, error=round(numbers["eval_loss"], 5), seconds=round(time.perf_counter() - self._began, 2))
            self.phase, self._began = "training", time.perf_counter()
            return
        # In training ACT adds a term of its variational part to the loss, in the check it does not. The mean error of the actions is in both.
        found = {"step": step, "error": round(numbers.get("l1_loss", numbers["loss"]), 5), "loss": round(numbers["loss"], 5), "seconds": round(numbers["step_s"], 4)}
        if torch.cuda.is_available():
            found |= {"memory": round(numbers["gpu_mem_gb"], 2), "reserved": round(torch.cuda.max_memory_reserved() / GB, 2)}
        if not math.isfinite(numbers["loss"]):
            raise Broken(f"loss {numbers['loss']} at step {step}")
        self.reports.keep("loss", **found, **({"heat": card["heat"]} if (card := self.card.look()) else {}))

    def log_policy(self, checkpoint):
        pass

    def finish(self):
        pass

    def saved(self, checkpoint):
        """Takes the place of the link "last": Windows does not let a usual user make one, and LeRobot fails there."""
        checkpoint, size = Path(checkpoint), sum(file.stat().st_size for file in Path(checkpoint).rglob("*") if file.is_file())
        part = checkpoint / f"{DONE}.part"
        part.write_text(json.dumps({"step": self.step, "bytes": size}), encoding="utf-8")
        os.replace(part, checkpoint / DONE)
        self.reports.keep("checkpoint", step=self.step, bytes=size, seconds=round(time.perf_counter() - self._began, 2))
        self.phase, self._paused = "training", True
        if self.stopping and self.step < self.steps:
            raise Stop

    # Around it

    def news(self):
        self._told = time.perf_counter()
        self.reports.tell("live", step=self.step, phase=self.phase, stopping=self.stopping, seconds=round(sum(self._times) / len(self._times), 4) if len(self._times) > 5 else None, card=self.card.look())

    def watch(self):
        """The start and a check take long without a step, and the card still has a temperature."""
        while True:
            time.sleep(1.0)
            if self.stopping and self.phase == "starting":      # not one step is done, so there is nothing to save
                self.reports.keep("end", state="stopped", step=self.step)
                os._exit(0)
            if time.perf_counter() - self._told > 1.0:
                self.news()

    def listen(self, for_program):
        """Waits for the word to stop. On Windows it only peeps: a thread that waits inside a pipe blocks every new process that inherits it."""
        if os.name != "nt":
            for _ in sys.stdin:
                self.stopping = True
            return
        import msvcrt
        while not self.stopping:
            time.sleep(0.2)
            if for_program:
                waiting = ctypes.c_ulong()
                there = ctypes.windll.kernel32.PeekNamedPipe(ctypes.c_void_p(msvcrt.get_osfhandle(0)), None, 0, None, ctypes.byref(waiting), None)
                self.stopping = not there or waiting.value > 0          # the other end is closed, or it has sent something
            elif msvcrt.kbhit():
                self.stopping = msvcrt.getwch() == "\r"

    def run(self, arguments):
        from lerobot.scripts import lerobot_train
        self._should_save = lerobot_train.should_save_checkpoint
        lerobot_train.should_save_checkpoint, lerobot_train.update_last_checkpoint, lerobot_train.make_trackio_logger = self.should_save, self.saved, self.logger
        lerobot_train.inside_slurm = lambda: True        # no moving bar of progress in the log
        sys.argv = ["lerobot-train", *arguments]
        lerobot_train.main()


def versions():
    from importlib.metadata import version

    import torch
    return {"python": sys.version.split()[0], "lerobot": version("lerobot"), "torch": torch.__version__, "device": torch.cuda.get_device_name(0) if torch.cuda.is_available() else "cpu"}


def reason(error):
    """Code of a text for the person."""
    chain = [error]
    while following := chain[-1].__cause__ or chain[-1].__context__:
        chain.append(following)
    text = " ".join(f"{type(one).__name__}: {one}" for one in chain)
    if isinstance(error, Broken):
        return "loss_broken"
    if "OutOfMemoryError" in text or "CUDA out of memory" in text:
        return "card_memory"
    if re.search(r"os error 112|No space left|\[Errno 28\]|not enough space on the disk", text):
        return "training_disk_full"
    if "MemoryError" in text or "1455" in text or "not enough memory" in text:
        return "memory"
    return "training_failed"


def pack_result(folder, order, state):
    """What goes back to the first computer: the events and the models. What is needed only for going on stays here."""
    files = {EVENTS: folder / EVENTS}
    for step, place in checkpoints(folder).items():
        files |= {f"{TRAINING}/checkpoints/{place.name}/{file.relative_to(place).as_posix()}": file for file in sorted(place.glob("pretrained_model/*")) + [place / DONE]}
    about = {"run": order["run"], "mark": order["mark"], "state": state, "files": {name: digest(file) for name, file in files.items()}}
    part, target = folder / "result.zip.part", folder / "result.zip"
    with zipfile.ZipFile(part, "w", zipfile.ZIP_STORED) as archive:
        archive.writestr("result.json", json.dumps(about))
        for name, file in files.items():
            archive.write(file, name)
    os.replace(part, target)
    return target


def main(folder, for_program):
    folder = Path(folder).resolve()
    order, reports = read(folder / ORDER), Reports(folder, for_program)
    # Everything that LeRobot and its libraries print.
    log = open(folder / "train.log", "a", encoding="utf-8", errors="replace", buffering=1)
    os.dup2(log.fileno(), 1)
    os.dup2(log.fileno(), 2)
    sys.stdout = sys.stderr = log
    if os.name == "nt":
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | 0x00000001)      # the laptop does not fall asleep until this process ends
    cache = Path(order.get("cache") or folder / "cache")
    cache.mkdir(parents=True, exist_ok=True)
    arguments = [part.replace("{folder}", str(folder)) for part in order["arguments"]]
    weights = folder / order["weights"]
    os.chdir(cache)                              # the place of the cache is relative, because its full path would make the file names longer than Windows allows
    os.environ |= {"HF_HOME": ".", "HF_HUB_DISABLE_TELEMETRY": "1", "TORCH_HOME": str(weights)}
    if not order.get("downloads"):
        os.environ |= {"HF_HUB_OFFLINE": "1", "HF_DATASETS_OFFLINE": "1"}
    training = Training(folder, reports, Card())
    state, content = "failed", {}
    try:
        for name, expected in order.get("files", {}).items():
            if digest(folder / name) != expected:
                raise OSError(f"{name} was damaged on the way")
        ready = checkpoints(folder)
        if ready:
            training.step = step = max(ready)
            arguments = [f"--config_path={ready[step] / 'pretrained_model/train_config.json'}", "--resume=true", *(part for part in arguments if part.startswith(("--dataset.root=", "--output_dir=")))]
        reports.keep("start", step=max(ready, default=0), pid=os.getpid(), versions=versions())
        for work, arguments_of in ((training.watch, ()), (training.listen, (for_program,))):
            threading.Thread(target=work, args=arguments_of, daemon=True).start()
        training.run(arguments)
        state = "finished"
    except Stop:
        state = "stopped"
    except BaseException as error:
        traceback.print_exc()
        content = {"code": reason(error), "details": f"{type(error).__name__}: {error}"[-1500:]}
    reports.keep("end", state=state, step=training.step, **content)
    if "mark" in order and state != "failed":
        reports.tell("result", file=str(pack_result(folder, order, state)))
    log.flush()
    os._exit(0 if state != "failed" else 1)      # the processes that read pictures are not waited for


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).parent, "--program" in sys.argv)
