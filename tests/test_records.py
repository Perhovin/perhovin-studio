"""Files: recorded episodes, settings, journal, copies of version 1, texts."""
import contextlib
import ctypes
import os
import re
import shutil
import sqlite3
import stat
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from bench import make_dataset
from studio import messages
from studio.episodes import Episodes, Pictures
from studio.journal import Journal
from studio.messages import TEXTS, describe
from studio.storage import SETTINGS, Storage, copy_checked, file_hash, read_json, write_json


@contextlib.contextmanager
def held(file):
    """Another program has the file open and shares it with nobody."""
    kernel = ctypes.WinDLL("kernel32")
    kernel.CreateFileW.restype, kernel.CloseHandle.argtypes = ctypes.c_void_p, [ctypes.c_void_p]
    handle = kernel.CreateFileW(str(file), 0x80000000, 0, None, 3, 0, None)
    try:
        yield
    finally:
        kernel.CloseHandle(handle)


class FolderTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)


class EpisodesTest(FolderTest):
    def test_angles_and_pictures_belong_together(self):
        episodes = Episodes(make_dataset(self.folder))
        self.assertEqual(len(episodes), 2)
        action, state = episodes.signals(1)
        self.assertEqual(action.shape, (90, 6))
        self.assertAlmostEqual(action[0][0], 1)
        self.assertAlmostEqual(state[0][0], 0)
        file, start = episodes.video(1, "gripper")
        self.assertAlmostEqual(start, 3.0)
        pictures = Pictures(file)
        self.addCleanup(pictures.close)
        first = pictures.at(start).mean()
        for frame in (0, 1, 2, 40, 89, 5, 60, 60, 0):          # forward, a jump, back, the same again
            self.assertAlmostEqual(pictures.at(start + frame / 30).mean() - first, frame, delta=0.4 + frame / 50, msg=frame)


class StorageTest(FolderTest):
    def test_settings_stay_after_a_restart(self):
        Storage(self.folder).save(language="ru", speed=45)
        again = Storage(self.folder)
        self.assertEqual((again.settings["language"], again.settings["speed"], again.settings["arm"]), ("ru", 45, SETTINGS["arm"]))
        self.assertFalse(again.damaged)

    def test_a_record_that_was_damaged_by_hand_is_skipped_and_named(self):
        storage = Storage(self.folder)
        for name, text in {"1": '{"files": {}, "id": "trials/1"}', "2": "{", "3": "[]", "4": '{"id": "trials/4"}', "5": '{"files": 5}'}.items():
            (self.folder / "trials" / name).mkdir()
            (self.folder / "trials" / name / "info.json").write_text(text)
        self.assertEqual(list(storage.records()), ["trials/1"])
        self.assertEqual(storage.unread, ["trials/2", "trials/3", "trials/4", "trials/5"])

    def test_descriptions_that_have_not_changed_are_not_opened_again(self):
        """They are asked for after every episode, while the arm follows the leader. With 800 recordings opening them all took longer than the arm waits for the program."""
        storage = Storage(self.folder)
        for number in range(30):
            (self.folder / f"takes/{number:02d}").mkdir()
            write_json(self.folder / f"takes/{number:02d}/info.json", {"id": f"takes/{number:02d}", "kept": False, "files": {}})
        before = storage.records()
        before["takes/07"]["kept"] = "changed by somebody who has got it"
        write_json(self.folder / "takes/05/info.json", {"id": "takes/05", "kept": True, "files": {}})
        with contextlib.ExitStack() as stack:
            for number in range(30):
                if number != 5:
                    stack.enter_context(held(self.folder / f"takes/{number:02d}/info.json"))
            after = storage.records()
        self.assertEqual((len(after), storage.unread), (30, []), "only the changed one was opened, the others cannot be")
        self.assertEqual([after[f"takes/{number}"]["kept"] for number in ("04", "05", "07")], [False, True, False])
        shutil.rmtree(self.folder / "takes/04")
        self.assertEqual(len(storage.records()), 29)

    def test_a_missing_folder_is_an_empty_one(self):
        storage = Storage(self.folder)
        (self.folder / "takes/1").mkdir()
        write_json(self.folder / "takes/1/info.json", {"id": "takes/1", "files": {}})
        (self.folder / "cases").rmdir()
        self.assertEqual(list(storage.records()), ["takes/1"])

    def test_two_parts_of_the_program_ask_at_the_same_time(self):
        storage = Storage(self.folder)
        for number in range(60):
            (self.folder / f"takes/{number:02d}").mkdir()
            write_json(self.folder / f"takes/{number:02d}/info.json", {"id": f"takes/{number:02d}", "files": {}})
        with ThreadPoolExecutor(4) as pool:
            self.assertEqual({len(found) for found in pool.map(lambda _: storage.records(), range(40))}, {60})

    def test_a_change_of_the_same_length_in_the_same_moment_is_seen(self):
        storage, file = Storage(self.folder), self.folder / "takes/1/info.json"
        file.parent.mkdir()
        for label in ("near", "left"):
            write_json(file, {"id": "takes/1", "label": label, "files": {}})
            os.utime(file, (1_800_000_000, 1_800_000_000))
            self.assertEqual(storage.records()["takes/1"]["label"], label)

    def test_a_description_that_another_program_holds_is_read_later(self):
        storage = Storage(self.folder)
        (self.folder / "takes/1").mkdir()
        write_json(self.folder / "takes/1/info.json", {"id": "takes/1", "files": {}})
        with held(self.folder / "takes/1/info.json"):
            self.assertEqual((storage.records(), storage.unread), ({}, ["takes/1"]))
        self.assertEqual((list(storage.records()), storage.unread), (["takes/1"], []))

    def test_damaged_settings_are_kept_and_reported(self):
        (self.folder / "settings.json").write_text('{"language": "ru", "spe')
        again = Storage(self.folder)
        self.assertTrue(again.damaged)
        self.assertEqual(again.settings, SETTINGS)
        self.assertEqual((self.folder / "settings-damaged.json").read_text(), '{"language": "ru", "spe')

    def test_an_interrupted_save_does_not_destroy_the_old_settings(self):
        data = Storage(self.folder)
        data.save(speed=45)
        with self.assertRaises(TypeError):
            data.save(speed=object())                   # breaks in the middle of the file
        self.assertEqual(Storage(self.folder).settings["speed"], 45)

    def test_somebody_looks_into_a_file_while_it_is_written(self):
        """A backup program or a virus scanner. For Windows the file is busy then."""
        file = self.folder / "settings.json"
        write_json(file, {"a": 1})
        reader = open(file)
        threading.Timer(0.1, reader.close).start()
        write_json(file, {"a": 2})
        self.assertEqual(read_json(file), {"a": 2})
        with open(file), self.assertRaises(PermissionError):
            write_json(file, {"a": 3})
        self.assertEqual(read_json(file), {"a": 2})

    def test_a_folder_must_have_a_full_path(self):
        for wrong in ("PerhovinProjects", "", "Q:/not/there"):
            with self.assertRaises(OSError):
                Storage(wrong)

    def test_a_copy_that_differs_gets_no_final_name(self):
        source, target = self.folder / "a.bin", self.folder / "copy/a.bin"
        source.write_bytes(os.urandom(9_000_000))

        def spoil(size):
            with open(f"{target}.part", "r+b") as copy:
                copy.write(b"spoiled")
        with self.assertRaises(OSError):
            copy_checked(source, target, spoil)
        self.assertFalse(target.exists())
        self.assertEqual(copy_checked(source, target), file_hash(source))
        self.assertEqual(target.read_bytes(), source.read_bytes())
        self.assertFalse(target.stat().st_mode & stat.S_IWRITE)


class JournalTest(FolderTest):
    def test_events_are_kept_in_order_and_readable_without_the_program(self):
        journal = Journal(self.folder / "journal.sqlite")
        journal.add("checked", {"good": 7, "attention": 2, "skipped": 0}, {"calibration": "calibrations/2026-12-18"}, virtual=True, at="2026-12-27T22:00:00")
        journal.add("v1_trained", at="2026-12-23T22:10:27")
        journal.add("stopped", {"reason": "hot", "joint": "elbow_flex", "heat": 61, "moving": "sliders"}, at="2026-12-27T22:00:00")
        journal.add("problem", {"code": "camera_cable", "device": "gripper"}, at="2026-12-27T22:00:01")
        self.assertEqual([e["code"] for e in journal.list()], ["problem", "stopped", "checked", "v1_trained"])
        self.assertEqual([e["code"] for e in journal.list("stop")], ["stopped"])
        first = journal.list(limit=2)
        self.assertEqual([e["code"] for e in journal.list(before=(first[-1]["at"], first[-1]["id"]))], ["checked", "v1_trained"])
        self.assertEqual(journal.list()[2]["versions"], {"calibration": "calibrations/2026-12-18"})
        journal.close()
        with sqlite3.connect(self.folder / "journal.sqlite") as plain:
            texts = [text for text, in plain.execute("SELECT text FROM events ORDER BY id")]
        plain.close()
        self.assertEqual(texts[2], "Arm stopped. A motor is hot: elbow, 61 °C.")
        self.assertEqual(texts[3], "No connection: gripper camera. The camera has disappeared from Windows: its USB cable came out.")


class TextsTest(unittest.TestCase):
    def leaves(self, node, path=""):
        if isinstance(node, dict):
            for key, value in node.items():
                yield from self.leaves(value, f"{path}/{key}")
        elif isinstance(node, list):
            yield path, node

    def test_both_languages_say_the_same(self):
        for path, texts in self.leaves(TEXTS):
            self.assertEqual(len(texts), 2, path)
            english, russian = texts
            self.assertEqual(sorted(set(re.findall(r"\{\w+\}", english))), sorted(set(re.findall(r"\{\w+\}", russian))), path)
            self.assertEqual(bool(english), bool(russian), path)
            self.assertFalse(re.search("[а-яё]", english, re.I), path)
            self.assertNotIn("—", english + russian, path)

    def test_every_problem_answers_three_questions(self):
        for code, texts in TEXTS["problems"].items():
            self.assertEqual(sorted(set(texts) - {"back"}), ["fix", "what", "why"], code)

    def test_every_code_in_the_program_has_a_text(self):
        source = "\n".join(file.read_text(encoding="utf-8") for file in Path(messages.__file__).parent.glob("*.py"))
        for pattern, group in ((r'Reason\("(\w+)"', "reasons"), (r'Refused\("(\w+)"', "refusals"), (r'"refused": "(\w+)"', "refusals"), (r'_problem\("(\w+)"', "problems"),
                               (r'Problem\(f?"[^"]*", "(\w+)"', "problems"), (r'(?:_event|\.log)\("(\w+)"', "events"), (r'add\([^,\n]+, "(\w+)"', "checks"), (r'No\("(\w+)"', "ways")):
            codes = set(re.findall(pattern, source))
            self.assertTrue(codes, pattern)
            for code in codes - {"arm_chosen"}:
                self.assertIn(code, TEXTS[group], pattern)

    def test_no_name_is_left_in_brackets(self):
        self.assertEqual(describe("solved", {"code": "chain", "device": "follower", "port": "COM15", "motors": [4, 5, 6], "before": 3, "after": 4, "seconds": 2.5}),
                         "Back again: follower. It lasted 2.5 s.")
        self.assertEqual(describe("solved", {"code": "hot", "device": "leader", "joint": "gripper", "heat": 71, "limit": 80, "seconds": 9}),
                         "Solved: A motor is hot: leader, gripper. It lasted 9 s.")


if __name__ == "__main__":
    unittest.main()
