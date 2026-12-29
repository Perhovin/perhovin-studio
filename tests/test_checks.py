"""“Check everything” with drawn pictures and made-up measurements."""
import re
import unittest
from pathlib import Path

import cv2
import numpy as np

from bench import scene
from studio import checks, devices
from studio.safety import VOLTS


def table():
    """Something like the table from above: a mat, a box and small marks."""
    picture = np.full((480, 640, 3), (190, 160, 120), np.uint8)
    cv2.rectangle(picture, (60, 90), (560, 470), (40, 90, 100), -1)
    cv2.rectangle(picture, (120, 20), (430, 210), (200, 155, 105), -1)
    cv2.rectangle(picture, (150, 50), (400, 180), (150, 110, 70), -1)
    for x, y in np.random.default_rng(3).integers((70, 220), (550, 460), (60, 2)):
        cv2.circle(picture, (int(x), int(y)), 4, (230, 230, 220), -1)
    return cv2.GaussianBlur(picture, (3, 3), 0)


def moved(picture, right, down, degrees):
    turn = cv2.getRotationMatrix2D((320, 240), -degrees, 1)
    turn[:, 2] += right, down
    return cv2.warpAffine(picture, turn, (640, 480), borderMode=cv2.BORDER_REPLICATE)


class ViewTest(unittest.TestCase):
    def test_a_known_shift_is_found(self):
        for right, down, degrees in ((0, 0, 0), (3, -2, 0), (15, 9, 0.5), (-22, 14, -1.5), (30, 0, 0)):
            x, y, turn = checks.view_shift(table(), moved(table(), right, down, degrees))
            self.assertAlmostEqual(x, right, delta=0.6)
            self.assertAlmostEqual(y, down, delta=0.6)
            self.assertAlmostEqual(turn, degrees, delta=0.15)

    def test_another_view_is_not_measured(self):
        for other in (scene("gripper"), np.zeros((480, 640, 3), np.uint8), np.full((480, 640, 3), 128, np.uint8)):
            self.assertIsNone(checks.view_shift(table(), other))

    def test_likeness(self):
        self.assertGreater(checks.likeness(table(), moved(table(), 5, 5, 0)), 0.8)
        self.assertLess(checks.likeness(table(), scene("gripper")), 0.4)
        self.assertEqual(checks.likeness(table(), np.zeros((480, 640, 3), np.uint8)), 0.0)


class RunTest(unittest.TestCase):
    def setUp(self):
        self.arms = {role: {"state": "ok", "port": port, "volts": [volts] * 6, "volts_ok": VOLTS[role], "heat": [30] * 6, "heat_limits": [70] * 6, "differs": []}
                     for role, port, volts in (("leader", "COM14", 4.9), ("follower", "COM15", 11.9))}
        self.pictures = {"front": table(), "gripper": scene("gripper")}
        self.training = {role: {"brightness": [checks.brightness(p)] * 2, "sharpness": [checks.sharpness(p)] * 2} for role, p in self.pictures.items()}
        self.rates, self.views = {"front": 30.0, "gripper": 30.0}, [table()]

    def run_checks(self):
        cameras = {role: {"state": "ok" if picture is not None else "cable", "picture": picture, "rate": self.rates[role]} for role, picture in self.pictures.items()}
        self.results = checks.run(self.arms, cameras, {"dataset": "datasets/2.0", "cameras": self.training, "views": self.views})
        return {result["code"]: result["state"] for result in self.results}

    def test_all_is_well(self):
        self.assertEqual(self.run_checks(), dict.fromkeys(("motors_ok", "heat_ok", "calibration_ok", "cameras_ok", "sharp_ok", "light_ok", "view_ok", "pictures_ok"), "good"))
        self.assertEqual(len(self.results), 9)

    def test_each_trouble_is_found(self):
        def change(**values):
            return lambda: self.arms["follower"].update(values)
        troubles = {
            "motors_missing": change(state="power"), "motors_volts": change(volts=[4.9] * 6), "heat_bad": change(heat=[30, 30, 61, 30, 30, 30]), "calibration_differs": change(differs=["elbow_flex"]),
            "cameras_swapped": lambda: self.pictures.update(front=self.pictures["gripper"], gripper=table()), "cameras_unlike": lambda: self.pictures.update(front=scene("somewhere else")),
            "cameras_missing": lambda: self.pictures.update(gripper=None), "sharp_bad": lambda: self.pictures.update(front=cv2.GaussianBlur(table(), (0, 0), 3)),
            "light_bad": lambda: self.pictures.update(front=cv2.subtract(table(), (25, 25, 25, 0))), "view_moved": lambda: self.pictures.update(front=moved(table(), 15, 6, 0)),
            "pictures_few": lambda: self.rates.update(front=19.8),
        }
        for code, happen in troubles.items():
            with self.subTest(code):
                self.setUp()
                happen()
                self.assertIn(self.run_checks().get(code), ("bad", "warn"), self.results)
                self.assertEqual(len(self.results), 9)

    def test_newer_episodes_were_recorded_with_another_view(self):
        """On 28 December 2026 the camera stood 9 to 13 pixels beside its old place, and 40 episodes were recorded like this."""
        self.pictures["front"] = moved(table(), -11, 7, 0.5)
        self.assertEqual(self.run_checks()["view_moved"], "warn", "version 1 has only the old view")
        small = lambda picture: cv2.resize(picture, (320, 240), interpolation=cv2.INTER_AREA)          # like first.jpg of a take
        self.views = [table(), small(moved(table(), -10, 3, 0.1)), small(moved(table(), -11, 8, 0.6)), small(moved(table(), 20, 0, 0))]
        self.assertEqual(self.run_checks()["view_ok"], "good")
        view = next(result["params"] for result in self.results if result["code"] == "view_ok")
        self.assertLessEqual(view["pixels"], 2, view)
        self.assertEqual(view["dataset"], "datasets/2.0")

    def test_a_camera_that_has_just_started(self):
        self.rates["gripper"] = None
        self.assertEqual(self.run_checks()["pictures_early"], "none")
        self.assertEqual(len(self.results), 9)

    def test_nothing_connected(self):
        for arm in self.arms.values():
            arm.update(state="never", port=None)
        self.pictures = {"front": None, "gripper": None}
        found = self.run_checks()
        self.assertEqual(len(self.results), 9)
        self.assertNotIn("good", found.values())


class OneWayTest(unittest.TestCase):
    """Goals reach the motors only through the safety module."""

    def test_only_the_loop_writes_goals(self):
        places = [(file.name, line.strip()) for file in Path(devices.__file__).parent.glob("*.py") for line in file.read_text(encoding="utf-8").splitlines()
                  if "Goal_Position" in line or re.search(r"\.write\(goal\)", line)]
        self.assertEqual(sorted({name for name, _ in places}), ["arm.py", "arm_process.py", "devices.py"])
        loop = Path(devices.__file__).with_name("arm_process.py").read_text(encoding="utf-8")
        self.assertEqual(loop.count("self.arm.write("), 1)
        self.assertRegex(loop, r"goal = self\.safety\.step\(now, follower\.position\)\n        if goal is not None:\n            try:\n                self\.arm\.write\(goal\)")



if __name__ == "__main__":
    unittest.main()
