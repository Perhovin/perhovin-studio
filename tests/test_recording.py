"""Recording of an episode in the process of the arm, with a virtual arm whose leader is led by an invisible hand."""
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import av
import numpy as np

from bench import Bench, make_dataset, scene
from studio import recording
from studio.episodes import CAMERAS, Episodes, Take
from studio.storage import file_hash, read_json

INFO = {"id": "takes/1", "made": "2026-12-28T12:00:00", "made_from": [], "task": "a task", "label": "usual"}


def pictures_of(file):
    with av.open(str(file)) as video:
        return [frame.to_ndarray(format="rgb24") for frame in video.decode(video=0)]


class RecordingTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.dataset = make_dataset(self.folder / "record/lerobot")

        def prepare(world):
            world.episodes = Episodes(self.dataset)
        self.bench = Bench(prepare=prepare)
        self.world = self.bench.devices
        self.addCleanup(self.bench.close)
        self.bench.run(1.5)
        self.take = self.folder / "take-1"

    def follow(self):
        self.bench.do("power", on=True)
        self.bench.do("speed", value=90)
        self.assertIsNone(self.bench.do("follow"))
        self.assertIsNotNone(self.bench.run(3, lambda: self.bench.loop.guide and self.bench.loop.guide.joined_at is not None))

    def record(self, longest=20):
        return self.bench.do("record", folder=str(self.take), info=INFO, longest=longest)

    def taken(self, seconds=5):
        """What the process of the arm says when the files are closed."""
        found = lambda: [content for kind, content in self.bench.outbox.sent if kind == "take"]
        self.assertIsNotNone(self.bench.run(seconds, found), "the episode was not closed")
        return found()[-1]

    def test_only_an_arm_that_repeats_the_leader_is_recorded(self):
        self.assertEqual(self.record(), {"refused": "not_following"})
        self.follow()
        self.bench.do("fault", name="camera_cable", on=True)
        self.bench.run(0.3)
        answer = self.record()
        self.assertIn(answer["refused"], ("no_picture", "not_following"))      # the arm stops too when a camera is gone
        self.assertFalse(self.take.exists())

    def test_angles_and_pictures_stay_together(self):
        self.follow()
        self.assertIsNone(self.record())
        self.assertEqual(self.record(), {"refused": "recording"})
        self.assertEqual(self.bench.run(9, lambda: self.world._waits) is not None, True, "the hand shows the task once")
        self.bench.run(0.5)
        self.assertGreater(self.bench.loop.state(time.perf_counter())["recording"]["frames"], 90)
        self.bench.do("record_end")
        report = self.taken()
        self.assertEqual((report["saved"], report["ended"], report["virtual"]), (True, "you", True))
        info, signals, take = read_json(self.take / "info.json"), json.loads((self.take / "signals.json").read_text()), Take(self.take)
        facts, (action, state) = info["facts"], take.signals(0)
        self.assertEqual((info["virtual"], info["kept"], info["label"], facts["ended"]), (True, False, "usual", "you"))
        self.assertEqual(info["files"].keys(), {"front.mp4", "gripper.mp4", "first.jpg", "signals.json"})
        for name, file in info["files"].items():
            self.assertEqual(file_hash(self.take / name), file["sha256"])
        videos = {camera: pictures_of(self.take / f"{camera}.mp4") for camera in CAMERAS}
        self.assertEqual({len(video) for video in videos.values()} | {len(action), len(state), len(signals["time"])}, {facts["frames"]})
        self.assertAlmostEqual(np.diff(signals["time"]).mean(), 1 / 30, delta=0.002)
        self.assertLess(np.abs(np.array(signals["leader"]) - action).max(), 8, "the command follows the leader")
        # In this dataset the picture gets brighter while the leader rises and falls, so both show the same moment.
        light = np.array([picture.mean() for picture in videos["front"]])
        moving = np.flatnonzero((light > light.min() + 8) & (light < light.max() - 8))
        top, middle = int(np.argmax(np.array(signals["leader"])[:, 1])), light.min() + (light.max() - light.min()) / 2
        self.assertGreater(len(moving), 30)
        self.assertLess(abs(int(np.argmin(np.abs(light - middle))) - top), 6, "pictures and angles are apart")

    def test_the_longest_time_ends_it(self):
        self.follow()
        self.record(longest=1)
        self.assertEqual(self.taken()["ended"], "longest")
        facts = read_json(self.take / "info.json")["facts"]
        self.assertAlmostEqual(facts["frames"] + facts["missed"], 30, delta=2)
        self.assertEqual(self.bench.loop.safety.source, "leader", "the arm still repeats the leader")

    def test_a_stop_ends_it_and_the_episode_stays(self):
        self.follow()
        self.record()
        self.bench.run(1)
        self.bench.do("stop")
        self.assertEqual({key: self.taken()[key] for key in ("saved", "ended")}, {"saved": True, "ended": "you_button"})

    def test_a_cable_that_is_pulled_out(self):
        self.follow()
        self.record()
        self.bench.run(1)
        self.bench.do("fault", name="follower_cable", on=True)
        report = self.taken()
        self.assertEqual((report["saved"], report["ended"]), (True, "arm_silent"))
        facts = read_json(self.take / "info.json")["facts"]
        self.assertGreater(facts["old"], 0, "the angles of the last rows are old")
        self.assertEqual(len(pictures_of(self.take / "front.mp4")), facts["frames"])

    def test_a_frozen_camera_is_counted(self):
        self.follow()
        self.record()
        self.bench.run(1)
        self.bench.do("fault", name="camera_frozen", on=True)
        self.assertEqual(self.taken()["ended"], "camera_silent")
        same = read_json(self.take / "info.json")["facts"]["same"]
        self.assertGreater(same["front"], 20)
        self.assertLess(same["gripper"], same["front"] / 2)

    def test_a_disk_that_is_full(self):
        self.follow()

        class Full:
            """The place on the disk ends after the first pictures."""
            def __init__(self, video):
                self.video, self.left = video, 10

            def __enter__(self):
                return self

            def __exit__(self, *_):
                self.video.close()

            def add_stream(self, *arguments, **options):
                return self.video.add_stream(*arguments, **options)

            def mux(self, packets):
                self.left -= 1
                if self.left < 0:
                    raise OSError(28, "No space left on device")
                self.video.mux(packets)
        real = av.open
        mine = lambda file, mode="r": Full(real(file, mode)) if str(self.take) in str(file) else real(file, mode)      # other tests run at the same time
        with mock.patch.object(recording.av, "open", mine):
            self.record()
            report = self.taken()
        self.assertEqual((report["saved"], report["ended"]), (False, "not_saved"))
        self.assertIn("No space", report["error"])
        self.assertFalse((self.take / "info.json").exists(), "it does not look like a finished episode")
        self.assertEqual(self.bench.loop.safety.source, "leader", "the arm goes on")

    def test_a_slow_encoder_never_moves_pictures_against_angles(self):
        recorder, picture = recording.Recorder(self.take, INFO, 60, 0.0), scene("front")
        for number in range(130):          # much faster than any encoder
            recorder.add(number / 30, [0] * 6, [0] * 6, [0] * 6, True, {camera: (number, picture) for camera in CAMERAS})
        self.assertTrue(recorder.finish())
        facts = read_json(self.take / "info.json")["facts"]
        self.assertGreater(facts["lost"]["front"], 0)
        self.assertEqual((len(pictures_of(self.take / "front.mp4")), facts["frames"], facts["moves"]), (130, 130, False))

    def test_the_program_is_closed_during_a_recording(self):
        self.follow()
        self.record()
        self.bench.run(1)
        self.bench.loop.close()
        self.assertEqual(read_json(self.take / "info.json")["facts"]["ended"], "program_closed")
        self.assertGreater(len(pictures_of(self.take / "gripper.mp4")), 25)

    def test_any_recording_is_repeated_slower_and_cut(self):
        self.bench.do("power", on=True)
        self.bench.do("speed", value=90)
        self.bench.do("repeat", folder=str(self.dataset.parent), episode=1, cut=[15, 30], rate=0.5, key="k", name=1)
        self.assertIsNotNone(self.bench.run(4, lambda: self.bench.loop.guide and self.bench.loop.guide.started))
        started, highest = time.perf_counter(), []
        self.assertIsNotNone(self.bench.run(6, lambda: highest.append(self.world.goal[1]) or "episode_finished" in self.bench.outbox.codes("event")))
        self.assertAlmostEqual(time.perf_counter() - started, 45 / 30 / 0.5, delta=0.4)
        self.assertAlmostEqual(max(highest), -50, delta=2)
        self.assertEqual(self.bench.loop.safety.source, None)


if __name__ == "__main__":
    unittest.main()
