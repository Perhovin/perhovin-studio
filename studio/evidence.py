"""What the records say about one launch: its pictures, its answers and the arm, next to the episodes the model learned from. It measures, the window concludes."""
import tempfile
from pathlib import Path

import numpy as np

from . import checks
from .episodes import CAMERAS, Pictures, open_recording
from .guides import RATE
from .storage import read_json

AHEAD = RATE           # rows of an answer that are compared, 1 s
EPISODES = 10          # the closest moments of so many episodes are looked at: from one pose people go on in different ways
SAME = 1.0             # °: moments this much farther than the closest one count too. An arm passes many poses twice, on the way there and back
SAMPLE = 300           # moments of the episodes that tell what is usual
EVERY = 100            # rows between two questions in an episode
MODEL, PERSON = 0, 2   # who led the arm in a row of a launch


class Examples:
    """All moments of the episodes of a dataset, with what was done in the next second."""

    def __init__(self, recording):
        action, state, episode = [], [], []
        for number in range(len(recording)):
            a, s = recording.signals(number)
            count = len(a) - AHEAD
            if count > 0:
                action.append(np.lib.stride_tricks.sliding_window_view(a, AHEAD, axis=0)[:count].transpose(0, 2, 1))
                state.append(s[:count])
                episode.append(np.full(count, number))
        self._action, self._state, self._episode = map(np.concatenate, (action, state, episode))
        ends = np.cumsum([0, *map(len, state)])
        self._rows = [slice(int(a), int(b)) for a, b in zip(ends, ends[1:])]

    def near(self, state, answer, without=None):
        """(how far the closest known pose is, how far the answer is from the most similar continuation), both as a mean over the joints."""
        far = np.abs(self._state - state).mean(1)
        if without is not None:
            far = np.where(self._episode == without, np.inf, far)
        closest = np.array([far[rows].min() for rows in self._rows])
        rows = np.concatenate([np.flatnonzero(far[self._rows[number]] <= closest[number] + SAME) + self._rows[number].start for number in np.argsort(closest)[:EPISODES] if np.isfinite(closest[number])])
        ahead = min(AHEAD, len(answer))
        return float(closest.min()), float(np.abs(self._action[rows, :ahead] - answer[:ahead]).mean((1, 2)).min())

    def usual(self):
        """The same two numbers for the episodes themselves, each compared with the others: 99 of 100 moments are not farther. None with a single episode."""
        if len(self._rows) < 2:
            return None
        rows = np.random.default_rng(0).choice(len(self._state), min(SAMPLE, len(self._state)), replace=False)
        found = np.array([self.near(self._state[row], self._action[row], self._episode[row]) for row in rows])
        return [round(float(value), 1) for value in np.percentile(found, 99, axis=0)]


def lag(action, state):
    """How far each joint stays behind its command, 95 of 100 moments are not farther."""
    return np.percentile(np.abs(action - state), 95, axis=0).round(1).tolist()


def leaders(folder):
    """Who led the arm in each row of a launch. None for an episode, there it was always a person."""
    file = Path(folder) / "signals.json"
    who = read_json(file).get("who") if file.exists() else None
    return who and np.array(who)


def row_at(recording, second):
    return int(np.abs(recording.times(0) - second).argmin())


def looks(folder):
    """{row: answer} of every moment when the model looked in the launch."""
    file = Path(folder) / "answers.npz"
    if not file.exists():
        return {}
    recording = open_recording(folder)
    with np.load(file) as saved:
        return {row_at(recording, second): actions for second, actions in zip(saved["second"], saved["actions"])}


def moments(folder, episode):
    """Rows where a model is asked again: where it looked in the launch, and everything that a person corrected. In an episode every hundredth."""
    recording, who = open_recording(folder), leaders(folder)
    if who is None:
        return list(range(0, len(recording.times(episode)) - 1, EVERY))
    led = np.flatnonzero(who == PERSON)
    return sorted({*looks(folder), *(int(row) for row in led[::AHEAD])})


def packed_again(pictures):
    """The same pictures after one more compression of video, as the recorder does it. A launch saw raw pictures, a recording has only compressed ones."""
    from .recording import Film
    found = {}
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        for camera, picture in pictures.items():
            film = Film(Path(folder) / f"{camera}.mp4")
            for _ in range(3):
                film.put(picture)
            film.finish()
            video = Pictures(Path(folder) / f"{camera}.mp4")
            found[camera] = video.at(0.0)
            video.close()
    return found


def launch(content, report):
    """content: folders of the launch and of the dataset the model learned from, and what that dataset shows."""
    folder = Path(content["launch"])
    recording, learned = open_recording(folder), open_recording(content["dataset"])
    action, state = recording.signals(0)
    who = leaders(folder)
    led = np.ones(len(state), bool) if who is None else who == MODEL
    first = {}
    for camera in CAMERAS:
        video = Pictures(recording.video(0, camera)[0])
        first[camera] = video.at(0.0)
        video.close()
    found = {"pictures": None if content["virtual"] else checks.look(first, checks.seen_pictures(content["seen"])), "start": round(float(np.abs(state[0][:5] - content["rest"][:5]).max()), 1)}
    report(0.3)
    known = [learned.signals(number) for number in range(len(learned))]
    found["lag"] = {"now": lag(action[led], state[led]) if led.any() else None, "episodes": lag(*(np.concatenate(both) for both in zip(*known)))}
    examples = Examples(learned)
    found["usual"] = examples.usual()
    report(0.7)
    seen = []
    for row, actions in looks(folder).items():
        pose, answer = examples.near(state[row], actions)
        seen.append({"second": round(row / RATE, 1), "pose": round(pose, 1), "answer": round(answer, 1)})
    return found | {"looks": seen}


def replayed(content, report):
    """Compares new answers with the ones of the launch, with what was recorded and with the episodes. rows: where the model was asked again. packed: how much one more compression changes the answer."""
    recording = open_recording(content["folder"])
    action, state = recording.signals(content["episode"])
    who, found, examples, before = leaders(content["folder"]), [], Examples(open_recording(content["dataset"])), looks(content["folder"])
    for row, answer, packed in zip(content["rows"], content["answers"], content["packed"]):
        answer, led = np.array(answer), action[row:row + AHEAD]
        ahead = min(len(led), len(answer))
        one = {"second": round(row / RATE, 1), "recorded": np.abs(answer[:ahead] - led[:ahead]).mean(0).round(1).tolist(), "person": bool(who is None or (who[row:row + ahead] == PERSON).all())}
        if row in before:
            one["before"], one["packed"] = round(float(np.abs(answer - before[row][:len(answer)]).mean()), 1), packed
        one["pose"], one["answer"] = (round(value, 1) for value in examples.near(state[row], answer))
        found.append(one)
    return {"moments": found, "usual": examples.usual()}
