"""Where the gripper is, which angles bring it to a point, and which ways are refused."""
import math
import random
import unittest

from bench import CALIBRATION
from studio.arm_process import limits_of
from studio.kinematics import AXIS, TILTS, Geometry, corrected, outside
from studio.planning import No, Planner, between
from studio.safety import Facts, Safety
from studio.table import PLACE, ZERO, clean_place, clean_scene
from studio.task import TEMPLATES

SCENE = clean_scene(TEMPLATES["tube"]["scene"])
LIMITS = [(-118.8, 118.8), (-105, 105), (-97.1, 97.1), (-103.3, 103.3), (-179.3, 179.3), (0, 100)]       # the arm of version 1
REST = [4.5, -103.8, 96.2, -101.1, -2.1, 1.2]
RULER = [(80, 0, 5), (200, 0, 5), (140, 50, 5), (80, -140, 5), (190, -120, 5)]       # the five places of the screen "Coordinates"
LEFT, RIGHT = (-70, 200, 20), (190, 20, 20)       # beside the box and in front of it


def at(x, y, z, tilt=-90, turn=0):
    """A place as the person counts it."""
    ox, oy, oz = PLACE["origin"]
    return {"x": x + ox, "y": y + oy, "z": z + oz, "tilt": tilt, "turn": turn}


class GeometryTest(unittest.TestCase):
    def setUp(self):
        self.arm = Geometry(LIMITS, ZERO, 128.6)
        self.chance = random.Random(3)

    def poses(self, count):
        """Random poses in which the gripper is in front of the arm and does not look back over it."""
        while count:
            angles = [self.chance.uniform(*limit) for limit in LIMITS]
            place = self.arm.forward(angles)
            ahead = (place["x"] - AXIS) * math.cos(math.radians(-angles[0])) + place["y"] * math.sin(math.radians(-angles[0]))
            if ahead > 0 and TILTS[0] <= place["tilt"] <= TILTS[1]:
                count -= 1
                yield angles, place

    def test_the_same_as_in_the_official_model(self):
        import mujoco
        import numpy as np
        from studio import scene
        model = scene.build(self.arm, detailed=False)
        data, hand, jaw = mujoco.MjData(model), model.body("gripper").id, model.body("moving_jaw_so101_v1").id
        for angles, place in self.poses(200):
            scene.pose(model, data, self.arm, angles)
            mujoco.mj_kinematics(model, data)
            tip = (data.xpos[hand] + data.xmat[hand].reshape(3, 3) @ np.array([-7.9, 0, -104.4]) / 1000) * 1000
            other = (data.xpos[jaw] + data.xmat[jaw].reshape(3, 3) @ np.array([0, -82, 19]) / 1000) * 1000
            self.assertLess(np.abs(tip - [place[k] for k in "xyz"]).max(), 0.01)
            self.assertLess(np.abs(other - place["jaw"]).max(), 0.01)

    def test_the_drawn_arm_is_light_and_has_the_same_shape(self):
        """With 400,000 faces in a picture the graphics card of a laptop drew five pictures a second instead of thirty."""
        import mujoco
        import numpy as np
        from studio import scene
        model = scene.build(self.arm)
        drawn = [model.geom_dataid[i] for i in range(model.ngeom) if model.geom_type[i] == mujoco.mjtGeom.mjGEOM_MESH and model.geom_group[i] in (scene.OWN_BODY, 2)]
        self.assertLess(sum(model.mesh_facenum[drawn]), 80_000)

        def box(name):
            mesh, turn = model.mesh(name), np.zeros(9)
            mujoco.mju_quat2Mat(turn, model.mesh_quat[mesh.id])
            first, count = model.mesh_vertadr[mesh.id], model.mesh_vertnum[mesh.id]
            corners = model.mesh_vert[first:first + count] @ turn.reshape(3, 3).T + model.mesh_pos[mesh.id]
            return np.array([corners.min(0), corners.max(0)])
        names = {model.mesh(int(i)).name for i in drawn}
        self.assertTrue(names)
        for name in names:
            self.assertTrue(name.endswith(" light"), name)
            self.assertLess(np.abs(box(name) - box(name.removesuffix(" light"))).max(), 0.001, name)

    def test_every_place_the_arm_can_take_is_found(self):
        for angles, place in self.poses(1000):
            found = self.arm.solve({k: place[k] for k in ("x", "y", "z", "tilt", "turn")}, angles[:5])
            self.assertIsNotNone(found, angles)
            self.assertLess(max(abs(a - b) for a, b in zip(found, angles)), 0.01)      # the closest way is the pose it came from

    def test_the_found_angles_stay_in_the_limits(self):
        narrow = Geometry([(-30, 30), (-60, 60), (-80, 80), (-90, 90), (-90, 90), (0, 100)], ZERO, 128.6)
        found = 0
        for _, place in self.poses(500):
            way = narrow.solve({k: place[k] for k in ("x", "y", "z", "tilt", "turn")})
            if way:
                found += 1
                self.assertTrue(all(lo <= a <= hi for a, (lo, hi) in zip(way, narrow.limits)))
        self.assertGreater(found, 20)

    def test_directions(self):
        """The base turns to the right with growing angles, the shoulder and the elbow go down, the wrist looks down."""
        start = [0, -30, 60, 40, 0, 0]
        before = self.arm.forward(start)
        after = [self.arm.forward([a + 10 * (i == k) for k, a in enumerate(start)]) for i in range(4)]
        self.assertLess(after[0]["y"], before["y"] - 10)
        for now in after[1:]:
            self.assertLess(now["z"], before["z"])
            self.assertAlmostEqual(now["tilt"], before["tilt"] - 10, places=6)

    def test_a_wrong_zero_is_found_with_a_ruler(self):
        true = [1.5, -4.0, 0.5, -3.0, -91.0]
        real, points = Geometry(LIMITS, true, 128.6), []
        for place in RULER:
            angles = [*self.arm.solve(at(*place)), 1.2]
            place = real.forward(angles)
            points.append({"angles": angles, "measured": [round(place[k]) for k in "xyz"]})       # a ruler shows whole millimetres
        error = lambda arm: max(math.dist([arm.forward(p["angles"])[k] for k in "xyz"], p["measured"]) for p in points)
        better = Geometry(LIMITS, corrected(ZERO, points, self.arm), 128.6)
        self.assertGreater(error(self.arm), 5)
        self.assertLess(error(better), 2)


class PlannerTest(unittest.TestCase):
    def setUp(self):
        self.arm = Geometry(LIMITS, ZERO, 128.6)
        self.planner = Planner(self.arm, PLACE, SCENE)

    def no(self, code, start, point, **params):
        with self.assertRaises(No) as caught:
            self.planner.plan(start, point)
        self.assertEqual(caught.exception.code, code)
        for name, value in params.items():
            self.assertEqual(caught.exception.params[name], value)
        return caught.exception.params

    def test_five_places_for_the_ruler_one_after_another(self):
        start = REST
        for place in RULER:
            route = self.planner.plan(start, at(*place))
            self.assertEqual(route[0], start)
            end = self.arm.forward(route[-1])
            self.assertLess(math.dist([end[k] for k in "xyz"], [at(*place)[k] for k in "xyz"]), 0.01)
            self.assertAlmostEqual(end["tilt"], -90)
            for angles in between(route):
                self.assertEqual(outside(PLACE, self.arm, angles)[0], 0)
                self.assertLessEqual(self.planner.hits(angles)[1], 1)
            start = route[-1]

    def test_an_arm_that_lies_on_itself_may_unfold(self):
        """Without power the arm sinks until its parts touch. It must be possible to leave such a pose."""
        planner = Planner(Geometry([(-118.8, 118.8), (-111, 111), (-110, 110), *LIMITS[3:]], ZERO, 128.6), PLACE, SCENE)
        lying = [12.1, -110.2, 109.4, 52, -1.9, 19]
        self.assertEqual(planner.hits(lying)[0], "itself")
        route = planner.plan(lying, at(150, -50, 60))
        self.assertLess(planner.hits(route[-1])[1], 1)

    def test_a_short_way_is_a_straight_line(self):
        start = self.planner.plan(REST, at(150, -50, 40))[-1]
        line = [self.arm.forward(angles) for angles in between(self.planner.plan(start, at(200, -50, 40)))]
        self.assertLess(max(abs(p["y"] - line[0]["y"]) for p in line), 0.5)
        self.assertLess(max(abs(p["z"] - line[0]["z"]) for p in line), 0.5)

    def test_every_refusal_says_why(self):
        self.no("point_table", REST, at(158, 29, -5), mm=5)
        self.no("point_zone", REST, at(500, 0, 50), side="ahead", mm=145)
        self.no("point_zone", REST, at(100, -330, 50), side="right", mm=10)
        self.no("tilt_limits", REST, at(158, 29, 60, tilt=120))
        far = self.no("point_far", REST, at(330, 0, 5))
        self.assertAlmostEqual(far["reach"] + far["mm"], 330 + 64.6 - AXIS, delta=1)
        self.assertGreater(far["tilts"][0], -90)                                   # with less tilt it reaches further
        self.assertIsNotNone(self.arm.solve(at(330, 0, 5, tilt=far["tilts"][0])))
        self.no("point_near", REST, at(158, 29, 60, tilt=0))
        self.no("point_joint", REST, at(-80, 20, 20), joint="shoulder_pan")
        self.no("point_tilt", REST, at(158, 29, 300))
        self.no("point_thing_touched", REST, at(150, 150, 5), thing="box")

    def test_a_box_in_the_way(self):
        start = self.planner.plan(REST, at(*RIGHT, tilt=-70))[-1]
        self.no("way_thing", start, at(*LEFT, tilt=-70), thing="box")
        self.planner.arrange(self.arm, PLACE, SCENE | {"things": SCENE["things"][:1]})
        self.planner.plan(start, at(*LEFT, tilt=-70))

    def test_a_movement_of_points_is_looked_along(self):
        left, right = ([*self.arm.solve(at(*place, tilt=-70)), 1.2] for place in (LEFT, RIGHT))
        self.planner.look_along([right, [*self.arm.solve(at(190, 0, 40)), 1.2]])
        with self.assertRaises(No) as caught:
            self.planner.look_along([[*self.arm.solve(at(190, 0, 40)), 1.2], right, left])
        self.assertEqual((caught.exception.code, caught.exception.params), ("way_thing", {"thing": "box", "step": 2}))

    def test_another_table_and_zone(self):
        high = PLACE | {"table": 20.0}
        self.planner.arrange(self.arm, high, SCENE)
        self.no("point_table", REST, at(158, 29, 10), mm=13)
        self.planner.arrange(self.arm, PLACE | {"zone": {"x": [-60, 200], "y": [-320, 320], "top": 420}}, SCENE)
        self.no("point_zone", REST, at(158, 29, 10), side="ahead", mm=23)


class ZoneTest(unittest.TestCase):
    """The last word belongs to the safety module, whatever the planner has said."""

    def safety(self, start, guarded):
        arm, safety = Geometry(LIMITS, ZERO, 128.6), Safety(LIMITS, [90] * 6)
        safety.zone = lambda angles: outside(PLACE, arm, angles)
        safety.switch_on(start)
        safety.lead("point", 60, 0.0, streams=True, guarded=guarded)
        return arm, safety

    def drive(self, start, goal, guarded=True):
        arm, safety = self.safety(start, guarded)
        lowest, now = 999, 0.0
        for _ in range(150):
            now += 1 / 30
            safety.want("point", goal, now)
            reason = safety.watch(now, Facts())
            if reason:
                return reason, lowest
            safety.step(now, list(safety.command))
            lowest = min(lowest, arm.lowest(safety.command))
        return None, lowest

    def test_the_gripper_does_not_go_below_the_table(self):
        arm = Geometry(LIMITS, ZERO, 128.6)
        above = [*arm.solve(at(158, 0, 40)), 1.2]
        below = [above[0], above[1] + 35, *above[2:]]
        self.assertLess(arm.lowest(below), -20)
        reason, lowest = self.drive(above, below)
        self.assertEqual((reason.code, reason.params), ("zone", {"side": "below"}))
        self.assertGreater(lowest, PLACE["table"] - 3.01)
        self.assertIsNone(self.drive(above, below, guarded=False)[0])          # the leader may press on the table, people do it on purpose

    def test_an_arm_that_stands_outside_may_come_in(self):
        arm = Geometry(LIMITS, ZERO, 128.6)
        above = [*arm.solve(at(158, 0, 40)), 1.2]
        below = [above[0], above[1] + 35, *above[2:]]
        self.assertIsNone(self.drive(below, above)[0])


class TableTest(unittest.TestCase):
    def test_numbers_are_kept_inside_their_limits(self):
        thing = clean_scene(SCENE | {"things": [SCENE["things"][0] | {"shape": "box", "mass": 9999, "x": -500, "turn": 500, "size": [1, 9999, 30]}]})["things"][0]
        self.assertEqual([thing[key] for key in ("mass", "x", "y", "turn", "size")], [1000, -50, 29, 180, [5, 400, 30]])
        self.assertEqual(clean_scene(SCENE), clean_scene(clean_scene(SCENE)))
        place = clean_place(PLACE | {"zone": {"x": [300, -9999], "y": [-100, 100], "top": 9999}})
        self.assertEqual(place["zone"], {"x": [-450, 300], "y": [-100, 100], "top": 550})
        with self.assertRaises(ValueError):
            clean_place(PLACE | {"zone": {"x": [0, 10], "y": [-100, 100], "top": 400}})
        for bad in ({}, SCENE | {"light": "bright"}, SCENE | {"things": None}, SCENE | {"things": [{}]}, SCENE | {"things": [SCENE["things"][0]] * 2}):
            with self.assertRaises((KeyError, TypeError, ValueError)):
                clean_scene(bad)

    def test_limits_of_the_calibration(self):
        self.assertEqual(len(limits_of(CALIBRATION["follower"])), 6)


if __name__ == "__main__":
    unittest.main()
