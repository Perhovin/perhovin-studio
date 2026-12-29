"""Recipes, measurements and versions of datasets. LeRobot itself opens what was built."""
import math
import os
import tempfile
import threading
import unittest
from pathlib import Path

import numpy as np

from bench import make_dataset, scene
from studio import data_process, examine, recipes
from studio.episodes import CAMERAS, Episodes, Pictures, Take
from studio.recording import Recorder
from studio.storage import file_hash, read_json, remove
from studio.task import CAP, INSIDE, TEMPLATES

os.environ |= {"HF_HUB_OFFLINE": "1", "HF_DATASETS_OFFLINE": "1"}
TASK, CONDITIONS = TEMPLATES["tube"]["task"], [one["id"] for one in TEMPLATES["tube"]["conditions"]]


def files_of(folder):
    return {file.relative_to(folder).as_posix(): file_hash(file) for file in sorted(Path(folder).rglob("*")) if file.is_file()}


def make_take(folder, frames=60, start=20.0):
    """A take made without an arm: the shoulder goes up by one degree per frame, the picture gets brighter."""
    recorder = Recorder(folder, {"id": "takes/1", "virtual": True, "task": "another task", "label": "tilted", "made_from": []}, 60, 0.0)
    for i in range(frames):
        angles = [start, -90 + i, 0, 0, 0, 50]
        recorder.add(i / 30, angles, angles, angles, True, {camera: (i, scene(camera) + np.uint8(i)) for camera in CAMERAS})
    assert recorder.finish()
    return folder


class RecipeTest(unittest.TestCase):
    def test_names_of_versions(self):
        self.assertEqual(recipes.next_name(["1.0"], "1.0", False), "1.1")
        self.assertEqual(recipes.next_name(["1.0", "1.1", "1.10", "2.0"], "1.0", False), "1.11")
        self.assertEqual(recipes.next_name(["1.0", "1.1"], "1.1", True), "2.0")
        self.assertEqual(recipes.next_name(["1.0", "2.0", "2.1", "import-1"], "2.0", False), "2.2")
        self.assertEqual(recipes.next_name(["1.0", "import-1"], "import-1", False), "2.0")

    def test_validation_is_at_the_end_and_excluded_episodes_are_out(self):
        recipe = recipes.recipe_of("datasets/1.0", {"facts": {"episodes": 5}})
        recipe["episodes"][1]["validation"] = recipe["episodes"][3]["validation"] = True
        recipe["episodes"][2]["use"] = False
        self.assertEqual([one["episode"] for one in recipes.used(recipe)], [0, 4, 1, 3])

    def test_a_cut_leaves_at_least_a_second(self):
        one = recipes.entry("datasets/1.0", 3)
        self.assertEqual(recipes.clean_episode(one | {"start": 10, "end": 50}, 90, CONDITIONS)["end"], 50)
        for wrong in ({"start": 11, "end": 50}, {"start": -1}, {"label": "upside down"}, {"end": "x"}):
            with self.assertRaises(ValueError):
                recipes.clean_episode(one | wrong, 90, CONDITIONS)

    def test_settings_stay_inside_their_limits(self):
        self.assertEqual(recipes.clean_augmentation({"on": 1, "brightness": 90, "contrast": -5, "saturation": 50, "hue": 5, "shift": 0}), {"on": True, "brightness": 50, "contrast": 0, "saturation": 50, "hue": 5, "shift": 0})
        plan = recipes.clean_plan(recipes.PLAN | {"target": 500, "longest": 1, "wanted": ["tilted", "nonsense", "usual"], "task": "  put   it "}, CONDITIONS)
        self.assertEqual(plan, {"task": "put it", "target": 50, "longest": 5, "pause": 0, "before": 0.5, "after": 1.0, "wanted": ["usual", "tilted"]})
        older = {key: value for key, value in recipes.PLAN.items() if key != "pause"}
        self.assertEqual([recipes.clean_plan(older | change, CONDITIONS)["pause"] for change in ({}, {"pause": 15}, {"pause": 999}, {"pause": -3})], [0, 15, 120, 0])
        with self.assertRaises(ValueError):
            recipes.clean_plan(recipes.PLAN | {"task": " "}, CONDITIONS)


class ExamineTest(unittest.TestCase):
    def signal(self, still_before, moves, still_after):
        rise = np.concatenate([np.zeros(still_before), np.linspace(0, 60, moves), np.full(still_after, 60.0)])
        return np.outer(rise, [1, 0, 0, 0, 0, 0])

    def test_still_parts(self):
        state = self.signal(30, 61, 90)
        found = examine.look(state, state)
        self.assertEqual((found["frames"], found["moves"], found["gap"]), (181, True, None))
        self.assertAlmostEqual(found["head"], 33, delta=1)         # the first frame that is more than 2° away
        self.assertAlmostEqual(found["tail"], 92, delta=1)
        self.assertAlmostEqual(found["speed"], 30, delta=0.1)

    def test_an_arm_that_never_moves(self):
        self.assertEqual({key: examine.look(np.zeros((50, 6)), np.zeros((50, 6)))[key] for key in ("moves", "head", "tail")}, {"moves": False, "head": 0, "tail": 0})

    def test_a_jerk_and_a_gap(self):
        state, times = self.signal(10, 61, 10), np.arange(81) / 30
        state[40, 2] += 5
        times[50:] += 0.1
        found = examine.look(state, state, times)
        self.assertGreater(found["jerk"], 9)
        self.assertEqual(found["gap"], 133)
        self.assertLess(examine.look(self.signal(10, 61, 10), state)["jerk"], 12)

    def test_repeats(self):
        a, b = self.signal(30, 61, 90), self.signal(80, 30, 71)
        self.assertEqual(examine.repeats([a, b, a + 0.4]), {2: 0})

    def test_the_blue_cap(self):
        picture = np.full((480, 640, 3), 120, np.uint8)
        self.assertIsNone(examine.find(picture, CAP))
        self.assertIsNone(examine.find(picture, None), "the project does not say what to look for")
        picture[420:445, 250:270] = (20, 20, 200)
        self.assertEqual(examine.find(picture, CAP), [259.5, 432.0])

    def test_the_tube_at_the_end(self):
        def ended(row, column, size=20):
            picture = np.full((480, 640, 3), 120, np.uint8)
            picture[350:360, 110:120] = (20, 20, 200)                # another small blue thing on the table
            picture[row:row + size, column:column + size] = (20, 20, 200)
            return examine.at_end(picture, CAP, INSIDE)
        self.assertEqual([ended(250, 300), ended(200, 205), ended(420, 240), ended(250, 560)], ["in", "in", "out", "out"])
        self.assertIsNone(ended(250, 300, 5), "too small, so it is not the cap")


class BuildTest(unittest.TestCase):
    """One version of two recorded episodes and one take: cut, split, built and opened by LeRobot."""

    lock, temporary = threading.Lock(), None

    def setUp(self):
        with BuildTest.lock:                    # the tests run side by side, the version is built once
            if BuildTest.temporary is None:
                BuildTest.temporary = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
                BuildTest.prepare()

    @classmethod
    def prepare(cls):
        folder = cls.folder = Path(cls.temporary.name)
        make_dataset(folder / "datasets/1.0/lerobot")
        make_take(folder / "takes/1")
        cls.before = files_of(folder)
        old, take = folder / "datasets/1.0", folder / "takes/1"
        cls.plan = [
            {"folder": str(old), "episode": 1, "start": 12, "end": 20, "task": TASK, "validation": False, "files": files_of(old)},
            {"folder": str(take), "episode": 0, "start": 5, "end": 0, "task": "another task", "validation": False, "files": files_of(take)},
            {"folder": str(old), "episode": 0, "start": 0, "end": 30, "task": TASK, "validation": True, "files": files_of(old)},
        ]
        cls.parts, cls.target = [], folder / "work/dataset-2.0"
        cls.done = data_process.build({"target": str(cls.target), "plan": cls.plan, "robot": "so_follower"}, cls.parts.append)

    def test_originals_did_not_change(self):
        now = files_of(self.folder)
        self.assertEqual({name: now[name] for name in self.before}, self.before)

    def test_what_it_says_about_itself(self):
        facts = self.done["facts"]
        self.assertEqual((facts["episodes"], facts["frames"]), (3, 58 + 55 + 60))
        self.assertEqual(self.done["files"].keys(), files_of(self.target).keys())
        self.assertEqual(sorted(self.parts), self.parts)
        self.assertLessEqual(self.parts[-1], 1)

    def test_lerobot_gives_the_same_rows_and_pictures(self):
        from lerobot.datasets.lerobot_dataset import LeRobotDataset
        dataset = LeRobotDataset("local/test", root=self.target / "lerobot")
        self.assertEqual((dataset.num_episodes, dataset.num_frames, dataset.fps, dataset.meta.robot_type), (3, 173, 30, "so_follower"))
        old, take, row = Episodes(self.folder / "datasets/1.0/lerobot"), Take(self.folder / "takes/1"), 0
        for number, (recording, episode, start, length) in enumerate(((old, 1, 12, 58), (take, 0, 5, 55), (old, 0, 0, 60))):
            action, state = recording.signals(episode)
            videos = {camera: recording.video(episode, camera) for camera in CAMERAS}
            for i in (0, 1, 29, length - 1):
                item = dataset[row + i]
                self.assertEqual((int(item["episode_index"]), int(item["frame_index"]), int(item["index"])), (number, i, row + i))
                self.assertAlmostEqual(float(item["timestamp"]), i / 30, places=4)
                np.testing.assert_allclose(item["action"], action[start + i], atol=1e-3)
                np.testing.assert_allclose(item["observation.state"], state[start + i], atol=1e-3)
                for camera, (file, begin) in videos.items():
                    pictures = Pictures(file)
                    wanted = {shift: pictures.at(begin + (start + i + shift) / 30).copy() / 255 for shift in (-1, 0, 1) if start + i + shift >= 0}
                    pictures.close()
                    seen = item[f"observation.images.{camera}"].numpy().transpose(1, 2, 0)
                    apart = {shift: np.abs(seen - picture).mean() for shift, picture in wanted.items()}
                    self.assertEqual(min(apart, key=apart.get), 0, f"{camera}, episode {number}, row {i}: {apart}")
            row += length
        self.assertEqual(dataset[0]["task"], TASK)
        self.assertEqual(dataset[58]["task"], "another task")

    def test_the_numbers_for_normalization_come_from_the_training_part(self):
        stats = read_json(self.target / "lerobot/meta/stats.json")
        old, take = Episodes(self.folder / "datasets/1.0/lerobot"), Take(self.folder / "takes/1")
        training = np.concatenate([old.signals(1)[1][12:70], take.signals(0)[1][5:]])
        everything = np.concatenate([training, old.signals(0)[1][:60]])
        for name, values in (("mean", training.mean(0)), ("std", training.std(0)), ("min", training.min(0)), ("max", training.max(0))):
            np.testing.assert_allclose(stats["observation.state"][name], values, atol=0.01, err_msg=name)
        self.assertGreater(np.abs(everything.mean(0) - training.mean(0)).max(), 1, "the test would not notice a leak")
        self.assertEqual(stats["observation.state"]["count"], [113])
        np.testing.assert_allclose(self.done["facts"]["numbers"]["mean"], training.mean(0), atol=0.01)
        light = np.array(stats["observation.images.front"]["mean"]).ravel()
        self.assertTrue(((light > 0.3) & (light < 0.6)).all(), light)

    def test_lerobot_takes_the_same_episodes_for_its_check(self):
        """LeRobot holds back the last ceil(n * eval_split) episodes of a task."""
        from lerobot.datasets.lerobot_dataset import LeRobotDataset
        tasks = LeRobotDataset("local/test", root=self.target / "lerobot").meta.episodes["tasks"]
        ours = [number for number, one in enumerate(self.plan) if one["validation"]]
        same_task = [number for number, names in enumerate(tasks) if names == [TASK]]
        self.assertEqual(same_task[len(same_task) - math.ceil(len(same_task) * 0.4):], ours)

    def test_a_wrong_version_is_noticed(self):
        from studio import datasets
        shifted = [self.plan[0] | {"start": 13, "end": 19}, *self.plan[1:]]
        with self.assertRaises(datasets.Wrong):
            datasets.prove(self.target / "lerobot", shifted)
        with self.assertRaises(datasets.Wrong):
            datasets.prove(self.target / "lerobot", self.plan[:2])

    def test_a_changed_original_is_noticed(self):
        from studio import datasets
        plan = [self.plan[1] | {"files": self.plan[1]["files"] | {"front.mp4": "0" * 64}}]
        with self.assertRaises(datasets.Wrong) as caught:
            datasets.build(self.folder / "work/broken", plan, "so_follower")
        self.assertEqual(caught.exception.code, "original_changed")

    def test_pictures_for_the_screen(self):
        content = {"folder": str(self.folder / "takes/1"), "episode": 0, "second": 1.0, "augmentation": recipes.AUGMENTATION | {"on": True}}
        shown = data_process.preview(content, None)
        self.assertEqual((len(shown), len(set(shown))), (6, 6))
        self.assertEqual(shown, data_process.preview(content, None), "the same settings show the same pictures")
        off = data_process.preview(content | {"augmentation": recipes.AUGMENTATION}, None)
        self.assertEqual(set(off), {shown[0]})

    def test_another_dataset_is_looked_at_before_it_is_copied(self):
        limits = [(-110, 110)] * 5 + [(0, 100)]
        found = data_process.check_import({"folder": str(self.target), "limits": limits}, None)
        self.assertEqual((found["episodes"], found["units"], found["outside"]), (3, "maybe", []))
        copied = data_process.bring({"folder": found["folder"], "target": str(self.folder / "work/import-1")}, self.parts[:0].append)
        self.assertEqual(copied["facts"]["frames"], 173)
        remove(self.folder / "work/import-1")

    def test_other_units_and_other_joints_are_refused(self):
        import json

        import pyarrow as pa
        import pyarrow.parquet as parquet
        limits = [(-110, 110)] * 5 + [(0, 100)]
        folder = make_dataset(self.folder / "other")
        check = lambda: data_process.check_import({"folder": str(folder), "limits": limits}, None)
        self.assertEqual(check()["no"], "import_no_dataset")
        info = read_json(self.target / "lerobot/meta/info.json")
        (folder / "meta/info.json").write_text(json.dumps(info))
        self.assertEqual(check()["units"], "maybe")
        file = folder / "data/chunk-000/file-000.parquet"
        table = parquet.read_table(file)
        for factor, units in ((math.pi / 180, "radians"), (4, "other")):
            changed = pa.table({name: [(np.array(row) * factor).tolist() for row in table[name].to_pylist()] if name in ("action", "observation.state") else table[name] for name in table.column_names})
            parquet.write_table(changed, file)
            self.assertEqual(check()["units"], units)
        for change, code in (({"codebase_version": "v2.1"}, "import_version"), ({"fps": 15}, "import_rate"), ({"features": info["features"] | {"action": {"names": ["a"]}}}, "import_joints"),
                             ({"features": {name: value for name, value in info["features"].items() if "gripper" not in name}}, "import_cameras")):
            (folder / "meta/info.json").write_text(json.dumps(info | change))
            self.assertEqual(check()["no"], code)

    def test_a_missing_file_is_named(self):
        with self.assertRaises(FileNotFoundError) as caught:
            open(self.folder / "gone.mp4")
        self.assertEqual(data_process.refusal(caught.exception), {"refused": "file_missing", "params": {"file": str(self.folder / "gone.mp4")}})
        self.assertEqual([data_process.refusal(error)["refused"] for error in (OSError(28, "full"), ValueError("no"))], ["disk_full", "job_failed"])

    def test_episodes_are_measured_once(self):
        reported = []
        found = data_process.look({"folder": str(self.folder / "datasets/1.0"), "cache": str(self.folder / "cache/datasets-1.0"), "look": CAP}, reported.append)
        self.assertEqual([one["frames"] for one in found], [90, 90])
        self.assertLess(max(one["same"][camera] for one in found for camera in CAMERAS), 5)
        self.assertEqual(read_json(self.folder / "cache/datasets-1.0/looked.json"), found)
        self.assertTrue((self.folder / "cache/datasets-1.0/1.jpg").exists())
        self.assertEqual(reported[-1], 1)


if __name__ == "__main__":
    unittest.main()
