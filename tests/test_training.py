"""Training: what is ordered, that it is the same as `lerobot-train` by hand, and that a run survives a stop, a crash and a missing internet connection."""
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

os.environ |= {"SMALL_MODEL": "1", "OMP_NUM_THREADS": "4"}      # several trainings run side by side
from bench import SMALL, make_dataset
from studio import data_process, orders, recipes, trainer
from studio.storage import SETTINGS, file_hash, read_json, write_json
from test_data import files_of

SETTING = orders.START | {"dataset": "datasets/1.1", "steps": 8, "batch": 1}
AUGMENTATION = recipes.AUGMENTATION | {"on": True}
SLOW = threading.Semaphore(3)            # each training is a process with PyTorch
LEROBOT = "import sys; from lerobot.scripts.lerobot_train import main; main()"


class OrdersTest(unittest.TestCase):
    def test_the_first_settings_are_the_ones_of_version_1(self):
        words = orders.arguments(SETTINGS["training"] | {"dataset": "datasets/1.0"}, "run-2", 0.0, recipes.AUGMENTATION)
        for word in ("--policy.type=act", "--steps=10000", "--batch_size=8", "--save_freq=2500", "--log_freq=100", "--seed=1000", "--num_workers=2", "--policy.optimizer_lr=1e-05", "--policy.optimizer_lr_backbone=1e-05"):
            self.assertIn(word, words)
        self.assertFalse(any("image_transforms" in word for word in words))
        self.assertIn("--num_workers=4", orders.arguments(SETTINGS["training"] | {"dataset": "datasets/1.0"}, "run-2", 0.0, AUGMENTATION), "changed pictures take longer to prepare")

    def test_nothing_is_ever_sent(self):
        for model in orders.MODELS:
            words = orders.arguments(SETTING | {"model": model}, "run-2", 0.1, AUGMENTATION)
            for word in ("--policy.push_to_hub=false", "--trackio.enable=false", "--trackio.push_to_hub=false", "--save_checkpoint_to_hub=false"):
                self.assertIn(word, words, model)

    def test_the_part_for_the_check_gives_exactly_the_chosen_episodes(self):
        import math
        for training_part, validation in ((27, 3), (1, 1), (45, 5), (99, 1), (7, 3), (200, 40)):
            part = orders.held_back([("a", False)] * training_part + [("a", True)] * validation)
            self.assertEqual(math.ceil((training_part + validation) * part), validation)
        self.assertEqual(orders.held_back([("a", False)] * 5), 0.0)

    def test_two_tasks_need_the_same_share(self):
        even = [("a", False)] * 9 + [("b", False)] * 18 + [("a", True)] + [("b", True)] * 2
        self.assertAlmostEqual(orders.held_back(even), 0.075, delta=0.026)
        self.assertIsNone(orders.held_back([("a", False)] * 9 + [("b", False)] * 9 + [("a", True)] * 3))

    def test_every_checkpoint_is_checked(self):
        for steps in (500, 1000, 2500, 10000, 33000, 100000):
            every = orders.pace(steps)
            self.assertEqual(every["save"] % every["check"], 0)
            self.assertLessEqual(every["save"], 2500)
            self.assertGreaterEqual(steps // every["log"], 50)
        self.assertEqual(orders.pace(10000), {"log": 100, "check": 1250, "save": 2500})
        self.assertEqual([orders.pace(20000, save)["save"] for save in (500, 5000, 30000)], [500, 5000, 20000], "chosen by the person")
        self.assertEqual(orders.pace(20000, 5000)["check"], 2500)

    def test_settings_stay_inside_their_limits(self):
        self.assertEqual(orders.clean(orders.START | {"batch": 1000, "seed": -5, "steps": 7}), orders.START | {"batch": 64, "seed": 0, "steps": 500})
        self.assertEqual([orders.clean(orders.START | {"save": save})["save"] for save in (0, 20, 3000)], [0, 500, 3000])
        for wrong in ({"rate": 0.5}, {"model": "gpt"}, {"steps": "many"}):
            with self.assertRaises(ValueError):
                orders.clean(SETTING | wrong)

    def test_what_is_left(self):
        pace = {"step": 0.5, "check": 40.0, "save": 1.0}
        self.assertEqual(orders.remaining(orders.START, 0, pace, 0.1), 5000 + 8 * 40 + 4)
        self.assertEqual(orders.remaining(orders.START, 0, pace, 0.0), 5000 + 4)
        self.assertEqual(orders.remaining(orders.START, 9999, pace, 0.1), round(0.5 + 40 + 1))
        self.assertEqual(orders.remaining(orders.START, 10000, pace, 0.1), 0)

    def test_a_continued_run_forgets_what_came_after_its_checkpoint(self):
        run, at = orders.nothing(), "2026-12-28T10:00:{:02}".format
        loss = lambda step, second: {"kind": "loss", "at": at(second), "step": step, "error": 1 / step, "loss": 2 / step, "seconds": 0.3, "memory": 3.0}
        for event in ({"kind": "start", "at": at(0), "step": 0, "pid": 1}, loss(10, 5), {"kind": "checkpoint", "at": at(6), "step": 10, "bytes": 5, "seconds": 0.1}, loss(20, 9)):
            orders.follow(run, event)
        self.assertEqual((run["state"], run["step"], run["worked"]), ("running", 20, 9))
        for event in ({"kind": "start", "at": at(30), "step": 10, "pid": 2}, loss(20, 34), {"kind": "end", "at": at(35), "state": "finished", "step": 20}):
            orders.follow(run, event)
        self.assertEqual([step for step, _ in run["train"]], [10, 20])
        self.assertEqual((run["starts"], run["worked"], run["state"]), ([0, 10], 14, "finished"), "a pause is not counted")

    def test_half_a_line_at_the_end(self):
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "events.jsonl"
            file.write_text(json.dumps({"kind": "start", "at": "2026-12-28T10:00:00", "step": 0, "pid": 1}) + '\n{"kind": "lo', encoding="utf-8")
            self.assertEqual(orders.read(file)["state"], "running")


class ReasonTest(unittest.TestCase):
    def test_causes_get_their_own_words(self):
        import torch
        for error, code in ((torch.OutOfMemoryError("CUDA out of memory. Tried to allocate"), "card_memory"), (trainer.Broken("nan"), "loss_broken"), (OSError(28, "No space left on device"), "training_disk_full"),
                            (RuntimeError("Error while serializing: I/O error: There is not enough space on the disk. (os error 112)"), "training_disk_full"), (MemoryError(), "memory"),
                            (OSError(22, "The paging file is too small for this operation to complete", None, 1455), "memory"), (KeyError("x"), "training_failed")):
            self.assertEqual(trainer.reason(error), code, repr(error))

    def test_an_error_that_is_not_a_number_ends_the_run(self):
        with tempfile.TemporaryDirectory() as folder:
            one = trainer.Training(Path(folder), None, trainer.Card())
            with self.assertRaises(trainer.Broken):
                one.log_dict({"loss": float("nan"), "l1_loss": float("nan"), "step_s": 0.3, "gpu_mem_gb": 1}, 100)


class TrainerTest(unittest.TestCase):
    """The real trainer with LeRobot and a tiny model on the processor, on a small dataset with one episode for the check."""

    lock, temporary = threading.Lock(), None

    def setUp(self):
        with TrainerTest.lock:
            if TrainerTest.temporary is None:
                TrainerTest.temporary = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
                folder = TrainerTest.folder = Path(TrainerTest.temporary.name)
                make_dataset(folder / "1.0/lerobot")
                plan = [{"folder": str(folder / "1.0"), "episode": i, "start": 0, "end": 75 * i, "task": "a", "validation": i == 1, "files": files_of(folder / "1.0")} for i in range(2)]
                data_process.build({"target": str(folder / "1.1"), "plan": plan, "robot": "so_follower"}, lambda part: None)
        SLOW.acquire()
        self.addCleanup(SLOW.release)

    def order(self, name, steps=8, augmentation=recipes.AUGMENTATION, **more):
        """The folder of a run. It is checked and saved after every fourth step."""
        place = self.folder / name
        place.mkdir()
        words = orders.arguments(SETTING | {"steps": steps}, "same", orders.held_back([("a", False), ("a", True)]), augmentation)
        words = [word.replace("{dataset}", (self.folder / "1.1/lerobot").as_posix()) for word in words if not word.startswith(("--log_freq", "--save_freq", "--eval_steps"))] + ["--log_freq=1", "--save_freq=4", "--eval_steps=4", *SMALL]
        write_json(place / "order.json", {"arguments": words, "weights": "weights", "cache": str(self.folder / f"c-{name}")} | more)
        return place

    def start(self, place, environment=None):
        process = subprocess.Popen([sys.executable, trainer.__file__, str(place), "--program"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8", env=os.environ | (environment or {}))
        self.addCleanup(process.stdout.close)
        self.addCleanup(process.stdin.close)
        self.addCleanup(process.kill)
        return process

    def follow(self, process, until=lambda event: False):
        """All events up to the wanted one, or to the end."""
        seen = []
        for line in process.stdout:
            event = json.loads(line)
            if event["kind"] != "live":
                seen.append(event)
            if until(event):
                return seen
        process.wait(30)
        return seen

    @staticmethod
    def numbers(place):
        run = orders.read(place / "events.jsonl")
        return run, run["train"], run["check"]

    def test_a_stop_changes_nothing_in_the_result(self):
        """Stopped after step 2 and continued, the run has the same errors and the same weights as one without a stop."""
        whole, parts = self.order("whole"), self.order("parts")
        at_once, first = self.start(whole), self.start(parts)
        self.follow(first, lambda event: event["kind"] == "loss" and event["step"] == 2)
        first.stdin.write("stop\n")
        first.stdin.flush()
        self.assertEqual(self.follow(first)[-1]["state"], "stopped")
        stopped = orders.read(parts / "events.jsonl")
        self.assertIn(stopped["checkpoints"][-1]["step"], range(2, 8))
        self.assertEqual(self.follow(self.start(parts))[-1]["state"], "finished")
        self.assertEqual(self.follow(at_once)[-1]["state"], "finished")
        (one, train, check), (two, train_too, check_too) = self.numbers(whole), self.numbers(parts)
        self.assertEqual((len(train), [step for step, _ in check]), (8, [4, 8]))
        self.assertEqual((train, check), (train_too, check_too))
        self.assertEqual(two["starts"], [0, stopped["checkpoints"][-1]["step"]])
        weights = [file_hash(place / "training/checkpoints/000008/pretrained_model/model.safetensors") for place in (whole, parts)]
        self.assertEqual(*weights)

    def test_the_same_as_by_hand(self):
        """`lerobot-train` with the same words writes the same settings and the same weights."""
        ours, hand = self.order("ours", 4, AUGMENTATION), self.order("hand", 4, AUGMENTATION)
        process = self.start(ours)
        words = [word.replace("{folder}", str(hand)) for word in read_json(hand / "order.json")["arguments"]]
        cache = self.folder / "h"
        cache.mkdir()
        environment = os.environ | {"HF_HUB_OFFLINE": "1", "HF_DATASETS_OFFLINE": "1", "HF_HOME": "."}
        done = subprocess.run([sys.executable, "-c", LEROBOT, *words], cwd=cache, env=environment, capture_output=True, text=True, encoding="utf-8", errors="replace")
        self.assertTrue(done.returncode == 0 or "symlink" in done.stderr, done.stderr[-2000:])      # without special rights Windows stops it after the checkpoint
        self.assertEqual(self.follow(process)[-1]["state"], "finished")
        model = "training/checkpoints/000004/pretrained_model"
        mine, theirs = (read_json(place / model / "train_config.json") for place in (ours, hand))
        self.assertEqual((mine.pop("output_dir"), theirs.pop("output_dir")), (str(ours / "training"), str(hand / "training")))
        self.assertEqual(mine, theirs)
        self.assertTrue(mine["dataset"]["image_transforms"]["enable"])
        self.assertEqual(file_hash(ours / model / "model.safetensors"), file_hash(hand / model / "model.safetensors"))

    def test_after_a_crash_it_goes_on_from_the_last_whole_checkpoint(self):
        place = self.order("crash", 500)
        process = self.start(place)
        self.follow(process, lambda event: event["kind"] == "loss" and event["step"] == 5)
        process.kill()
        process.wait()
        half = place / "training/checkpoints/000099"
        (half / "pretrained_model").mkdir(parents=True)                  # a checkpoint that was being written has no mark
        self.assertEqual(max(trainer.checkpoints(place)), 4)
        again = self.start(place)
        seen = self.follow(again, lambda event: event["kind"] == "loss")
        self.assertEqual((seen[0]["step"], seen[-1]["step"]), (4, 5))
        again.stdin.close()                                              # the program died: the trainer saves and leaves by itself
        seen = self.follow(again)
        self.assertEqual((seen[-1]["kind"], seen[-1]["state"]), ("end", "stopped"))
        self.assertEqual(seen[-2]["kind"], "checkpoint")
        self.assertIn(seen[-2]["step"], trainer.checkpoints(place))

    def test_nobody_is_called_on_the_internet(self):
        """Everything that wants to go outside would come to this listener."""
        listener, calls = socket.create_server(("127.0.0.1", 0)), []

        def count():
            try:
                while True:
                    connection, _ = listener.accept()
                    calls.append(connection.recv(200))
                    connection.close()
            except OSError:
                pass
        threading.Thread(target=count, daemon=True).start()
        self.addCleanup(listener.close)
        address = f"http://127.0.0.1:{listener.getsockname()[1]}"
        proxies = {name: address for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy")} | {"NO_PROXY": "", "no_proxy": ""}
        self.assertEqual(self.follow(self.start(self.order("quiet", 4), proxies))[-1]["state"], "finished")
        self.assertEqual(calls, [])
        text = (self.folder / "quiet/train.log").read_text(encoding="utf-8")
        self.assertIn("End of training", text)

    def test_a_stop_before_the_first_step(self):
        process = self.start(self.order("early"))
        process.stdin.write("stop\n")
        process.stdin.flush()
        began = time.monotonic()
        seen = self.follow(process)
        self.assertEqual((seen[-1]["state"], seen[-1]["step"]), ("stopped", 0))
        self.assertLess(time.monotonic() - began, 60)

    def test_an_error_is_explained(self):
        place = self.order("wrong")
        order = read_json(place / "order.json")
        order["arguments"].append("--batch_size=-1")
        write_json(place / "order.json", order)
        last = self.follow(self.start(place))[-1]
        self.assertEqual((last["state"], last["code"]), ("failed", "training_failed"))
        self.assertIn("batch_size", last["details"])
