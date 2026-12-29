"""The layer over LeRobot. Only the lowest parts are pretended, the bus of rustypot and the capture of OpenCV. Everything above them is real."""
import multiprocessing
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

import cv2
import numpy as np

from bench import CALIBRATION, TRAINING, wait_for
from pretend import Capture, plug
from studio import arm_process
from studio.arm import Arm, CameraLink, Presence
from studio.arm_process import limits_of
from studio.calibrating import Calibrating
from studio.devices import Busy, Camera, Motors, Moved, Outside, RealDevices
from studio.safety import JOINTS


class MotorsTest(unittest.TestCase):
    def setUp(self):
        self.port, self.bus = plug("follower")
        self.motors = Motors(self.port, CALIBRATION["follower"])

    def test_the_ends_of_the_range_are_the_limits_of_the_safety_module(self):
        limits = limits_of(CALIBRATION["follower"])
        for end, register in enumerate(("min_position_limit", "max_position_limit")):
            for values in self.bus.values.values():
                values["present_position"] = values[register]
            np.testing.assert_allclose(self.motors.positions(), [limit[end] for limit in limits], atol=0.001)

    def test_health_is_in_volts_and_degrees(self):
        self.bus.values[3].update(status=32, torque_enable=1)
        health = self.motors.health()
        self.assertEqual(health["volts"], [11.9] * 6)
        self.assertEqual(health["heat"], [30, 31, 32, 33, 34, 35])
        self.assertEqual(health["alarms"], [0, 0, 32, 0, 0, 0])
        self.assertEqual(health["torque"], [0, 0, 1, 0, 0, 0])
        self.assertEqual(self.motors.heat_limits(), [70] * 6)

    def test_calibration_of_the_motors_is_comparable_with_the_file(self):
        self.assertEqual(self.motors.calibration(), CALIBRATION["follower"])

    def test_silent_motors_are_named(self):
        self.assertEqual(self.motors.silent(), [])
        self.bus.dead = {4, 5, 6}
        with self.assertRaises(ConnectionError):
            self.motors.positions()
        self.assertEqual(self.motors.silent(), list(JOINTS[3:]))
        self.bus.dead = set(range(1, 7))
        self.assertEqual(self.motors.silent(), list(JOINTS))

    def test_a_port_of_another_program_is_busy_and_a_missing_one_is_not(self):
        with self.assertRaises(Busy):
            Motors(self.port, CALIBRATION["follower"])
        self.bus.gone = True
        with self.assertRaises(ConnectionError):
            Motors(self.port, CALIBRATION["follower"])

    def test_the_goal_is_the_present_pose_before_the_motors_get_power(self):
        """All 12 motors had the goal 0 on 27 December. With it the arm would have jumped."""
        self.motors.hold()
        names = [name for _, name, _ in self.bus.writes]
        self.assertLess(max(i for i, name in enumerate(names) if name == "goal_position"), names.index("torque_enable", names.index("goal_position")))
        for motor in self.bus.values.values():
            self.assertEqual((motor["goal_position"], motor["torque_enable"]), (motor["present_position"], 1))
        self.assertEqual([self.bus.values[i]["max_torque_limit"] for i in range(1, 7)], [1000] * 5 + [500], "only the gripper is weaker")
        self.assertEqual(self.bus.values[1]["p_coefficient"], 16)

    def test_motors_that_hold_already_are_taken_over_without_letting_go(self):
        self.motors.hold()
        self.bus.writes.clear()
        self.motors.hold()
        self.assertEqual({(name, value) for _, name, value in self.bus.writes if name != "goal_position"}, {("torque_enable", 1)})

    def test_a_joint_beyond_its_limit_gets_no_power(self):
        self.bus.values[2]["present_position"] = self.bus.values[2]["max_position_limit"] + 200
        with self.assertRaises(Outside) as caught:
            self.motors.hold()
        self.assertEqual(caught.exception.joints, ["shoulder_lift"])
        self.assertEqual([motor["torque_enable"] for motor in self.bus.values.values()], [0] * 6)

    def test_settings_are_the_ones_of_lerobot(self):
        from lerobot.robots.so_follower import SOFollower
        from lerobot.robots.so_follower.config_so_follower import SOFollowerRobotConfig
        self.motors.hold()
        ours = {number: {name: motor[name] for name in ("p_coefficient", "i_coefficient", "d_coefficient", "acceleration", "maximum_acceleration", "return_delay_time", "operating_mode",
                                                        "max_torque_limit", "protection_current", "overload_torque")} for number, motor in self.bus.values.items()}
        port, bus = plug("follower")
        bus.values = {number: motor | {"phase": 0} for number, motor in bus.values.items()}
        with tempfile.TemporaryDirectory() as folder:
            robot = SOFollower(SOFollowerRobotConfig(port=port, id="test", calibration_dir=Path(folder)))
            robot.bus.connect(handshake=False)
            robot.configure()
            robot.bus.disconnect(disable_torque=False)
        self.assertEqual(ours, {number: {name: bus.values[number][name] for name in ours[number]} for number in ours})

    def test_a_goal_goes_out_in_degrees(self):
        self.motors.write([10, 0, 0, 0, 0, 50])
        middle = 2050
        self.assertAlmostEqual(self.bus.values[1]["goal_position"], middle + 10 * 4095 / 360, delta=1)
        self.assertEqual(self.bus.values[6]["goal_position"], middle)

    def test_calibration_by_hand_and_return_of_the_old_one(self):
        link = Calibrating(self.motors.calibration(), CALIBRATION["follower"])
        for motor in self.bus.values.values():
            motor["present_position"] = 2150                 # the hand puts the joints 100 steps beside the old middle
        self.motors.set_middle()
        self.assertTrue(all(abs(v - 2047) <= 1 for v in self.motors.raw()))
        link.middle_set(self.motors.calibration())
        link.look(self.motors.raw())
        self.assertEqual(len(link.short), 5)
        for shift in (-1350, 1150):                          # the same ends as before
            link.look([2047 + shift] * 6)
        self.assertEqual(link.short, [])
        new = link.result()
        self.assertEqual((new["wrist_roll"]["range_min"], new["wrist_roll"]["range_max"]), (0, 4095))
        self.assertAlmostEqual(link.state()["moved"][0], 0, delta=0.2)      # the ends are the same, so the middle is
        self.assertAlmostEqual(link.state()["new"][0], link.state()["old"][0], delta=0.1)
        self.motors.apply(link.before)
        self.assertEqual(self.motors.calibration(), CALIBRATION["follower"])
        self.assertEqual(self.motors.raw(), [2150] * 6)
        self.assertEqual({motor["torque_enable"] for motor in self.bus.values.values()}, {0})

    def test_nothing_is_written(self):
        self.motors.positions(), self.motors.health(), self.motors.heat_limits(), self.motors.calibration(), self.motors.silent()
        self.motors.close()
        self.assertEqual(self.bus.writes, [])
        self.assertTrue(self.bus.closed)


class Plugs(RealDevices):
    """The real devices with pretended plugs."""

    def __init__(self, *views, **ports):
        self.plugged, self.views = ports, views

    def ports(self):
        return dict(self.plugged)

    def cameras(self):
        return set(self.views)

    def open_camera(self, path):
        return Camera(self.views.index(path))


class ArmTest(unittest.TestCase):
    def setUp(self):
        self.leader_port, self.leader = plug("leader", volts=49)
        self.follower_port, self.follower = plug("follower")
        self.plugs = Plugs(first=self.leader_port, second=self.follower_port)
        self.arm = Arm(self.plugs, CALIBRATION, {})
        self.addCleanup(self.arm.close)

    def tick(self, seconds=0.0):
        end = time.perf_counter() + seconds
        self.arm.presence.look()
        while True:
            self.arm.tick(time.perf_counter())
            if time.perf_counter() >= end:
                return {role: link.state for role, link in self.arm.links.items()}
            time.sleep(0.01)

    def test_new_arms_are_recognised_by_their_calibration(self):
        self.assertEqual(self.tick(0.1), {"leader": "ok", "follower": "ok"})
        self.assertEqual(self.arm.learned, {"leader": "first", "follower": "second"})
        self.assertEqual([link.port for link in self.arm.links.values()], [self.leader_port, self.follower_port])
        self.assertEqual(self.arm.problems(time.perf_counter())[0].params, {"devices": ["front", "gripper"]})

    def test_cable_out_and_in_again_with_another_port_number(self):
        self.tick(0.1)
        self.follower.gone = True
        del self.plugs.plugged["second"]
        self.assertEqual(self.tick()["follower"], "cable")
        self.assertIn("cable follower", [p.id for p in self.arm.problems(time.perf_counter())])
        port, _ = plug("follower")
        self.plugs.plugged["second"] = port
        self.assertEqual(self.tick(0.1)["follower"], "ok")
        self.assertEqual(self.arm.follower.port, port)

    def test_power_off_with_the_cable_in(self):
        self.tick(0.1)
        self.assertEqual(self.arm.follower.health["volts"], [11.9] * 6)
        self.follower.dead = set(range(1, 7))
        self.assertEqual(self.tick(0.5)["follower"], "power")
        self.assertEqual((self.arm.follower.position, self.arm.follower.health), (None, None), "old numbers are not shown as measured")
        self.follower.dead = set()
        self.assertEqual(self.tick(1.2)["follower"], "ok")
        self.assertEqual(self.arm.follower.health["volts"], [11.9] * 6)

    def test_health_is_there_from_the_first_moment_after_a_short_loss(self):
        self.tick(0.1)
        self.follower.gone = True
        self.assertEqual(self.tick()["follower"], "cable")
        del self.plugs.plugged["second"]
        self.assertEqual((self.tick()["follower"], self.arm.follower.health), ("cable", None))
        self.follower.gone, self.plugs.plugged["second"] = False, self.follower_port
        self.assertEqual(self.tick()["follower"], "ok")
        self.assertIsNotNone(self.arm.follower.health)

    def test_a_dead_port_that_windows_still_lists_is_a_cable_and_not_the_power(self):
        """On 27 December the hub came out, and for two seconds the program said that there was no 12 V."""
        self.tick(0.1)
        self.follower.gone = True
        self.assertEqual(self.tick(1.0)["follower"], "cable")
        self.follower.gone, self.follower.closed = False, True
        self.assertEqual(self.tick(1.0)["follower"], "ok")

    def test_nothing_is_written_all_the_time(self):
        self.tick(0.5)
        self.arm.close()
        self.assertEqual(self.leader.writes + self.follower.writes, [])


class TableTest(unittest.TestCase):
    """OpenCV keeps the cameras of a process by their numbers. Two of them must never have the same one."""

    def test_a_new_plug_moves_the_numbers(self):
        class Quiet:
            def __init__(self, *_): self.on = True
            def connect(self): pass
            def disconnect(self): self.on = False
            def async_read(self, timeout_ms):
                if not self.on:
                    raise RuntimeError("read thread is not running")
                return "picture"
        def open_(camera, index): camera._camera = Quiet()
        original, Camera._open = Camera._open, open_
        self.addCleanup(setattr, Camera, "_open", original)
        gripper = Camera(1)
        front = Camera(1)                   # the top camera was plugged in and is number 1 now
        with self.assertRaises(Moved):
            gripper.read()
        gripper.close()                     # must not close the other one
        self.assertEqual(front.read(), "picture")
        again = Camera(2)
        self.assertEqual((front.read(), again.read()), ("picture", "picture"))
        front.close(), again.close()
        self.assertFalse({1, 2} & Camera.numbers.keys())


class CameraTest(unittest.TestCase):
    def setUp(self):
        original, cv2.VideoCapture = cv2.VideoCapture, Capture
        self.addCleanup(setattr, cv2, "VideoCapture", original)
        self.addCleanup(setattr, Capture, "pulled", False)

    def test_the_camera_of_lerobot_with_the_settings_of_version_1(self):
        camera = Camera(3)
        self.assertEqual(Capture.opened[-1], (3, cv2.CAP_DSHOW))
        settings = camera._camera.videocapture._settings
        self.assertEqual([settings[k] for k in (cv2.CAP_PROP_FRAME_WIDTH, cv2.CAP_PROP_FRAME_HEIGHT, cv2.CAP_PROP_FPS, cv2.CAP_PROP_FOURCC)], [640, 480, 30, cv2.VideoWriter.fourcc(*"MJPG")])
        first, second = camera.read(), camera.read()
        self.assertEqual(first[0, 0, 2], 200, "red, green, blue")
        self.assertNotEqual(first[0, 0, 0], second[0, 0, 0])
        camera.close()

        class Devices:
            open_camera = staticmethod(lambda path: Camera(0))
            ports = staticmethod(dict)
            cameras = staticmethod(lambda: {"a camera"})
        link = CameraLink("a camera", Devices, Presence(Devices), time.perf_counter)
        self.addCleanup(link.join, 5)
        self.addCleanup(link.close)
        link.start()
        wait_for(lambda: link.state == "ok" and link.feed.rate(time.perf_counter()), 6)
        time.sleep(1)
        self.assertAlmostEqual(statistics.mean(link.feed.rate(time.perf_counter()) for _ in range(3)), 30, delta=4)
        Capture.pulled = True
        wait_for(lambda: link.state == "frozen", 4)


def whole_process(folder):
    """The process of the arm with pretended plugs. When both arms and both cameras work, the program says goodbye."""
    cv2.VideoCapture = Capture
    leader, follower = plug("leader", volts=49)[0], plug("follower")[0]
    arm_process.RealDevices = lambda: Plugs("one", "two", first=leader, second=follower)
    (commands, program), (window, reports) = multiprocessing.Pipe(duplex=False), multiprocessing.Pipe(duplex=False)

    def listen():
        while True:
            kind, content, *_ = window.recv()
            if kind == "live" and all(thing["state"] == "ok" for thing in [*content["arms"].values(), *content["cameras"].values()]):
                print("everything works", flush=True)
                program.close()
                return window.close()
    threading.Thread(target=listen, daemon=True).start()
    arm_process.main(commands, reports, {"arm": "real", "calibration": CALIBRATION, "training": TRAINING, "known": {}, "log": f"{folder}/arm.log"})
    print("the end", flush=True)


class ProcessTest(unittest.TestCase):
    def test_the_process_of_the_arm_ends_by_itself_and_cleanly(self):
        here = Path(__file__).resolve().parent
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            done = subprocess.run([sys.executable, "-c", f"import sys; sys.path[:0] = {[str(here), str(here.parent)]}; import test_devices; test_devices.whole_process({folder!r})"],
                                  capture_output=True, text=True, timeout=30)
            log, crash = (Path(folder, name).read_text() for name in ("arm.log", "arm-crash.log"))
        self.assertEqual((done.returncode, done.stdout.split("\n")[:2], crash), (0, ["everything works", "the end"], ""), done.stderr + log)
        self.assertNotIn("ERROR", log)


if __name__ == "__main__":
    unittest.main()
