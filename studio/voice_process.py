"""The process of the voice. Only here the microphone is opened, and only while a person holds the key or the arm moves.

It turns sound into text and saves no sound. It cannot move anything: it tells the program what it heard.
"""
import json
import logging
import logging.handlers
import queue
import threading
import time
import wave
from pathlib import Path

import numpy as np

from .phrases import STOP, grammar

RATE = 16_000          # per second, what the models were trained for
BLOCK = 1_600          # 0.1 s
TAIL = 0.3             # s that are still heard after the key is up: people let it go with the last letter
SILENT = 2.0           # s without any sound data: the microphone is gone
MODELS = Path(__file__).parent / "speech"
SOFTEST = -99.0        # dB, shown when there is no sound at all


class Microphone:
    def __init__(self, name, put):
        import sounddevice
        found = [number for number, device in inputs() if device["name"] == name] or [None]
        self._stream = sounddevice.RawInputStream(samplerate=RATE, blocksize=BLOCK, device=found[0] if found[0] is not None else first(), channels=1, dtype="int16",
                                                  extra_settings=sounddevice.WasapiSettings(auto_convert=True), callback=lambda data, *_: put(bytes(data)))
        self._stream.start()

    def close(self):
        self._stream.abort()
        self._stream.close()


def inputs():
    """[(number, device)] of the microphones. Windows shows each one several times, WASAPI once and with its whole name."""
    import sounddevice
    wasapi = [number for number, api in enumerate(sounddevice.query_hostapis()) if "WASAPI" in api["name"]]
    return [(number, device) for number, device in enumerate(sounddevice.query_devices()) if device["hostapi"] in wasapi and device["max_input_channels"] > 0]


def first():
    """The microphone that is chosen in Windows."""
    import sounddevice
    for api in sounddevice.query_hostapis():
        if "WASAPI" in api["name"] and api["default_input_device"] >= 0:
            return api["default_input_device"]
    raise OSError("Windows shows no microphone")


def microphones():
    """Names, the one chosen in Windows first. Looks again, because the list is made only once at the start of the library."""
    import sounddevice
    sounddevice._terminate()
    sounddevice._initialize()
    found = inputs()
    try:
        chosen = first()
    except OSError:
        return []
    return list(dict.fromkeys(device["name"] for number, device in sorted(found, key=lambda one: one[0] != chosen)))


class Pretended:
    """Silence, and every wave file that a test puts into the folder."""

    def __init__(self, folder, put):
        self._folder, self._put, self._open = Path(folder), put, True
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        waiting, at = b"", time.monotonic()
        while self._open:
            for file in [] if waiting else sorted(self._folder.glob("*.wav"))[:1]:
                with wave.open(str(file)) as sound:
                    waiting = sound.readframes(sound.getnframes())
                file.unlink()
            piece, waiting = waiting[:2 * BLOCK], waiting[2 * BLOCK:]
            self._put(piece.ljust(2 * BLOCK, b"\0"))
            at += BLOCK / RATE
            time.sleep(max(0, at - time.monotonic()))

    def close(self):
        self._open = False


class Voice:
    def __init__(self, reports, options):
        self._reports, self._options, self.files = reports, options, MODELS
        self.coming = queue.SimpleQueue()            # commands and pieces of sound, in their order
        self._models, self._language, self._phrases, self._name = {}, None, [], ""
        self._microphone, self._number, self._heard_at = None, 0, 0.0
        self._listy = self._free = self._watch = self._said = None  # recognizers: the list, any words, the word "stop" while the arm moves, phrases without the key
        self._until, self._peak, self._shown = None, SOFTEST, 0
        self._keyed = False                          # a part of what is said now was said with the key down

    def tell(self, kind, content=None):
        self._reports.send((kind, content))

    # Recognizers

    def _model(self, language):
        if language not in self._models:
            import vosk
            vosk.SetLogLevel(-1)
            if not (self.files / language).is_dir():
                raise FileNotFoundError(self.files / language)
            self._models[language] = vosk.Model(str(self.files / language))
        return self._models[language]

    def _known(self, language):
        model = self._model(language)
        return lambda word: model.vosk_model_find_word(word) >= 0

    def _recognizer(self, listed=True):
        import vosk
        model = self._model(self._language)
        return vosk.KaldiRecognizer(model, RATE, grammar(self._phrases, self._language, self._known(self._language))) if listed else vosk.KaldiRecognizer(model, RATE)

    # Microphone

    def _open(self):
        if self._microphone:
            return
        self._number += 1
        put = lambda piece, number=self._number: self.coming.put((number, piece))
        self._heard_at = time.monotonic()
        try:
            self._microphone = self.microphone(put)
        except Exception as error:                   # the library has errors of its own
            logging.exception("microphone")
            self._give_up("mic_missing", f"{type(error).__name__}: {error}")

    def microphone(self, put):
        return Pretended(self._options["sounds"], put) if self._options.get("sounds") else Microphone(self._name, put)

    def _close(self):
        if self._microphone and not (self._listy or self._watch):
            self._microphone.close()
            self._microphone = None
            self._number += 1                        # pieces that still wait in the queue are old

    def _give_up(self, code, details):
        waiting, self._listy, self._free, self._watch, self._said, self._until = self._listy, None, None, None, None, None
        if self._microphone:
            try:
                self._microphone.close()
            except Exception:
                logging.exception("close")
        self._microphone = None
        self._number += 1
        self.tell("problem", {"code": code, "details": details})
        if waiting:
            self.tell("heard", None)

    # Commands

    def do_set(self, command):
        """Language, phrases and microphone. The models come from the disk, never from the internet."""
        self._language, self._phrases, self._name = command["language"], command["phrases"], command["microphone"]
        if self._watch:
            self._watch = self._said = None
            self._close()
        for other in [language for language in self._models if language != self._language]:
            del self._models[other]
        self._model(self._language)
        self.tell("ready", {"language": self._language, "microphones": ["pretended"] if self._options.get("sounds") else microphones() if not self._microphone else None})

    def do_words(self, command):
        """Which words of the phrases the models do not know. Such a word would silently be left out of its phrase."""
        unknown = {}
        for language, phrases in command["phrases"].items():
            known = self._known(language)
            unknown[language] = [word for word in dict.fromkeys(word for phrase in phrases for word in phrase.split()) if not known(word)]
        for other in [language for language in self._models if language != self._language]:
            del self._models[other]
        self.tell("words", {"number": command["number"], "unknown": unknown})

    def do_hold(self, command):
        if command["on"]:
            self._listy, self._free, self._until, self._peak, self._shown = self._recognizer(), self._recognizer(listed=False), None, SOFTEST, 0
            self._open()
        elif self._listy:
            if self._shown:
                self._until = time.monotonic() + TAIL
            else:                                    # the key was up before the microphone gave anything
                self._finish()

    def do_watch(self, command):
        if command["on"] and not self._watch:
            self._watch = self._recognizer()
            self._open()
        elif not command["on"]:
            self._watch = self._said = None
            self._close()

    def do_phrases(self, command):
        """Whole phrases without the key. Off while the program itself speaks, so that it does not hear its own voice. "Stop" is listened to all the time."""
        self._said, self._keyed = self._recognizer() if command["on"] and self._watch else None, False

    # Sound

    def _finish(self):
        def text(recognizer):
            return json.loads(recognizer.FinalResult())["text"]
        heard = {"listed": " ".join([*self._parts[0], text(self._listy)]).strip(), "free": " ".join([*self._parts[1], text(self._free)]).strip(), "level": self._peak} if self._shown else {"listed": "", "free": "", "level": None}
        self._listy = self._free = self._until = None
        self._close()
        self.tell("heard", heard)

    def listen(self, piece):
        self._heard_at = time.monotonic()
        if self._watch:
            text = json.loads(self._watch.Result())["text"] if self._watch.AcceptWaveform(piece) else json.loads(self._watch.PartialResult())["partial"]
            if STOP[self._language] in text.split():
                self._watch.Reset()
                self.tell("stop")
        if self._said:
            self._keyed = self._keyed or bool(self._listy)
            if self._said.AcceptWaveform(piece):
                text = json.loads(self._said.Result())["text"]
                if text in self._phrases and not self._keyed:
                    self.tell("phrase", text)
                elif text and not self._keyed:
                    logging.info("no command: %s", text)
                self._keyed = False
        if self._listy:
            if not self._shown:
                self._parts = [], []
                self.tell("listening")
            self._shown += 1
            sound = np.frombuffer(piece, np.int16).astype(np.float32)
            level = round(max(SOFTEST, 10 * np.log10(max(1e-12, float((sound ** 2).mean()) / 32768 ** 2))), 1)
            self._peak = max(self._peak, level)
            if self._shown % 2:
                self.tell("level", level)
            for recognizer, parts in zip((self._listy, self._free), self._parts):
                if recognizer.AcceptWaveform(piece):
                    parts.append(json.loads(recognizer.Result())["text"])

    def tick(self):
        now = time.monotonic()
        if self._until and now >= self._until:
            self._finish()
        elif self._microphone and now - self._heard_at > SILENT:
            self._give_up("mic_silent", f"no sound for {SILENT:g} s")

    def run(self):
        while True:
            try:
                kind, content = self.coming.get(timeout=0.05)
            except queue.Empty:
                self.tick()
                continue
            if kind == "command":
                if content is None:
                    return
                try:
                    getattr(self, f"do_{content['cmd']}")(content)
                except FileNotFoundError as error:
                    self.tell("problem", {"code": "voice_files", "details": str(error)})
            elif kind == self._number:
                self.listen(content)
            self.tick()


def main(commands, reports, options):
    logger = logging.getLogger()
    handler = logging.handlers.RotatingFileHandler(options["log"], maxBytes=500_000, backupCount=1, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    voice = Voice(reports, options)

    def read():
        try:
            while True:
                voice.coming.put(("command", commands.recv()))
        except (EOFError, OSError):
            voice.coming.put(("command", None))
    threading.Thread(target=read, daemon=True).start()
    try:
        voice.run()
    except Exception:
        logging.exception("the voice process ends")
        raise
