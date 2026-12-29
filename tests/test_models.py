"""Which model works, the search for a cause, cases, publishing, backups and the trash. Nothing here reaches the internet."""
import asyncio
import json
import shutil
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np

from bench import make_dataset, make_project, scene
from studio import checks, copies, evidence, privacy, publisher, releases
from studio.datasets import Wrong
from studio.episodes import CAMERAS, open_recording
from studio.safety import Refused
from studio.storage import file_hash
from test_data import make_take
from test_program import FEW, Running

MODEL, SECOND = "models/model-1", "models/model-2"
KEY = "hf_" + "Ab3" * 12


class WayTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        FEW.acquire()
        self.addCleanup(FEW.release)
        temporary = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name).resolve()

    def second_model(self):
        """Like a model that was trained in the program."""
        make_project(self.folder / "data", model=True)
        place = self.folder / "data" / SECOND
        shutil.copytree(self.folder / "data/models/model-1/pretrained_model", place / "pretrained_model")
        files = {file.relative_to(place).as_posix(): {"bytes": file.stat().st_size, "sha256": file_hash(file)} for file in place.rglob("*") if file.is_file()}
        (place / "info.json").write_text(json.dumps({"id": SECOND, "made": "2026-12-28T06:00:00", "made_from": ["datasets/1.0", "calibrations/2026-12-18"], "facts": {"type": "ACT", "steps": 4, "batch": 2}, "files": files}))

    async def test_from_a_failure_to_a_new_working_model_and_back(self):
        self.second_model()
        async with Running(self.folder, small=True) as p:
            await p.virtual_arm()
            await p.until(lambda: "trials/2" in p.program["records"])
            await p.do("drive_open", models=[MODEL])
            await p.until(lambda: MODEL in p.drive["loaded"], 40)
            await p.do("power", on=True)
            await p.do("drive_set", settings={"every": 10, "seconds": 5, "speed": 100})
            launch = (await p.do("drive", model=MODEL))["id"]
            await p.until(lambda: p.live["drive"] and p.live["drive"]["second"] > 1.5)
            self.assertEqual(await p.do("replay", source="takes/none", model=MODEL), {"refused": "record_gone", "params": {"record": "takes/none"}})
            self.assertEqual(await p.do("replay", source="datasets/1.0", episode=1, model=MODEL), {"refused": "moving"})
            await p.do("take_over")
            await p.until(lambda: p.live["drive"]["who"] == "you")
            at = p.live["drive"]["second"]
            await p.until(lambda: p.live["drive"]["second"] > at + 2.2)
            await p.do("finish")
            await p.until(lambda: launch in p.program["records"])

            found = await p.do("cause", launch=launch)
            self.assertIsNone(found["pictures"], "pictures of the virtual arm are drawn")
            self.assertGreater(len(found["looks"]), 1)
            self.assertEqual([len(found["lag"]["now"]), len(found["usual"])], [6, 2])

            again = await p.do("replay", source=launch, model=MODEL)
            asked = [one for one in again["moments"] if "before" in one]
            self.assertGreaterEqual(len(asked), 2)
            self.assertLess(max(one["before"] for one in asked), 1.0, "the same model answers the same to its own recording")
            self.assertTrue(all(one["packed"] is not None for one in asked))
            self.assertTrue(any(one["person"] for one in again["moments"]), "it is also asked where a person has corrected it")
            episode = await p.do("replay", source="datasets/1.0", episode=1, model=MODEL)
            self.assertEqual([one["second"] for one in episode["moments"]], [0.0])
            self.assertEqual((len(episode["answers"][0]), len(episode["moments"][0]["recorded"])), (100, 6))

            self.assertEqual(await p.do("case_save", trial="trials/2", number=0), {"refused": "bad_command"}, "this attempt succeeded")
            self.assertEqual(await p.do("case_save", trial="trials/2", number=8), {"id": "cases/1"})
            self.assertEqual(await p.do("case_save", trial="trials/2", number=8), {"refused": "case_known"})
            self.assertEqual(await p.do("case_save", launch=launch), {"id": "cases/2"})
            self.assertEqual((await p.do("launch_delete", launch=launch))["refused"], "record_used")
            cases = lambda: {id: info for id, info in p.program["records"].items() if id.startswith("cases/")}
            await p.until(lambda: len(cases()) == 2)
            self.assertEqual([(one["condition"], one["virtual"], one["launch"]) for one in cases().values()], [("tilted", False, None), ("usual", True, launch)])

            self.assertEqual(await p.do("release", model=SECOND, why="faster"), {"refused": "cases_first"})
            self.assertIsNone(await p.do("cases_check", 60, model=SECOND))
            await p.until(lambda: SECOND in cases()["cases/2"]["checks"] and not p.program["checking"])
            self.assertEqual(cases()["cases/1"]["checks"], {}, "there is no recording of it")
            self.assertIsNone(await p.do("release", model=SECOND, why="  better with  the cap  "))
            await p.until(lambda: p.program["settings"]["model"] == SECOND)
            self.assertEqual(p.program["releases"]["previous"], MODEL)
            self.assertEqual({key: value for key, value in p.program["releases"]["decisions"][0].items() if key != "at"}, {"returned": False, "record": SECOND, "old": MODEL, "reason_text": "better with the cap"})
            self.assertIsNone(await p.do("release", model=MODEL, why="drops the tube"), "the way back is never blocked, although this model has not seen the case")
            await p.until(lambda: p.program["settings"]["model"] == MODEL and "model_returned" in p.codes())
            self.assertIsNone(p.program["releases"]["previous"])
            self.assertIsNone(await p.do("case_delete", case="cases/1"))
            await p.until(lambda: len(cases()) == 1)
            self.assertEqual(await p.do("case_save", trial="trials/2", number=9), {"id": "cases/3"}, "a number is never given twice")
        async with Running(self.folder, small=True) as p:
            await p.until(lambda: p.program and p.program["releases"])
            self.assertEqual([one["record"] for one in p.program["releases"]["decisions"]], [MODEL, SECOND])

    async def test_backup_trash_and_publishing(self):
        make_project(self.folder / "data")
        async with Running(self.folder) as p:
            await p.until(lambda: p.live and "trials/2" in p.program.get("records", {}))
            await p.virtual_arm()
            await p.until(lambda: p.live["arms"]["follower"]["position"])
            pose = (await p.do("pose_save", name="Over the box"))["id"]
            self.assertIsNone(await p.do("delete", kind="pose", what=pose))

            places = await p.do("backup_places")
            self.assertIn(self.folder.anchor, [one["disk"] for one in places["disks"]])
            self.assertTrue(next(one for one in places["disks"] if one["disk"] == self.folder.anchor)["same"])
            self.assertEqual(await p.do("backup", folder=str(self.folder / "data/models")), {"refused": "backup_inside"})
            for wrong in ("outside", str(self.folder / "local/folder.txt")):
                self.assertEqual(await p.do("backup", folder=wrong), {"refused": "bad_folder"})
            made = await p.do("backup", folder=str(self.folder / "outside"))
            self.assertNotIn("refused", made, "a folder that is not there yet is made")
            saved = Path(made["folder"])
            self.assertEqual((saved.parent.name, saved.name[:22], p.program["settings"]["backup"]["folder"]), ("outside", "PerhovinStudio-backup-", str(saved)))
            self.assertEqual(json.loads((saved / "settings.json").read_text())["calibration"], p.program["calibration"])
            self.assertFalse([name for name in ("work", "trash", "logs") if (saved / name).exists()])
            self.assertIn(str(saved), [one["folder"] for one in (await p.do("backup_places"))["backups"]])

            self.assertEqual(await p.do("restore", source=str(self.folder / "outside")), {"refused": "no_backup"})
            back = await p.do("restore", source=str(saved))
            self.assertEqual((back["files"], Path(back["folder"]).parent, Path(p.program["folder"]).name), (made["files"], self.folder, "data"), "a new project beside the present one, which stays open")
            (saved / "models/model-1/info.json").write_text("{}")
            self.assertEqual(await p.do("restore", source=str(saved)), {"refused": "backup_damaged", "params": {"file": "models/model-1/info.json"}})
            self.assertEqual(len((await p.do("projects"))["projects"]), 2, "half a copy does not stay")

            thrown, = await p.do("trash")
            self.assertEqual((thrown["id"], thrown["name"], thrown["returns"]), (f"poses/{pose}", "Over the box", True))
            self.assertIsNone(await p.do("trash_return", file=thrown["file"]))
            await p.until(lambda: pose in p.program["library"]["poses"])
            await p.do("delete", kind="pose", what=pose)
            self.assertIsNone(await p.do("trash_empty"))
            self.assertEqual(await p.do("trash"), [])

            shown = await p.do("publish_look", model=MODEL)
            self.assertEqual({one["file"].split("/")[0] for one in shown["files"]}, {"pretrained_model"})
            self.assertIn("| 2 | cap right | 0 of 1 |", shown["card"])
            self.assertFalse(shown["key"])
            files = [one["file"] for one in shown["files"]]
            self.assertEqual(await p.do("publish", model=MODEL, page="no page", files=files), {"refused": "bad_page"})
            self.assertEqual(await p.do("publish", model=MODEL, page="me/arm", files=files), {"refused": "no_key"})
            self.assertEqual(await p.do("publish", model=MODEL, page="me/arm", files=["info.json"], key="secret"), {"refused": "bad_command"})
            # The restored folder works like the old one.
            self.assertIsNone(await p.do("project_open", folder=back["folder"]))
            await p.until(lambda: p.program["folder"] == back["folder"] and p.program["arm_running"], 40)
            self.assertIn("trials/2", p.program["records"])


class CopyTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name).resolve()
        self.data = self.folder / "data"
        for name, text in {"settings.json": "{}", "models/a/info.json": '{"files": {}}', "work/x": "x", "trash/y": "y", "logs/z": "z", "half.part": "h"}.items():
            (self.data / name).parent.mkdir(parents=True, exist_ok=True)
            (self.data / name).write_text(text)
        with closing(sqlite3.connect(self.data / "journal.sqlite")) as journal:
            journal.execute("CREATE TABLE events (text TEXT)")
            journal.execute("INSERT INTO events VALUES ('one')")
            journal.commit()

    def test_a_backup_while_the_journal_is_open(self):
        with closing(sqlite3.connect(self.data / "journal.sqlite")) as journal:
            journal.execute("INSERT INTO events VALUES ('not finished')")
            parts = []
            made = copies.backup({"folder": str(self.data), "target": str(self.folder / "copy")}, parts.append)
        self.assertEqual((made["files"], parts[-1]), (3, 1.0))
        self.assertEqual(sorted(file.relative_to(self.folder / "copy").as_posix() for file in (self.folder / "copy").rglob("*") if file.is_file()), ["backup.json", "journal.sqlite", "models/a/info.json", "settings.json"])
        copies.restore({"source": str(self.folder / "copy"), "target": str(self.folder / "back")}, parts.append)
        with closing(sqlite3.connect(self.folder / "back/journal.sqlite")) as journal:
            self.assertEqual(journal.execute("SELECT text FROM events").fetchall(), [("one",)])

    def test_a_key_never_gets_into_a_backup(self):
        (self.data / "models/a/notes.txt").write_text(f"token: {KEY}")
        with self.assertRaises(Wrong) as wrong:
            copies.backup({"folder": str(self.data), "target": str(self.folder / "copy")}, lambda part: None)
        self.assertEqual((wrong.exception.code, wrong.exception.params), ("backup_key", {"file": "models/a/notes.txt"}))
        self.assertFalse((self.folder / "copy").exists())


class TrashTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temporary.cleanup)
        self.folder, self.tasks, self.problems, self.live = Path(temporary.name), [], [], {"source": None}
        self.thrown = self.folder / "trash/takes-2026-12-28-150000-20261228150100000000"
        self.thrown.mkdir(parents=True)
        (self.thrown / "front.mp4").write_bytes(b"video")
        (self.folder / "takes").mkdir()

        def still():
            if self.live["source"]:
                raise Refused("moving")
        self.program = SimpleNamespace(folder=self.folder, storage=SimpleNamespace(records=dict), training=SimpleNamespace(returned=lambda id: None), records={}, log=lambda *_: None, changed=lambda: None,
                                       _still=still, _not_saved=self.problems.append, _later=lambda work: self.tasks.append(asyncio.create_task(work)))
        self.copies = copies.Copies(self.program)

    def test_the_program_goes_on_while_a_file_is_held(self):
        """A virus scanner reads the video. The arm repeats the leader meanwhile and must hear from the program all the time."""
        said, beats = [], 0

        async def bring_back():
            nonlocal beats
            self.assertIs(self.copies._do_trash_return({"file": self.thrown.name}, lambda content, refusal=None: said.append(refusal)), copies.LATER)
            while not self.tasks[0].done():
                await asyncio.sleep(0.01)
                beats += 1
                if beats == 20:
                    reader.close()
        reader = (self.thrown / "front.mp4").open("rb")
        asyncio.run(bring_back())
        self.assertGreater(beats, 20)
        self.assertEqual((said, self.problems, (self.folder / "takes/2026-12-28-150000/front.mp4").read_bytes()), ([None], [], b"video"))

    def test_the_trash_is_not_emptied_while_the_arm_moves(self):
        self.live["source"] = "leader"
        with self.assertRaises(Refused):
            self.copies._do_trash_empty({}, None)
        self.assertTrue(self.thrown.exists())
        self.live["source"] = None
        self.copies._do_trash_empty({}, None)
        self.assertFalse(self.thrown.exists())


class PrivacyTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)

    def look(self, content, name="file.json", names=("Someone", "LAPTOP-1")):
        (self.folder / name).write_bytes(content if isinstance(content, bytes) else content.encode())
        return privacy.look(self.folder / name, names)

    def test_what_is_found(self):
        for text, found in ((KEY, ["key"]), ('{"api_key": "1234567890"}', ["key"]), ("-----BEGIN OPENSSH PRIVATE KEY-----", ["key"]), ("sk-" + "a1B2" * 8, ["key"]), ("C:\\\\Users\\\\x\\\\data", ["path"]), ("/home/x/data", ["path"]),
                            ("made by SOMEONE.", ["name"]), ("laptop-1", ["name"]), ("mail: a.b@example.org", ["address"]), ('{"token": null, "steps": 10000}', []), ("nobody and awesomeone", []), ("a task-for-the-robot-arm-with-a-long-name", [])):
            self.assertEqual(self.look(text), found, text)

    def test_weights(self):
        header = json.dumps({"__metadata__": {"path": "C:\\Users\\x"}}).encode()
        self.assertEqual(self.look(len(header).to_bytes(8, "little") + header + b"\0a@example.org", "w.safetensors"), ["path"], "random numbers that look like an address do not count")
        self.assertEqual(self.look(b"\0" * (privacy.PIECE - 10) + KEY.encode(), "w.safetensors"), ["key"], "also between two pieces")

    def test_only_the_shown_files_are_sent(self):
        (self.folder / "model/pretrained_model").mkdir(parents=True)
        for name in ("config.json", "train_config.json", "model.safetensors"):
            (self.folder / "model/pretrained_model" / name).write_text("{}")
        content = {"folder": str(self.folder / "model"), "target": str(self.folder / "stage"), "files": ["pretrained_model/config.json", "pretrained_model/model.safetensors"], "card": "# Model"}
        self.assertEqual(releases.stage(content, None), [])
        calls = []
        api = SimpleNamespace(create_repo=lambda *a, **k: calls.append((a, k)), upload_folder=lambda **k: calls.append(sorted(file.name for file in Path(k["folder_path"]).iterdir())))
        self.assertEqual(publisher.send(api, {"page": "me/arm", "private": True, "folder": str(self.folder / "stage"), "message": "Model 1"}), {"page": "https://huggingface.co/me/arm"})
        self.assertEqual(calls, [(("me/arm",), {"private": True, "exist_ok": True}), ["README.md", "config.json", "model.safetensors"]])
        self.assertEqual(releases.stage(content | {"card": KEY}, None), ["README.md"])

    def test_the_page_counts_only_what_the_model_learned_from(self):
        facts = {"type": "ACT", "steps": 100, "batch": 8}
        page = lambda learned: releases.card("models/model-2", {"models/model-2": {"facts": facts, "made_from": ["datasets/2.0"]}, "datasets/2.0": {"facts": learned}})
        whole = page({"episodes": 70, "frames": 39600, "training": 63, "validation": 7, "numbers": {"frames": 36000}})
        self.assertIn("- Episodes: 63, 36000 frames, 20.0 minutes", whole)
        self.assertIn("validation, not learned from: 7", whole)
        self.assertIn("- Episodes: 30, 18000 frames, 10.0 minutes", page({"episodes": 30, "frames": 18000}))

    def test_why_publishing_failed(self):
        self.assertEqual(publisher.reason(type("ConnectError", (Exception,), {})()), "publish_offline")
        self.assertEqual(publisher.reason(type("HfHubHTTPError", (Exception,), {"response": SimpleNamespace(status_code=401)})()), "publish_key")
        self.assertEqual(publisher.reason(type("HfHubHTTPError", (Exception,), {"response": SimpleNamespace(status_code=500)})("Connection")), "publish_failed")


class EvidenceTest(unittest.TestCase):
    def test_a_known_and_an_unknown_movement(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            make_dataset(Path(folder) / "lerobot")
            recording = open_recording(folder)
            examples = evidence.Examples(recording)
            action, state = recording.signals(0)
            pose, answer = examples.near(state[20], action[20:60])
            self.assertEqual((pose, answer), (0.0, 0.0))
            self.assertAlmostEqual(examples.near(state[20], action[20:50], without=0)[1], 1 / 6, places=5, msg="the other episode is 1° aside in one joint")
            self.assertGreater(examples.near(state[20], action[20:50] + 15)[1], 14)
            self.assertGreater(examples.near(state[20] + 6, action[20:50])[0], 2)
            self.assertLess(examples.usual()[1], 1)
            self.assertEqual(evidence.lag(action, state), [1.0] * 6)
            self.assertEqual((evidence.moments(folder, 0), evidence.looks(folder)), ([0], {}))
            picture = np.random.default_rng(0).integers(0, 255, (480, 640, 3)).astype(np.uint8)
            again = evidence.packed_again({"front": picture})["front"]
            self.assertEqual((again.shape, bool((again != picture).any())), ((480, 640, 3), True))

    def test_the_view_is_compared_with_the_episodes_the_model_learned_from(self):
        """Otherwise every failure of Model 2 would be the fault of the camera: 40 of its 70 episodes have another view than version 1."""
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            folder = Path(folder)
            make_dataset(folder / "learned/lerobot")
            launch, old = make_take(folder / "launch"), folder / "top_reference.png"
            cv2.imwrite(str(old), cv2.cvtColor(np.roll(scene("front"), (4, -12), (0, 1)), cv2.COLOR_RGB2BGR))
            cameras = {camera: {"brightness": [checks.brightness(scene(camera))] * 2, "sharpness": [checks.sharpness(scene(camera)) / 2] * 2} for camera in CAMERAS}

            def view(*views):
                seen = {"dataset": "datasets/2.0", "cameras": cameras, "views": [str(file) for file in views]}
                found = evidence.launch({"launch": str(launch), "dataset": str(folder / "learned"), "seen": seen, "rest": [0] * 6, "virtual": False}, lambda part: None)
                return next(one for one in found["pictures"] if one["code"].startswith("view"))
            self.assertEqual((view(old)["code"], view(old)["params"]["pixels"]), ("view_moved", 13))
            self.assertEqual((view(old, launch / "first.jpg")["code"], view(old, launch / "first.jpg")["params"]["pixels"]), ("view_ok", 0))


if __name__ == "__main__":
    unittest.main()
