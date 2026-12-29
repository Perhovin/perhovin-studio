"""Phrases, the process that listens, and the voice in the whole program. Sound comes from files, no test ever opens a microphone."""
import asyncio
import json
import shutil
import tempfile
import time
import unittest
import wave
from pathlib import Path
from unittest import mock

from bench import make_project
from studio import phrases, voice_process
from studio.phrases import COMMANDS, clean, grammar, meaning
from studio.safety import Refused
from studio.storage import with_answers, without_stop
from test_program import FEW, Running

SOUNDS = Path(__file__).parent / "speech"
SAID = {"stop": "stop", "rest": "rest", "model": "model", "record": "record", "finish": "finish", "talk": None}
ANSWERS = {"keep": "keep", "again": "again"}          # only in English: no Russian voice was at hand when they were added
THINGS = {"poses": {"rest": {}, "p1": {}}, "movements": {"m1": {}}}
POSE = {"action": "pose", "what": "p1", "en": "look at the box", "ru": "посмотри на коробку"}


def sound(name, language, number=1):
    with wave.open(str(SOUNDS / language / f"{name}-{number}.wav")) as opened:
        return opened.readframes(opened.getnframes())


class PhraseTest(unittest.TestCase):
    def test_only_whole_phrases_are_commands_and_stop_counts_anywhere(self):
        for text, language, expected in (("Go to rest!", "en", "rest"), ("запусти МОДЕЛЬ.", "ru", "model"), ("please stop it now", "en", "stop"), ("ой стоп стоп", "ru", "stop"),
                                         ("", "en", None), ("[unk]", "en", None), ("I will go to rest after lunch", "en", None), ("start the", "en", None), ("nonstop music", "en", None),
                                         ("иди в покой пожалуйста", "ru", None), ("[unk] go to rest", "en", None), ("go to rest", "ru", None)):
            self.assertEqual(meaning(text, COMMANDS, language), expected, text)
        self.assertEqual(meaning("пошел домой", [{"id": "x", "ru": "пошёл домой"}], "ru"), "x")

    def test_a_list_is_checked_before_it_is_saved(self):
        saved = clean([*COMMANDS, POSE], THINGS)
        self.assertEqual((saved[-1]["id"], saved[-1]["what"], [one["id"] for one in saved[:4]]), ("pose-p1", "p1", ["rest", "model", "record", "finish"]))
        self.assertEqual(clean([POSE | {"en": "  Look,  at THE box 2! "}], THINGS)[0]["en"], "look at the box")
        for change, code in (({"en": " "}, "phrase_empty"), ({"ru": "коробка"}, "phrase_short"), ({"en": "stop at the box"}, "phrase_stop"), ({"ru": "Иди в покой"}, "phrase_twice")):
            with self.assertRaises(Refused) as caught:
                clean([*COMMANDS, POSE | change], THINGS)
            self.assertEqual(caught.exception.code, code)
        with self.assertRaises(Refused) as caught:
            clean([POSE, POSE | {"en": "see the box", "ru": "смотри на коробку"}], THINGS)
        self.assertEqual(caught.exception.code, "command_twice")
        for wrong in ({"what": "gone"}, {"action": "power"}, {"action": "movement", "what": "p1"}):
            with self.assertRaises(ValueError):
                clean([POSE | wrong], THINGS)

    def test_words_like_stop_are_not_among_the_ordinary_ones(self):
        for language in phrases.LANGUAGES:
            heard = json.loads(grammar([one[language] for one in COMMANDS], language))
            self.assertEqual((heard[0], heard[-1], len(heard) > 130), (phrases.STOP[language], "[unk]", True))
            self.assertFalse({"step", "top", "stock", "топ", "стол", "стал", "сто"} & set(heard))


class SettingsTest(unittest.TestCase):
    def test_the_answers_come_once_into_an_older_list(self):
        old = {"on": True, "language": "en", "commands": COMMANDS[1:4]}
        new = with_answers(old)
        self.assertEqual(([one["id"] for one in new["commands"]], new["aloud"], new["on"]), (["model", "record", "finish", "keep", "again"], True, True))
        fewer = new | {"commands": new["commands"][:2]}
        self.assertEqual(with_answers(fewer), fewer, "removed on purpose, they do not come back")


    def test_the_word_stop_belongs_to_the_arm(self):
        old = {"on": True, "commands": [COMMANDS[0], COMMANDS[3] | {"en": "stop recording"}]}
        self.assertEqual(without_stop(old)["commands"], [COMMANDS[0], COMMANDS[3]])
        self.assertEqual(meaning("stop recording", COMMANDS, "en"), "stop")


@unittest.skipUnless(SOUNDS.exists(), "needs the spoken commands, see README.md")
class ListenTest(unittest.TestCase):
    """The process of the voice inside this one, fed as fast as it can."""

    def setUp(self):
        self.told = []
        self.voice = voice_process.Voice(self, {"sounds": "nowhere"})
        self.voice.microphone = mock.Mock()          # nothing comes by itself

    def send(self, report):
        self.told.append(report)

    def set(self, language, phrases=None):
        self.voice.do_set({"language": language, "phrases": phrases or [one[language] for one in COMMANDS], "microphone": ""})

    def feed(self, data):
        for at in range(0, len(data), 2 * voice_process.BLOCK):
            self.voice.listen(data[at:at + 2 * voice_process.BLOCK].ljust(2 * voice_process.BLOCK, b"\0"))

    def say(self, *arguments):
        self.voice.do_hold({"on": True})
        self.feed(bytes(6400) + sound(*arguments) + bytes(12800))
        self.voice.do_hold({"on": False})
        self.voice._until = 0.001
        self.voice.tick()
        return next(content for kind, content in reversed(self.told) if kind == "heard")

    def test_every_command_in_both_languages(self):
        for language in phrases.LANGUAGES:
            self.set(language)
            said = SAID | (ANSWERS if language == "en" else {})
            right = {(name, number): meaning(self.say(name, language, number)["listed"], COMMANDS, language) for name in said for number in (1, 2)}
            self.assertEqual(right, {(name, number): said[name] for name in said for number in (1, 2)})
        self.assertIsNone(self.voice._microphone, "the microphone is closed after every phrase")

    def test_stop_is_heard_soon_and_other_speech_is_not(self):
        for language in phrases.LANGUAGES:
            self.set(language)
            self.voice.do_watch({"on": True})
            self.told.clear()
            self.feed(sound("talk", language, 1) + bytes(16000) + sound("talk", language, 2) + sound("rest", language))
            stops = lambda: [kind for kind, _ in self.told if kind == "stop"]
            self.assertEqual(stops(), [])
            data = sound("stop", language, 2)
            self.feed(bytes(16000) + data)
            self.feed(bytes(2 * int(0.6 * voice_process.RATE)))
            self.assertEqual(stops(), ["stop"], "within 0.6 s after the end of the word, and once")
            self.voice.do_watch({"on": False})
            self.assertIsNone(self.voice._microphone)

    def test_without_the_key_only_whole_phrases_are_told(self):
        pause = bytes(2 * int(1.5 * voice_process.RATE))
        for language in phrases.LANGUAGES:
            self.set(language)
            self.voice.do_watch({"on": True})
            self.told.clear()
            self.feed(sound("record", language) + pause)
            self.assertEqual(self.told, [], "nobody has asked for phrases yet")
            self.voice.do_phrases({"on": True})
            self.feed(sound("talk", language, 1) + pause)
            self.assertEqual(self.told, [])
            for name in ("record", "finish"):
                self.feed(sound(name, language) + pause)
            self.assertEqual(self.told, [("phrase", next(one[language] for one in COMMANDS if one["id"] == name)) for name in ("record", "finish")])
            self.told.clear()
            self.say("record", language)
            self.feed(pause)
            self.assertNotIn("phrase", [kind for kind, _ in self.told], "said with the key, so it was told already")
            self.feed(sound("finish", language) + pause)
            self.assertEqual(self.told[-1][0], "phrase", "the next one counts again")
            self.told.clear()
            self.voice.do_phrases({"on": False})
            self.feed(sound("record", language) + pause + sound("stop", language) + pause)
            self.assertEqual([kind for kind, _ in self.told], ["stop"], "while the program speaks, only stop counts")
            self.voice.do_watch({"on": False})

    def test_a_word_that_the_model_does_not_know_is_named(self):
        self.set("ru")
        self.voice.do_words({"number": 3, "phrases": {"en": ["go to the tube", "go to the qzxv"], "ru": ["встань над пробиркой", "иди к пробирке"]}})
        self.assertEqual(self.told[-1], ("words", {"number": 3, "unknown": {"en": ["qzxv"], "ru": ["пробиркой"]}}))
        self.assertEqual(list(self.voice._models), ["ru"], "the other model leaves the memory")

    def test_the_key_is_up_too_early(self):
        self.set("en")
        self.voice.do_hold({"on": True})
        self.voice.do_hold({"on": False})
        self.assertEqual(self.told[-1], ("heard", {"listed": "", "free": "", "level": None}))

    def test_a_microphone_that_is_gone_or_silent_is_told(self):
        self.set("en")
        self.voice.do_hold({"on": True})
        self.voice._heard_at = time.monotonic() - 5
        self.voice.tick()
        self.assertEqual(([kind for kind, _ in self.told[-2:]], self.told[-2][1]["code"], self.told[-1][1]), (["problem", "heard"], "mic_silent", None))
        self.voice.microphone.side_effect = OSError("unplugged")
        self.voice.do_watch({"on": True})
        self.assertEqual((self.told[-1][1]["code"], self.voice._watch, self.voice._microphone), ("mic_missing", None, None))
        self.voice.microphone.side_effect = None
        self.voice.do_hold({"on": True})
        self.feed(bytes(32000))
        self.assertIn(("level", voice_process.SOFTEST), self.told, "no sound at all is shown as such")

    def test_missing_files_are_told(self):
        self.voice.files = Path("nowhere")
        self.voice.coming.put(("command", {"cmd": "set", "language": "en", "phrases": [], "microphone": ""}))
        self.voice.coming.put(("command", None))
        self.voice.run()
        self.assertEqual(self.told[-1][1]["code"], "voice_files")


@unittest.skipUnless(SOUNDS.exists(), "needs the spoken commands, see README.md")
class VoiceTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        FEW.acquire()
        self.addCleanup(FEW.release)
        temporary = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        make_project(self.folder / "data")

    def play(self, name, language, number=1):
        part = self.folder / "sounds" / f"{time.monotonic_ns()}.part"
        shutil.copy(SOUNDS / language / f"{name}-{number}.wav", part)
        part.rename(part.with_suffix(".wav"))

    async def say(self, p, name, language, **more):
        """Holds the key, speaks, lets it go."""
        self.assertIsNone(await p.do("voice_hold", on=True))
        self.play(name, language)
        await p.until(lambda: not list((self.folder / "sounds").glob("*.wav")))
        await asyncio.sleep(len(sound(name, language)) / 32000 + 0.2)
        return await p.do("voice_hold", on=False, **more)

    async def on(self, p, language):
        self.assertIsNone(await p.do("voice_set", on=True, language=language))
        await p.until(lambda: p.voice.get("ready") and p.voice["language"] == language)

    async def test_a_command_moves_nothing_and_stop_stops(self):
        async with Running(self.folder) as p:
            await p.virtual_arm()
            self.assertEqual(await p.do("voice_hold", on=True), {"refused": "voice_off"})
            self.assertFalse((self.folder / "data/logs/voice.log").exists(), "nothing listens until it is switched on")
            await self.on(p, "ru")
            self.assertIsNone(await p.do("power", on=True))
            for name in ("rest", "model", "record"):
                heard = await self.say(p, name, "ru")
                self.assertEqual(heard["command"], name)
            heard = await self.say(p, "talk", "ru")
            self.assertEqual((heard["command"], "погода" in heard["text"]), (None, True))
            self.assertIsNone(p.live["source"])
            self.assertFalse({"movement_started", "model_started"} & set(p.codes()), "a phrase never moves the arm by itself")
            await p.do("speed", value=10)
            await p.do("slide", goal=[90, -60, 60, 60, 20, 50])
            await p.until(lambda: p.live["source"] == "sliders" and p.voice["watching"])
            self.play("talk", "ru")
            await asyncio.sleep(1.5)
            self.assertEqual(p.live["source"], "sliders")
            await p.until(lambda: not list((self.folder / "sounds").glob("*.wav")))
            self.play("stop", "ru")
            await p.until(lambda: p.live["stopped"], 12)
            self.assertEqual(p.live["stopped"]["code"], "you_voice")
            await p.until(lambda: not p.voice["watching"])
            self.assertIn("voice_unknown", p.codes())
            self.assertFalse([file for file in (self.folder / "data").rglob("*") if file.suffix in (".wav", ".mp3", ".flac")], "sound is not kept")

    async def test_without_the_key_only_recording_listens_and_only_after_its_button(self):
        async with Running(self.folder, pretended=True) as p:
            await p.until(lambda: p.live and all(arm["state"] == "ok" for arm in p.live["arms"].values()) and all(camera["rate"] > 25 for camera in p.live["cameras"].values()))
            await self.on(p, "ru")
            self.assertIsNone(await p.do("power", on=True, ready=True))
            self.assertIsNone(await p.do("follow"))
            await p.until(lambda: p.live["source"] == "leader" and p.voice["watching"], 20)

            async def heard(*names):
                before = p.codes().count("voice_heard")
                for name in names:
                    self.play(name, "ru")
                    await p.until(lambda: not list((self.folder / "sounds").glob("*.wav")))
                    await asyncio.sleep(len(sound(name, "ru")) / 32000 + 1.5)
                return p.codes().count("voice_heard") - before

            self.assertEqual(await heard("record"), 0, "the button was not pressed")
            self.assertIsNone(await p.do("voice_free", on=True))
            self.assertEqual(await heard("model", "rest"), 0, "a movement needs the key and a yes")
            self.assertEqual(await heard("record", "finish"), 2)
            self.assertEqual(p.live["source"], "leader")
            self.assertIsNone(await p.do("voice_speaks", on=True, asks=False))
            self.assertEqual(await heard("record"), 0, "the program speaks itself")
            self.assertIsNone(await p.do("voice_speaks", on=False, asks=True))
            self.assertIsNone(await p.do("finish"))
            await p.until(lambda: not p.live["source"])
            await asyncio.sleep(0.5)
            self.assertTrue(p.voice["watching"], "an episode waits for an answer, although the arm stands")
            self.assertEqual(await heard("record"), 0, "only an answer counts then")
            self.assertIsNone(await p.do("voice_set", language="en"))
            await p.until(lambda: p.voice["ready"] and p.voice["watching"])
            self.play("keep", "en")
            await p.until(lambda: p.events[-1]["code"] == "voice_heard" and p.events[-1]["params"]["text"] == "save recording", 8)
            self.assertIsNone(await p.do("voice_speaks", on=False, asks=False))
            await p.until(lambda: not p.voice["watching"])
            self.assertIsNone(await p.do("follow"))
            await p.until(lambda: p.live["source"] == "leader")
            self.assertIsNone(await p.do("voice_set", on=False))
            await p.until(lambda: not p.voice["free"] and not p.voice["watching"])
            self.assertIsNone(await p.do("voice_free", on=True))
            await p.until(lambda: p.program["settings"]["voice"]["on"] and p.voice["free"] and p.voice["watching"], 20)

    async def test_the_check_counts_and_the_list_is_saved(self):
        async with Running(self.folder) as p:
            await p.virtual_arm()
            await self.on(p, "en")
            for name, expected in (("rest", "rest"), ("rest", "rest"), ("talk", "rest"), ("stop", "stop")):
                await self.say(p, name, "en", expects=expected)
            await p.until(lambda: p.program["settings"]["voice"]["checked"]["en"]["counts"] == {"rest": [2, 3], "stop": [1, 1]})
            self.assertIsNone(p.live["stopped"], "in the check nothing happens")
            self.assertNotIn("voice_heard", p.codes())
            pose = (await p.do("pose_save", name="Box"))["id"]
            own = {"action": "pose", "what": pose, "en": "look at the box", "ru": "встань над пробиркой"}
            self.assertEqual(await p.do("voice_save", commands=[*COMMANDS, own]), {"refused": "phrase_unknown", "params": {"text": "пробиркой"}})
            self.assertIsNone(await p.do("voice_save", commands=[*COMMANDS, own | {"ru": "посмотри на коробку"}]))
            await p.until(lambda: p.voice["ready"])
            self.assertEqual((await self.say(p, "pose", "en"))["command"], f"pose-{pose}")
            await p.do("delete", kind="pose", what=pose)
            self.assertIsNone((await self.say(p, "pose", "en"))["command"], "its pose is gone")

    async def test_the_process_dies_and_comes_back(self):
        async with Running(self.folder) as p:
            await p.virtual_arm()
            await self.on(p, "en")
            import psutil
            before = {one.pid for one in psutil.Process(p.process.pid).children()}
            log = self.folder / "data/logs/voice.log"
            holds = [one for one in psutil.Process(p.process.pid).children() if any(Path(file.path) == log for file in one.open_files())]
            self.assertEqual(len(holds), 1)
            await self.say(p, "rest", "en")
            self.assertEqual(holds[0].net_connections(), [], "it has no connection to anything")
            holds[0].kill()
            await p.until(lambda: p.voice["problem"] and p.voice["problem"]["code"] == "voice_down")
            self.assertTrue(p.live["arm"] == "virtual" and p.program["arm_running"], "the arm does not need the voice")
            await p.until(lambda: p.voice["ready"] and not p.voice["problem"], 25)
            self.assertEqual((await self.say(p, "rest", "en"))["command"], "rest")
            self.assertTrue(before)


if __name__ == "__main__":
    unittest.main()
