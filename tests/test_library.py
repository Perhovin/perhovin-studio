"""Poses and movements on the disk: versions, the trash folder, files that were edited by hand."""
import json
import tempfile
import unittest
from pathlib import Path

from studio.library import REST, Library, clean_name, clean_steps

ANGLES = [1.0, 2.0, 3.0, 4.0, 5.0, 60.0]


class LibraryTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.library = Library(self.folder)

    def pose(self, name, angles=ANGLES, id=None):
        return self.library.save("poses", id, {"name": name, "angles": angles, "calibration": "calibrations/2026-12-18", "virtual": False})

    def movement(self, *poses, id=None, speed=30.0):
        return self.library.save("movements", id, {"name": "there and back", "steps": [{"pose": pose, "speed": speed, "pause": 0.0} for pose in poses]})

    def test_every_change_is_a_new_version_and_an_old_one_can_be_returned(self):
        pose = self.pose("one")
        self.pose("one", [9.0] * 6, pose)
        self.library.return_version("poses", pose, 1)
        for library in (self.library, Library(self.folder)):
            self.assertEqual([(v["version"], v["angles"][0]) for v in library.things["poses"][pose]], [(1, 1.0), (2, 9.0), (3, 1.0)])
        self.assertEqual(sorted(file.name for file in (self.folder / "poses" / pose).iterdir()), ["1.json", "2.json", "3.json"])
        with self.assertRaises(StopIteration):
            self.library.return_version("poses", pose, 7)

    def test_deleted_things_lie_in_the_trash_folder(self):
        pose = self.pose("one")
        self.pose("two", id=pose)
        self.library.delete("poses", pose)
        self.assertEqual((self.library.things["poses"], Library(self.folder).things["poses"]), ({}, {}))
        trash, = (self.folder / "trash").iterdir()
        self.assertEqual(json.loads((trash / "1.json").read_text(encoding="utf-8"))["name"], "one")
        self.pose("three", id=pose)
        self.library.delete("poses", pose)
        self.assertEqual(len(list((self.folder / "trash").iterdir())), 2, "nothing is replaced there")

    def test_a_pose_is_needed_also_by_an_old_version_of_a_movement(self):
        one, two, three = self.pose("one"), self.pose("two"), self.pose("three")
        movement = self.movement(one, two)
        self.movement(two, id=movement)
        self.assertEqual([self.library.used(pose) for pose in (one, two, three)], [True, True, False])

    def test_a_file_edited_by_hand_does_not_break_the_program(self):
        pose, movement = self.pose("one"), self.movement(REST)
        good = json.loads((self.folder / "poses" / pose / "1.json").read_text(encoding="utf-8"))
        for number, broken in enumerate(("{", "[]", "7", {"angles": [1, 2]}, {"angles": [1, 2, 3, 4, 5, None]}, {"angles": [1, 2, 3, 4, 5, float("nan")]}, {"name": 5}, {"version": 1}, {"calibration": None}), 2):
            text = broken if isinstance(broken, str) else json.dumps(good | {"version": number} | broken)
            (self.folder / "poses" / pose / f"{number}.json").write_text(text, encoding="utf-8")
        for number, step in enumerate(({"speed": "fast"}, {"pause": float("inf")}, {"pose": None}), 2):
            content = json.loads((self.folder / "movements" / movement / "1.json").read_text(encoding="utf-8")) | {"version": number}
            (self.folder / "movements" / movement / f"{number}.json").write_text(json.dumps(content | {"steps": [content["steps"][0] | step]}))
        (self.folder / "poses/notes.txt").write_text("my notes")
        (self.folder / "poses" / pose / "notes.json").write_text("{}")
        library = Library(self.folder)
        self.assertEqual({kind: {id: len(versions) for id, versions in things.items()} for kind, things in library.things.items() if things}, {"poses": {pose: 1}, "movements": {movement: 1}})
        self.library = library
        self.pose("again", id=pose)
        self.assertEqual(library.now("poses", pose)["version"], 11, "a broken file is never replaced")

    def test_equal_names_get_a_number(self):
        self.pose("one"), self.pose("one 2")
        self.assertEqual([self.library.free_name("poses", name) for name in ("one", "two", "Rest", "Покой")], ["one 3", "two", "Rest 2", "Покой 2"])
        self.assertEqual(self.library.free_name("movements", "one"), "one")

    def test_names_and_steps_are_cleaned(self):
        self.assertEqual(clean_name("  над \n коробкой  "), "над коробкой")
        self.assertEqual(len(clean_name("x" * 100)), 60)
        poses = {"a": 1}
        self.assertEqual(clean_steps([{"pose": "a", "speed": 500, "pause": -3}], poses), [{"pose": "a", "speed": 90, "pause": 0}])
        for steps in ([], [{"pose": "b", "speed": 5, "pause": 0}], [{"pose": "a", "speed": 5, "pause": 0}] * 51):
            with self.assertRaises(ValueError):
                clean_steps(steps, poses)
        with self.assertRaises(ValueError):
            clean_name(" ")


if __name__ == "__main__":
    unittest.main()
