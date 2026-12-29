"""The virtual arm moves, and something goes wrong."""
import tempfile
import time
import unittest

from bench import REST, Bench, Key, make_dataset
from studio.episodes import Episodes


class MovingArm(unittest.TestCase):
    def setUp(self):
        self.key = Key()
        self.bench = Bench(key=self.key)
        self.addCleanup(self.bench.close)
        self.assertIsNotNone(self.bench.ready())
        self.follower = self.bench.loop.arm.follower
        self.safety = self.bench.loop.safety

    def start(self, goal=(60, -90, 90, 60, 0, 20)):
        self.assertIsNone(self.bench.do("power", on=True))
        self.assertIsNone(self.bench.do("slide", goal=list(goal)))
        self.bench.run(0.6)
        self.assertEqual(self.safety.source, "sliders")
        self.assertGreater(self.follower.position[0], 5)

    def stopped(self, code, seconds=2.0):
        """The arm stops for the right reason and stays where it is."""
        self.assertIsNotNone(self.bench.run(seconds, lambda: self.safety.stopped), "the arm did not stop")
        self.assertEqual(self.safety.stopped.code, code)
        self.assertIsNone(self.safety.source)
        self.bench.run(0.7)
        held = list(self.follower.position or self.safety.command)
        self.bench.run(0.5)
        self.assertLess(max(abs(a - b) for a, b in zip(held, self.follower.position or self.safety.command)), 0.1)
        self.assertLess(held[0], 55)
        self.assertIn("stopped", self.bench.outbox.codes("event"))
        self.assertFalse(self.key.watching)


class MovementTest(MovingArm):
    def test_opening_and_connecting_does_not_move_the_arm(self):
        self.bench.run(1)
        self.assertEqual(self.follower.position, REST)
        self.assertEqual(self.bench.do("slide", goal=[50, 0, 0, 0, 0, 0]), {"refused": "motors_off"})
        self.bench.do("power", on=True)
        self.bench.run(0.5)
        self.assertEqual(self.follower.position, REST)

    def test_sliders_reach_the_goal_with_the_chosen_speed(self):
        self.bench.do("speed", value=60)
        self.bench.do("power", on=True)
        self.bench.do("slide", goal=[30, -90, 90, 60, 0, 20])
        self.assertTrue(self.key.watching)
        seconds = self.bench.run(4, lambda: self.safety.source is None)
        self.assertGreater(seconds, 0.5 + 0.5 - 0.1)      # 30° at 60 °/s, then half a second of rest
        self.assertAlmostEqual(self.follower.position[0], 30, delta=0.5)
        self.assertFalse(self.key.watching)

    def test_stop_button_and_key(self):
        self.start()
        self.bench.do("stop")
        self.stopped("you_button")
        self.assertEqual(self.bench.do("slide", goal=REST), {"refused": "stopped"})
        self.bench.do("resume")
        self.bench.do("slide", goal=[60, -90, 90, 60, 0, 20])
        self.bench.run(0.2)
        self.key.pressed.set()
        self.stopped("you_key")

    def test_no_movement_without_the_stop_key(self):
        bench = Bench(key=Key(free=False))
        self.addCleanup(bench.close)
        self.assertIsNotNone(bench.ready())
        bench.do("power", on=True)
        self.assertEqual(bench.do("slide", goal=[60, -90, 90, 60, 0, 20]), {"refused": "stop_key_taken"})
        bench.run(0.5)
        self.assertEqual(bench.loop.arm.follower.position, REST)

    def test_window_closed(self):
        self.start()
        self.bench.window = "closed"
        self.stopped("window_closed", 0.2)

    def test_window_frozen(self):
        self.start()
        self.bench.window = "frozen"
        self.stopped("window_frozen", 0.2)

    def test_program_silent(self):
        self.start()
        self.bench.beats = False
        self.stopped("program_silent", 0.8)

    def test_a_repeated_episode(self):
        with tempfile.TemporaryDirectory() as folder:
            self.bench.devices.episodes = Episodes(make_dataset(folder))
            self.repeat_episodes()
            self.bench.close()

    def repeat_episodes(self):
        self.bench.do("power", on=True)
        self.assertIsNone(self.bench.do("play", episode=1))
        highest = []
        self.assertIsNotNone(self.bench.run(6, lambda: highest.append(self.follower.position[1]) or self.safety.source is None))
        self.assertAlmostEqual(max(highest), -50, delta=5)
        self.assertIn("episode_finished", self.bench.outbox.codes("event"))
        self.bench.do("play", episode=0)
        self.bench.run(0.3)
        self.bench.do("fault", name="late", on=True)
        self.assertIsNotNone(self.bench.run(0.6, lambda: self.safety.stopped))
        self.assertEqual(self.safety.stopped.code, "late")

    def test_the_real_arm_does_not_repeat_episodes(self):
        self.bench.devices.kind = "real"
        self.assertEqual(self.bench.do("play", episode=0), {"refused": "only_virtual"})

    def test_nonsense_commands_are_refused(self):
        self.bench.do("power", on=True)
        for name, params in (("slide", {"goal": [1, 2]}), ("slide", {"goal": [float("nan")] * 6}), ("slide", {}), ("limits", {"value": [[5, -5]] * 6}),
                             ("speed", {"value": "fast"}), ("__class__", {}), ("nothing", {}), ("fault", {"name": "fire", "on": True}), ("use", {"arm": "other"})):
            self.assertEqual(self.bench.do(name, **params), {"refused": "bad_command"}, (name, params))
        self.bench.do("speed", value=100000)
        self.assertLessEqual(self.bench.loop.speed, 90)
        self.assertIsNone(self.safety.source)

    def test_limits_from_the_settings_hold(self):
        bench = Bench(limits=[[-20, 20]] + [[-180, 180]] * 4 + [[0, 100]])
        self.addCleanup(bench.close)
        self.assertIsNotNone(bench.ready())
        bench.do("power", on=True)
        bench.do("speed", value=90)
        bench.do("slide", goal=[90, -90, 90, 60, 0, 20])
        self.assertIsNotNone(bench.run(4, lambda: bench.loop.safety.source is None))
        self.assertAlmostEqual(bench.loop.arm.follower.position[0], 20, delta=0.5)


class FaultTest(MovingArm):
    """The arm stops, says why, and does not go on by itself after the repair."""

    def fault(self, name, code, seconds):
        self.start()
        self.bench.do("fault", name=name, on=True)
        self.stopped(code, seconds)
        self.bench.do("fault", name=name, on=False)
        self.assertIsNotNone(self.bench.run(5, lambda: self.follower.state == "ok" and not self.bench.problems))
        self.assertIsNotNone(self.bench.ready())
        place = self.follower.position[0]
        self.bench.run(0.3)
        self.assertIsNotNone(self.safety.stopped)
        self.assertAlmostEqual(self.follower.position[0], place, delta=0.1)
        self.assertIsNone(self.bench.do("resume"))
        self.assertIsNone(self.bench.do("slide", goal=REST))
        self.assertIsNotNone(self.bench.run(4, lambda: self.safety.source is None))
        self.assertAlmostEqual(self.follower.position[0], REST[0], delta=0.5)

    def test_follower_cable(self):
        self.fault("follower_cable", "arm_silent", 0.5)

    def test_power(self):
        """The motors lose their torque, so afterwards a person has to switch them on again."""
        self.start()
        self.bench.do("fault", name="power", on=True)
        self.stopped("arm_silent", 0.5)
        self.bench.do("fault", name="power", on=False)
        self.assertIsNotNone(self.bench.run(5, lambda: "motors_lost" in self.bench.outbox.codes("event")))
        self.assertFalse(self.safety.power)
        self.assertEqual(self.bench.do("slide", goal=REST), {"refused": "motors_off"})
        self.assertIsNone(self.bench.do("power", on=True))

    def test_hub(self):
        self.fault("hub", "arm_silent", 0.5)

    def test_camera_cable(self):
        self.fault("camera_cable", "camera_silent", 1.4)

    def test_camera_frozen(self):
        self.fault("camera_frozen", "camera_silent", 1.4)

    def test_voltage(self):
        self.fault("voltage", "voltage", 1.2)

    def readings(self, *odd):
        """The next readings of the follower are these, afterwards all is well again. Returns the times when it was read."""
        motors, waiting, times = self.bench.loop.arm.follower._motors, list(odd), []
        usual = motors.health
        def health():
            times.append(time.perf_counter())
            return usual() | (waiting.pop(0) if waiting else {})
        motors.health = health
        self.addCleanup(lambda: setattr(motors, "health", usual))
        return times

    def test_one_or_two_odd_readings_do_not_stop_the_arm(self):
        low, hot = {"volts": [11.9] * 5 + [9.0]}, {"heat": [30] * 5 + [82]}
        for odd in ([low], [low, low], [hot], [hot, hot]):
            self.start()
            times = self.readings(*odd)
            self.assertIsNone(self.bench.run(1.6, lambda: self.safety.stopped), odd)
            self.assertGreater(len(times), len(odd), "it was read again")
            self.assertLess(times[len(odd)] - times[0], 0.2, "at once, not a second later")
            self.bench.do("slide", goal=REST)
            self.assertIsNotNone(self.bench.run(5, lambda: self.safety.source is None))

    def test_the_third_odd_reading_stops_it_at_once(self):
        self.start()
        times = self.readings(*[{"volts": [11.9] * 5 + [9.9]}] * 30)
        self.assertIsNotNone(self.bench.run(1.6, lambda: self.safety.stopped))
        self.assertEqual((self.safety.stopped.code, self.safety.stopped.params["volts"], len(times)), ("voltage", 9.9, 3))
        self.assertLess(times[-1] - times[0], 0.2)

    def test_a_dip_goes_into_the_journal_and_the_arm_goes_on(self):
        self.start()
        self.readings(*[{"volts": [11.8, 11.7, 11.6, 11.2, 10.9, 10.6]}] * 30)
        self.assertIsNone(self.bench.run(2.5, lambda: self.safety.stopped))
        told = [content["params"] for kind, content in self.bench.outbox.sent if kind == "event" and content["code"] == "voltage_dip"]
        self.assertEqual(told, [{"volts": 10.6, "joint": "gripper", "best": 11.8, "count": 3}], "once a minute")

    def test_heat(self):
        self.fault("hot", "hot", 1.2)

    def test_alarm(self):
        self.fault("alarm", "alarm", 1.2)


if __name__ == "__main__":
    unittest.main()
