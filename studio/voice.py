"""The main process: what was heard becomes the name of a command. The window shows it, and only a "yes" there moves the arm. The word "stop" goes to the arm at once."""
import logging
import os
import time
from datetime import datetime

from .child import Child
from .phrases import COMMANDS, LANGUAGES, NAMED, OTHERS, clean, meaning
from .safety import Refused

LATER = object()          # the answer comes later
AGAIN = 5.0               # s before a microphone or a process that failed is tried again
IDLE = 60.0               # s: how long the process stays when the voice is off
TALK = 60.0               # s of other speech in the check
LONGEST = 20.0            # s: a sentence of the program is over by then, also when the window did not say so
WAITS = 20.0              # s for an answer of the process: a cold start reads the models from the disk


class Voice:
    def __init__(self, program):
        self.program, self.storage = program, program.storage
        self.child, self.language, self.microphones, self.problem = None, None, [], None
        self.holding, self.watching, self.talk = False, False, None      # talk: {"until", "stops"} of the check with other speech
        self.free = False                                                # recording listens without the key
        self.asking, self.hearing, self._quiet = False, False, 0.0       # an episode waits for "save" or "again"; phrases are listened to; until when the program speaks
        self._answer, self._expected, self._asked_at, self._used_at = None, None, 0.0, 0.0     # who waits for what was heard
        self._again_at = 0.0
        self._saving, self._number = None, 0                             # a list whose words are being looked up

    @property
    def settings(self):
        return self.storage.settings["voice"]

    @property
    def chosen(self):
        """The language of the speech. Until it is chosen, it is the one of the window."""
        return self.settings["language"] or self.storage.settings["language"]

    def commands(self):
        """Without the ones whose pose or movement is gone."""
        things = self.program.library.things
        return [one for one in self.settings["commands"] if one["action"] not in NAMED or one["what"] in things[NAMED[one["action"]]]]

    def state(self):
        return {"ready": self.child is not None and self.language == self.chosen, "language": self.chosen, "microphones": self.microphones, "problem": self.problem, "holding": self.holding,
                "watching": self.watching, "free": self.free, "start": COMMANDS, "talk": self.talk and {"left": max(0, round(self.talk["until"] - time.monotonic())), "stops": self.talk["stops"]}}

    def show(self):
        self.program.push("voice", self.state())

    def open(self):
        if self.settings["on"]:
            self._start()

    def close(self):
        child, self.child = self.child, None
        if child:
            child.kill()
        self.language, self.holding, self.watching, self.hearing, self.talk = None, False, False, False, None
        self._reply({"refused": "voice_gone"})
        if self._saving:
            self._save_answer({"refused": "voice_gone"})

    def _start(self):
        self._used_at = time.monotonic()
        if not self.child:
            self.child = Child("voice_process", {"log": str(self.program.folder / "logs/voice.log"), "sounds": os.environ.get("STUDIO_SOUNDS")}, lambda report: self._on_report(*report), self._on_end)
        self._tell_settings()

    def _tell_settings(self):
        self.language, self.watching, self.hearing = None, False, False
        self.child.send({"cmd": "set", "language": self.chosen, "phrases": [one[self.chosen] for one in self.commands()], "microphone": self.settings["microphone"]})

    def tick(self, now):
        if self.talk and now >= self.talk["until"]:
            stops, self.talk = self.talk["stops"], None
            self.save(talked=self.settings["talked"] | {self.chosen: {"at": f"{datetime.now():%Y-%m-%dT%H:%M:%S}", "seconds": round(TALK), "stops": stops}})
            self.program.log("voice_talked", {"count": stops, "seconds": round(TALK)})
            self.follow(self.program.live)
        if self.talk:
            self.show()
        if self.child and self.language and self.language != self.chosen and not self.holding:      # the language of the window changed
            self._tell_settings()
        if (self._answer or self._saving) and now - self._asked_at > WAITS:
            self._broken("no answer")
        elif self.settings["on"] and not self.child and now > self._again_at:
            self._start()
        elif self.child and not self.settings["on"] and not self.holding and not self._saving and now - self._used_at > IDLE:
            self.close()
            self.show()

    def follow(self, live):
        """While the arm moves, the word "stop" is listened to all the time."""
        moves = bool(live and live["source"])
        wanted = bool(self.child and self.settings["on"] and self.language and (moves or self.talk or (self.free and self.asking)))
        if wanted != self.watching and self.child and (not wanted or time.monotonic() > self._again_at):
            self.watching = wanted
            self.hearing = False
            self.child.send({"cmd": "watch", "on": wanted})
            self.show()
        hears = self.watching and self.free and not self.talk and time.monotonic() > self._quiet
        if hears != self.hearing and self.child:
            self.hearing = hears
            self.child.send({"cmd": "phrases", "on": hears})

    def save(self, **changes):
        self.program._keep(voice=self.settings | changes)
        self.program.changed()

    # What the process says

    def _on_report(self, kind, content):
        getattr(self, f"_on_{kind}")(content)

    def _on_end(self):
        self.child = None
        self._broken("the process ended")

    def _broken(self, details):
        self.close()
        self._again_at = time.monotonic() + AGAIN
        self.problem = {"code": "voice_down", "params": {"log": str(self.program.folder / "logs/voice.log")}, "details": details}
        self.show()

    def _on_ready(self, content):
        self.language, self.problem = content["language"], None
        if content["microphones"] is not None:
            self.microphones = content["microphones"]
        self.show()

    def _on_problem(self, content):
        logging.warning("voice: %s", content)
        self.problem = {"code": content["code"], "params": {}, "details": content["details"]}
        self.holding, self.watching, self.hearing, self.talk, self._again_at = False, False, False, None, time.monotonic() + AGAIN
        self._reply({"refused": content["code"]})
        self.show()

    def _on_listening(self, _):
        self.problem = None
        self.program.push("voice_level", {"on": True})

    def _on_level(self, level):
        self.program.push("voice_level", {"on": True, "level": level})

    def _on_heard(self, content):
        self.holding = False
        if content is None:                       # the problem was told already
            return
        command = meaning(content["listed"], self.commands(), self.chosen)
        text = content["listed"] if command else content["free"]
        if command == "stop":
            text = next(word for word in content["listed"].split() if meaning(word, [], self.chosen))
        found, expected = {"text": text, "command": command, "level": content["level"]}, self._expected
        if expected:
            self._count(expected, command)
        elif content["level"] is not None:
            if command == "stop":
                self._stop()
            if text:
                self.program.log("voice_heard" if command else "voice_unknown", {"text": text})
        self._reply(found)
        self.show()

    def _on_stop(self, _):
        if self.talk:
            self.talk["stops"] += 1
            self.show()
        elif self.watching:
            self._stop()

    def _on_phrase(self, text):
        """Said without the key. Only recording listens to it, and only after its button was pressed."""
        command, live = meaning(text, self.commands(), self.chosen), self.program.live
        answers = self.asking and command in ("keep", "again")
        if self.free and command in OTHERS and (answers or live and live["source"] == "leader"):
            self.program.log("voice_heard", {"text": text})
            self.program.push("voice_said", {"command": command})

    def _stop(self):
        if self.program.arm:
            self.program.arm.send({"cmd": "stop", "by": "voice"})

    def _on_words(self, content):
        if not self._saving or content["number"] != self._number:
            return
        commands = self._saving[0]
        for language in LANGUAGES:
            if unknown := content["unknown"][language]:
                return self._save_answer({"refused": "phrase_unknown", "params": {"text": ", ".join(unknown)}})
        self.save(commands=commands)
        self.program.log("voice_commands", {"count": len(commands)})
        self._tell_settings()
        self.show()
        self._save_answer(None)

    def _count(self, expected, command):
        """The check: how often each phrase is understood, for this language and this microphone."""
        key, checks = self.chosen, self.settings["checked"]
        microphone = self.settings["microphone"] or (self.microphones or [""])[0]
        known = checks.get(key)
        if not known or known["microphone"] != microphone:
            known = {"microphone": microphone, "counts": {}}
        good, tries = known["counts"].get(expected, (0, 0))
        known = known | {"at": f"{datetime.now():%Y-%m-%dT%H:%M:%S}", "counts": known["counts"] | {expected: [good + (command == expected), tries + 1]}}
        self.save(checked=checks | {key: known})

    # Commands of the window

    def receive(self, window, message):
        answered = lambda answer: self.program._answer(window, message, answer)
        answer = getattr(self, f"_do_{message['cmd']}")(message, answered)
        if answer is not LATER:
            answered(answer)

    def _reply(self, answer):
        waiting, self._answer = self._answer, None
        if waiting:
            waiting(answer)

    def _save_answer(self, answer):
        (_, waiting), self._saving = self._saving, None
        waiting(answer)

    def _do_voice_open(self, message, answer):
        """The screen is shown: the models and the list of microphones are needed, the microphone itself is not."""
        self._start()
        self.show()

    def _do_voice_set(self, message, answer):
        changes = {}
        if "on" in message:
            changes["on"] = bool(message["on"])
            self.free = self.free and changes["on"]
        if "aloud" in message:
            changes["aloud"] = bool(message["aloud"])
        if "language" in message:
            if message["language"] not in LANGUAGES:
                raise ValueError(message["language"])
            changes["language"] = message["language"]
        if "microphone" in message:
            changes["microphone"] = str(message["microphone"])[:200]
        self.save(**changes)
        if "on" in changes:
            self.program.log("voice_on" if changes["on"] else "voice_off")
        if set(changes) != {"aloud"}:
            self._start()
        self.show()

    def _do_voice_free(self, message, answer):
        """The button on the screen Record: an episode starts and ends by voice, without the key. Not kept for the next start of the program."""
        self.free = bool(message["on"])
        if self.free and not self.settings["on"]:
            return self._do_voice_set({"on": True}, answer)
        self.show()

    def _do_voice_speaks(self, message, answer):
        """The window begins or ends a sentence. asks: an episode waits for "save" or "again", so the microphone stays open although the arm may stand."""
        self._quiet = time.monotonic() + LONGEST if message["on"] else 0.0
        self.asking = bool(message["asks"])
        self.follow(self.program.live)

    def window_gone(self):
        self.asking = False
        self.follow(self.program.live)

    def _do_voice_hold(self, message, answer):
        """The key goes down and up. The answer to "up" is what was heard. expects: the check, nothing is done then."""
        if message["on"]:
            if not self.settings["on"]:
                raise Refused("voice_off")
            if self._answer:
                raise Refused("voice_busy")
            if not self.child:
                self._start()
            if self.language != self.chosen:
                raise Refused("voice_loading")
            self.holding, self._used_at = True, time.monotonic()
            self.child.send({"cmd": "hold", "on": True})
            return self.show()
        if not self.holding or self._answer:
            return {"text": "", "command": None, "level": None}
        self._answer, self._asked_at, self._expected = answer, time.monotonic(), message.get("expects")
        self.child.send({"cmd": "hold", "on": False})
        return LATER

    def _do_voice_save(self, message, answer):
        if self._saving:
            raise Refused("voice_busy")
        commands = clean(message["commands"], self.program.library.things)
        if not self.child:
            self._start()
        self._number += 1
        self._saving, self._asked_at = (commands, answer), time.monotonic()
        self.child.send({"cmd": "words", "number": self._number, "phrases": {language: [one[language] for one in commands] for language in LANGUAGES}})
        return LATER

    def _do_voice_again(self, message, answer):
        """The counts of this language start anew."""
        self.save(checked={language: known for language, known in self.settings["checked"].items() if language != self.chosen})

    def _do_voice_talk(self, message, answer):
        if not self.settings["on"]:
            raise Refused("voice_off")
        if self.program.live and self.program.live["source"]:
            raise Refused("moving")
        if self.language != self.chosen:
            raise Refused("voice_loading")
        self.talk = {"until": time.monotonic() + TALK, "stops": 0} if message["on"] else None
        self.follow(self.program.live)
        self.show()
