"""Leader, poses, movements, calibration and the time of the stop, with the virtual arm."""
import json
import tempfile
import time
import unittest
from unittest import mock

from bench import CALIBRATION, REST, Bench, Key, make_dataset
from studio import arm_process
from studio.calibrating import Calibrating
from studio.episodes import Episodes
from studio.guides import Steps, StopWatch
from studio.safety import JOINTS

UP = [20.0, -70.0, 70.0, 40.0, 10.0, 50.0]


class Guided(unittest.TestCase):
    def setUp(self):
        self.key = Key()
        self.bench = Bench(key=self.key)
        self.addCleanup(self.bench.close)
        self.assertIsNotNone(self.bench.ready())
        self.world, self.safety, self.follower = self.bench.devices, self.bench.loop.safety, self.bench.loop.arm.follower
        self.bench.do("speed", value=60)

    def event(self, code):
        return next((content["params"] for kind, content in reversed(self.bench.outbox.sent) if kind == "event" and content["code"] == code), None)

    def near(self, goal, delta=1.0):
        self.assertLess(max(abs(a - b) for a, b in zip(self.follower.position, goal)), delta, self.follower.position)

    def move(self, *steps):
        return self.bench.do("move", name="test", key="k", steps=[{"angles": angles, "speed": speed, "pause": pause} for angles, speed, pause in steps])


class LeaderTest(Guided):
    def follow(self):
        self.bench.do("power", on=True)
        self.world.angles["leader"] = list(UP)
        self.assertIsNone(self.bench.do("follow"))

    def test_first_slowly_then_at_once(self):
        self.follow()
        self.bench.run(0.2)
        self.assertLess(self.follower.position[0], REST[0] + 60 * 0.25)
        self.assertIsNone(self.bench.loop._session(time.perf_counter())["seconds"])
        self.assertIsNotNone(self.bench.run(2, lambda: self.bench.loop.guide.joined_at))
        self.bench.run(0.6)
        self.near(UP)
        self.world.angles["leader"][0] = 45                 # faster than the slider speed now
        self.bench.run(0.7)
        self.assertGreater(self.follower.position[0], 20 + 60 * 0.35)
        self.bench.do("finish")
        self.bench.run(0.1)
        self.assertEqual(self.event("leader_finished")["errors"], 0)
        self.assertFalse(self.key.watching)

    def test_the_leader_cable(self):
        self.follow()
        self.bench.run(0.3)
        self.bench.do("fault", name="leader_cable", on=True)
        self.assertIsNotNone(self.bench.run(0.5, lambda: self.safety.stopped))
        self.assertEqual(self.safety.stopped.code, "leader_silent")

    def test_a_leader_beyond_the_limits(self):
        self.bench.do("limits", value=[[-10, 10]] + [[-180, 180]] * 4 + [[0, 100]])
        self.follow()
        self.bench.run(2.5)
        self.near([10] + UP[1:])

    def test_the_invisible_hand_plays_the_recorded_episodes(self):
        with tempfile.TemporaryDirectory() as folder:
            self.world.episodes = Episodes(make_dataset(folder))
            self.bench.do("power", on=True)
            self.bench.do("speed", value=90)
            self.bench.do("follow")
            seen, shown = [], set()
            self.bench.run(4.5, lambda: seen.append((self.world.angles["leader"][1], self.follower.position[1])) or shown.add(self.world.shown) or False)
            self.assertAlmostEqual(max(leader for leader, _ in seen), -50, delta=2)      # the highest place of the short episodes
            self.assertAlmostEqual(max(follower for _, follower in seen), -50, delta=6)
            self.assertGreater(len(shown), 60, "the pictures belong to the angles")
            self.bench.do("finish")
            self.bench.run(0.1)
            place = list(self.world.angles["leader"])
            self.bench.run(0.3)
            self.assertEqual(self.world.angles["leader"], place)
            self.bench.close()

    def test_refusals(self):
        self.assertEqual(self.bench.do("follow"), {"refused": "motors_off"})
        self.bench.do("power", on=True)
        self.bench.do("fault", name="leader_cable", on=True)
        self.bench.run(0.1)
        self.assertEqual(self.bench.do("follow"), {"refused": "no_leader"})

    def test_a_leader_that_holds_is_let_go(self):
        self.world.torque["leader"] = 1
        self.bench.run(1.1)
        self.follow()
        self.assertEqual(self.world.torque["leader"], 0)


class MovementTest(Guided):
    def test_poses_speed_and_pause(self):
        self.assertEqual(self.move((UP, 60, 0)), {"refused": "motors_off"})
        self.bench.do("power", on=True)
        self.assertIsNone(self.move((UP, 60, 0.5), (REST, 60, 0)))
        halfway = max(abs(a - b) for a, b in zip(UP, REST)) / 60 / 2
        self.bench.run(halfway + 4 / 30)
        parts = [(q - a) / (b - a) for q, a, b in zip(self.follower.position, REST, UP)]
        self.assertLess(max(parts) - min(parts), 0.08, "all joints are equally far")
        self.assertAlmostEqual(parts[0], 0.5, delta=0.12)
        self.assertIsNotNone(self.bench.run(6, lambda: self.safety.source is None))
        self.bench.run(0.5)
        self.near(REST)
        self.assertEqual({name: self.event("movement_finished")[name] for name in ("name", "key")}, {"name": "test", "key": "k"})
        self.assertEqual(len(self.event("movement_finished")["places"]), 3)       # the start and both poses

    def test_a_blocked_arm_gives_up_and_says_which_joint(self):
        self.bench.do("power", on=True)
        move = self.world.move
        def blocked():
            move()
            self.world.angles["follower"][0] = min(self.world.angles["follower"][0], 5)
        self.world.move = blocked
        self.move((UP, 60, 0))
        self.assertIsNotNone(self.bench.run(4, lambda: self.safety.stopped))
        self.assertEqual((self.safety.stopped.code, self.safety.stopped.params), ("blocked", {"joint": "shoulder_pan"}))

    def test_stop_in_every_way_of_moving_and_its_time(self):
        for way in ("sliders", "leader", "movement"):
            self.bench.do("power", on=True)
            self.world.angles["leader"] = list(UP)
            goal = REST if self.follower.position[0] > 10 else UP
            self.world.angles["leader"] = list(goal)
            {"sliders": lambda: self.bench.do("slide", goal=goal), "leader": lambda: self.bench.do("follow"), "movement": lambda: self.move((goal, 60, 0))}[way]()
            self.bench.run(0.25)
            self.bench.do("stop")
            self.bench.run(1.2)
            found = self.event("stop_measured")
            self.assertEqual(found["way"], way)
            self.assertLess(found["ms"], 500)
            self.assertGreater(found["speed"], 5)
            self.bench.do("resume")

    def test_every_pose_is_reached_before_the_next_one(self):
        """Otherwise a gripper would close while the arm is still on its way. The base here is slower than the movement was told."""
        self.safety.top_speed[0] = 40
        self.bench.do("power", on=True)
        corner, seen = [40, *REST[1:]], []
        self.move((corner, 90, 0), (REST, 90, 0), (corner, 90, 0))
        self.assertIsNotNone(self.bench.run(6, lambda: seen.append(self.follower.position[0]) or self.safety.source is None))
        there = next(i for i, angle in enumerate(seen) if angle > 38)
        back = next(i for i, angle in enumerate(seen) if i > there and angle < 2)
        self.assertGreater(seen[-1], 39)
        self.assertGreater((back - there) / 30, 36 / 40, "not faster than the joint may turn")

    def test_an_arm_that_hangs_a_little_lower_still_reaches_its_poses(self):
        steps, now = Steps([{"angles": [0, 20, 0, 0, 0, 0], "speed": 40, "pause": 0}] * 2, [0.0] * 6, [(-100, 100)] * 6, [90] * 6), 0.0
        while now < 5 and steps.goal(now, [0, 17.5, 0, 0, 0, 0]) is not None:
            now += 1 / 30
        self.assertAlmostEqual(now, 0.5 + 0.5 + 0.5 + 0.5, delta=0.2)

    def test_the_time_counts_from_the_press(self):
        self.bench.do("power", on=True)
        for pressed, expected in ((0.2, (190, 700)), (30, (0, 499)), ("nonsense", (0, 499)), (float("nan"), (0, 499)), (-10 ** 400, (0, 499)), (None, (0, 499))):
            self.bench.do("slide", goal=REST if self.follower.position[0] > 10 else UP)
            self.bench.run(0.25)
            self.bench.do("stop", at=(time.time() - pressed) * 1000 if isinstance(pressed, (int, float)) and abs(pressed) < 99 else pressed)
            self.assertIsNotNone(self.safety.stopped, pressed)           # whatever else is in the message, the arm stops
            self.bench.run(1.2)
            low, high = expected
            self.assertTrue(low <= self.event("stop_measured")["ms"] <= high, (pressed, self.event("stop_measured")))
            self.bench.outbox.sent.clear()
            self.bench.do("resume")
        self.bench.do("slide", goal=UP if self.follower.position[0] < 10 else REST)
        self.bench.run(0.25)
        self.key.pressed_at = time.perf_counter() - 0.2
        self.key.pressed.set()
        self.bench.run(1.2)
        self.assertGreater(self.event("stop_measured")["ms"], 190)

    def test_the_time_of_the_stop(self):
        watch = StopWatch("sliders", 10.0, [0.0] * 6, [1.0] + [0.0] * 5, 0.033)
        result, q = None, 1.0
        for i in range(1, 40):
            q = min(1.0 + i, 4.0)
            result = result or watch.look(10.0 + i / 30, [q] + [0.0] * 5)
        self.assertEqual((result["ms"], result["degrees"], result["speed"]), (100, 3.0, 30))

    def test_bad_steps(self):
        self.bench.do("power", on=True)
        nan = float("nan")
        for steps in ([], [{"angles": [1, 2], "speed": 30, "pause": 0}], [{"angles": UP}], [{"angles": [nan] * 6, "speed": 30, "pause": 0}],
                      [{"angles": UP, "speed": 0, "pause": 0}], [{"angles": UP, "speed": -5, "pause": 0}], [{"angles": UP, "speed": nan, "pause": 0}], [{"angles": UP, "speed": 30, "pause": float("inf")}]):
            self.assertEqual(self.bench.do("move", name="x", steps=steps), {"refused": "bad_command"}, steps)
        self.assertIsNone(self.safety.source)


class PowerTest(Guided):
    def test_the_real_arm_asks_to_get_ready_first(self):
        self.world.kind = "real"
        self.assertEqual(self.bench.do("power", on=True), {"refused": "remind"})
        self.assertEqual(self.bench.do("power", on=True, ready="yes"), {"refused": "remind"})
        self.assertFalse(self.safety.power)
        self.assertEqual(self.world.torque["follower"], 0)
        self.assertIsNone(self.bench.do("power", on=True, ready=True))
        self.assertTrue(self.safety.power)

    def test_the_laptop_stays_awake_while_the_real_arm_is_held(self):
        self.world.kind = "real"
        with mock.patch.object(arm_process, "stay_awake") as awake:
            self.bench.run(0.1)
            self.bench.do("power", on=True, ready=True)
            self.bench.run(0.2)
            self.bench.do("power", on=False)
            self.bench.run(0.2)
        self.assertEqual([call.args for call in awake.call_args_list], [(True,), (False,)])

    def test_a_short_loss_of_power_is_noticed_before_the_next_goal(self):
        """The motors start anew without torque. The arm has sunk meanwhile and must not be pulled back."""
        self.bench.do("power", on=True)
        self.bench.do("slide", goal=UP)
        self.bench.run(0.4)
        self.bench.run(1.0, lambda: self.bench.loop.clock() - self.follower._health_at < 0.05)      # the next regular look is a second away
        self.world.torque["follower"] = 0
        self.follower._bad = 1                              # one answer was lost
        self.bench.run(0.05)
        self.assertFalse(self.safety.power)
        self.assertIn("motors_lost", self.bench.outbox.codes("event"))

    def test_switching_on_twice_does_not_undo_a_stop(self):
        self.bench.do("power", on=True)
        self.bench.do("stop")
        self.assertIsNone(self.bench.do("power", on=True))
        self.assertIsNotNone(self.safety.stopped)

    def test_when_the_motors_are_not_released_the_arm_stands(self):
        self.bench.do("power", on=True)
        self.bench.do("slide", goal=UP)
        self.bench.run(0.3)
        with mock.patch.object(self.follower, "release", side_effect=ConnectionError("no answer")):
            self.follower.release.__name__ = "release"
            self.assertEqual(self.bench.do("power", on=False), {"refused": "motors_failed"})
        self.assertTrue(self.safety.power)
        self.assertIsNone(self.safety.source, "nothing moves while the STOP key is given back")

    def test_joints_beyond_their_limit_are_named(self):
        with mock.patch.object(self.follower, "hold", side_effect=arm_process.Outside(["elbow_flex"])):
            self.assertEqual(self.bench.do("power", on=True), {"refused": "outside", "params": {"joints": ["elbow_flex"]}})
        self.assertFalse(self.safety.power)

    def test_without_a_camera_the_arm_can_still_be_brought_home(self):
        self.bench.do("speed", value=20)
        self.bench.do("power", on=True)
        self.bench.do("slide", goal=UP)
        self.bench.do("fault", name="camera_cable", on=True)
        self.assertIsNotNone(self.bench.run(2, lambda: self.safety.stopped))
        self.assertEqual(self.safety.stopped.code, "camera_silent")
        self.bench.do("resume")
        self.bench.do("slide", goal=REST)
        self.assertIsNotNone(self.bench.run(4, lambda: self.safety.source is None))
        self.assertIsNone(self.safety.stopped)
        self.near(REST)
        self.bench.do("fault", name="camera_cable", on=False)                 # it came back, so it counts again
        self.assertIsNotNone(self.bench.ready())
        self.bench.do("slide", goal=UP)
        self.bench.do("fault", name="camera_cable", on=True)
        self.assertIsNotNone(self.bench.run(2, lambda: self.safety.stopped))

    def test_a_mistake_in_one_command_does_not_end_the_loop(self):
        with mock.patch.object(self.bench.loop, "_do_speed", side_effect=ZeroDivisionError):
            self.assertEqual(self.bench.do("speed", value=30), {"refused": "bad_command"})


class CalibrationTest(Guided):
    def do(self, step, role="follower"):
        return self.bench.do("calibrate", role=role, step=step)

    def test_the_scale_shows_the_joints_now(self):
        self.do("begin")
        self.bench.run(0.1)
        state = self.bench.loop.state(time.perf_counter())["calibrating"]
        self.assertEqual(state["step"], "middle")
        self.assertLess(max(map(abs, state["now"])), 1, "the hand stands where the old 0° is")
        self.do("middle")
        self.bench.run(1.6)                                # a quarter of the sweep
        state = self.bench.loop.state(time.perf_counter())["calibrating"]
        self.assertGreater(state["now"][0], 90)
        self.assertEqual(state["low"][0] < state["now"][0] <= state["high"][0], True)

    def test_a_scale_that_went_over_its_edge_is_refused(self):
        self.do("begin"), self.do("middle")
        work = self.bench.loop.arm.follower.calibrating
        self.bench.run(4.9)
        work.look([4090] + [2047] * 5)
        work.look([5] + [2047] * 5)
        self.assertEqual(self.do("compare"), {"refused": "calibration_jumped", "params": {"joints": ["shoulder_pan"]}})
        self.assertIsNone(self.do("cancel"))
        self.assertEqual(self.world.registers["follower"], CALIBRATION["follower"])

    def test_the_first_reading_after_the_middle_is_not_a_jump(self):
        old = CALIBRATION["follower"]
        work = Calibrating(old, old)
        work.look([4000] * 6)
        work.middle_set(old)
        work.look([2047] * 6)
        self.assertEqual(work.jumped, set())

    def test_all_steps_and_the_motors_get_the_old_one_back(self):
        for role in ("follower", "leader"):
            self.assertIsNone(self.do("begin", role))
            self.assertEqual(self.do("compare", role), {"refused": "bad_command"})
            self.assertIsNone(self.do("middle", role))
            self.bench.run(0.1)
            self.assertEqual(self.do("compare", role)["refused"], "calibration_short")
            self.bench.run(4.9)
            self.assertIsNone(self.do("compare", role))
            json.dumps(self.bench.loop.state(time.perf_counter()))
            self.assertIsNone(self.do("save", role))
            sent = next(content for kind, content in reversed(self.bench.outbox.sent) if kind == "calibrated")
            self.assertEqual((sent["role"], sent["virtual"], list(sent["calibration"])), (role, True, list(JOINTS)))
            self.assertAlmostEqual(sent["calibration"]["elbow_flex"]["range_max"] - sent["calibration"]["elbow_flex"]["range_min"], 2500, delta=30)
            self.assertEqual(self.world.registers[role], CALIBRATION[role])
            self.bench.run(0.1)
            self.assertIsNotNone(self.bench.loop.arm.links[role].position)

    def test_cancel_and_close_return_the_old_one(self):
        for end in (lambda: self.do("cancel"), self.bench.loop.close):
            self.do("begin"), self.do("middle")
            self.assertNotEqual(self.world.registers["follower"], CALIBRATION["follower"])
            end()
            self.assertEqual(self.world.registers["follower"], CALIBRATION["follower"])

    def test_no_calibration_with_power_and_no_power_while_calibrating(self):
        self.bench.do("power", on=True)
        self.assertEqual(self.do("begin"), {"refused": "motors_on"})
        self.bench.do("power", on=False)
        self.do("begin")
        self.bench.run(0.1)
        self.assertEqual(self.bench.do("power", on=True), {"refused": "calibrating"})
        self.assertEqual(self.do("begin", "leader"), {"refused": "calibrating"})
        self.assertEqual(self.bench.do("use", arm="real"), {"refused": "calibrating"})

    def test_an_interrupted_one_is_noticed_and_repaired(self):
        self.do("begin"), self.do("middle")
        self.bench.do("fault", name="follower_cable", on=True)
        self.bench.run(0.2)
        self.bench.do("fault", name="follower_cable", on=False)
        self.assertIsNotNone(self.bench.run(4, lambda: "calibration follower" in self.bench.problems))
        self.assertEqual(self.bench.do("power", on=True), {"refused": "calibration_differs"})
        self.assertEqual(self.do("begin"), {"refused": "calibration_differs"})
        self.assertIsNone(self.bench.do("calibration_write", role="follower"))
        self.assertEqual(self.world.registers["follower"], CALIBRATION["follower"])
        self.assertIsNone(self.bench.do("power", on=True))


if __name__ == "__main__":
    unittest.main()
