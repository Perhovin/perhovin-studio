"""Launches and trials through the whole program, with a tiny model in its own process and the virtual arm. And the rules of a trial."""
import asyncio
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import psutil

from bench import make_project
from studio import launches, task, trials
from studio.launches import Launches
from studio.safety import Refused
from studio.storage import SETTINGS
from studio.trials import Trials, count, mark_of
from test_program import FEW, Running

MODEL, TRAINED = "models/model-1", "calibrations/2026-12-18"


class WayTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        FEW.acquire()
        self.addCleanup(FEW.release)
        temporary = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        make_project(self.folder / "data", model=True)

    def running(self):
        return Running(self.folder, small=True)

    async def ready(self, p):
        """The model is loaded and the virtual arm has power."""
        await p.virtual_arm()
        await p.until(lambda: "models/model-1" in p.program["records"] and "trials/2" in p.program["records"])
        self.assertIsNone(await p.do("drive_open", models=[MODEL]))
        await p.until(lambda: MODEL in p.drive["loaded"], 40)
        self.assertIsNone(await p.do("power", on=True))

    async def to_the_start(self, p):
        self.assertIsNone(await p.do("go", pose="rest"))
        await p.until(lambda: "movement_finished" in p.codes()[-1:] and not p.live["source"])

    def model_process(self, p):
        """The process that holds the model: the one of the program with the most memory besides the arm."""
        return max(psutil.Process(p.process.pid).children(recursive=True), key=lambda one: one.memory_info().rss)

    async def test_a_launch_with_a_correction_is_kept(self):
        async with self.running() as p:
            await p.virtual_arm()
            self.assertEqual(await p.do("drive", model="models/model-7"), {"refused": "no_model"})
            await self.ready(p)
            self.assertEqual(p.drive["loaded"][MODEL]["device"], "cpu")
            await p.until(lambda: p.drive["loaded"][MODEL].get("answers"), 30)
            self.assertGreater(p.drive["loaded"][MODEL]["answers"]["usual"], 0)
            self.assertIsNone(await p.do("drive_set", settings={"every": 30, "seconds": 500, "speed": 100}))
            await p.until(lambda: p.drive["settings"] == {"speed": 100, "every": 30, "seconds": 120})
            id = (await p.do("drive", model=MODEL))["id"]
            await p.until(lambda: p.live["drive"] and p.live["drive"]["answers"] and p.live["drive"]["second"] > 2.5)
            self.assertEqual((p.live["source"], p.live["drive"]["who"], p.live["drive"]["late"]), ("model", "model", 0))
            self.assertEqual(await p.do("drive", model=MODEL), {"refused": "moving"})
            self.assertEqual(await p.do("launch_delete", launch=id), {"refused": "bad_command"}, "it is not saved yet")
            self.assertIsNone(await p.do("take_over"))
            await p.until(lambda: p.live["drive"]["who"] == "you")
            at = p.live["drive"]["second"]
            await p.until(lambda: p.live["drive"]["second"] > at + 1.6)
            self.assertIsNone(await p.do("give_back"))
            await p.until(lambda: p.live["drive"]["who"] == "model")
            self.assertIsNone(await p.do("finish"))
            await p.until(lambda: p.drive["last"] == id and id in p.program["records"])
            info = p.program["records"][id]
            self.assertEqual((info["model"], info["virtual"], info["made_from"], info["settings"]["every"]), (MODEL, True, [MODEL, TRAINED], 30))
            self.assertEqual((info["facts"]["ended"], info["facts"]["corrections"], info["facts"]["late"]), ("you", 1, 0))
            take, = (key for key in p.program["records"] if key.startswith("takes/"))
            self.assertEqual((p.program["records"][take]["made_from"], p.program["records"][take]["kept"]), ([TRAINED, id], False))
            shown = await p.do("episode", source=id)
            self.assertEqual(shown["frames"], info["facts"]["frames"])
            self.assertEqual(await p.do("launch_delete", launch=id), {"refused": "record_used", "params": {"record": [take]}})
            self.assertEqual([code for code in p.codes() if code in ("model_started", "taken_over", "given_back", "model_finished", "launch_saved")], ["model_started", "taken_over", "given_back", "model_finished", "launch_saved"])
            self.assertEqual(p.program["settings"]["tried"], [], "the virtual arm proves nothing for the real one")

    async def test_a_model_that_hangs_stops_the_arm(self):
        async with self.running() as p:
            await self.ready(p)
            await p.do("drive_set", settings={"every": 10})
            await p.do("drive", model=MODEL)
            await p.until(lambda: p.live["drive"] and p.live["drive"]["answers"])
            other = self.model_process(p)
            other.suspend()
            try:
                await p.until(lambda: p.live["stopped"], 12)
                self.assertEqual(p.live["stopped"]["code"], "model_late")
                self.assertIsNone(await p.do("stop"))
                await p.until(lambda: p.drive["last"])
                self.assertEqual(p.program["records"][p.drive["last"]]["facts"]["ended"], "model_late")
            finally:
                other.resume()
            self.assertIsNone(await p.do("resume"))
            await p.do("drive", model=MODEL)
            await p.until(lambda: p.live["drive"] and p.live["drive"]["answers"])

    async def test_a_model_that_dies_stops_the_arm(self):
        async with self.running() as p:
            await self.ready(p)
            await p.do("drive", model=MODEL)
            await p.until(lambda: p.live["drive"] and p.live["drive"]["answers"])
            self.model_process(p).kill()
            await p.until(lambda: p.live["stopped"])
            self.assertEqual(p.live["stopped"]["code"], "model_failed")
            await p.until(lambda: p.drive["problem"] and not p.drive["loaded"])
            self.assertEqual(p.drive["problem"]["code"], "model_broken")
            await p.do("resume")
            self.assertIsNone(await p.do("drive_open", models=[MODEL]), "the next try loads it again")
            await p.until(lambda: MODEL in p.drive["loaded"] and not p.drive["problem"], 40)

    async def test_after_the_death_of_the_arm_process_the_next_launch_starts(self):
        async with self.running() as p:
            await self.ready(p)
            id = (await p.do("drive", model=MODEL))["id"]
            await p.until(lambda: p.live["drive"] and p.live["drive"]["answers"])
            arm, = set(psutil.Process(p.process.pid).children()) - {self.model_process(p)}
            p.live = {}
            arm.kill()
            await p.until(lambda: not p.drive["running"], 10)
            self.assertNotIn(id, p.program["records"])
            self.assertEqual(list((self.folder / "data/work").iterdir()), [], "half a record lies in the trash")
            await p.until(lambda: p.live and not p.program["problems"])
            await self.ready(p)
            id = (await p.do("drive", model=MODEL))["id"]
            await p.until(lambda: p.live["drive"] and p.live["drive"]["answers"])
            self.assertIsNone(await p.do("finish"))
            await p.until(lambda: p.drive["last"] == id and id in p.program["records"])
            self.assertIn("trash", await p.do("launch_delete", launch=id))
            await p.until(lambda: id not in p.program["records"])

    async def test_the_first_run_on_real_motors_is_slow(self):
        """With pretended motors and cameras, everything else as with the real arm."""
        async with Running(self.folder, pretended=True, small=True) as p:
            await p.until(lambda: p.live and "trials/2" in p.program["records"] and p.live["arms"]["follower"]["state"] == "ok" and all(c["state"] == "ok" for c in p.live["cameras"].values()), 30)
            self.assertIsNone(await p.do("drive_open", models=[MODEL]))
            await p.until(lambda: MODEL in p.drive["loaded"], 40)
            self.assertIsNone(await p.do("power", on=True, ready=True))
            self.assertIsNone(await p.do("drive_set", settings={"speed": 100, "seconds": 6}))
            self.assertEqual(await p.do("trial_new", conditions=["usual"], per=1, threshold=80, models=[MODEL]), {"id": "trials/3"})
            self.assertIn((await p.do("trial_start", trial="trials/3"))["refused"], "model_new")
            self.assertIsNone(await p.do("trial_end", trial="trials/3"))
            for rate, known in ((0.5, []), (1.0, [MODEL])):
                self.assertEqual(p.drive["known"], known)
                id = (await p.do("drive", model=MODEL))["id"]
                await p.until(lambda: p.live["drive"] and p.live["drive"]["answers"])
                self.assertEqual((p.live["drive"]["rate"], p.live["drive"]["longest"]), (rate, 6 / rate))
                await p.until(lambda: p.drive["last"] == id)
                self.assertEqual((p.program["records"][id]["virtual"], p.program["records"][id]["facts"]["ended"]), (False, "longest"))
            self.assertIsNone(await p.do("power", on=False))

    async def test_a_trial_from_the_plan_to_the_result(self):
        async with self.running() as p:
            await self.ready(p)
            id = (await p.do("trial_new", conditions=["tilted", "usual"], per=1, threshold=80, models=[MODEL], settings={"seconds": 5, "speed": 100}))["id"]
            self.assertEqual(id, "trials/3")
            self.assertEqual(await p.do("trial_new", conditions=["usual"], per=1, threshold=80, models=[MODEL]), {"refused": "trial_open"})
            now = lambda: p.program["records"][id]
            for number, success in enumerate((True, False)):
                await self.to_the_start(p)
                launch = (await p.do("trial_start", trial=id))["id"]
                if number == 0:
                    await p.until(lambda: p.live["drive"] and p.live["drive"]["second"] > 1)
                    await p.do("finish")
                await p.until(lambda: len(now()["attempts"]) == number + 1)
                self.assertEqual(now()["attempts"][-1]["launch"], launch)
                self.assertEqual(await p.do("trial_start", trial=id), {"refused": "mark_first"})
                if number == 1:
                    self.assertIsNone(await p.do("trial_void", trial=id))
                    await p.until(lambda: len(now()["void"]) == 1 and len(now()["attempts"]) == 1)
                    await self.to_the_start(p)
                    self.assertIn("id", await p.do("trial_start", trial=id))
                    await p.until(lambda: len(now()["attempts"]) == 2)
                self.assertIsNone(await p.do("trial_mark", trial=id, success=success, reason=None if success else "closed"))
            await p.until(lambda: now()["state"] == "finished")
            self.assertEqual(sorted(one["condition"] for one in now()["attempts"]), ["tilted", "usual"])
            self.assertEqual(count(now()), (1, 2))
            self.assertNotIn("model_started", p.codes(), "nobody is told which model leads")
            self.assertEqual(p.codes().count("attempt_started"), 3)
            self.assertIsNone(await p.do("mark_change", trial=id, number=1, success=True))
            self.assertIsNone(await p.do("mark_change", trial="trials/2", number=3, success=True))
            await p.until(lambda: mark_of(p.program["records"]["trials/2"]["facts"]["attempts"][3])["success"] and count(now()) == (2, 2))
            self.assertEqual([m["success"] for m in now()["attempts"][1]["marks"]], [False, True])
            whole = p.program["records"][launch]
        # The program died: one record was already whole, the other one was not.
        work = self.folder / "data/work"
        for name in ("launch-whole", "launch-broken"):
            (work / name).mkdir()
            (work / name / "front.mp4").write_bytes(b"x")
        (work / "launch-whole/info.json").write_text(json.dumps(whole | {"id": "launches/whole", "files": {}}))
        async with self.running() as p:
            await p.until(lambda: p.program.get("records", {}).get(id, {}).get("state") == "finished")
            self.assertEqual(count(p.program["records"][id]), (2, 2))
            self.assertIn("launches/whole", p.program["records"])
            self.assertFalse(list(work.glob("launch-*")))
            self.assertTrue(list((self.folder / "data/trash").glob("work-launch-broken-*")))


class Program:
    """As much of the main process as launches and trials need."""

    def __init__(self, folder):
        self.folder, self.events, self.sent = Path(folder), [], []
        for kind in ("models", "trials", "launches", "takes", "work", "logs"):
            (self.folder / kind).mkdir(parents=True)
        self.settings = SETTINGS | {"project": task.describe("Tube", "tube")}
        self.storage = SimpleNamespace(settings=self.settings, records=lambda: self.records, save=lambda **values: self.settings.update(values))
        self.calibration, self.training, self.data = TRAINED, None, None
        self.live = {"arm": "real", "arms": {"follower": {"position": [0, -90, 90, 60, 0, 20]}}}
        self.records = {"datasets/1.0": {"facts": {"rest": [0, -90, 90, 60, 0, 20]}}} | {f"models/model-{n}": {"made_from": [TRAINED], "facts": {"type": "ACT"}} for n in (1, 2)}
        self.records["models/model-3"] = {"made_from": ["calibrations/new"], "facts": {"type": "ACT"}}
        self.records["models/model-4"] = {"made_from": [TRAINED], "facts": {"type": "Diffusion"}}
        self.free = 1e12
        self.launches, self.trials = Launches(self), Trials(self)
        self.launches.child, self.launches.address = SimpleNamespace(send=lambda command: None, kill=lambda: None), "pipe"
        self.launches.loaded = {"models/model-1": {}, "models/model-2": {}}
        write_json_of(self)

    def push(self, kind, content): pass
    def changed(self): pass
    def log(self, code, params=None, virtual=False): self.events.append(code)
    def _free(self): return self.free
    def start_pose(self, model=None): return self.records["datasets/1.0"]["facts"]["rest"]
    def _key(self, content): return "-".join(content)
    def _send_to_arm(self, command, answer): self.sent.append((command, answer))


def write_json_of(program):
    """The records of a trial live in files, the program reads them again after every change."""
    fixed = dict(program.records)

    def read():
        return fixed | {f"trials/{place.parent.name}": json.loads(place.read_text(encoding="utf-8")) for place in (program.folder / "trials").glob("*/info.json")}
    program.storage.records = read


class RuleTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temporary.cleanup)
        self.program = Program(temporary.name)
        self.launches, self.trials = self.program.launches, self.program.trials

    def refused(self, function, *arguments, **named):
        with self.assertRaises(Refused) as found:
            function(*arguments, **named)
        return found.exception.answer["refused"]

    def new(self, **more):
        return self.trials._do_trial_new({"conditions": ["usual", "near_wall"], "per": 3, "threshold": 80, "models": ["models/model-1", "models/model-2"]} | more, None)["id"]

    def attempt(self, id, saved=True):
        """One attempt of the arm: the order goes out, the record of the launch comes back."""
        said = []
        self.trials._do_trial_start({"trial": id}, lambda content, refusal=None: said.append(refusal or content))
        command, answered = self.program.sent[-1]
        answered(None)
        launch = said[0]["id"]
        self.program.records[launch] = {"trial": command["info"]["trial"], "model": command["model"]}
        self.launches.running = None
        self.trials.on_launch(launch, saved)
        return command

    def test_first_run_of_a_model_is_slow_and_only_for_the_real_arm(self):
        start = lambda speed, **more: self.launches.ready("models/model-1", {"speed": speed, "every": 100, "seconds": 30}, **more)
        self.assertEqual((start(100), start(30)), (50, 30))
        self.assertEqual(self.refused(start, 100, trial={"id": "trials/3", "number": 0}), "model_new")
        self.program.settings["tried"] = ["model-models/model-1"]
        self.assertEqual(start(100), 100)
        self.program.settings["tried"], self.program.live["arm"] = [], "virtual"
        self.assertEqual(start(100), 100)

    def test_what_a_launch_needs(self):
        start = lambda model="models/model-1", **more: self.launches.ready(model, {"speed": 50, "every": 100, "seconds": 30}, **more)
        self.assertEqual(self.refused(start, "models/model-9"), "no_model")
        self.assertEqual(self.refused(start, "datasets/1.0"), "no_model")
        self.assertEqual(self.refused(start, "models/model-4"), "model_elsewhere")
        self.assertEqual(self.refused(start, "models/model-3"), "model_loads")
        self.launches.loading = []
        self.launches.loaded["models/model-3"] = {}
        self.assertEqual(self.refused(start, "models/model-3"), "model_calibration")
        self.program.free = 1000
        self.assertEqual(self.refused(start), "disk_full")
        self.program.free = 1e12
        self.program.training = SimpleNamespace(running="runs/run-2", code="")
        self.assertEqual(self.refused(start), "training_card")
        self.program.training = None
        self.launches.running = "launches/x"
        self.assertEqual(self.refused(start), "moving")
        self.assertEqual(self.refused(self.launches.leave), "moving", "a training does not take the model away from a moving arm")

    def test_the_arm_must_stand_at_the_start(self):
        self.program.settings["tried"] = ["model-models/model-1"]
        trial = {"id": "trials/3", "number": 0}
        start = lambda: self.launches.ready("models/model-1", {"speed": 50, "every": 100, "seconds": 30}, trial=trial)
        self.assertEqual(start(), 50)
        self.program.live["arms"]["follower"]["position"] = [0, -90, 90, 75, 0, 20]
        self.assertEqual(self.refused(start), "not_at_start")

    def test_a_slower_arm_gets_more_time(self):
        """The time is counted at the speed of the recordings. 61 of the 70 episodes of version 2.0 last longer than 15 s, so 30 s would end almost every first run in the middle."""
        def longest(speed):
            self.launches.start("models/model-1", {"speed": speed, "every": 100, "seconds": 30}, lambda content, refusal=None: None)
            self.launches.running = None
            return self.program.sent[-1][0]["longest"]
        self.assertEqual(longest(100), 60, "the first run goes at 50 %, whatever is set")
        self.program.settings["tried"] = ["model-models/model-1"]
        self.assertEqual([longest(speed) for speed in (100, 50, 20)], [30, 60, 150])

    def test_a_trial_goes_to_the_trash_with_its_launches(self):
        gone = []
        self.program.data = SimpleNamespace(delete=lambda id, answer, also=(): gone.append((id, list(also))))
        drop = lambda id: self.trials._do_trial_delete({"trial": id}, None)
        self.program.live["arm"] = "virtual"
        id = self.new()
        self.attempt(id)
        self.trials._do_trial_void({"trial": id}, None)
        self.attempt(id)
        self.trials._do_trial_mark({"trial": id, "success": False, "reason": "stood"}, None)
        self.attempt(id)
        self.launches.running = "launches/x"
        self.assertEqual(self.refused(drop, id), "moving")
        self.launches.running = None
        self.program.records["trials/9"] = {"facts": {"attempts": []}, "made_from": []}
        drop("trials/9")
        self.assertEqual(gone.pop(), ("trials/9", []), "one that came with a copied project has no launches")
        info, names = self.program.records[id], ["launches/a", "launches/b", "launches/c"]            # made within one second, the names of the three were the same
        real = self.program.storage.records
        self.program.storage.records = lambda: real() | {name: {"made_from": []} for name in names} | {name: one for name, one in self.program.records.items() if name.startswith(("takes/", "cases/"))}
        self.trials._save(id, info | {"void": [info["void"][0] | {"launch": names[0]}], "attempts": [one | {"launch": name} for one, name in zip(info["attempts"], names[1:])], "made_from": [*info["made_from"][:3], *names]})
        self.program.records["takes/a"] = {"made_from": [names[0]]}
        self.program.records["cases/1"] = {"made_from": [id, names[1]]}
        self.assertEqual(self.refused(drop, id), "record_used")
        del self.program.records["cases/1"]
        drop(id)
        info = self.program.records[id]
        self.assertEqual((info["state"], len(info["attempts"]), len(info["void"])), ("ended", 1, 2), "another trial may be open when it comes back")
        self.assertEqual((gone[0][0], sorted(gone[0][1])), (id, sorted(names[1:])), "a launch with new episodes stays")
        self.assertNotEqual(self.new(), id)

    def test_the_newest_attempt_can_be_repeated_even_after_its_mark(self):
        self.program.live["arm"] = "virtual"
        id = self.new()
        repeat = lambda **more: self.trials._do_trial_void({"trial": id} | more, None)
        with self.assertRaises(ValueError):
            repeat()
        for _ in range(2):
            self.attempt(id)
            self.trials._do_trial_mark({"trial": id, "success": False, "reason": "stood"}, None)
        with self.assertRaises(ValueError):
            repeat(number=0)
        self.program.records["cases/1"] = {"trial": id, "number": 1, "made_from": []}
        self.assertEqual(self.refused(repeat), "record_used")
        del self.program.records["cases/1"]
        self.launches.running = "launches/x"
        self.assertEqual(self.refused(repeat), "moving")
        self.launches.running = None
        repeat(number=1)
        info = self.program.records[id]
        self.assertEqual((len(info["attempts"]), len(info["void"]), count(info)), (1, 1, (0, 1)))
        self.assertEqual(self.attempt(id)["model"], info["plan"][1]["model"], "the same step again")

    def test_the_plan_is_mixed_whole_and_fixed(self):
        id = self.new()
        info = self.program.records[id]
        steps = [(one["condition"], one["model"]) for one in info["plan"]]
        self.assertEqual({step: steps.count(step) for step in steps}, {(c, m): 3 for c in ("usual", "near_wall") for m in ("models/model-1", "models/model-2")})
        plans = {tuple(one["model"] for one in trials.mixed(["usual"], 5, ["a", "b"], __import__("random").Random(seed))) for seed in range(20)}
        self.assertGreater(len(plans), 15)
        for bad in ({"conditions": []}, {"models": []}, {"models": ["models/model-9"]}, {"models": ["datasets/1.0"]}):
            with self.assertRaises((ValueError, Refused)):
                self.new(**bad)

    def test_both_models_get_the_same_settings_whatever_is_changed_meanwhile(self):
        self.program.live["arm"] = "virtual"
        id = self.new(settings={"speed": 80, "every": 50, "seconds": 20})
        for change in (100, 20, 60):
            self.program.settings["drive"] = {"speed": change, "every": change, "seconds": 9}
            command = self.attempt(id)
            self.assertEqual((command["rate"], command["every"], command["longest"]), (0.8, 50, 25))
            self.trials._do_trial_mark({"trial": id, "success": True}, None)

    def test_marks(self):
        self.program.live["arm"] = "virtual"
        id = self.new(per=1, models=["models/model-1"])
        with self.assertRaises(ValueError):
            self.trials._do_trial_mark({"trial": id, "success": True}, None)
        self.attempt(id, saved=False)
        self.assertEqual(self.program.records[id]["attempts"], [], "an attempt without a record does not count")
        self.attempt(id)
        self.assertEqual(self.refused(self.trials._do_trial_start, {"trial": id}, None), "mark_first")
        self.assertEqual(self.refused(self.trials._do_trial_end, {"trial": id}, None), "mark_first")
        for bad in ({"success": 1}, {"success": False, "reason": "moon"}):
            with self.assertRaises(ValueError):
                self.trials._do_trial_mark({"trial": id} | bad, None)
        self.trials._do_trial_mark({"trial": id, "success": False, "reason": "dropped"}, None)
        self.assertEqual(count(self.program.records[id]), (0, 1))
        self.trials._do_mark_change({"trial": id, "number": 0, "success": True, "reason": "dropped"}, None)
        self.assertEqual([(m["success"], m["reason"]) for m in self.program.records[id]["attempts"][0]["marks"]], [(False, "dropped"), (True, None)])
        for number in (-1, 5):
            with self.assertRaises((ValueError, IndexError)):
                self.trials._do_mark_change({"trial": id, "number": number, "success": True}, None)
        self.trials._do_trial_end({"trial": id}, None)
        info = self.program.records[id]
        self.assertEqual((info["state"], len(info["attempts"]), len(info["plan"])), ("ended", 1, 2))
        self.assertIsNone(self.trials.open_one())

    def test_arms_and_calibrations_are_not_mixed(self):
        id = self.new()
        self.program.live["arm"] = "virtual"
        self.assertEqual(self.refused(self.trials._do_trial_start, {"trial": id}, None), "trial_other_arm")
        self.program.live["arm"], self.program.calibration = "real", "calibrations/new"
        self.assertEqual(self.refused(self.trials._do_trial_start, {"trial": id}, None), "model_calibration")

    def test_a_model_that_leads_never_waits_for_another_one(self):
        """Both want the graphics card. The answers would come too late, and the arm would stop."""
        self.program.live["arm"], settings = "virtual", {"speed": 50, "every": 100, "seconds": 30}
        self.launches.loading = ["models/model-3"]
        self.assertEqual(self.refused(self.launches.ready, "models/model-1", settings), "model_loads")
        self.launches.loading = []
        self.launches.start("models/model-1", settings, lambda content, refusal=None: None)
        self.launches.need("models/model-1", "models/model-2")           # both are loaded
        self.assertEqual(self.refused(self.launches.need, "models/model-3"), "moving")
        self.program.settings["drive"] = settings | {"speed": 100}
        self.assertEqual(self.launches.state()["now"], settings | {"model": "models/model-1"}, "the window shows what the arm really does")

    def test_a_launch_ends_together_with_the_process_of_the_arm(self):
        """Otherwise every later launch and training is refused, because the arm seems to move."""
        self.program.live["arm"] = "virtual"
        id = self.launches.start("models/model-1", {"speed": 50, "every": 100, "seconds": 30}, lambda content, refusal=None: None)
        command, answered = self.program.sent[-1]
        answered(None)
        place = Path(command["folder"])
        place.mkdir()
        (place / "front.mp4").write_bytes(b"half")
        self.program.data = SimpleNamespace(_throw_away=lambda place, kind: shutil.rmtree(place))
        self.assertEqual(self.launches.running, id)

        async def end():
            self.launches.arm_ended()
            await asyncio.gather(*self.launches._tasks)
        asyncio.run(end())
        self.assertEqual((self.launches.running, self.launches.last, place.exists()), (None, None, False))
        self.launches.leave()                                    # no "Stop the arm first" any more

    def test_a_record_that_is_being_saved_survives_the_end_of_the_arm_process(self):
        self.program.live["arm"] = "virtual"
        self.launches.start("models/model-1", {"speed": 50, "every": 100, "seconds": 30}, lambda content, refusal=None: None)
        command, answered = self.program.sent[-1]
        answered(None)
        place = Path(command["folder"])
        place.mkdir()
        (place / "info.json").write_text(json.dumps(command["info"] | {"facts": {"frames": 90}}))
        self.program.data = SimpleNamespace(_keep_take=lambda place, reload: shutil.move(place, self.program.folder / "launches" / place.name.removeprefix("launch-")), _throw_away=lambda *_: self.fail("it was whole"))
        read = self.program.storage.records
        self.program.storage.records = lambda: read() | {f"launches/{one.parent.name}": json.loads(one.read_text()) for one in (self.program.folder / "launches").glob("*/info.json")}

        async def end():
            self.launches.on_launch({"folder": str(place), "saved": True, "takes": [], "virtual": True})
            self.launches.arm_ended()
            await asyncio.gather(*self.launches._tasks)
        asyncio.run(end())
        self.assertEqual((self.launches.running, self.launches.last), (None, command["info"]["id"]))

    def test_the_models_leave_the_memory(self):
        killed = []
        self.launches.child.kill = lambda: killed.append(1)
        self.launches._used_at = 100.0
        self.launches.tick(100.0 + launches.IDLE - 1)
        self.assertFalse(killed)
        self.launches.tick(100.0 + launches.IDLE + 1)
        self.assertEqual((len(killed), self.launches.loaded), (1, {}))


if __name__ == "__main__":
    unittest.main()
