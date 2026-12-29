"""A model leads the arm. The buffer of its actions, looking at the cameras in time, and the person who takes over with the leader.

Like every guide it only names the next goal. The safety module decides how much of it the arm gets.
"""
import math
import threading
from collections import deque
from multiprocessing.connection import Client

import numpy as np

from .guides import KNOWN, NEAR, RATE, Halt, far
from .safety import ARM_SILENT, JOINTS, clamp

FIRST_ANSWER = 2.0    # s: the arm waits this long in its pose for the first answer, also after a correction
RESERVE = 1.5         # times the slowest recent answer: so early the model is asked again
LATE = 0.3            # s: the arm holds its pose this long when the buffer is empty, then it stops
GRIP = 15.0           # %: the gripper of the leader must be this close, otherwise a held thing would fall at the take-over
BEYOND = 0.5          # ° or %: a model that asks for more than this outside the limits is counted
MODEL, MEET, YOU = range(3)
WHO = ("model", "meet", "you")


class Brain(threading.Thread):
    """The way to the process of the model. The loop of the arm never waits for it."""

    def __init__(self, address, key, model):
        super().__init__(daemon=True, name="brain")
        self._pipe, self._model = Client(address, family="AF_PIPE", authkey=key), model
        self._wake, self._question, self._answer, self.error, self._over = threading.Event(), None, None, None, False
        self.start()

    def ask(self, at, state, pictures):
        self._question = at, state, pictures
        self._wake.set()

    def answer(self):
        """(moment of the question, actions, ms) or None. Each one is given once."""
        found, self._answer = self._answer, None
        return found

    def run(self):
        try:
            while self._wake.wait() and not self._over:
                self._wake.clear()
                at, state, pictures = self._question
                self._pipe.send((self._model, state, pictures))
                actions, spent = self._pipe.recv()
                if actions is None:
                    raise RuntimeError(spent)
                if actions.ndim != 2 or actions.shape[1] != len(JOINTS) or not np.isfinite(actions).all():
                    raise ValueError(f"answer of shape {actions.shape} or not numbers")
                self._answer = at, actions, spent
        except Exception as error:
            self.error = f"{type(error).__name__}: {error}"
        finally:
            self._pipe.close()

    def close(self):
        self._over = True
        self._wake.set()


class Drive:
    source = "model"

    def __init__(self, brain, see, start, leader, safety, full_speed, rate=1.0, every=100, longest=30.0, model="", key=None, trial=None, slowest=0.0):
        """see() gives the measured angles and the newest pictures. rate: 0.5 is half as fast as the recordings. every: actions before the model looks again. slowest: ms, measured before the launch."""
        self.brain, self._see, self._leader, self._safety, self._slowest = brain, see, leader, safety, slowest
        self.rate, self.every, self.longest, self.model, self.key, self.trial = rate, every, longest, model, key, trial
        self._full, self.speed = full_speed, full_speed * rate
        self.mode, self.hold, self.started, self.second, self.why = MODEL, list(start), None, 0.0, "you"
        self._actions, self._from, self._asked_at, self._apart = None, 0.0, None, None
        self.left, self.late, self.corrections, self.beyond = 0, 0, 0, {}
        self.spent, self.answers = deque(maxlen=2000), []     # ms of the answers; (second, ms, actions) for the record

    def goal(self, now, position):
        self.started = now if self.started is None else self.started
        self.second = now - self.started
        if self.second >= self.longest:
            self.why = "longest"
            return None
        self.hold = self._model_goal(now) if self.mode == MODEL else self._leader_goal(now)
        return self.hold

    # The model

    def _ahead(self):
        """Actions that pass while the model thinks. Answers differ, so there is a reserve: a card that has rested for some seconds is ten times slower."""
        slowest = max(self._slowest, *[*self.spent][-30:]) / 1000
        return (math.ceil(slowest * RESERVE * RATE) + 2) * self.rate

    def _ask(self, now):
        self._asked_at = now
        self.brain.ask(now, *self._see())

    def _model_goal(self, now):
        if self.brain.error:
            raise Halt("model_failed")
        if answer := self.brain.answer():
            at, actions, spent = answer
            if at == self._asked_at:                  # an answer from before a correction is of no use
                self._actions, self._from, self._asked_at = actions, at, None
                self.spent.append(spent)
                self.answers.append((at - self.started, spent, actions))
        if self._actions is None:
            if self._asked_at is None:
                self._ask(now)
            elif now - self._asked_at > FIRST_ANSWER:
                raise Halt("model_late")
            self.left = 0
            return self.hold
        last = len(self._actions) - 1
        place = (now - self._from) * RATE * self.rate
        if self._asked_at is None and place >= min(self.every, last) - self._ahead():
            self._ask(now)
        self.left = max(0, last - int(place))
        if place > last:
            self.late += 1
            if (place - last) / RATE / self.rate > LATE:
                raise Halt("model_late")
            place = last
        row = int(place)
        now_row, next_row = self._actions[row], self._actions[min(row + 1, last)]
        goal = [float(v) for v in now_row + (next_row - now_row) * (place - row)]
        for i, (v, (low, high)) in enumerate(zip(goal, self._safety.allowed)):
            if v < low - BEYOND or v > high + BEYOND:
                times, most = self.beyond.get(JOINTS[i], (0, 0.0))
                self.beyond[JOINTS[i]] = times + 1, v if abs(v) > abs(most) else most
        return goal

    # The person

    def take_over(self):
        """The arm holds its pose until the leader has the same one. So nothing jumps and nothing falls."""
        self.mode, self._actions, self._asked_at, self.left = MEET, None, None, 0

    def give_back(self):
        self.mode, self.speed, self._apart = MODEL, self._full * self.rate, None

    def _leader_goal(self, now):
        leader = self._leader
        silent = leader.position is None or now - leader.read_at > ARM_SILENT
        if silent and self.mode == YOU:
            raise Halt("leader_silent")
        if silent:
            self._apart = None
            return self.hold
        goal = [clamp(v, low, high) for v, (low, high) in zip(leader.position, self._safety.allowed)]
        if self.mode == YOU:
            return goal
        self._apart = [q - h for q, h in zip(goal, self.hold)]
        if far(goal, self.hold)[0] < NEAR and abs(self._apart[5]) < GRIP:
            self.mode, self.speed, self._apart, self.corrections = YOU, self._full, None, self.corrections + 1
            return goal
        return self.hold

    # Reports

    def state(self):
        from .policy import delays
        return {"who": WHO[self.mode], "second": round(self.second, 1), "longest": self.longest, "left": self.left, "every": self.every, "late": self.late, "corrections": self.corrections, "rate": self.rate,
                "answers": delays(self.spent) if self.spent else None, "apart": self._apart and [round(v, 1) for v in self._apart]}

    def facts(self):
        from .policy import delays
        return {"answers": delays(self.spent) if self.spent else None, "late": self.late, "corrections": self.corrections, "beyond": {joint: [times, round(most, 1)] for joint, (times, most) in self.beyond.items()}}

    # In a trial nobody is told which model leads, before the attempt is marked.

    def began(self):
        return ("attempt_started", {"record": self.trial["id"], "number": self.trial["number"] + 1}) if self.trial else ("model_started", {"model": self.model, "percent": round(self.rate * 100), "every": self.every})

    def ended(self):
        if self.trial:
            return "attempt_finished", {"record": self.trial["id"], "number": self.trial["number"] + 1, "seconds": round(self.second)}
        return "model_finished", {"model": self.model, "seconds": round(self.second), "corrections": self.corrections, "key": self.key if self.second >= KNOWN else None}
