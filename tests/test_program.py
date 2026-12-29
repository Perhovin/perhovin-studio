"""The whole program without its window: server, files, journal and the process of the arm. A test connection plays the window."""
import asyncio
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import psutil
from websockets.asyncio.client import connect
from websockets.exceptions import InvalidStatus

from bench import make_project
from studio import program, server
from studio.safety import Refused

HERE = Path(__file__).resolve().parent
FEW = threading.Semaphore(5)       # each run is three processes
GOAL = [60, -60, 60, 60, 20, 50]


class Connection:
    """Speaks with the program like its window."""

    def __init__(self):
        self.live, self.program, self.data, self.training, self.trainer, self.drive, self.copies, self.voice, self.events, self.takes, self.answers, self.pictures = {}, {}, {}, {}, {}, {}, {}, {}, [], [], {}, {}
        self.beating, self._number = True, 0

    async def open(self, host, key):
        self.host = host
        self.socket = await connect(f"ws://{host}/live?key={key}", origin=f"http://{host}")
        self._tasks = [asyncio.create_task(self._listen()), asyncio.create_task(self._beat())]

    async def close(self):
        for task in self._tasks:
            task.cancel()
        await self.socket.close()

    async def _listen(self):
        async for message in self.socket:
            if isinstance(message, bytes):
                self.pictures[message[0]] = message[1:]
                continue
            message = json.loads(message)
            if message["type"] in ("live", "program", "data", "training", "trainer", "drive", "copies", "voice"):
                setattr(self, message["type"], message["content"])
            elif message["type"] == "answer":
                self.answers[message["id"]] = message["answer"]
            elif message["type"] == "take":
                self.takes.append(message["content"]["id"])
            elif message["type"] == "event":
                self.events.append(message["content"])

    async def _beat(self):
        while True:
            if self.beating:
                await self.socket.send('{"cmd":"beat"}')
            await asyncio.sleep(0.25)

    async def do(self, command, /, seconds=20, **params):
        self._number += 1
        number = self._number
        await self.socket.send(json.dumps({"cmd": command, "id": number} | params))
        await self.until(lambda: number in self.answers, seconds)
        return self.answers[number]

    async def until(self, condition, seconds=20):
        end = time.monotonic() + seconds
        while not condition():
            if time.monotonic() > end:
                raise AssertionError(f"did not happen. Problems: {self.program.get('problems')} {self.live.get('problems')}, events: {[e['code'] for e in self.events][-8:]}")
            await asyncio.sleep(0.02)

    async def virtual_arm(self):
        await self.until(lambda: self.live)
        await self.do("use", arm="virtual")
        await self.until(lambda: self.live["arm"] == "virtual" and self.live["cameras"]["front"]["rate"] > 25 and self.live["episodes"])

    async def moving(self):
        await self.virtual_arm()
        await self.do("power", on=True)
        await self.do("slide", goal=GOAL)
        await self.until(lambda: self.live["source"] == "sliders" and self.live["arms"]["follower"]["position"][0] > 3)

    def codes(self):
        return [event["code"] for event in self.events]


class Running(Connection):
    """The program in folders of its own, and one connection to it."""

    def __init__(self, folder, pretended=False, small=False, empty=False):
        super().__init__()
        self._empty = ["empty"] if empty else []
        self.folder, self._more = Path(folder), ({"PRETEND_ARM": str(folder)} if pretended else {}) | ({"SMALL_MODEL": "1"} if small else {})

    async def __aenter__(self):
        self.process = subprocess.Popen([sys.executable, str(HERE / "serve.py"), str(self.folder), *self._empty], stdout=subprocess.PIPE, text=True, env=os.environ | self._more | ({"STUDIO_FIRST": str(self.folder / "first")} if self._empty else {}))
        url = await asyncio.to_thread(self.process.stdout.readline)
        await self.open(url.split("//")[1].split("/")[0], "test-key")
        return self

    async def __aexit__(self, *_):
        for task in self._tasks:
            task.cancel()
        self.process.kill()
        self.process.stdout.close()
        await asyncio.to_thread(self.process.wait)
        await asyncio.sleep(0.5)


class ProgramTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        FEW.acquire()
        self.addCleanup(FEW.release)
        temporary = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        make_project(self.folder / "data")

    async def test_first_start_fills_the_program_and_the_second_one_remembers(self):
        async with Running(self.folder) as p:
            await p.virtual_arm()
            await p.until(lambda: len(p.program["records"]) == 5)      # a calibration, a dataset, a model and two trials
            self.assertEqual(p.program["records"]["trials/2"]["made_from"], ["models/model-1", "calibrations/2026-12-18"])
            self.assertIsNone(await p.do("speed", value=45))
            self.assertIsNone(await p.do("limits", value=[[-20, 20]] + p.live["calibration_limits"][1:]))
            self.assertIsNone(await p.do("stop_key", value="F9"))
            self.assertEqual(await p.do("limits", value=[[20, -20]] * 6), {"refused": "bad_command"})
            self.assertEqual(await p.do("stop_key", value="A"), {"refused": "bad_command"})
            await p.do("language", value="ru")
            self.assertIsNone(await p.do("check"))
            await p.until(lambda: p.program["checked"])
            self.assertEqual([(r["state"], r["code"]) for r in p.program["checked"]["results"] if r["state"] != "good"], [("none", "pictures_drawn")])
            journal = await p.do("journal", kind=None, before=None)
            self.assertEqual(journal["events"][-1]["code"], "program_started")
            self.assertIn("checked", [e["code"] for e in journal["events"]])
            self.assertEqual(sorted(p.pictures), [0, 1, 2])
            await asyncio.sleep(1.3)
        async with Running(self.folder) as p:
            await p.until(lambda: p.live)
            settings = p.program["settings"]
            self.assertEqual((settings["speed"], settings["stop_key"], settings["language"], settings["arm"]), (45, "F9", "ru", "virtual"))
            self.assertEqual((p.live["speed"], p.live["limits"][0]), (45, [-20, 20]))
            journal = await p.do("journal", kind=None, before=None)
            codes = [e["code"] for e in journal["events"]]
            self.assertEqual(codes[:2], ["program_started", "not_closed"])       # the first run was killed
        log = (self.folder / "data/logs/program.log").read_text(encoding="utf-8")
        self.assertNotIn("test-key", log)

    async def test_only_the_window_gets_in(self):
        async with Running(self.folder) as p:
            for key, origin in (("wrong", f"http://{p.host}"), ("", f"http://{p.host}"), ("test-key", "http://example.com"), ("test-key", None), ("test-key", "http://127.0.0.1")):
                with self.assertRaises(InvalidStatus, msg=(key, origin)) as refused:
                    await connect(f"ws://{p.host}/live?key={key}", origin=origin)
                self.assertEqual(refused.exception.response.status_code, 403)

            def ask(path, host=p.host):
                request = urllib.request.Request(f"http://{p.host}{path}", headers={"Host": host})
                try:
                    with urllib.request.urlopen(request, timeout=5) as answer:
                        return answer.status, dict(answer.headers), answer.read()
                except urllib.error.HTTPError as error:
                    return error.code, {}, b""
            status, headers, page = await asyncio.to_thread(ask, "/")
            self.assertEqual(status, 200)
            self.assertIn("frame-ancestors 'none'", headers["content-security-policy"])
            self.assertNotIn(b"test-key", page)
            self.assertEqual((await asyncio.to_thread(ask, "/", "example.com"))[0], 403)
            for path in ("/../storage.py", "/..%5cstorage.py", "/%2e%2e/storage.py", "/live", "/settings.json"):
                self.assertNotEqual((await asyncio.to_thread(ask, path))[0], 200, path)
            address = p.host.split(":")[0]
            listening = [c.laddr.ip for c in psutil.Process(p.process.pid).net_connections() if c.status == "LISTEN"]
            self.assertEqual((address, set(listening)), ("127.0.0.1", {"127.0.0.1"}))

    async def test_nonsense_does_not_stop_the_program(self):
        async with Running(self.folder) as p:
            for text in ("", "{", "[]", "7", "null", '{"cmd":"close"}', '{"cmd":"__init__"}', '{"cmd":"journal","before":7,"id":1}', '{"cmd":"project_open"}', '{"cmd":"project_new","name":7}', '{"cmd":["stop"]}', '{"cmd":"use","arm":["virtual"]}'):
                await p.socket.send(text)
            for folder in ("relative/path", "Q:/PerhovinProjects"):
                self.assertEqual(await p.do("projects_folder", value=folder), {"refused": "bad_folder"})
            await p.virtual_arm()

    async def test_what_cannot_be_written_is_said(self):
        async with Running(self.folder) as p:
            await p.virtual_arm()
            with open(self.folder / "data/settings.json", "rb"):                # like another program that holds the file
                self.assertEqual(await p.do("rest", pose="rest"), {"refused": "not_saved"})
                await p.until(lambda: "save_failed" in [x["code"] for x in p.program["problems"]])
                self.assertTrue(p.live)
            await p.do("retry")
            p.live = {}
            await p.until(lambda: p.live and not p.program["problems"])
            self.assertIsNone(await p.do("rest", pose="rest"))
            await p.until(lambda: "rest_chosen" in p.codes())

    async def test_poses_stay_after_a_restart_and_belong_to_their_calibration(self):
        async with Running(self.folder) as p:
            await p.moving()
            pose = (await p.do("pose_save", name="  A   pose "))["id"]
            await p.do("stop")
            self.assertEqual(await p.do("go", pose="rest"), {"refused": "stopped"})
            await p.do("resume")
            for nonsense in ({"pose": "nothing"}, {}, {"pose": ["rest"]}):
                self.assertEqual(await p.do("go", **nonsense), {"refused": "bad_command"})
                self.assertEqual(await p.do("rest", **nonsense), {"refused": "bad_command"})
            steps = [{"pose": pose, "speed": 40, "pause": 0}, {"pose": "rest", "speed": 40, "pause": 1}]
            movement = (await p.do("movement_save", name="B", steps=steps))["id"]
            self.assertEqual(await p.do("movement_save", name="B", steps=[{"pose": "nothing", "speed": 40, "pause": 0}]), {"refused": "bad_command"})
            self.assertEqual(await p.do("movement_save", movement="../..", name="B", steps=steps), {"refused": "bad_command"})
            self.assertIsNone(await p.do("run", movement=movement))
            await p.until(lambda: "movement_finished" in p.codes())
            self.assertEqual(p.program["settings"]["tried"], [], "only the real arm makes a movement tried")
            self.assertEqual(await p.do("delete", kind="pose", what=pose), {"refused": "pose_used"})
            self.assertIsNone(await p.do("delete", kind="movement", what=movement))
            self.assertEqual(await p.do("calibration_use", calibration="calibrations/2026-12-18"), {"refused": "motors_on"})
            for nonsense in ("models/model-1", "calibrations/1999-01-01", "calibrations/../models"):
                self.assertEqual(await p.do("calibration_use", calibration=nonsense), {"refused": "bad_command"})
            await asyncio.sleep(1.2)
        async with Running(self.folder) as p:
            await p.until(lambda: p.live)
            shelf = p.program["library"]
            self.assertEqual((shelf["poses"][pose]["name"], shelf["poses"][pose]["virtual"], shelf["movements"]), ("A pose", True, {}))

    async def test_a_window_that_hangs_stops_the_arm(self):
        async with Running(self.folder) as p:
            await p.moving()
            p.beating = False
            await p.until(lambda: p.live["stopped"], 3)
            self.assertEqual(p.live["stopped"]["code"], "window_frozen")
            place = p.live["arms"]["follower"]["position"][0]
            self.assertLess(place, 58)
            p.beating = True
            await asyncio.sleep(1)
            self.assertAlmostEqual(p.live["arms"]["follower"]["position"][0], place, delta=0.5)

    async def test_a_closed_window_stops_the_arm_and_ends_the_program(self):
        async with Running(self.folder) as p:
            await p.moving()
            family = [psutil.Process(p.process.pid), *psutil.Process(p.process.pid).children(recursive=True)]
            p.socket.transport.abort()
            gone, alive = await asyncio.to_thread(psutil.wait_procs, family, 15)
            self.assertEqual(alive, [])
        async with Running(self.folder) as p:
            await p.until(lambda: p.program)
            events = (await p.do("journal", kind=None, before=None))["events"]
            stopped = next(e for e in events if e["code"] == "stopped")
            self.assertEqual((stopped["params"]["reason"], stopped["params"]["moving"], stopped["virtual"]), ("window_closed", "sliders", True))
            self.assertIn("program_closed", [e["code"] for e in events])
            self.assertNotIn("not_closed", [e["code"] for e in events])

    async def test_a_dead_program_leaves_no_arm_process_behind(self):
        async with Running(self.folder) as p:
            await p.moving()
            children = psutil.Process(p.process.pid).children(recursive=True)
            self.assertTrue(children)
            p.process.kill()
            gone, alive = await asyncio.to_thread(psutil.wait_procs, children, 8)
            self.assertEqual(alive, [])

    async def test_a_dead_arm_process_is_started_again(self):
        async with Running(self.folder) as p:
            await p.moving()
            for death in range(3):
                child, = psutil.Process(p.process.pid).children()
                child.kill()
                code = "arm_restarting" if death < 2 else "arm_down"
                await p.until(lambda: code in [x["code"] for x in p.program["problems"]], 5)
                if death < 2:
                    p.live = {}
                    await p.until(lambda: p.live and not p.program["problems"])
                    self.assertFalse(p.live["power"])                # it never goes on by itself
            self.assertEqual(await p.do("check"), {"refused": "arm_not_running"})
            p.live = {}
            await p.do("retry")
            await p.until(lambda: p.live and not p.program["problems"])

    async def test_a_hanging_arm_process_is_replaced(self):
        async with Running(self.folder) as p:
            await p.virtual_arm()
            child, = psutil.Process(p.process.pid).children()
            child.suspend()
            await p.until(lambda: "arm_restarting" in [x["code"] for x in p.program["problems"]], 6)
            p.live = {}
            await p.until(lambda: p.live and not p.program["problems"])
            self.assertFalse(child.is_running())

    async def test_the_laptop_falls_asleep(self):
        """All processes stand still and go on together. Nobody hung: the arm has stopped, and its process stays."""
        async with Running(self.folder) as p:
            await p.moving()
            program = psutil.Process(p.process.pid)
            child, = program.children()
            for one in (program, child):
                one.suspend()
            await asyncio.sleep(4)
            for one in (program, child):
                one.resume()
            await p.until(lambda: p.live["stopped"], 5)
            await asyncio.sleep(1)
            self.assertIn(p.live["stopped"]["code"], ("program_silent", "camera_silent", "window_frozen", "arm_silent"), "whatever was silent first")
            self.assertEqual((p.live["power"], p.program["problems"], child.is_running()), (True, [], True))

    async def test_a_missing_disk(self):
        (self.folder / "local").mkdir()
        (self.folder / "local/folder.txt").write_text("Q:/PerhovinProjects/tube")
        (self.folder / "local/projects.txt").write_text(str(self.folder))
        async with Running(self.folder) as p:
            await p.until(lambda: p.program)
            for _ in range(2):
                self.assertEqual([x["code"] for x in p.program["problems"]], ["folder_missing"])
                await p.do("retry")
                await asyncio.sleep(0.5)
            self.assertIsNone(await p.do("project_open", folder=str(self.folder / "data")))
            await p.until(lambda: p.live and len(p.program["records"]) == 5)
            self.assertEqual((p.program["problems"], Path(p.program["folder"])), ([], self.folder / "data"))

    async def test_damaged_files_are_reported_and_the_arm_works(self):
        (self.folder / "data/journal.sqlite").write_bytes(b"this is not a database" * 100)
        (self.folder / "data/settings.json").write_text("{")
        (self.folder / "data/poses/rest").mkdir(parents=True)
        (self.folder / "data/poses/rest/1.json").write_text('{"angles": [1, 2]}')
        async with Running(self.folder) as p:
            await p.until(lambda: p.program)
            self.assertEqual(sorted(x["code"] for x in p.program["problems"]), ["journal_broken", "settings_damaged"])
            self.assertEqual(p.program["calibration"], "calibrations/2026-12-18", "the one that is in the folder")
            await p.virtual_arm()
            self.assertEqual((await p.do("journal", kind=None, before=None))["events"], [])
            self.assertEqual(p.program["library"]["poses"]["rest"]["version"], 2, "a damaged pose of rest is made again, its file stays")


class RepairTest(unittest.IsolatedAsyncioTestCase):
    """ "Try again" and another folder, in the main process alone."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name) / "data"
        make_project(self.folder)

    async def asyncSetUp(self):
        self.p = program.Program()
        self.p.projects.__class__ = type("Own", (type(self.p.projects),), {"root": self.folder.parent})      # other tests run in this process at the same time
        self.p.folder, self.p._start_arm = self.folder, lambda: setattr(self.p, "arm", self.arm)
        self.arm = SimpleNamespace(finish=lambda seconds: self.fail("the arm was ended"))
        self.p.open_project()
        self.assertEqual((self.p.problems, self.p.arm), ({}, self.arm))
        self.training = self.p.training
        self.training.trainer, self.training.running = SimpleNamespace(leave=lambda: self.fail("the training was ended")), "runs/run-2"
        self.said = []
        self.p.push = lambda kind, content: self.said.append((kind, content))
        self.addCleanup(lambda: self.p.journal and self.p.journal.close())

    async def retry(self):
        answer = self.p._do_retry({})
        await asyncio.sleep(0)
        self.assertIs(self.p.training, self.training, "the training goes on")
        return answer

    async def test_a_file_that_could_not_be_saved(self):
        self.p._not_saved(OSError("held"))
        self.p._problem("take_failed", {})
        with mock.patch.object(self.p.storage, "save", side_effect=OSError("still held")):
            self.assertEqual(await self.retry(), {"refused": "still_broken"})
        self.assertEqual(sorted(self.p.problems), ["save_failed", "take_failed"])
        self.assertIsNone(await self.retry())
        self.assertEqual(self.p.problems, {})
        self.assertEqual([content["code"] for kind, content in self.said if kind == "solved"], ["save_failed", "take_failed"])
        self.assertEqual(self.p.journal.last("problem", "solved"), "solved")

    async def test_a_record_that_cannot_be_read(self):
        """It would only be missing in every list, and nobody would know why."""
        file = self.folder / "takes/2026-12-28-140003/info.json"
        file.parent.mkdir(parents=True)
        file.write_text('{"id": "takes/2026-12-28-140003", "made"')
        self.assertEqual(await self.retry(), {"refused": "still_broken"})
        self.assertEqual(self.p.problems["record_unreadable"]["params"]["records"], ["takes/2026-12-28-140003"])
        file.write_text('{"id": "takes/2026-12-28-140003", "made": "2026-12-28T14:00:03", "facts": {}, "label": "usual", "files": {}}')
        self.assertIsNone(await self.retry())
        self.assertEqual(self.p.problems, {})
        self.assertIn("takes/2026-12-28-140003", self.p.records)

    async def test_a_full_disk(self):
        with mock.patch.object(self.p, "_free", lambda: 10):
            self.p._not_saved(OSError("full"))
            self.assertEqual(await self.retry(), {"refused": "still_broken"})
            self.assertEqual(list(self.p.problems), ["disk_full"])
        self.assertIsNone(await self.retry())
        self.assertEqual(self.p.problems, {})

    async def test_the_journal(self):
        self.p.journal._db.close()
        self.p.log("trash_emptied", {"count": 0})
        self.assertEqual((self.p.journal, list(self.p.problems)), (None, ["journal_broken"]))
        self.assertIsNone(await self.retry())
        self.p.log("trash_emptied", {"count": 1})
        self.assertEqual([event["code"] for event in self.p.journal.list()][:2], ["trash_emptied", "solved"])

    async def test_the_process_of_the_arm(self):
        self.p._problem("arm_down", {"log": "arm.log"})
        self.p.arm = None
        self.assertIsNone(await self.retry())
        self.assertEqual((self.p.problems, self.p.arm), ({}, self.arm))

    async def test_another_folder_does_not_end_work_silently(self):
        make_project(self.folder.parent / "other")

        def refused():
            codes = set()
            for ask in (lambda: self.p.projects._do_project_open({"folder": str(self.folder.parent / "other")}, None), lambda: self.p.projects._do_project_new({"name": "New", "task": "Do it"}, None),
                        lambda: self.p.projects._do_project_delete({"folder": str(self.folder)}, None)):
                with self.assertRaises(Refused) as caught:
                    ask()
                codes.add(caught.exception.code)
            self.assertEqual(len(codes), 1, codes)
            return codes.pop()
        self.assertEqual(refused(), "training_runs")
        self.training.running = None
        self.p.data.building = {"name": "2.0"}
        self.assertEqual(refused(), "building")
        self.p.data.building, self.p.copies.running = None, {"what": "backup"}
        self.assertEqual(refused(), "copying_now")
        self.p.copies.running, self.p.live = None, {"source": "leader"}
        self.assertEqual(refused(), "moving")
        self.assertEqual(sorted(one.name for one in self.folder.parent.iterdir() if (one / "settings.json").exists()), ["data", "other"])

    async def test_a_window_that_gets_nothing_is_closed(self):
        """Then the page connects anew. Silently it would show old numbers while the arm moves."""
        closed = []

        async def close(): closed.append(1)
        window = server.Window(SimpleNamespace(close=close), SimpleNamespace(state=lambda: {}["a mistake"]))
        window.push("program", None)
        await asyncio.wait_for(window.deliver(), 2)
        self.assertEqual(closed, [1])


if __name__ == "__main__":
    unittest.main()
