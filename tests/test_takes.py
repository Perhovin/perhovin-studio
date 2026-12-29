"""The way of an episode through the whole program: recorded, kept, put into a version. And what happens when something breaks on the way."""
import asyncio
import json
import re
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import psutil

from bench import make_project
from studio import recipes, server, task
from studio.data import FREE, LATER, Data
from studio.safety import Refused
from studio.storage import SETTINGS, read_json, write_json
from test_data import files_of, make_take
from test_program import FEW, Running


class PieceTest(unittest.TestCase):
    def test_a_long_video_goes_out_in_pieces_and_stays_free(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(server, "PIECE", 1000):
            file = Path(folder) / "front.mp4"
            file.write_bytes(bytes(range(250)) * 10)
            found, first = b"", 0
            while first < 2500:                              # like the player: it asks for the next piece itself
                answer = server.piece(file, re.fullmatch(r"bytes=(\d+)-(\d*)", f"bytes={first}-"))
                self.assertEqual(answer.headers["content-range"], f"bytes {first}-{first + len(answer.body) - 1}/2500")
                found, first = found + answer.body, first + len(answer.body)
                file.rename(file.with_name("moved.mp4")).rename(file)
            self.assertEqual(found, file.read_bytes())


class WayTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        FEW.acquire()
        self.addCleanup(FEW.release)
        temporary = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        make_project(self.folder / "data")

    async def following(self, p):
        await p.virtual_arm()
        await p.until(lambda: p.live["simulation"])
        await p.do("speed", value=90)
        self.assertIsNone(await p.do("power", on=True))
        self.assertIsNone(await p.do("follow"))
        await p.until(lambda: (p.live["leader"] or {}).get("seconds") is not None)

    async def take(self, p, seconds=2.0, label="usual"):
        count = len(p.takes)
        self.assertIsNone(await p.do("take", label=label))
        await p.until(lambda: p.live["recording"] and p.live["recording"]["second"] >= seconds)
        self.assertIsNone(await p.do("record_end"))
        await p.until(lambda: len(p.takes) > count and p.takes[-1] in p.program["records"])
        return p.takes[-1]

    async def get(self, p, path, key="test-key", **headers):
        def ask():
            request = urllib.request.Request(f"http://{p.host}/media/{path}?key={key}", headers=headers)
            try:
                with urllib.request.urlopen(request) as answer:
                    return answer.status, answer.read()
            except urllib.error.HTTPError as error:
                return error.code, b""
        return await asyncio.to_thread(ask)

    async def test_from_a_recording_to_a_version(self):
        async with Running(self.folder) as p:
            await self.following(p)
            data = Path(p.program["folder"])
            before = files_of(data / "datasets/1.0")
            id = await self.take(p, label="tilted")
            info = p.program["records"][id]
            self.assertEqual((info["virtual"], info["kept"], info["label"], info["made_from"]), (True, False, "tilted", ["calibrations/2026-12-18"]))
            self.assertEqual(p.live["source"], "leader", "the arm goes on repeating the leader")
            self.assertIsNone(await p.do("take_keep", take=id))
            await p.until(lambda: p.program["records"][id]["kept"])
            self.assertIsNone(await p.do("take_label", take=id, label="cap_right"))
            self.assertEqual(await p.do("take_label", take=id, label="?"), {"refused": "bad_command"})

            self.assertIsNone(await p.do("data"))
            await p.until(lambda: "datasets/1.0" in p.data.get("looked", {}) and p.data["repeats"] == {"1": 0}, 40)
            self.assertEqual([one["episode"] for one in p.data["draft"]["episodes"]], [0, 1])
            self.assertEqual(await p.do("draft_add", records=[id]), {"refused": "virtual_episodes"})
            self.assertEqual(await p.do("draft_add", records=[id], sure=True), {"added": 1, "first": 2})
            self.assertEqual(await p.do("draft_add", records=[id], sure=True), {"refused": "nothing_new"})
            self.assertEqual(await p.do("draft", episodes=[[0, {"start": 50, "end": 30}]]), {"refused": "bad_command"})
            self.assertIsNone(await p.do("draft", episodes=[[0, {"start": 10, "end": 20}], [1, {"validation": True}]]))
            await p.until(lambda: p.data["draft"]["episodes"][0]["end"] == 20)
            self.assertEqual(p.data["draft"]["episodes"][2]["label"], "cap_right")

            shown = await p.do("episode", source=id)
            self.assertEqual((len(shown["state"]), shown["frames"]), (6, info["facts"]["frames"]))
            status, video = await self.get(p, f"{id}/{shown['videos']['front']['file']}", Range="bytes=0-99")
            self.assertEqual((status, len(video)), (206, 100))
            whole = (data / id / shown["videos"]["front"]["file"]).read_bytes()
            self.assertEqual(await self.get(p, f"{id}/front.mp4", Range="bytes=50-"), (206, whole[50:]))
            self.assertEqual((await self.get(p, f"{id}/front.mp4", Range=f"bytes={len(whole)}-"))[0], 416)
            for path in (f"{id}/signals.json", f"{id}/../../settings.json", "settings.json", "cache/x/looked.json", f"{id}/none.mp4", "cache/../settings.json"):
                self.assertEqual((await self.get(p, path))[0], 404, path)
            self.assertEqual((await self.get(p, f"{id}/front.mp4", key="wrong"))[0], 404)
            self.assertEqual((await self.get(p, "cache/datasets-1.0/0.jpg"))[0], 200)

            answers = await asyncio.gather(p.do("dataset_save", seconds=80), p.do("numbers"))
            self.assertEqual(answers[0], {"id": "datasets/2.0"})
            made = p.program["records"]["datasets/2.0"]
            self.assertEqual({key: made["facts"][key] for key in ("episodes", "training", "validation", "virtual")}, {"episodes": 3, "training": 2, "validation": 1, "virtual": 1})
            self.assertEqual(made["facts"]["frames"], 60 + 90 + info["facts"]["frames"])
            self.assertEqual(made["facts"]["numbers"], answers[1][1], "the screen has shown the same numbers before")
            self.assertEqual(made["made_from"], ["datasets/1.0", id, "calibrations/2026-12-18"])
            self.assertEqual(files_of(data / "datasets/1.0"), before)
            self.assertEqual(p.data["draft"]["from"], "datasets/2.0")
            self.assertFalse(list((data / "work").glob("dataset-*")))
            self.assertIn("dataset_saved", p.codes())

            self.assertEqual((await p.do("record_delete", record=id))["refused"], "record_used")
            self.assertEqual((await p.do("record_delete", record="datasets/1.0"))["refused"], "record_used", "the second version and the model were made from it")
            self.assertIsNone(await p.do("dataset_use", record="datasets/2.0"))
            self.assertIn("trash", await p.do("record_delete", record="datasets/2.0"))
            await p.until(lambda: "datasets/2.0" not in p.program["records"])
            self.assertEqual(p.program["settings"]["dataset"], "datasets/1.0")
            self.assertTrue(list((data / "trash").glob("datasets-2.0-*")))

    async def test_a_recorded_episode_is_repeated_by_the_arm(self):
        async with Running(self.folder) as p:
            await self.following(p)
            id = await self.take(p, 1.5)
            self.assertIsNone(await p.do("finish"))
            self.assertIsNone(await p.do("repeat", source=id, episode=0, cut=[0, 0], rate=1))
            await p.until(lambda: "episode_simulated" in p.codes())
            self.assertEqual(p.events[-1]["params"]["episode"], id)

    async def test_a_gripper_that_squeezes_the_tube_does_not_end_the_episode(self):
        hands = lambda **what: (self.folder / "hands.part").write_text(json.dumps(what)) and (self.folder / "hands.part").replace(self.folder / "hands.json")
        near, eased = [20, -40, 50, 40, 10], lambda p: [one["code"] for one in p.live["problems"]]
        async with Running(self.folder, pretended=True) as p:
            await p.until(lambda: p.live and all(arm["state"] == "ok" for arm in p.live["arms"].values()) and all(camera["rate"] > 25 for camera in p.live["cameras"].values()))
            hands(leader=[*near, 60], tube=12)
            await p.do("speed", value=90)
            self.assertIsNone(await p.do("power", on=True, ready=True))
            self.assertIsNone(await p.do("follow"))
            await p.until(lambda: (p.live["leader"] or {}).get("seconds") is not None)
            self.assertIsNone(await p.do("take", label="usual"))
            hands(leader=[*near, 0.6], tube=12)                   # as on 28 December: the leader is closed, the gripper stays at 11.8 %
            await p.until(lambda: eased(p) == ["gripper_eased"], 10)
            second = p.live["recording"]["second"]
            await p.until(lambda: p.live["recording"]["second"] > second + 4, 10)
            self.assertEqual((p.live["source"], p.live["stopped"], round(p.live["arms"]["follower"]["position"][5])), ("leader", None, 12))
            hands(leader=[*near, 60], tube=12)
            await p.until(lambda: not eased(p) and p.live["arms"]["follower"]["position"][5] > 55, 10)
            self.assertIsNone(await p.do("record_end"))
            await p.until(lambda: p.takes and p.takes[-1] in p.program["records"])
            self.assertEqual(p.program["records"][p.takes[-1]]["facts"]["ended"], "you")
            self.assertTrue({"problem", "solved"} <= set(p.codes()), "both are in the journal")

    async def test_the_arm_process_dies_during_a_recording(self):
        async with Running(self.folder) as p:
            await self.following(p)
            await p.do("take", label="usual")
            await p.until(lambda: p.live["recording"] and p.live["recording"]["second"] >= 1)
            arm, = psutil.Process(p.process.pid).children()
            p.live = {}
            arm.kill()
            await p.until(lambda: p.takes == [None], 10)
            self.assertIn("take_lost", p.codes())
            self.assertEqual(list((Path(p.program["folder"]) / "work").iterdir()), [])
            await p.until(lambda: p.live and not p.program["problems"])
            await self.following(p)
            await self.take(p, 1.0)

    async def test_the_program_dies_during_a_recording(self):
        async with Running(self.folder) as p:
            await self.following(p)
            first = await self.take(p, 1.0)
            data = Path(p.program["folder"])
            before = files_of(data / first)
            await p.do("take", label="usual")
            await p.until(lambda: p.live["recording"] and p.live["recording"]["second"] >= 1)
        await asyncio.sleep(2)
        async with Running(self.folder) as p:
            await p.until(lambda: p.program and p.live)
            events = (await p.do("journal"))["events"]
            self.assertTrue({"take_found", "take_lost"} & {event["code"] for event in events})
            self.assertEqual(files_of(data / first), before)
            self.assertIn(first, p.program["records"])
            self.assertEqual([place.name for place in (data / "work").iterdir()], [])

    async def test_what_the_last_start_has_left(self):
        async with Running(self.folder) as p:
            await p.until(lambda: len(p.program.get("records", {})) == 5)
            data = Path(p.program["folder"])
        whole = make_take(data / "work/take-whole")
        write_json(whole / "info.json", read_json(whole / "info.json") | {"id": "takes/whole"})
        (data / "work/take-half").mkdir()
        (data / "work/take-half/front.mp4").write_bytes(b"half")
        (data / "work/dataset-1.1").mkdir()
        (data / "work/dataset-1.1/file").write_text("x")
        (data / "work/dataset-1.1/file").chmod(0o400)
        async with Running(self.folder) as p:
            await p.until(lambda: "takes/whole" in p.program.get("records", {}))
            self.assertEqual(list((data / "work").iterdir()), [])
            self.assertEqual([file.read_bytes() for file in (data / "trash").glob("take-take-half-*/front.mp4")], [b"half"])

    async def test_a_cancelled_version_leaves_nothing(self):
        async with Running(self.folder) as p:
            await p.until(lambda: len(p.program.get("records", {})) == 5)
            await p.do("data")
            await p.until(lambda: "datasets/1.0" in p.data.get("looked", {}), 40)
            saving = asyncio.create_task(p.do("dataset_save", seconds=60))
            await p.until(lambda: p.data["building"])
            self.assertEqual(await p.do("dataset_save"), {"refused": "building"})
            await p.do("job_cancel")
            self.assertEqual(await saving, {"refused": "cancelled"})
            await p.until(lambda: not p.data["building"])
            self.assertEqual(len(p.program["records"]), 5)


class DeskTest(unittest.TestCase):
    """Decisions of the main process without other processes."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.orders, folder = [], Path(temporary.name)
        settings = SETTINGS | {"tried": [], "project": task.describe("Tube", "tube")}
        self.program = SimpleNamespace(
            folder=folder, storage=SimpleNamespace(settings=settings, save=settings.update), calibration="calibrations/a", live={"arm": "real"}, problems={},
            records={"datasets/1.0": {"made": "2026-12-23T20:58:43", "made_from": ["calibrations/a"], "facts": {"episodes": 3}}, "datasets/import-1": {"made": "2026-12-20T10:00:00", "made_from": [], "facts": {"episodes": 3}}},
            _free=lambda: self.free, _key=lambda content: str(content), _send_to_arm=lambda order, answer: self.orders.append(order), push=lambda *said: self.said.append(said), changed=lambda: None,
            log=lambda code, params=None, virtual=False: self.events.append(code), _problem=lambda code, params, details="": self.program.problems.update({code: params}), _not_saved=lambda error: self.program.problems.update(save_failed=error),
            _solved=lambda code: self.program.problems.pop(code, None))
        self.said, self.events = [], []
        self.free, self.data = 10 * FREE, Data(self.program)
        self.data._ask = lambda *job: None      # a process of the data would only begin its work

    @staticmethod
    def write(place, info):
        place.mkdir(parents=True)
        write_json(place / "info.json", info)

    def take(self, name, **more):
        """A finished episode with the files that matter here."""
        info = {"id": f"takes/{name}", "made_from": ["calibrations/a"], "label": "usual", "kept": True, "virtual": False, "facts": {"frames": 90}, "files": {}} | more
        self.write(self.program.folder / "takes" / name, info)
        self.program.storage.records = lambda: {id: one for id, one in self.program.records.items() if not id.startswith("takes/")} | {f"takes/{one.parent.name}": json.loads(one.read_text()) for one in (self.program.folder / "takes").glob("*/info.json")}
        self.program.records = self.program.storage.records()
        return info["id"]

    def asked(self, command, **message):
        """What the window gets as the answer."""
        async def ask():
            answers = asyncio.get_running_loop().create_future()
            given = getattr(self.data, f"_do_{command}")(message, lambda content, refusal=None: answers.set_result(refusal or content))
            return await asyncio.wait_for(answers, 5) if given is LATER else given
        try:
            return asyncio.run(ask())
        except Refused as error:
            return error.answer

    def test_what_a_version_shows_comes_from_its_training_part(self):
        """The checks of the cameras compare with it. The camera stood differently when the newer episodes were recorded."""
        names = {name: self.take(name) for name in ("a", "b", "c")}
        for name in names:
            (self.program.folder / f"takes/{name}/first.jpg").write_bytes(b"picture")
        old, episodes = self.program.folder / "datasets/1.0/top_reference.png", [recipes.entry("datasets/1.0", 0), recipes.entry("datasets/1.0", 1), *(recipes.entry(id, 0) for id in names.values())]
        episodes[3]["validation"], episodes[4]["use"] = True, False
        old.parent.mkdir(parents=True)
        old.write_bytes(b"picture")
        ranges = {"front": {"brightness": [120, 131]}}
        for id, more in (("datasets/1.0", {}), ("datasets/2.0", {"recipe": {"episodes": episodes, "augmentation": recipes.AUGMENTATION}})):
            self.program.records[id] = {"made_from": [], "facts": {"episodes": 3, "cameras": ranges}} | more
        self.assertEqual(self.data.seen("datasets/1.0")["views"], [str(old)])
        self.assertEqual(self.data.seen("datasets/2.0"), {"dataset": "datasets/2.0", "cameras": ranges, "views": [str(old), str(self.program.folder / "takes/a/first.jpg")]})

    def test_the_episode_of_a_dead_arm_process_is_lost_with_a_word(self):
        """Otherwise the window would wait for it, and its rest would stay until the next start."""
        place = self.program.folder / "work/take-2026-12-28-150000"
        place.mkdir(parents=True)
        (place / "front.mp4").write_bytes(b"half")

        async def end():
            self.data.arm_ended()
            await asyncio.gather(*self.data._tasks)
        asyncio.run(end())
        self.assertFalse(place.exists())
        self.assertEqual((self.events, self.said), (["take_lost"], [("take", {"id": None})]))
        self.assertEqual(len(list((self.program.folder / "trash").iterdir())), 1)
        asyncio.run(end())
        self.assertEqual(self.events, ["take_lost"], "nothing was being recorded")

    def test_the_window_hears_about_an_episode_that_could_not_be_moved(self):
        place = self.program.folder / "work/take-1"
        self.write(place, {"id": "takes/1"})
        self.write(self.program.folder / "takes/1", {})             # its place is taken, so Windows refuses
        asyncio.run(self.data._save_take(place))
        self.assertEqual((self.said, list(self.program.problems)), ([("take", {"id": None})], ["save_failed"]))

    def test_a_deleted_episode_can_be_returned_at_once(self):
        id = self.take("2026-12-28-150000")
        answer = self.asked("record_delete", record=id)
        self.assertTrue((self.program.folder / "trash" / answer["trash"]).is_dir())
        self.assertNotIn(id, self.program.records)
        with self.assertRaises(ValueError):                      # the second press of a double one
            self.data._do_record_delete({"record": id}, None)
        self.assertEqual(self.events, ["moved_to_trash"])

    def test_why_an_episode_cannot_be_deleted(self):
        id, other = self.take("2026-12-28-150000"), self.take("2026-12-28-150100")
        self.program.records["datasets/2.0"] = {"made": "2026-12-28T16:00:00", "made_from": ["datasets/1.0", other], "facts": {}}
        self.data.draft = {"from": "datasets/1.0", "episodes": [recipes.entry(one, 0, "usual") for one in (id, other)], "augmentation": recipes.AUGMENTATION}
        self.assertEqual(self.asked("record_delete", record=other), {"refused": "record_used", "params": {"record": ["datasets/2.0"]}})
        self.assertEqual(self.asked("record_delete", record=other, draft=True), {"refused": "record_used", "params": {"record": ["datasets/2.0"]}})
        self.assertEqual(self.asked("record_delete", record=id), {"refused": "in_draft"})
        self.assertIn("trash", self.asked("record_delete", record=id, draft=True))
        self.assertEqual([one["source"] for one in self.data.draft["episodes"]], [other])

    def test_a_draft_survives_the_version_it_began_from(self):
        id = self.take("2026-12-28-150000")
        self.write(self.program.folder / "datasets/2.0", {})
        self.program.records["datasets/2.0"] = {"made": "2026-12-28T16:00:00", "made_from": [id], "facts": {"episodes": 1}}
        self.program.storage.settings["dataset"] = "datasets/2.0"
        changed = [recipes.entry(id, 0, "usual") | {"start": 12}]
        self.data.draft = {"from": "datasets/2.0", "episodes": changed, "augmentation": recipes.AUGMENTATION}
        self.assertIn("trash", self.asked("record_delete", record="datasets/2.0"))
        self.assertEqual((self.data.draft["from"], self.data.draft["episodes"], self.program.storage.settings["dataset"]), ("datasets/1.0", changed, "datasets/1.0"))

    def test_a_corrected_condition_is_the_same_on_both_screens(self):
        id, other = self.take("2026-12-28-150000"), self.take("2026-12-28-150100")
        self.data.draft = {"from": "datasets/1.0", "episodes": [recipes.entry(one, 0, "usual") for one in ("datasets/1.0", id)], "augmentation": recipes.AUGMENTATION}
        self.assertIsNone(self.asked("take_label", take=id, label="cap_right"))
        self.assertEqual((self.program.records[id]["label"], [one["label"] for one in self.data.draft["episodes"]]), ("cap_right", ["usual", "cap_right"]))
        self.assertIsNone(self.asked("take_label", take=other, label="tilted"))
        self.assertEqual([one["label"] for one in self.data.draft["episodes"]], ["usual", "cap_right"])

    def test_a_correction_after_a_version_was_built_counts_for_it_too(self):
        """Otherwise a draft that begins from this version brings the wrong condition back."""
        id = self.take("2026-12-28-150000")
        self.program.records["datasets/2.0"] = {"made": "2026-12-28T16:00:00", "made_from": [id], "facts": {"episodes": 2}, "recipe": {"episodes": [recipes.entry("datasets/1.0", 0, "tilted"), recipes.entry(id, 0, "new_place")], "augmentation": recipes.AUGMENTATION}}
        self.asked("take_label", take=id, label="right_new")
        self.asked("draft_from", record="datasets/2.0")
        self.assertEqual([one["label"] for one in self.data.draft["episodes"]], ["tilted", "right_new"])

    def test_a_recording_that_is_not_here_any_more(self):
        """Its folder was moved by hand or its description is damaged. The screen "Data" waited for it without end."""
        gone, stays = self.take("a"), self.take("b")
        entries = [recipes.entry("datasets/1.0", 0), recipes.entry(gone, 0), recipes.entry(stays, 0)]
        self.program.records["datasets/2.0"] = {"made": "2026-12-28T16:00:00", "made_from": [gone, stays], "facts": {"episodes": 3}, "recipe": {"episodes": entries, "augmentation": recipes.AUGMENTATION}}
        self.asked("draft_from", record="datasets/2.0")
        self.asked("draft", episodes=[[2, {"end": 30}]])
        del self.program.records[gone]
        self.asked("data")
        self.assertEqual([(one["source"], one["end"]) for one in self.data.draft["episodes"]], [("datasets/1.0", 0), (stays, 30)], "what the person has done with the others stays")
        self.asked("draft_from", record="datasets/2.0")
        self.assertEqual(len(self.data.draft["episodes"]), 2)
        self.program.storage.settings["dataset"] = "datasets/3.0"        # this one is gone too
        self.data.draft = None
        self.asked("data")
        self.assertEqual(self.data.draft["from"], "datasets/2.0", "the newest one that is here")

    def test_one_heavy_job_does_not_end_another_one(self):
        """They share a process, and it ends after a build and after an import."""
        self.data.building = {"name": "2.0"}
        self.assertEqual(self.asked("import", folder="C:/somewhere", sure=True), {"refused": "building"})
        self.data.building, self.data.bringing = None, {"part": 0.5}
        self.assertEqual(self.asked("dataset_save"), {"refused": "building"})
        self.assertEqual(self.asked("import", folder="C:/somewhere", sure=True), {"refused": "building"})

    def test_no_recording_on_a_full_disk(self):
        self.free = FREE - 1
        with self.assertRaises(Refused) as caught:
            self.data._do_take({"label": "usual"}, None)
        self.assertEqual((caught.exception.code, self.orders), ("disk_full", []))

    def test_the_real_arm_repeats_slowly_the_first_time(self):
        order = {"source": "datasets/1.0", "episode": 1, "cut": [0, 5], "rate": 1}
        self.assertIs(self.data._do_repeat(order, None), LATER)
        self.assertEqual(self.orders[-1]["rate"], 0.5)
        self.program.storage.settings["tried"].append(self.orders[-1]["key"])
        self.data._do_repeat(order, None)
        self.assertEqual(self.orders[-1]["rate"], 1)
        self.data._do_repeat(order | {"cut": [0, 6]}, None)
        self.assertEqual(self.orders[-1]["rate"], 0.5, "another cut is another movement")

    def test_the_real_arm_refuses_another_calibration(self):
        for source, calibration in (("datasets/import-1", "calibrations/a"), ("datasets/1.0", "calibrations/b")):
            self.program.calibration = calibration
            with self.assertRaises(Refused) as caught:
                self.data._do_repeat({"source": source, "episode": 0, "cut": [0, 0], "rate": 1}, None)
            self.assertEqual(caught.exception.code, "other_calibration")
        self.assertEqual(self.orders, [])

    def test_something_must_be_left_for_training(self):
        self.data.draft = recipes.recipe_of("datasets/1.0", self.program.records["datasets/1.0"])
        for change in ({"use": False}, {"validation": True}):
            self.data.draft["episodes"] = [one | change for one in self.data.draft["episodes"]]
            with self.assertRaises(Refused) as caught:
                self.data._do_dataset_save({}, None)
            self.assertEqual(caught.exception.code, "nothing_left")


if __name__ == "__main__":
    unittest.main()
