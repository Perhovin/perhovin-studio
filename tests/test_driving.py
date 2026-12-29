"""A model leads the arm: the buffer of actions, late answers, a model that hangs, the take-over with the leader, and what is recorded."""
import json
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

import av
import numpy as np

from bench import REST, Bench
from studio import arm_process, recording
from studio.guides import Halt
from studio.driving import MEET, MODEL, YOU, Drive

ALLOWED = [(-100.0, 100.0)] * 5 + [(0.0, 100.0)]
START = [0.0] * 5 + [20.0]


class FakeBrain:
    """Answers after a delay with actions that count up from the moment of the question: 1° per action."""

    def __init__(self, clock, delay=0.02, length=100):
        self.clock, self.delay, self.length, self.error, self.questions, self._waiting = clock, delay, length, None, [], None

    def ask(self, at, state, pictures):
        self.questions.append(at)
        actions = np.tile(np.arange(self.length, dtype=np.float32)[:, None], 6) * 0.1 + at
        self._waiting = at + self.delay, (at, actions, self.delay * 1000)

    def answer(self):
        if self._waiting and self.clock.now >= self._waiting[0]:
            found, self._waiting = self._waiting[1], None
            return found


class DriveTest(unittest.TestCase):
    def drive(self, delay=0.02, **options):
        self.clock = SimpleNamespace(now=0.0)
        self.brain = FakeBrain(self.clock, delay, options.pop("length", 100))
        self.leader = SimpleNamespace(position=None, read_at=0.0)
        return Drive(self.brain, lambda: (START, {}), START, self.leader, SimpleNamespace(allowed=ALLOWED), 200.0, **({"longest": 60.0} | options))

    def run_for(self, drive, seconds):
        goals = []
        for _ in range(round(seconds * 30)):
            goals.append(drive.goal(self.clock.now, START))
            self.clock.now += 1 / 30
        return goals

    def test_it_holds_its_pose_until_the_first_answer(self):
        goals = self.run_for(self.drive(delay=0.5), 0.5)
        self.assertTrue(all(goal == START for goal in goals[:15]))

    def test_actions_belong_to_the_moment_of_the_look(self):
        """With 0.1 per action and 30 actions per second the goal is 3 per second from the moment of the question, whatever the delay was."""
        drive = self.drive(delay=0.2)
        self.run_for(drive, 1)
        self.assertAlmostEqual(drive.goal(self.clock.now, START)[0], self.clock.now * 3, places=4)

    def test_it_looks_again_in_time_and_is_never_late(self):
        for every, looks in ((100, 3.13), (30, 0.83), (10, 0.17)):
            drive = self.drive(delay=0.06, every=every)
            self.run_for(drive, 20)
            gaps = np.diff(self.brain.questions)
            self.assertEqual(drive.late, 0, every)
            self.assertAlmostEqual(float(np.median(gaps)), looks, delta=0.12)

    def test_answers_of_different_length(self):
        """A card that rests between the questions answers now in 190 ms, now in 260."""
        drive = self.drive(delay=0.03, slowest=200)           # the first answer is quick, the card is still awake
        for i in range(12):
            self.run_for(drive, 0.2)
            self.brain.delay = 0.19 if i % 2 else 0.28
            self.run_for(drive, 3)
        self.assertEqual(drive.late, 0)

    def test_half_speed_looks_half_as_often(self):
        drive = self.drive(every=30, rate=0.5)
        self.run_for(drive, 20)
        self.assertAlmostEqual(float(np.median(np.diff(self.brain.questions))), 1.9, delta=0.12)
        self.assertEqual((drive.speed, drive.late), (100.0, 0))

    def test_a_model_that_hangs_stops_the_arm(self):
        drive = self.drive()
        self.run_for(drive, 2)
        self.brain.delay = 1e9
        with self.assertRaises(Halt) as halt:
            self.run_for(drive, 10)
        self.assertEqual(halt.exception.reason.code, "model_late")
        self.assertGreater(drive.late, 5)
        self.assertLess(self.clock.now, 3.3 * 2 + 0.6)

    def test_no_first_answer_and_an_error(self):
        with self.assertRaises(Halt) as halt:
            self.run_for(self.drive(delay=1e9), 5)
        self.assertEqual(halt.exception.reason.code, "model_late")
        drive = self.drive()
        self.brain.error = "RuntimeError"
        with self.assertRaises(Halt) as halt:
            drive.goal(0.0, START)
        self.assertEqual(halt.exception.reason.code, "model_failed")

    def test_the_end(self):
        drive = self.drive(longest=2)
        self.assertIsNone(self.run_for(drive, 2.2)[-1])
        self.assertEqual(drive.why, "longest")

    def test_angles_beyond_the_joint_are_counted(self):
        drive = self.drive()
        drive._safety.allowed = [(-100.0, 1.0)] + ALLOWED[1:]
        self.run_for(drive, 2)
        times, most = drive.beyond["shoulder_pan"]
        self.assertGreater(times, 10)
        self.assertGreater(most, 1.5)
        self.assertEqual(list(drive.beyond), ["shoulder_pan"])

    def test_take_over_waits_for_the_same_pose_and_the_gripper(self):
        drive = self.drive()
        self.run_for(drive, 1)
        held = list(drive.hold)
        drive.take_over()
        self.leader.position, self.leader.read_at = [50.0] * 5 + [90.0], 1e9
        self.assertEqual(self.run_for(drive, 1)[-1], held, "the arm does not move towards the leader")
        self.assertEqual(drive.mode, MEET)
        self.leader.position = [v + 1 for v in held[:5]] + [held[5] + 40]
        self.run_for(drive, 0.2)
        self.assertEqual(drive.mode, MEET, "the gripper is not close enough: a held thing would fall")
        self.assertAlmostEqual(drive.state()["apart"][5], 40, delta=0.2)
        self.leader.position = [v + 1 for v in held[:5]] + [held[5] + 5]
        self.assertEqual(self.run_for(drive, 0.1)[-1], self.leader.position)
        self.assertEqual((drive.mode, drive.speed, drive.corrections), (YOU, 200.0, 1))
        self.leader.read_at = -1.0
        with self.assertRaises(Halt) as halt:
            self.run_for(drive, 0.1)
        self.assertEqual(halt.exception.reason.code, "leader_silent")

    def test_an_old_answer_after_a_correction_is_not_used(self):
        drive = self.drive(delay=0.3, every=10)
        self.run_for(drive, 1)
        drive.take_over()
        old = self.brain._waiting
        drive.give_back()
        self.brain.questions.clear()
        goals = self.run_for(drive, 0.2)
        self.assertEqual(len(self.brain.questions), 1, "it looks anew")
        self.assertTrue(all(goal == goals[0] for goal in goals), "and holds until the new answer")
        self.assertIsNot(self.brain._waiting, old)

    def test_a_leader_that_is_not_there_does_not_hurt_while_waiting(self):
        drive = self.drive()
        self.run_for(drive, 1)
        drive.take_over()
        self.run_for(drive, 3)
        self.assertEqual((drive.mode, drive.state()["apart"]), (MEET, None))
        drive.give_back()
        self.run_for(drive, 1)
        self.assertEqual(drive.mode, MODEL)


class PipeBrain(FakeBrain):
    """In place of driving.Brain inside the loop of the arm: asks for a slow turn of the base."""

    def __init__(self, address, key, model):
        super().__init__(SimpleNamespace(now=0.0), 0.0)
        self.closed, self.seen = False, []

    def ask(self, at, state, pictures):
        self.seen.append({camera: picture.shape for camera, picture in pictures.items()})
        actions = np.tile(np.array(state, np.float32), (100, 1))
        actions[:, 0] += np.arange(100) * 0.3
        self._waiting = 0.0, (at, actions, 12.0)

    def close(self):
        self.closed = True


arm_process.Brain = PipeBrain          # the tests run side by side, so it is replaced once for all of them


class ArmTest(unittest.TestCase):
    """The whole loop of the arm with the virtual arm."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.bench = Bench()
        self.addCleanup(self.bench.close)
        self.assertIsNotNone(self.bench.ready())
        self.loop = self.bench.loop

    def order(self, **more):
        return {"address": "", "secret": b"", "model": "models/model-1", "key": "k", "rate": 1.0, "every": 30, "longest": 20, "slowest": 0, "folder": str(self.folder / "launch"),
                "info": {"id": "launches/x", "made_from": []}, "corrected": {"id": "takes/x", "folder": str(self.folder / "take"), "label": "usual"}} | more

    def ask(self, command, **params):
        """The answer comes from the calculation beside the loop."""
        self.bench.outbox.sent.clear()
        self.loop.handle({"cmd": command, "id": 7} | params, time.perf_counter())
        found = lambda: next((content for kind, content in self.bench.outbox.sent if kind == "answer"), None)
        self.assertIsNotNone(self.bench.run(4, found))
        return found()[1]

    def sent(self, kind):
        return [content for name, content in self.bench.outbox.sent if name == kind]

    def test_a_launch_with_a_correction(self):
        self.assertEqual(self.ask("drive", **self.order()), {"refused": "motors_off"})
        self.assertIsNone(self.bench.do("power", on=True))
        self.assertIsNone(self.ask("drive", **self.order()))
        self.bench.run(1.2)
        self.assertEqual(self.loop.safety.source, "model")
        self.assertGreater(self.loop.arm.follower.position[0], REST[0] + 3)
        brain = self.loop.guide.brain
        self.assertEqual(brain.seen[0], {"front": (480, 640, 3), "gripper": (480, 640, 3)})
        self.assertEqual(self.loop.state(time.perf_counter())["drive"]["who"], "model")
        self.assertIsNone(self.bench.do("take_over"))
        self.assertIsNotNone(self.bench.run(6, lambda: self.loop.guide.mode == YOU), "the invisible hand brings the leader")
        self.bench.run(1.5)
        self.assertIsNone(self.bench.do("give_back"))
        self.bench.run(0.7)
        self.assertEqual(self.loop.guide.mode, MODEL)
        self.assertIsNone(self.bench.do("finish"))
        self.assertIsNotNone(self.bench.run(6, lambda: self.sent("launch")))
        self.assertTrue(brain.closed)
        launch, = self.sent("launch")
        self.assertEqual((launch["saved"], launch["ended"], launch["virtual"], len(launch["takes"])), (True, "you", True, 1))
        info = json.loads((self.folder / "launch/info.json").read_text())
        signals = json.loads((self.folder / "launch/signals.json").read_text())
        self.assertEqual((info["facts"]["corrections"], info["facts"]["late"]), (1, 0))
        self.assertEqual(sorted(set(signals["who"])), [MODEL, MEET, YOU])
        answers = np.load(self.folder / "launch/answers.npz")
        self.assertEqual(answers["actions"].shape[1:], (100, 6))
        (first, last), = recording.corrections(signals["who"])
        take = json.loads((self.folder / "take-1/signals.json").read_text())
        self.assertEqual((take["action"], len(take["time"]), take["time"][0]), (signals["action"][first:last], last - first, 0))
        self.assertNotIn("who", take)
        self.assertIn("model_finished", [event["code"] for event in self.sent("event")])

    def test_the_end_of_an_episode_does_not_end_the_record_of_a_launch(self):
        """An order that comes late would leave a model that leads without being recorded."""
        self.bench.do("power", on=True)
        self.assertIsNone(self.ask("drive", **self.order()))
        self.bench.run(0.5)
        self.bench.do("record_end")
        self.bench.run(0.5)
        self.assertEqual((self.sent("launch"), self.loop.safety.source), ([], "model"))
        self.assertIsNone(self.bench.do("finish"))
        self.assertIsNotNone(self.bench.run(6, lambda: self.sent("launch")))
        self.assertTrue(self.sent("launch")[0]["saved"])

    def test_stop_and_a_touched_slider_end_the_launch(self):
        self.bench.do("power", on=True)
        self.assertIsNone(self.ask("drive", **self.order()))
        self.bench.run(0.5)
        self.bench.do("stop")
        self.assertIsNotNone(self.bench.run(5, lambda: self.sent("launch")))
        self.assertEqual(self.sent("launch")[0]["ended"], "you_button")
        self.assertEqual(self.ask("drive", **self.order()), {"refused": "stopped"})
        self.bench.do("resume")
        self.assertIsNone(self.ask("drive", **self.order(folder=str(self.folder / "second"))))
        self.bench.run(0.5)
        self.bench.do("slide", goal=REST)
        self.assertIsNotNone(self.bench.run(5, lambda: self.sent("launch")))
        self.assertEqual((self.sent("launch")[0]["ended"], self.sent("take")), ("you", []))
        self.assertEqual(self.loop.safety.source, "sliders")

    def test_a_model_that_hangs(self):
        """STOP and the arm work, only the model does not answer."""
        self.bench.do("power", on=True)
        self.assertIsNone(self.ask("drive", **self.order()))
        self.bench.run(0.3)
        self.loop.guide.brain.ask = lambda *_: None
        self.assertIsNotNone(self.bench.run(6, lambda: self.loop.safety.stopped))
        self.assertEqual(self.loop.safety.stopped.code, "model_late")

    def test_take_over_without_a_model(self):
        self.assertEqual(self.bench.do("take_over"), {"refused": "no_model_leads"})
        self.assertEqual(self.bench.do("give_back"), {"refused": "no_model_leads"})


class CutTest(unittest.TestCase):
    def test_parts_led_by_a_person(self):
        who = [0] * 10 + [1] * 5 + [2] * 45 + [0] * 3 + [2] * 10 + [0] * 2 + [2] * 31
        self.assertEqual(recording.corrections(who), [(16, 60), (76, 106)], "10 rows are too few, and the first row is even")
        self.assertEqual(recording.corrections([]), [])

    def test_pictures_and_signals_stay_together(self):
        with tempfile.TemporaryDirectory() as folder:
            source, target = Path(folder) / "a", Path(folder) / "b"
            recorder = recording.Recorder(source, {"id": "launches/a"}, 60, 0.0, "model")
            for i in range(90):
                picture = np.zeros((480, 640, 3), np.uint8)
                picture[:, :i * 7] = 200                                   # a bar that grows shows the number of the picture
                recorder.add(i / 30, [i] * 6, [i] * 6, None, True, {"front": (i, picture), "gripper": (i, picture)}, 2 if i >= 20 else 0)
            recorder.ended = "you"
            self.assertTrue(recorder.finish())
            (first, last), = recording.corrections([2 if i >= 20 else 0 for i in range(90)])
            recording.cut(source, target, first, last, {"id": "takes/a"})
            with av.open(str(target / "front.mp4")) as video:
                bars = [int((frame.to_ndarray(format="gray")[240] > 100).sum()) for frame in video.decode(video=0)]
            signals = json.loads((target / "signals.json").read_text())
            self.assertEqual(len(bars), len(signals["state"]))
            for bar, state in zip(bars, signals["state"]):
                self.assertAlmostEqual(bar, state[0] * 7, delta=8)
            with self.assertRaises(OSError):
                recording.cut(source, Path(folder) / "c", 21, 60, {"id": "takes/c"})


if __name__ == "__main__":
    unittest.main()
