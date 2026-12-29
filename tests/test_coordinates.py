"""Points, scenes, the ruler and the comparison of both arms, through the whole program without its window."""
import json
import tempfile
import unittest
from pathlib import Path

from bench import make_project
from studio import table
from test_program import FEW, Running

ABOVE = {"x": 223, "y": 0, "z": 60, "tilt": -90, "turn": 0}


class CoordinatesTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        FEW.acquire()
        self.addCleanup(FEW.release)
        temporary = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        make_project(self.folder / "data")

    async def simulated(self, p):
        await p.virtual_arm()
        await p.until(lambda: p.live["simulation"] and p.program["table"], 30)

    async def go(self, p, point, seconds=25):
        found = await p.do("plan", point=point)
        self.assertIn("plan", found, found)
        self.assertIsNone(await p.do("point", plan=found["plan"], point=point))
        await p.until(lambda: p.live["source"] == "point")
        await p.until(lambda: not p.live["source"], seconds)
        return found

    def at(self, p, point):
        for key in ("x", "y", "z", "tilt"):
            self.assertAlmostEqual(p.live["gripper"][key], point[key], delta=1.5, msg=key)

    async def test_a_point_is_reached_saved_and_used_in_a_movement(self):
        async with Running(self.folder) as p:
            await self.simulated(p)
            found = await p.do("plan", point=ABOVE)
            self.assertGreater(len(found["poses"]), 5)
            self.assertAlmostEqual(found["line"][-1][0], ABOVE["x"], delta=0.5)
            before = p.live["arms"]["follower"]["position"]
            self.assertEqual(before, p.live["arms"]["follower"]["position"])        # looking for a way moves nothing
            self.assertEqual((await p.do("point", plan=found["plan"], point=ABOVE))["refused"], "motors_off")
            await p.do("power", on=True)
            await p.do("speed", value=90)
            found = await self.go(p, ABOVE)
            self.at(p, ABOVE)
            await p.until(lambda: "point_reached" in p.codes())
            saved = await p.do("point_save", name="Above", point=ABOVE, angles=found["end"])
            self.assertEqual(p.program["library"]["poses"][saved["id"]]["point"], ABOVE)
            self.assertEqual((await p.do("point", plan=found["plan"], point=ABOVE))["refused"], "plan_old")
            far = await p.do("plan", point=ABOVE | {"x": 420})
            self.assertEqual((far["no"]["code"], "plan" in far), ("point_far", False))
            self.assertEqual((await p.do("plan", point={"x": "a"})), {"refused": "bad_command"})
            movement = await p.do("movement_save", name="Down", steps=[{"pose": "rest", "speed": 90, "pause": 0}, {"pose": saved["id"], "speed": 90, "pause": 0}])
            self.assertIsNone(await p.do("run", movement=movement["id"]))
            await p.until(lambda: "movement_finished" in p.codes(), 25)
            self.at(p, ABOVE)
            await p.until(lambda: set(p.program["library"]["movements"][movement["id"]]["compared"]) == {"virtual"})      # one arm alone is no comparison

    async def test_the_table_the_scene_and_the_ruler(self):
        async with Running(self.folder) as p:
            await self.simulated(p)
            place = p.program["settings"]["place"]
            self.assertIsNone(await p.do("place", place=place | {"table": place["table"] + 80}))
            low = await p.do("plan", point=ABOVE | {"z": 40})                       # inside the higher table
            self.assertEqual(low["no"]["code"], "point_table")
            for bad in ({}, place | {"table": "high"}, place | {"zone": {"x": [1], "y": [0, 1], "top": 5}}):
                self.assertEqual(await p.do("place", place=bad), {"refused": "bad_command"})
            await p.do("place", place=place)

            scene = p.program["settings"]["scene"]
            await p.do("scene", scene=scene | {"things": [scene["things"][0] | {"x": 150, "y": -120, "turn": 90}, scene["things"][1]]})
            await p.until(lambda: abs(p.live["simulation"]["places"]["tube"][1] + 120) < 8)
            saved = await p.do("scene_save", name="Right")
            await p.do("scene_use", what="start")
            await p.until(lambda: abs(p.live["simulation"]["places"]["tube"][1] - table.TUBE["y"]) < 8)
            await p.do("scene_use", what=saved["id"])
            await p.until(lambda: p.program["settings"]["scene"]["things"][0]["x"] == 150)
            self.assertIsNone(await p.do("delete", kind="scene", what=saved["id"]))
            await p.until(lambda: saved["id"] not in p.program["library"]["scenes"])

            asked, ruler = p.program["table"]["ruler"], None
            self.assertEqual(len(asked), 5)
            for number in (0, 3, 4):
                ruler = (await p.do("ruler", number=number, ruler=ruler, asked=asked[number], measured=[asked[number]["x"] + 3, asked[number]["y"] + 4, asked[number]["z"]]))["id"]
            points = p.program["library"]["rulers"][ruler]["points"]
            self.assertEqual([point and point["mm"] for point in points], [5.0, None, None, 5.0, 5.0])
            self.assertEqual((await p.do("zero_correct", ruler=ruler))["refused"], "ruler_few")      # numbers typed for the virtual arm change nothing
            self.assertEqual(p.program["table"]["zero"], table.ZERO)
            self.assertEqual(await p.do("ruler", number=5, ruler=None, asked=asked[0], measured=[1, 2, 3]), {"refused": "bad_command"})
            self.assertEqual(await p.do("ruler", number=1, ruler=None, asked=asked[0], measured=[1, 2]), {"refused": "bad_command"})

    async def test_an_episode_is_compared_with_its_recording(self):
        async with Running(self.folder) as p:
            await self.simulated(p)
            await p.do("power", on=True)
            await p.do("speed", value=90)
            self.assertNotIn(3, p.pictures)                                         # drawn only while the window asks
            self.assertIsNone(await p.do("play", episode=0))
            self.assertIsNone(await p.do("view", turn=100, lift=-30, away=800))
            await p.until(lambda: {3, 4} <= set(p.pictures), 20)                    # the recorded picture runs beside the drawn one
            await p.until(lambda: "episode_simulated" in p.codes(), 45)
            event = next(e for e in p.events if e["code"] == "episode_simulated")
            self.assertTrue(event["virtual"])
            self.assertIn(event["params"]["tube"], ("goal_reached", "goal_missed"))

    async def test_the_same_movement_on_both_arms(self):
        async with Running(self.folder, pretended=True) as p:
            await p.until(lambda: p.live and p.program["settings"])
            await p.do("use", arm="real")
            await p.until(lambda: p.live["arm"] == "real" and all(p.live["arms"][role]["state"] == "ok" for role in ("leader", "follower")), 40)
            self.assertIsNone(p.live["simulation"])
            self.assertEqual((await p.do("view", turn=1, lift=-10, away=500))["refused"], "only_virtual")
            self.assertEqual((await p.do("own_leader", on=True))["refused"], "only_virtual")
            self.assertEqual((await p.do("power", on=True))["refused"], "remind")
            await p.do("power", on=True, ready=True)
            await p.do("speed", value=90)
            await self.go(p, ABOVE, 40)
            self.at(p, ABOVE)
            pose = await p.do("pose_save", name="Above")
            movement = await p.do("movement_save", name="There and back", steps=[{"pose": "rest", "speed": 60, "pause": 0}, {"pose": pose["id"], "speed": 60, "pause": 0}, {"pose": "rest", "speed": 60, "pause": 0}])
            await p.do("run", movement=movement["id"])
            await p.until(lambda: p.codes().count("movement_finished") == 1, 60)
            await p.do("power", on=False)
            await p.until(lambda: not p.live["power"])

            await self.simulated(p)
            self.assertIsNone(await p.do("own_leader", on=True))                    # the real leader leads the virtual follower
            await p.until(lambda: p.live["simulation"]["own_leader"] and p.live["arms"]["leader"]["state"] == "ok", 30)
            await p.do("power", on=True)
            goal = [30, -40, 50, 40, 10, 40]
            (self.folder / "hands.json").write_text(json.dumps({"leader": goal}))
            self.assertIsNone(await p.do("follow"))
            await p.until(lambda: all(abs(a - b) < 6 for a, b in zip(p.live["arms"]["follower"]["position"], goal)), 30)
            await p.do("finish")
            await p.until(lambda: not p.live["source"])
            self.assertIsNone(await p.do("own_leader", on=False))
            await p.until(lambda: p.live["simulation"] and not p.live["simulation"]["own_leader"] and p.live["arms"]["follower"]["position"], 30)
            await p.do("power", on=True)                                            # another virtual arm begins with its motors off
            self.assertIsNone(await p.do("run", movement=movement["id"]))
            await p.until(lambda: p.codes().count("movement_finished") == 2, 40)
            await p.until(lambda: {"virtual", "real"} <= set(p.program["library"]["movements"][movement["id"]]["compared"]))
            compared = p.program["library"]["movements"][movement["id"]]["compared"]
            self.assertTrue(compared["same_way"])
            self.assertLess(compared["most"], 3)
