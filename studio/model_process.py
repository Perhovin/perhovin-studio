"""The process of the models. It gets pictures and angles straight from the process of the arm and answers with the next actions.

Nothing here can move anything. If it hangs, the buffer of the arm runs empty and the arm stops by itself.
"""
import logging
import logging.handlers
import threading
import time
from multiprocessing.connection import Listener

import psutil

WARM = 10             # questions before the first real one: the first ones are slower than all others
PAUSE, PAUSES = 2.5, 4      # s between the questions that tell how long an answer takes, as in a launch, and how many of them

class Models:
    def __init__(self, reports, options):
        self.loaded, self._reports, self._options = {}, reports, options
        self._busy = threading.Lock()              # one question at a time
        self._leads = False                        # an arm is connected
        self._listener = Listener(family="AF_PIPE", authkey=options["key"])
        self.address = self._listener.address

    def serve(self):
        """One arm after another. A connection lasts as long as one launch."""
        while True:
            try:
                pipe = self._listener.accept()
            except Exception as error:             # a wrong key or an arm that is already gone
                logging.warning("connection: %r", error)
                time.sleep(0.1)
                continue
            threading.Thread(target=self._answer, args=(pipe,), daemon=True).start()

    def _answer(self, pipe):
        with pipe:
            self._leads = True
            try:
                while True:
                    model, state, pictures = pipe.recv()
                    try:
                        began = time.perf_counter()
                        with self._busy:
                            actions = self.loaded[model].ask(state, pictures)
                        pipe.send((actions, (time.perf_counter() - began) * 1000))
                    except Exception as error:
                        logging.exception("answer")
                        pipe.send((None, f"{type(error).__name__}: {error}"))
            except (EOFError, OSError):
                self._leads = False

    def _measure(self, id, policy):
        """How long an answer takes with the pauses of a launch. The launch itself is never disturbed."""
        from .policy import delays
        spent = []
        for _ in range(PAUSES):
            time.sleep(PAUSE)
            if self._leads or self.loaded.get(id) is not policy:
                return
            with self._busy:
                spent += policy.measure(1)
        self._reports.send(("measured", {"id": id, **delays(spent)}))

    def load(self, command):
        id = command["id"]
        try:
            from .policy import Policy
            with self._busy:
                policy = Policy(command["folder"], self._options.get("device"))
                policy.measure(self._options.get("warm", WARM))
            self.loaded[id] = policy
            self._reports.send(("loaded", {"id": id, "device": policy.device, "length": policy.length}))
            threading.Thread(target=self._measure, args=(id, policy), daemon=True, name="measure").start()
        except Exception as error:
            logging.exception("model %s", id)
            code = "card_memory" if type(error).__name__ == "OutOfMemoryError" else "model_unfit" if type(error).__name__ == "Unfit" else "model_broken"
            self._reports.send(("failed", {"id": id, "code": code, "details": f"{type(error).__name__}: {error}"}))

    def replay(self, command):
        """The model gets recorded pictures and angles. No arm takes part."""
        from .episodes import CAMERAS, Pictures, open_recording
        from .evidence import RATE, looks, moments, packed_again
        try:
            recording, rows, asked, answers, packed = open_recording(command["folder"]), moments(command["folder"], command["episode"]), looks(command["folder"]), [], []
            state, videos = recording.signals(command["episode"])[1], {camera: recording.video(command["episode"], camera) for camera in CAMERAS}
            opened = {camera: (Pictures(file), start) for camera, (file, start) in videos.items()}
            for row in rows:
                pictures = {camera: video.at(start + row / RATE) for camera, (video, start) in opened.items()}
                with self._busy:
                    answer = self.loaded[command["id"]].ask(state[row], pictures)
                    again = self.loaded[command["id"]].ask(state[row], packed_again(pictures)) if row in asked else None
                answers.append(answer.round(2).tolist())
                packed.append(None if again is None else round(float(abs(again - answer).mean()), 1))
            for video, _ in opened.values():
                video.close()
            self._reports.send(("replayed", {"number": command["number"], "rows": rows, "answers": answers, "packed": packed}))
        except Exception as error:
            logging.exception("replay")
            self._reports.send(("replayed", {"number": command["number"], "details": f"{type(error).__name__}: {error}"}))


def main(commands, reports, options):
    handler = logging.handlers.RotatingFileHandler(options["log"], maxBytes=1_000_000, backupCount=2, encoding="utf-8")
    logging.basicConfig(level=logging.INFO, handlers=[handler], format="%(asctime)s %(levelname)s %(threadName)s %(message)s")
    psutil.Process().nice(psutil.ABOVE_NORMAL_PRIORITY_CLASS)
    models = Models(reports, options)
    threading.Thread(target=models.serve, daemon=True, name="serve").start()
    reports.send(("address", models.address))
    while True:
        try:
            command = commands.recv()
        except (EOFError, OSError):
            return                                 # the program is gone
        getattr(models, command["cmd"])(command)
