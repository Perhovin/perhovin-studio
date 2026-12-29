import math
import random
import unittest

from studio.safety import CAMERA_SILENT, GOAL_SILENT, HEAT_MARGIN, JOINTS, LONGEST_STEP, SETTLE, STUCK, VOLTS, Facts, Reason, Refused, Safety

ANGLES = [(-100, 100)] * 5 + [(0, 100)]
TOP = [60, 80, 100, 120, 40, 90]
STEP = 1 / 30


class Follower:
    """Goes to its goal at once, unless something holds a joint."""

    def __init__(self, position):
        self.position, self.held = list(position), {}

    def go(self, goal):
        self.position = [self.held.get(i, g) for i, g in enumerate(goal)]


class SafetyTest(unittest.TestCase):
    def setUp(self):
        self.safety = Safety(ANGLES, TOP)
        self.arm = Follower([10, -20, 30, 0, 5, 50])
        self.now = 100.0
        self.safety.step(self.now, self.arm.position)
        self.safety.switch_on(self.arm.position)

    def run_for(self, seconds, goal=None, source="sliders"):
        steps = []
        for _ in range(round(seconds / STEP)):
            self.now += STEP
            if goal is not None:
                self.safety.want(source, goal, self.now)
            before = list(self.safety.command)
            command = self.safety.step(self.now, self.arm.position)
            steps.append([c - b for c, b in zip(command, before)])
            self.arm.go(command)
        return steps

    def test_switching_on_keeps_the_pose(self):
        self.assertEqual(self.safety.command, [10, -20, 30, 0, 5, 50])
        self.run_for(1)
        self.assertEqual(self.arm.position, [10, -20, 30, 0, 5, 50])

    def test_switching_on_needs_a_known_pose(self):
        with self.assertRaises(Refused):
            Safety(ANGLES, TOP).switch_on(None)

    def test_nothing_is_sent_with_motors_off(self):
        self.safety.switch_off()
        self.assertIsNone(self.safety.step(self.now + STEP, self.arm.position))
        with self.assertRaises(Refused) as caught:
            self.safety.lead("sliders", 30, self.now)
        self.assertEqual(caught.exception.code, "motors_off")

    def test_goals_without_a_source_are_ignored(self):
        self.assertFalse(self.safety.want("sliders", [0] * 6, self.now))
        self.safety.lead("sliders", 30, self.now)
        self.assertFalse(self.safety.want("model", [0] * 6, self.now))
        self.assertEqual(self.safety.goal, [10, -20, 30, 0, 5, 50])

    def test_broken_goals_are_ignored(self):
        self.safety.lead("sliders", 30, self.now)
        for goal in ([math.nan] * 6, [0, 0, math.inf, 0, 0, 0], [0] * 5, []):
            self.assertFalse(self.safety.want("sliders", goal, self.now))
        self.run_for(0.3)
        self.assertEqual(self.arm.position, [10, -20, 30, 0, 5, 50])

    def test_speed_and_limits_hold_for_any_goals(self):
        random.seed(1)
        self.safety.narrow([(-50, 50)] * 5 + [(10, 90)])
        for speed in (5, 30, 1000):
            self.safety.lead("model", speed, self.now, streams=True)
            for _ in range(300):
                self.now += random.choice([0.001, STEP, STEP, 0.05, 0.5, 7])
                self.safety.want("model", [random.uniform(-500, 500) for _ in JOINTS], self.now)
                before = list(self.safety.command)
                self.arm.go(self.safety.step(self.now, self.arm.position))
                for i, (a, b) in enumerate(zip(before, self.safety.command)):
                    self.assertLessEqual(abs(b - a), min(speed, TOP[i]) * LONGEST_STEP + 1e-9)
                    self.assertTrue((-50 <= b <= 50) if i < 5 else (10 <= b <= 90))

    def test_an_arm_outside_the_limits_only_moves_back_inside(self):
        self.arm.position = [70, 0, 0, 0, 0, 50]
        self.safety.switch_on(self.arm.position)
        self.safety.narrow([(-50, 50)] * 5 + [(0, 100)])
        self.safety.lead("sliders", 30, self.now)
        steps = self.run_for(1.5, [90, 0, 0, 0, 0, 50])
        self.assertTrue(all(step[0] <= 0 for step in steps))
        self.assertEqual(self.arm.position[0], 50)

    def test_limits_can_only_be_narrowed(self):
        self.safety.narrow([(-500, 500)] * 6)
        self.assertEqual(self.safety.allowed, self.safety.angles)
        for wrong in ([(50, -50)] * 6, [(20, 20)] * 6, [(200, 300)] * 6, [(math.nan, 5)] * 6, [(-5, 5)] * 5):
            with self.assertRaises(ValueError):
                self.safety.narrow(wrong)
        self.assertEqual(self.safety.allowed, self.safety.angles)

    def test_a_blocked_joint_is_not_pushed_further(self):
        self.arm.held = {0: 10}
        self.safety.lead("sliders", 30, self.now)
        self.run_for(STUCK, [90, 0, 0, 0, 0, 50])
        self.assertLessEqual(self.safety.command[0] - 10, 30 * 0.3 + 1e-9)
        self.assertEqual(self.arm.position[1:], [0, 0, 0, 0, 50])
        self.assertIsNone(self.safety.watch(self.now, Facts()))
        self.run_for(1, [0, 0, 0, 0, 0, 50])
        self.assertAlmostEqual(self.safety.command[0], 1, delta=1.1)   # it may always go back

    def test_a_joint_that_does_not_get_on_stops_the_arm_and_is_named(self):
        self.arm.held = {1: -20}
        self.safety.lead("sliders", 30, self.now)
        self.run_for(2 + STUCK, [30, 40, 30, 0, 5, 50])
        self.assertEqual(self.safety.watch(self.now, Facts()), Reason("blocked", {"joint": "shoulder_lift"}))
        self.assertEqual(self.safety.source, "sliders")

    def test_the_gripper_squeezes_what_it_holds_and_the_movement_ends(self):
        """In the 30 episodes the goal of the gripper was up to 19 % further than the tube let it."""
        self.arm.held = {5: 40}
        self.safety.lead("sliders", 30, self.now)
        self.run_for(1, [10, -20, 30, 0, 5, 0])
        self.assertAlmostEqual(self.safety.command[5], 20, delta=1)
        self.run_for(STUCK + 0.2)
        self.assertIsNone(self.safety.source)
        self.run_for(1)
        self.assertAlmostEqual(self.safety.command[5], 20, delta=1)

    def test_limits_narrowed_on_the_way_hold_at_once(self):
        self.safety.lead("sliders", 30, self.now)
        self.run_for(0.3, [90, -20, 30, 0, 5, 50])
        self.safety.narrow([(-100, 40)] + [(-100, 100)] * 4 + [(0, 100)])
        self.run_for(4)
        self.assertEqual(self.arm.position[0], 40)

    def test_stop_holds_the_measured_pose(self):
        self.safety.lead("sliders", 30, self.now)
        self.run_for(0.5, [90, 0, 0, 0, 0, 50])
        self.arm.position[0] -= 2
        real = list(self.arm.position)
        self.assertTrue(self.safety.stop(Reason("you_button"), real))
        self.assertFalse(self.safety.stop(Reason("late"), [0] * 6))
        self.assertEqual(self.safety.stopped.code, "you_button")
        self.run_for(1, [90, 0, 0, 0, 0, 50])
        self.assertEqual(self.arm.position, real)
        with self.assertRaises(Refused) as caught:
            self.safety.lead("sliders", 30, self.now)
        self.assertEqual(caught.exception.code, "stopped")

    def test_the_arm_does_not_go_on_by_itself_after_stop(self):
        self.safety.lead("sliders", 30, self.now)
        self.run_for(0.5, [90, 0, 0, 0, 0, 50])
        self.safety.stop(Reason("you_button"), self.arm.position)
        self.arm.position[2] += 4            # somebody moved it
        real = list(self.arm.position)
        self.safety.resume(real)
        self.run_for(1, [90, 0, 0, 0, 0, 50])
        self.assertEqual(self.arm.position, real)

    def test_a_movement_ends_by_itself(self):
        self.safety.lead("sliders", 30, self.now)
        self.safety.want("sliders", [20, -20, 30, 0, 5, 50], self.now)
        self.run_for(10 / 30 + SETTLE - 0.1)
        self.assertEqual(self.safety.source, "sliders")
        self.run_for(0.3)
        self.assertIsNone(self.safety.source)
        self.assertEqual(self.arm.position[0], 20)

    def test_a_silent_arm_that_was_moved_is_not_pulled_back(self):
        self.now += 5
        self.arm.position = [40, 0, 0, 0, 0, 50]
        self.assertEqual(self.safety.step(self.now, self.arm.position), [40, 0, 0, 0, 0, 50])

    def test_every_rule_has_its_reason(self):
        good = dict(volts=[11.9] * 6, volt_limits=(10.8, 13.2), heat=[30] * 6, heat_limits=[70] * 6, alarms=[0] * 6, camera_ages={"front": 0.03})
        broken = {
            "window_closed": dict(window="closed"), "window_frozen": dict(window="frozen"), "program_silent": dict(program_age=0.6),
            "arm_silent": dict(arm_age=0.25), "camera_silent": dict(camera_ages={"front": CAMERA_SILENT + 0.1}),
            "voltage": dict(volts=[11.9] * 5 + [9.0]), "hot": dict(heat=[30, 30, 70 - HEAT_MARGIN, 30, 30, 30]), "alarm": dict(alarms=[0, 32, 0, 0, 0, 0]),
        }
        self.assertIsNone(self.safety.watch(self.now, Facts(window="closed")))     # nothing moves, nothing to stop
        self.safety.lead("sliders", 30, self.now)
        self.assertIsNone(self.safety.watch(self.now, Facts(**good)))
        for code, change in broken.items():
            self.assertEqual(self.safety.watch(self.now, Facts(**good | change)).code, code)

    def test_voltage_and_heat_need_three_readings_in_a_row(self):
        self.safety.lead("sliders", 30, self.now)
        for change in (dict(volts=[11.9] * 5 + [9.9], volt_limits=VOLTS["follower"]), dict(volts=[11.9] * 5 + [13.3], volt_limits=VOLTS["follower"]), dict(heat=[30] * 5 + [82], heat_limits=[70] * 6)):
            self.assertEqual([bool(self.safety.watch(self.now, Facts(**change, odd=odd))) for odd in (1, 2, 3, 4)], [False, False, True, True], change)
        self.assertIsNone(self.safety.watch(self.now, Facts(volts=[11.9] * 5 + [10.6], volt_limits=VOLTS["follower"])), "the arm goes on at 10.6 V")
        self.assertEqual(self.safety.watch(self.now, Facts(alarms=[0, 32, 0, 0, 0, 0], odd=0)).code, "alarm", "an alarm of a motor needs only one")
        self.assertEqual(self.safety.watch(self.now, Facts(arm_age=0.25, odd=0)).code, "arm_silent")

    def test_only_the_overload_of_the_gripper_goes_on(self):
        self.safety.lead("sliders", 30, self.now)
        fine = dict(heat=[30] * 6, heat_limits=[70] * 6)
        for i, joint in enumerate(JOINTS):
            for bit in (1, 2, 4, 8, 32, 32 | 4, 32 | 8):
                found = self.safety.watch(self.now, Facts(**fine, alarms=[bit if k == i else 0 for k in range(6)]))
                if (joint, bit) == ("gripper", 32):
                    self.assertIsNone(found)
                else:
                    self.assertEqual((found.code, found.params), ("alarm", {"joint": joint}), (joint, bit))
        self.assertEqual(self.safety.watch(self.now, Facts(alarms=[0, 32, 0, 0, 0, 32])).params, {"joint": "shoulder_lift"}, "another joint still counts beside it")
        self.assertEqual(self.safety.watch(self.now, Facts(heat=[30] * 5 + [60], heat_limits=[70] * 6, alarms=[0] * 5 + [32])).code, "hot", "a hot gripper still stops the arm")
        self.assertEqual(self.safety.watch(self.now, Facts(volts=[11.9] * 5 + [9.0], volt_limits=(10.8, 13.2), alarms=[0] * 5 + [32])).code, "voltage")

    def test_late_goals_stop_only_a_source_that_streams(self):
        self.safety.lead("sliders", 30, self.now)
        self.assertIsNone(self.safety.watch(self.now + 9, Facts()))
        self.safety.lead("model", 30, self.now, streams=True)
        self.assertIsNone(self.safety.watch(self.now + GOAL_SILENT - 0.01, Facts()))
        self.assertEqual(self.safety.watch(self.now + GOAL_SILENT + 0.01, Facts()).code, "late")


if __name__ == "__main__":
    unittest.main()
