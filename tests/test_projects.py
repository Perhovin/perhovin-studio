"""Projects: made, described, opened, copied and deleted. Each one has its own work, the arm is the same everywhere."""
import asyncio
import json
import shutil
import sqlite3
import tempfile
import time
import unittest
from contextlib import closing
from pathlib import Path

import numpy as np

from bench import CALIBRATION, REST, make_calibration, make_project, record
from studio import hand, projects, table, task
from studio.arm_process import limits_of
from studio.kinematics import Geometry
from studio.safety import Refused
from studio.simulation import Simulation
from studio.storage import FACTS, read_json, write_json
from test_data import files_of
from test_program import FEW, Running


def make_first(folder):
    """Data of the program before this one: the same records, but its settings know nothing about projects."""
    make_project(folder)
    settings = read_json(folder / "settings.json")
    info = read_json(folder / "datasets/1.0/info.json")
    write_json(folder / "datasets/1.0/info.json", info | {"facts": info["facts"] | {"speed_max": FACTS["speed_max"]}})          # the drawn episodes are slower than an arm
    write_json(folder / "settings.json", {key: value for key, value in settings.items() if key not in ("project", "facts", "scene")} | {"language": "ru", "stop_key": "F9", "limits": [[-20, 20], *limits_of(CALIBRATION["follower"])[1:]]})
    for part in ("view", "places"):
        shutil.rmtree(folder / part, ignore_errors=True)
    with closing(sqlite3.connect(folder / "journal.sqlite")) as db:
        db.execute("create table if not exists old (name)")
        db.commit()
    return folder


class WayTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        FEW.acquire()
        self.addCleanup(FEW.release)
        temporary = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name).resolve()

    async def opened(self, p, folder):
        await p.until(lambda: p.program["settings"] and Path(p.program["folder"]) == Path(folder) and p.live and p.program["arm_running"], 40)

    async def test_two_projects_of_one_arm(self):
        before = files_of(make_first(self.folder / "first"))
        async with Running(self.folder, empty=True) as p:
            await p.until(lambda: p.program)
            self.assertEqual((p.program["settings"], p.live, p.program["projects"]["language"], p.program["projects"]["first"]), (None, {}, "ru", str(self.folder / "first")))
            self.assertEqual((await p.do("projects"))["projects"], [])
            for wrong in ({"name": " ", "task": "Do it"}, {"name": "A", "task": ""}, {"name": "A", "task": "Do it", "template": "none"}):
                self.assertEqual(await p.do("project_new", **wrong), {"refused": "bad_command"})
            self.assertEqual([one.name for one in self.folder.iterdir() if (one / "settings.json").exists()], ["first"], "nothing is left of what was refused")

            one = (await p.do("project_new", name="Кубик на полку", task="Put the block on the shelf", template="spot", language="en"))["folder"]
            await self.opened(p, one)
            settings = p.program["settings"]
            self.assertEqual((Path(one).name, settings["project"]["name"], settings["plan"]["task"], settings["language"]), ("kubik-na-polku", "Кубик на полку", "Put the block on the shelf", "en"))
            self.assertEqual((settings["stop_key"], settings["limits"][0], settings["calibration"]), ("F9", [-20, 20], "calibrations/2026-12-18"), "they belong to the arm")
            self.assertEqual((list(p.program["records"]), settings["plan"]["wanted"], p.program["problems"]), (["calibrations/2026-12-18"], ["usual", "turned", "moved"], []))
            self.assertEqual((await p.do("journal", kind=None, before=None))["events"][-1]["code"], "project_made")

            self.assertIsNone(await p.do("limits", value=[[-30, 30], *settings["limits"][1:]]))
            self.assertEqual(await p.do("condition_save", name="At the edge", about="Right at the edge of the table"), {"condition": "condition-1"})
            two = (await p.do("project_new", name="Second", task="Another task", like=one))["folder"]
            await self.opened(p, two)
            self.assertEqual([c["id"] for c in p.program["settings"]["project"]["conditions"]], ["usual", "turned", "moved", "condition-1"])
            self.assertEqual((p.program["settings"]["limits"][0], p.program["settings"]["plan"]["task"]), ([-30, 30], "Another task"))
            await p.do("condition_delete", condition="condition-1")
            await p.do("limits", value=[[-40, 40], *settings["limits"][1:]])
            await p.until(lambda: p.program["settings"]["limits"][0] == [-40, 40])

            self.assertEqual(await asyncio.gather(p.do("project_open", folder=one), p.do("project_open", folder=one)), [None, None])
            await self.opened(p, one)
            await asyncio.sleep(2)
            self.assertEqual((len(p.program["settings"]["project"]["conditions"]), p.program["settings"]["limits"][0], p.program["problems"]), (4, [-40, 40], []), "the task is its own, the limits of the arm came along")
            self.assertEqual({one["name"]: one["conditions"] for one in (await p.do("projects"))["projects"]}, {"Кубик на полку": 4, "Second": 3})

            self.assertIsNone(await p.do("project_rename", folder=two, name="Renamed"))
            self.assertIsNone(await p.do("project_delete", folder=two))
            self.assertIsNone(await p.do("project_delete", folder=one), "the open one is closed first")
            await p.until(lambda: p.program["settings"] is None)
            found = await p.do("projects")
            self.assertEqual((found["projects"], sorted(one["name"] for one in found["gone"]), found["open"]), ([], ["Renamed", "Кубик на полку"], None))
            gone = {one["name"]: one["folder"] for one in found["gone"]}
            self.assertEqual(await p.do("project_forget", folder=gone["Renamed"]), {"refused": "bad_command"}, "only after a question")
            self.assertIsNone(await p.do("project_forget", folder=gone["Renamed"], sure=True))
            self.assertIsNone(await p.do("project_return", folder=gone["Кубик на полку"]))
            found = await p.do("projects")
            self.assertEqual((len(found["projects"]), found["gone"]), (1, []))
            self.assertIsNone(await p.do("project_open", folder=found["projects"][0]["folder"]))
            await self.opened(p, found["projects"][0]["folder"])
        self.assertEqual(files_of(self.folder / "first"), before, "the data of the other program are only read")

    async def test_the_data_of_the_other_program_become_a_project(self):
        before = files_of(make_first(self.folder / "first"))
        async with Running(self.folder, empty=True) as p:
            await p.until(lambda: p.program)
            made = await p.do("project_copy", name="Tube")
            self.assertNotIn("refused", made)
            self.assertEqual(files_of(self.folder / "first"), before)
            copied = {name: sum_ for name, sum_ in files_of(made["folder"]).items() if name.split("/")[0] in ("calibrations", "datasets", "models", "trials")}
            self.assertEqual(copied, {name: sum_ for name, sum_ in before.items() if name.split("/")[0] in ("calibrations", "datasets", "models", "trials")})
            self.assertIsNone(await p.do("project_open", folder=made["folder"]))
            await self.opened(p, made["folder"])
            self.assertEqual(len(p.program["records"]), 5)
            settings = p.program["settings"]
            self.assertEqual((settings["dataset"], settings["model"], settings["project"]["template"], len(settings["project"]["conditions"])), ("datasets/1.0", "models/model-1", "tube", 12))
            self.assertTrue((Path(made["folder"]) / "view/front.png").exists(), "the check of the cameras compares with it")
            again = await p.do("project_copy", folder=made["folder"], name="Tube 2")
            self.assertEqual(len((await p.do("projects"))["projects"]), 2)
            self.assertEqual(read_json(Path(again["folder"]) / "settings.json")["project"]["name"], "Tube 2")

    async def test_a_task_is_described_and_recorded(self):
        make_first(self.folder / "first")
        async with Running(self.folder, empty=True) as p:
            await p.until(lambda: p.program)
            folder = Path((await p.do("project_new", name="Block", task="Move the block", template="spot"))["folder"])
            await self.opened(p, folder)
            await p.do("use", arm="virtual")
            await p.until(lambda: p.live["arm"] == "virtual" and p.live["simulation"] and p.live["cameras"]["front"]["rate"] > 25 and p.live["cameras"]["gripper"]["rate"] > 25, 40)

            self.assertEqual(await p.do("look_pick", x=600, y=30), {"refused": "look_pale"}, "the bare table")
            self.assertEqual(await p.do("goal", area=[10, 10, 12, 12]), {"refused": "area_small"})
            at = (await p.do("look_pick", x=325, y=405))["at"]
            self.assertLess(abs(at[0] - 324) + abs(at[1] - 408), 8)
            self.assertIsNone(await p.do("goal", area=[365, 320, 230, 185]))
            await p.until(lambda: p.program["settings"]["project"]["goal"] == [230, 185, 365, 320])
            self.assertEqual(await p.do("view_remember"), {})
            await p.until(lambda: (p.program["settings"]["project"]["view"] or {}).get("virtual"))
            made = await p.do("condition_save", name="At the edge", about="")
            picture = (await p.do("condition_picture", condition=made["condition"], on=True))["picture"]
            await p.until(lambda: p.program["settings"]["project"]["conditions"][-1]["picture"])
            one = p.program["settings"]["project"]["conditions"][-1]
            self.assertEqual((one["picture"], one["virtual"], round(one["at"][0]) in range(320, 330)), (picture, True, True))
            self.assertTrue((folder / picture).exists())
            await p.do("condition_save", condition="turned", name="Turned", about="By a right angle")
            await p.until(lambda: p.program["settings"]["project"]["conditions"][1]["about"] == "By a right angle")
            self.assertEqual(p.program["settings"]["project"]["conditions"][1]["name"], ["Turned", "Повёрнут"], "a name that was not changed keeps both languages")
            await p.do("condition_move", condition=made["condition"], down=False)
            await p.until(lambda: [c["id"] for c in p.program["settings"]["project"]["conditions"]] == ["usual", "turned", "condition-1", "moved"])
            self.assertIsNone(await p.do("reason_save", name="Slipped out"))
            await p.until(lambda: p.program["settings"]["project"]["reasons"] == [{"id": "reason-1", "name": "Slipped out"}])

            await p.do("limits", value=p.live["calibration_limits"])
            await p.do("power", on=True)
            self.assertIsNone(await p.do("follow"))
            await p.until(lambda: (p.live["leader"] or {}).get("seconds") is not None)
            await p.until(lambda: max(abs(a - b) for a, b in zip(p.live["arms"]["leader"]["position"], p.program["settings"]["facts"]["rest"])) < 2, 30)          # between two attempts of the hand nothing covers the object
            self.assertIsNone(await p.do("take", label=made["condition"]))
            await p.until(lambda: p.live["simulation"]["there"] and (p.live["recording"] or {"second": 0})["second"] > 12, 30)
            await p.do("record_end")
            await p.until(lambda: p.takes and p.takes[-1] in p.program["records"], 30)
            take = p.takes[-1]
            info = p.program["records"][take]
            self.assertEqual((info["label"], info["task"], info["virtual"]), (made["condition"], "Move the block", True))
            self.assertLess(abs(info["facts"]["cap"][0] - at[0]) + abs(info["facts"]["cap"][1] - at[1]), 8)
            self.assertEqual((await p.do("episode", source=take, episode=0))["end"], "in")
            await p.do("take_keep", take=take)
            self.assertEqual(await p.do("condition_delete", condition=made["condition"]), {"refused": "condition_used", "params": {"count": 1}})
            self.assertEqual((await p.do("condition_delete", condition="usual"))["refused"], "condition_last")
            self.assertIsNone(await p.do("condition_delete", condition="moved"))
            await p.do("finish")


class ArmTest(unittest.TestCase):
    """What goes from one project to another one."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.one, self.two = make_project(self.folder / "one"), make_project(self.folder / "two")

    def settings(self, folder):
        return read_json(folder / "settings.json")

    def change(self, folder, **values):
        write_json(folder / "settings.json", self.settings(folder) | values)

    def newer(self):
        content = json.loads(json.dumps(CALIBRATION))
        content["follower"]["gripper"]["homing_offset"] += 40
        make_calibration(self.one, "calibrations/2026-12-29", content)
        self.change(self.one, calibration="calibrations/2026-12-29", limits=[[-5, 5]] * 6, stop_key="F9")

    def test_a_project_with_recordings_keeps_its_calibration(self):
        self.newer()
        projects.bring_arm(self.one, self.two)
        found = self.settings(self.two)
        self.assertEqual((found["calibration"], found["stop_key"]), ("calibrations/2026-12-18", "F9"))
        self.assertTrue((self.two / "calibrations/2026-12-29/info.json").exists(), "the new one is there to be chosen")
        projects.bring_arm(self.one, self.two)
        self.assertEqual(len(list((self.two / "calibrations").iterdir())), 2, "it is not copied twice")

    def test_a_project_without_recordings_takes_the_new_one(self):
        for kind in ("datasets", "models"):
            shutil.rmtree(self.two / kind)
        self.newer()
        projects.bring_arm(self.one, self.two)
        self.assertEqual((self.settings(self.two)["calibration"], self.settings(self.two)["limits"]), ("calibrations/2026-12-29", [[-5, 5]] * 6))

    def test_another_calibration_with_the_same_day(self):
        content = json.loads(json.dumps(CALIBRATION))
        content["leader"]["gripper"]["homing_offset"] += 1
        shutil.rmtree(self.one / "calibrations")
        make_calibration(self.one, content=content)
        self.assertEqual(projects.bring_calibration(self.one, self.two, "calibrations/2026-12-18"), "calibrations/2026-12-18-2")

    def test_names_of_folders(self):
        self.assertEqual([projects.folder_name(name) for name in ("Кубик в коробку", "  A/B: c?", "Щётка", "日本", "x" * 80)], ["kubik-v-korobku", "a-b-c", "schetka", "project", "x" * 24])

    def test_what_the_list_shows(self):
        found = projects.summary(self.one)
        self.assertEqual([found[key] for key in ("name", "takes", "brought", "conditions", "datasets", "models", "trials", "runs")], ["Tube into the box", 0, 2, 12, 1, 1, 2, 0])
        self.assertTrue(found["picture"].startswith("data:image/png;base64,"))
        (self.one / "settings.json").write_text("{")
        self.assertIsNone(projects.summary(self.one))


class HandTest(unittest.TestCase):
    """The invisible hand does the ready tasks in the physics, so that everything can be tried without an arm."""

    def there(self, scene):
        geometry = Geometry(limits_of(CALIBRATION["follower"]), table.ZERO, 128.6)
        simulation, now = Simulation(geometry, table.PLACE, scene, FACTS["rest"]), 0.0
        for command in hand.shown(geometry, table.PLACE, scene, FACTS["rest"]):
            now += 1 / 30
            simulation.run(now, command, True)
        return simulation.things()["there"]

    def test_things_of_the_templates_come_to_the_goal(self):
        for name in ("container", "spot", "stack", "tube"):
            with self.subTest(name):
                self.assertTrue(self.there(table.clean_scene(task.TEMPLATES[name]["scene"])))

    def test_wider_limits_reach_the_physics_too(self):
        limits = limits_of(CALIBRATION["follower"])
        narrow, wide = (Geometry([first, *limits[1:]], table.ZERO, 128.6) for first in ((-20, 20), limits[0]))
        simulation, now = Simulation(narrow, table.PLACE, table.clean_scene(table.SCENE), REST), 0.0
        simulation.arrange(wide, table.PLACE, simulation.scene)
        for _ in range(60):
            now += 1 / 30
            simulation.run(now, [40, *REST[1:]], True)
        self.assertAlmostEqual(simulation.angles()[0], 40, delta=2)

    def test_every_template_gives_a_movement(self):
        geometry = Geometry(limits_of(CALIBRATION["follower"]), table.ZERO, 128.6)
        for name, template in task.TEMPLATES.items():
            way = np.array(hand.shown(geometry, table.PLACE, table.clean_scene(template["scene"]), REST))
            self.assertLess(np.abs(way[0] - REST).max(), 1, name)
            self.assertLess(np.abs(way[-1] - REST).max(), 1, name)
            self.assertLess(np.abs(np.diff(way, axis=0)).max() * 30, 260, f"{name}: a jump")


if __name__ == "__main__":
    unittest.main()
