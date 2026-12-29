"""A training through the whole program: probe, start, stop, continue, model, package and its result. And what happens when something breaks on the way."""
import asyncio
import json
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace

import psutil

import test_training                   # switches the tiny model on for every process started from here
from bench import SMALL, make_project
from studio import orders, recipes, training
from studio.safety import Refused
from studio.storage import Storage, file_hash, read_json, write_json
from test_program import FEW, Running

SLOW = test_training.SLOW


def events_of(folder):
    return [json.loads(line) for line in (folder / "events.jsonl").read_text(encoding="utf-8").splitlines() if line]


class RunsTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        for gate in (SLOW, FEW):
            gate.acquire()
            self.addCleanup(gate.release)
        temporary = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        make_project(self.folder / "data")

    async def version(self, p):
        """Version 1.1: one episode for training and a short one for the check."""
        await p.until(lambda: len(p.program.get("records", {})) >= 5, 40)
        self.assertIsNone(await p.do("data"))
        await p.until(lambda: p.data.get("draft") and "datasets/1.0" in p.data["looked"], 40)
        self.assertIsNone(await p.do("draft", episodes=[[1, {"validation": True, "end": 60}]]))
        self.assertEqual(await p.do("dataset_save", seconds=80), {"id": "datasets/1.1"})

    async def test_a_probe(self):
        async with Running(self.folder) as p:
            await self.opened(p)
            await self.version(p)
            self.assertIsNone(await p.do("train_set", settings={"dataset": "datasets/1.1", "steps": 24, "batch": 1}))
            await p.until(lambda: p.training["settings"]["steps"] == 24)
            forecast = p.training["forecast"]
            self.assertEqual((forecast["frames"], forecast["validation"], forecast["split"], forecast["probe"], forecast["seconds"]), (90, 1, True, None, None))
            self.assertAlmostEqual(forecast["epochs"], 24 / 90)

            self.assertIsNone(await p.do("train_probe"))
            self.assertEqual(await p.do("train_start"), {"refused": "training_runs"})
            await p.until(lambda: p.training["forecast"]["probe"], 80)
            measured = p.training["forecast"]
            self.assertGreater(measured["probe"]["step"], 0)
            self.assertGreater(measured["probe"]["check"], 0)
            self.assertGreater(measured["seconds"], 24 * measured["probe"]["step"])
            self.assertIn("probe_finished", p.codes())
            self.assertFalse(list(Path(p.program["folder"], "runs").iterdir()))

    async def test_from_a_run_to_a_model(self):
        async with Running(self.folder) as p:
            data = Path((await self.opened(p))["folder"])
            await self.version(p)
            self.assertIsNone(await p.do("train_set", settings={"dataset": "datasets/1.1", "steps": 8, "batch": 2}))
            self.assertEqual(await p.do("train_start"), {"id": "runs/run-1"})
            await p.until(lambda: p.training["runs"]["runs/run-1"]["step"] >= 1, 60)
            self.assertEqual(p.trainer["running"], "runs/run-1")
            for refused in ({"command": "run_delete", "run": "runs/run-1"}, {"command": "train_continue", "run": "runs/run-1"}, {"command": "train_probe"}):
                command = refused.pop("command")
                self.assertEqual(await p.do(command, **refused), {"refused": "training_runs"}, command)
            self.assertIsNone(await p.do("train_stop"))
            await p.until(lambda: p.trainer["running"] is None, 40)
            run = p.training["runs"]["runs/run-1"]
            self.assertEqual(run["state"], "stopped")
            stopped = run["checkpoints"][-1]["step"]
            self.assertLess(stopped, 8)
            self.assertIn("training_stopped", p.codes())

            self.assertIsNone(await p.do("train_continue", run="runs/run-1"))
            await p.until(lambda: p.trainer["running"] is None and p.training["runs"]["runs/run-1"]["state"] == "finished", 100)
            run, info = p.training["runs"]["runs/run-1"], p.program["records"]["runs/run-1"]
            self.assertEqual((run["step"], run["starts"], run["problem"]), (8, [0, stopped], None))
            self.assertEqual([step for step, _ in run["check"]], [4, 8])
            self.assertEqual((info["made_from"], info["settings"]["steps"], info["settings"]["batch"]), (["datasets/1.1"], 8, 2))
            self.assertIn("commit", info["code"])
            self.assertEqual({"training_started", "training_continued", "training_finished"} - set(p.codes()), set())

            self.assertEqual(await p.do("model_save", run="runs/run-1", step=7), {"refused": "bad_command"})
            self.assertEqual(await p.do("model_save", run="runs/run-1", step=4), {"id": "models/model-2"})
            model = p.program["records"]["models/model-2"]
            self.assertEqual(model["made_from"], ["runs/run-1", "datasets/1.1", "calibrations/2026-12-18"])
            self.assertEqual((model["facts"]["steps"], model["facts"]["check"]), (4, round(dict(map(tuple, run["check"]))[4], 4)))
            here, there = data / "models/model-2/pretrained_model", data / "runs/run-1/training/checkpoints/000004/pretrained_model"
            self.assertEqual({file.name: file_hash(file) for file in here.iterdir()}, {file.name: file_hash(file) for file in there.iterdir()})
            self.assertEqual(await p.do("model_save", run="runs/run-1", step=4), {"refused": "model_known"})
            self.assertEqual(await p.do("run_delete", run="runs/run-1"), {"refused": "record_used", "params": {"record": ["models/model-2"]}})
            self.assertEqual((await p.do("record_delete", record="datasets/1.1"))["refused"], "record_used")
            self.assertFalse(list((data / "work").glob("model-*")))

    async def opened(self, p):
        await p.until(lambda: p.program.get("folder") and p.training)
        return p.program

    async def test_the_program_is_closed_during_a_training(self):
        """The trainer saves a checkpoint by itself. The next start shows where it is and goes on."""
        async with Running(self.folder) as p:
            await self.version(p)
            self.assertIsNone(await p.do("train_set", settings={"dataset": "datasets/1.1", "steps": 60, "batch": 1}))
            self.assertEqual(await p.do("train_start"), {"id": "runs/run-1"})
            await p.until(lambda: p.training["runs"]["runs/run-1"]["step"] >= 1, 60)
            pid, data = p.training["runs"]["runs/run-1"]["pid"], Path(p.program["folder"])
        async with Running(self.folder) as p:                                 # the first one was killed
            await p.until(lambda: p.training and p.training["runs"]["runs/run-1"]["state"] == "stopped", 60)
            await p.until(lambda: not psutil.pid_exists(pid))
            step = p.training["runs"]["runs/run-1"]["checkpoints"][-1]["step"]
            self.assertIsNone(await p.do("train_continue", run="runs/run-1"))
            await p.until(lambda: p.training["runs"]["runs/run-1"]["step"] > step, 60)
            psutil.Process(p.training["runs"]["runs/run-1"]["pid"]).kill()      # now the trainer itself dies
            await p.until(lambda: p.training["runs"]["runs/run-1"]["state"] == "failed")
            run = p.training["runs"]["runs/run-1"]
            self.assertEqual((run["problem"]["code"], run["starts"]), ("training_interrupted", [0, step]))
            self.assertIn("training_failed", p.codes())
            self.assertIsNone(p.trainer["running"])
            await asyncio.sleep(1)
            self.assertIsNone(await p.do("run_delete", run="runs/run-1"))
            await p.until(lambda: "runs/run-1" not in p.program["records"])
            self.assertTrue(list((data / "trash").glob("runs-run-1-*")))

    async def test_a_package_and_its_result(self):
        """The package is unpacked in another place and started there without the program."""
        async with Running(self.folder) as p:
            data = Path((await self.opened(p))["folder"])
            await self.version(p)
            self.assertIsNone(await p.do("train_set", settings={"dataset": "datasets/1.1", "steps": 8, "batch": 1}))
            made = await p.do("package", seconds=40)
            self.assertEqual(made["id"], "runs/run-1")
            away = self.folder / "another computer"
            with zipfile.ZipFile(made["file"]) as archive:
                archive.extractall(away)
                inside = b"".join(archive.read(name) for name in archive.namelist() if name.endswith((".json", ".txt", ".py", ".jsonl")))
            for secret in (os.environ["USERNAME"], str(data), data.as_posix(), str(self.folder)):
                self.assertNotIn(json.dumps(secret)[1:-1].encode(), inside)
                self.assertNotIn(secret.encode(), inside)
            place = away / "run-1"
            self.assertIn("lerobot[training]==0.7.1", (place / "START.txt").read_text(encoding="utf-8"))
            self.assertEqual(await p.do("train_continue", run="runs/run-1"), {"refused": "bad_command"})
            result = await asyncio.to_thread(subprocess.run, [sys.executable, "train.py"], cwd=place, stdin=subprocess.DEVNULL, capture_output=True, text=True)
            self.assertIn("state: finished", result.stdout, result.stderr[-1000:])

            good = place / "result.zip"
            broken, foreign = self.folder / "broken.zip", self.folder / "foreign.zip"
            broken.write_bytes(good.read_bytes()[:-3000])
            self.copy_with(good, foreign, lambda about: about | {"mark": "0" * 16})
            for file, answer in ((self.folder / "no.zip", "result_missing"), (broken, "result_damaged"), (foreign, "result_other")):
                self.assertEqual((await p.do("result_take", file=str(file)))["refused"], answer, file.name)
            sneaky = self.folder / "sneaky.zip"
            self.copy_with(good, sneaky, lambda about: about, {"../../evil.py": b"print()"})
            self.assertEqual(await p.do("result_take", file=str(sneaky)), {"refused": "result_damaged"})
            self.assertEqual(p.training["runs"]["runs/run-1"]["starts"], [])

            self.assertEqual(await p.do("result_take", file=f'"{good}"'), {"id": "runs/run-1"})
            await p.until(lambda: p.training["runs"]["runs/run-1"]["state"] == "finished")
            self.assertEqual(p.training["runs"]["runs/run-1"]["step"], 8)
            self.assertEqual(await p.do("model_save", run="runs/run-1", step=8), {"id": "models/model-2"})
            self.assertIn("result_taken", p.codes())

    @staticmethod
    def copy_with(source, target, change, more={}):
        with zipfile.ZipFile(source) as old, zipfile.ZipFile(target, "w") as new:
            for name in old.namelist():
                new.writestr(name, json.dumps(change(json.loads(old.read(name)))) if name == "result.json" else old.read(name))
            for name, content in more.items():
                new.writestr(name, content)


class RefusalTest(unittest.TestCase):
    """What is refused before anything starts."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temporary.cleanup)
        folder = Path(temporary.name)
        storage = Storage(folder)
        storage.save(dataset="datasets/1.0")
        one = lambda number, validation, label="usual": recipes.entry("datasets/1.0", number, label) | {"validation": validation}
        write_json(folder / "info.json", {})
        records = {"datasets/1.0": {"facts": {"episodes": 4, "frames": 400}, "files": {}},
                   "datasets/1.1": {"facts": {"episodes": 4, "frames": 400, "numbers": {"frames": 300}}, "recipe": {"episodes": [one(i, i == 3) for i in range(4)], "augmentation": recipes.AUGMENTATION}, "files": {}}}
        self.program = SimpleNamespace(folder=folder, storage=storage, records=records, windows={}, launches=None, projects=SimpleNamespace(root=folder), _free=lambda: 10 ** 12, push=lambda *_: None, changed=lambda: None)
        self.training = training.Training(self.program)
        training.SMALL = SMALL
        self.addCleanup(setattr, training, "SMALL", [])

    def refusal(self, command, **message):
        with self.assertRaises(Refused) as caught:
            getattr(self.training, f"_do_{command}")(message, None)
        return caught.exception.answer["refused"]

    def test_a_full_disk(self):
        self.program._free = lambda: training.FREE - 1
        for command in ("train_start", "train_probe", "package"):
            self.assertEqual(self.refusal(command), "disk_full", command)

    def test_a_model_for_another_computer(self):
        self.program.storage.save(training=orders.START | {"dataset": "datasets/1.1", "model": "smolvla", "rate": 1e-4})
        self.assertEqual(self.refusal("train_start"), "model_elsewhere")

    def test_no_card_and_no_start_values(self):
        training.SMALL = []
        self.training._card = SimpleNamespace(look=lambda: None)
        self.assertEqual(self.refusal("train_start"), "no_card")
        self.training._card = SimpleNamespace(look=lambda: {"used": 0})
        home = Path.home
        Path.home = staticmethod(lambda: self.program.folder)
        self.addCleanup(setattr, Path, "home", home)
        self.assertEqual(self.refusal("train_start"), "no_weights")

    def test_the_forecast_counts_the_training_part(self):
        self.program.storage.save(training=orders.START | {"dataset": "datasets/1.1"})
        found = self.training.state()["forecast"]
        self.assertEqual((found["frames"], found["validation"], found["saves"]), (300, 1, 4))
        self.assertAlmostEqual(found["epochs"], 10000 * 8 / 300)
        self.program.storage.save(training=orders.START)                 # nothing chosen: the version in use
        self.assertEqual(self.training.state()["forecast"]["validation"], 0)

    def test_a_run_keeps_the_chosen_distance_of_checkpoints(self):
        folder, words = self.program.folder, lambda: read_json(folder / "runs/run-1/order.json")["arguments"]
        for kind in ("runs", "work", "trash"):
            (folder / kind).mkdir(exist_ok=True)
        self.program.storage.save(training={name: value for name, value in orders.START.items() if name != "save"} | {"dataset": "datasets/1.1"})
        self.assertEqual(self.training.state()["forecast"]["every"], 2500, "settings of an older program have no distance")
        self.training._do_train_set({"settings": {"save": 5000}}, None)
        found = self.training.state()["forecast"]
        self.assertEqual((found["every"], found["saves"]), (5000, 2))
        known = dict(self.program.records)
        id = self.training._new_run(self.training.settings)
        self.program.records |= known
        self.assertNotIn("save", self.program.records[id]["settings"])
        self.assertIn("--save_freq=5000", words())
        begun = []
        self.training._train, self.training.busy = begun.append, None
        self.program.storage.save(training=orders.START)                 # another choice for the next run
        self.training._do_train_continue({"run": id}, None)
        self.assertEqual(begun, [id])
        self.assertIn("--save_freq=5000", words())

    def test_a_mistake_nobody_expected_does_not_block_later_orders(self):
        checkpoint = self.program.folder / "checkpoint"
        (checkpoint / "pretrained_model").mkdir(parents=True)
        self.program.records["runs/run-2"] = {"settings": orders.START | {"model": "unknown"}}
        self.training.runs["runs/run-2"], self.training.busy = orders.nothing(), "model"
        with self.assertRaises(KeyError):
            asyncio.run(self.training._save_model("runs/run-2", 100, checkpoint, None))
        self.assertIsNone(self.training.busy)

    def test_numbers_of_runs_are_not_given_twice(self):
        (self.program.folder / "runs/run-2").mkdir(parents=True)
        (self.program.folder / "trash/runs-run-5-20261228").mkdir(parents=True)
        self.assertEqual(self.training._name("runs", "run"), "run-6")
