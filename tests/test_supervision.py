"""Cables, power and cameras are taken away one by one, at rest."""
import unittest
from types import SimpleNamespace

import numpy as np

from bench import REST, Bench
from studio.arm import OVERLOAD, Arm, Feed
from studio.arm_process import BusyProgram
from studio.messages import TEXTS


class SupervisionTest(unittest.TestCase):
    def setUp(self):
        self.bench = Bench()
        self.addCleanup(self.bench.close)
        self.assertIsNotNone(self.bench.ready())
        self.arm = self.bench.loop.arm

    def fault(self, name, problem, code):
        """The fault is named, the rest goes on, and after the repair everything works again."""
        self.bench.do("fault", name=name, on=True)
        self.assertIsNotNone(self.bench.run(4, lambda: problem in self.bench.problems), self.bench.problems)
        found = self.bench.problems[problem]
        self.assertEqual(found.code, code)
        self.assertEqual(list(self.bench.problems), [problem])
        self.bench.do("fault", name=name, on=False)
        self.assertIsNotNone(self.bench.run(4, lambda: not self.bench.problems), self.bench.problems)
        self.assertIsNotNone(self.bench.ready())
        self.assertEqual(self.bench.outbox.codes("problem"), [code])
        self.assertEqual(self.bench.outbox.codes("solved"), [code])
        self.assertEqual(self.arm.follower.position, REST)
        return found

    def test_follower_cable(self):
        self.assertEqual(self.fault("follower_cable", "cable follower", "cable").params, {"device": "follower", "port": "COM15"})

    def test_leader_cable(self):
        self.fault("leader_cable", "cable leader", "cable")

    def test_hub_is_one_problem_and_not_three(self):
        self.assertEqual(sorted(self.fault("hub", "hub", "hub").params["devices"]), ["follower", "front", "leader"])

    def test_no_power(self):
        self.assertEqual(self.fault("power", "power follower", "power").params["supply"], 12)

    def test_a_cable_between_two_motors(self):
        params = self.fault("chain", "chain follower", "chain").params
        self.assertEqual((params["motors"], params["before"], params["after"]), ([4, 5, 6], 3, 4))

    def test_camera_cable(self):
        self.fault("camera_cable", "cable front", "camera_cable")

    def test_frozen_camera(self):
        self.fault("camera_frozen", "frozen front", "camera_frozen")

    def test_voltage_heat_and_alarm(self):
        self.assertEqual(self.fault("voltage", "voltage follower", "voltage").params["volts"], 9.4)
        self.bench.outbox.sent.clear()
        self.assertEqual(self.fault("hot", "hot follower elbow_flex", "hot").params["heat"], 61)
        self.bench.outbox.sent.clear()
        self.assertEqual(self.fault("alarm", "alarm follower shoulder_lift", "alarm").params["alarms"], ["overload"])

    def test_an_alarm_about_the_voltage_does_not_speak_of_a_blocked_joint(self):
        """The gripper motor of the leader reported it three times on 28 December, while nothing was in its way."""
        def said(alarm):
            health = {"volts": [4.9] * 6, "heat": [26] * 6, "alarms": [0] * 5 + [alarm]}
            problem, = Arm._health_problems(SimpleNamespace(role="leader", health=health, heat_limits=[70] * 6, odd=0))
            return " ".join(text[0] for text in TEXTS["problems"][problem.code].values()), problem.params["alarms"]
        self.assertEqual(said(1)[1], ["voltage"])
        self.assertNotRegex(said(1)[0], "pushes|in its way")
        self.assertRegex(said(1)[0], "cable")
        self.assertEqual(said(OVERLOAD | 1)[1], ["voltage", "overload"])
        self.assertRegex(said(OVERLOAD)[0], "pushes")

    def solved(self):
        return [(content["code"], sorted(content["params"].get("devices") or [content["params"]["device"]])) for kind, content in self.bench.outbox.sent if kind == "solved"]

    def test_a_device_that_has_another_problem_now_is_not_back(self):
        """On 28 December the power went first and then the USB cable. The journal said "back again" at that moment."""
        for faults, problem in ({"power"}, "power follower"), ({"power", "follower_cable"}, "cable follower"), ({"power"}, "power follower"):
            self.bench.devices.faults = faults
            self.assertIsNotNone(self.bench.run(4, lambda: list(self.bench.problems) == [problem]), self.bench.problems)
        self.assertEqual(self.solved(), [])
        self.bench.devices.faults = set()
        self.assertIsNotNone(self.bench.run(4, lambda: self.solved()), self.bench.problems)
        self.assertEqual(self.solved(), [("power", ["follower"])])

    def test_a_device_that_does_not_answer_is_not_called_healthy(self):
        for faults, problem, solved in (({"voltage"}, "voltage follower", []), ({"voltage", "follower_cable"}, "cable follower", []), ({"voltage"}, "voltage follower", [("cable", ["follower"])])):
            self.bench.devices.faults = faults
            self.assertIsNotNone(self.bench.run(4, lambda: list(self.bench.problems) == [problem]), self.bench.problems)
            self.assertEqual(self.solved(), solved)

    def test_only_what_is_back_of_a_hub_is_called_back(self):
        for faults, problem in ({"hub"}, "hub"), ({"power"}, "power follower"):
            self.bench.devices.faults = faults
            self.assertIsNotNone(self.bench.run(6, lambda: list(self.bench.problems) == [problem]), self.bench.problems)
        self.assertEqual(self.solved(), [("hub", ["front", "leader"])])

    def test_nothing_is_called_a_problem_when_all_is_well(self):
        self.bench.run(1.5)
        self.assertEqual(self.bench.problems, {})
        self.assertGreaterEqual(self.bench.outbox.state["rate"], 28)
        self.assertGreater(self.bench.outbox.state["cameras"]["front"]["rate"], 25)


class StartTest(unittest.TestCase):
    def bench(self, **options):
        bench = Bench(**options)
        self.addCleanup(bench.close)
        return bench

    def test_a_port_that_another_program_holds(self):
        for known, running, code in ((True, "SenseCraft Robotics.exe", "port_busy"), (False, "SenseCraft Robotics.exe", "port_busy"), (True, "other.exe", "port_busy_unknown")):
            with self.subTest(known=known, running=running):
                bench = self.bench(known=known, prepare=lambda devices: devices.faults.add("port_busy"))
                bench.loop.busy = BusyProgram(lambda: ["explorer.exe", running])
                self.assertIsNotNone(bench.run(5, lambda: any(p.code == code for p in bench.problems.values())), bench.problems)
                problem = next(p for p in bench.problems.values() if p.code == code)
                self.assertEqual((problem.params["program"], problem.params["port"]), ("SenseCraft Robotics" if code == "port_busy" else None, "COM15"))
                self.assertNotIn("never", bench.problems)
                bench.devices.faults = set()
                self.assertIsNotNone(bench.run(4, lambda: bench.loop.arm.follower.state == "ok" and not bench.problems))

    def test_devices_that_come_later(self):
        bench = self.bench(known=False, prepare=lambda devices: devices.faults.add("hub"))
        self.assertIsNotNone(bench.run(3, lambda: "never" in bench.problems))
        self.assertEqual(sorted(bench.problems["never"].params["devices"]), ["follower", "front", "leader"])
        bench.devices.faults = set()
        self.assertIsNotNone(bench.run(5, lambda: not bench.problems and bench.loop.arm.leader.state == "ok"))

    def test_unknown_arms_are_recognised_by_their_calibration(self):
        bench = self.bench(known=False, prepare=lambda devices: setattr(devices, "ports", lambda: {"second": "COM14", "first": "COM15"}))
        self.assertIsNotNone(bench.run(3, lambda: bench.loop.arm.follower.state == "ok" and bench.loop.arm.leader.state == "ok"))
        self.assertEqual({role: link.port for role, link in bench.loop.arm.links.items()}, {"leader": "COM14", "follower": "COM15"})
        learned = next(content for kind, content in bench.outbox.sent if kind == "learned")
        self.assertEqual((learned["leader"], learned["follower"]), ("second", "first"))

    def test_an_arm_on_another_port_and_a_camera_in_another_socket(self):
        bench = self.bench()
        self.assertIsNotNone(bench.ready())
        first, cameras = bench.devices.open_motors, bench.devices.open_camera
        bench.devices.ports = lambda: {"virtual leader": "COM14", "virtual follower": "COM7"}
        bench.devices.open_motors = lambda port, calibration: first({"COM7": "COM15"}.get(port, port), calibration)
        bench.devices.cameras = lambda: {"virtual gripper", "another socket"}
        bench.devices.open_camera = lambda path: cameras({"another socket": "virtual front"}.get(path, path))
        bench.loop.arm.follower.close()
        self.assertIsNotNone(bench.run(5, lambda: bench.loop.arm.follower.port == "COM7" and bench.loop.arm.camera_of["front"] == "another socket"))
        self.assertIsNotNone(bench.ready())

    def test_different_calibration_is_noticed(self):
        bench = self.bench()
        self.assertIsNotNone(bench.ready())
        self.assertEqual(bench.loop.arm.follower.differs, [])
        bench.devices.registers["follower"]["elbow_flex"]["range_min"] += 1
        bench.loop.arm.follower.compare_calibration()
        self.assertEqual(bench.loop.arm.follower.differs, ["elbow_flex"])


class FeedTest(unittest.TestCase):
    def test_a_repeated_picture_is_not_a_new_one(self):
        feed, picture = Feed(), np.zeros((480, 640, 3), np.uint8)
        self.assertTrue(feed.put(picture, 1.0))
        self.assertFalse(feed.put(picture.copy(), 2.0))
        self.assertEqual((feed.number, feed.at), (1, 1.0))
        picture = picture.copy()
        picture[80, 80, 1] = 1
        self.assertTrue(feed.put(picture, 3.0))
        self.assertEqual((feed.number, feed.at), (2, 3.0))

    def test_rate_counts_new_pictures_only(self):
        feed = Feed()
        for i in range(60):
            picture = np.full((480, 640, 3), i // 2, np.uint8)
            feed.put(picture, i / 30)
        self.assertAlmostEqual(feed.rate(59 / 30), 15, delta=0.5)
        self.assertEqual(feed.rate(99.0), 0.0)

    def test_rate_is_not_guessed_from_the_first_pictures(self):
        feed = Feed()
        self.assertIsNone(feed.rate(0.0))
        for i in range(31):
            feed.put(np.full((480, 640, 3), i, np.uint8), 5 + i / 300)      # ten times too fast
        self.assertIsNone(feed.rate(5.2))
        self.assertAlmostEqual(feed.rate(7.0), 15, delta=1)
        feed.restart()
        self.assertIsNone(feed.rate(7.0))


if __name__ == "__main__":
    unittest.main()
