"""Records one episode: a video of each camera and signals.json. It works in the process of the arm, which owns the cameras.

LeRobot's own writer is not used here: it takes 700 MB of memory and drops pictures silently when the computer is busy.
"""
import queue
import threading
from pathlib import Path

import av
import cv2
import numpy as np

from .episodes import CAMERAS, Pictures
from .examine import find, look
from .guides import RATE
from .safety import JOINTS
from .storage import file_hash, read_json, write_json

WAITING = 90                                    # pictures that may wait for the encoder: three seconds
CODEC = {"crf": "30", "g": "2"}                 # with h264 the window can play it


class Film(threading.Thread):
    """Writes the video of one camera: one picture for every row of signals, so both always have the same length."""

    def __init__(self, file):
        super().__init__(daemon=True, name=f"film {file.stem}")
        self.error, self.lost, self._file, self._waiting = None, 0, file, queue.Queue()
        self.start()

    def put(self, picture):
        if self._waiting.qsize() >= WAITING:
            picture, self.lost = None, self.lost + 1        # the encoder repeats the last picture instead
        self._waiting.put((picture,))

    def run(self):
        try:
            with av.open(str(self._file), "w") as out:
                stream, last = out.add_stream("libx264", rate=RATE, options=CODEC), None
                stream.pix_fmt = "yuv420p"
                while item := self._waiting.get():
                    if last is None:
                        stream.height, stream.width = item[0].shape[:2]
                    last = last if item[0] is None else item[0]
                    out.mux(stream.encode(av.VideoFrame.from_ndarray(last, format="rgb24")))
                out.mux(stream.encode())
        except Exception as error:
            self.error = error

    def finish(self):
        self._waiting.put(None)
        self.join()


class Recorder:
    def __init__(self, folder, info, longest, now, source="leader", seen=None):
        """folder: a new one, it becomes a record when info.json is in it. info: what the program already knows about the episode. source: who has to lead the arm meanwhile. seen: the object to look for in the pictures, see examine.find()."""
        self.source, self.guide, self.corrected = source, None, None       # the model that leads, and what is known about an episode made of a correction
        self.answers, self.about, self.seen = None, {}, seen
        self.folder, self.info, self.longest, self.started = Path(folder), info, longest, now
        self.folder.mkdir(parents=True)
        self.films = {camera: Film(self.folder / f"{camera}.mp4") for camera in CAMERAS}
        self.rows, self.first, self.ended, self.why, self.old = {name: [] for name in ("time", "action", "state", "leader", *CAMERAS)}, None, None, {}, 0

    def add(self, now, action, state, leader, fresh, pictures, who=None):
        """One row, 30 times per second. action: what was sent to the motors. fresh: the angles were read in this cycle. pictures: {camera: (number, picture)}. who: 0 the model, 1 nobody, 2 a person."""
        self.first = pictures["front"][1] if self.first is None else self.first
        self.rows["time"].append(now - self.started)
        if who is not None:
            self.rows.setdefault("who", []).append(who)
        for name, values in (("action", action), ("state", state), ("leader", leader if leader or self.source == "leader" else state)):
            self.rows[name].append(self.rows[name][-1] if values is None else [round(float(value), 3) for value in values])      # the cable was just pulled out
        self.old += not fresh
        for camera, (number, picture) in pictures.items():
            self.rows[camera].append(number)
            self.films[camera].put(picture)

    @property
    def error(self):
        return next((film.error for film in self.films.values() if film.error), None)

    def finish(self):
        """Takes about a second, so it does not run in the loop of the arm. Returns False when nothing was recorded."""
        for film in self.films.values():
            film.finish()
        if self.error:
            raise self.error
        if len(self.rows["time"]) < 2:
            return False
        if self.answers:
            np.savez(self.folder / "answers.npz", second=np.array([one[0] for one in self.answers]), ms=np.array([one[1] for one in self.answers]), actions=np.stack([one[2] for one in self.answers]))
        write_record(self.folder, self.info, self.rows, self.first, {"old": self.old, "lost": {camera: film.lost for camera, film in self.films.items()}, "ended": self.ended, "why": self.why} | self.about, self.seen)
        return True


def write_record(folder, info, rows, first, about, seen=None):
    """Everything besides the videos. info.json comes last: with it the folder is whole."""
    times = np.array(rows["time"])
    gaps, runs = np.diff(times), {}
    for camera in CAMERAS:
        changed = np.flatnonzero(np.diff([-1, *rows[camera], 10 ** 9]))
        runs[camera] = int(np.diff(changed).max()) - 1
    facts = look(np.array(rows["action"]), np.array(rows["state"]), times) | {
        "gap": round(float(gaps.max()) * 1000), "missed": int(np.maximum(0, np.round(gaps * RATE) - 1).sum()), "same": runs, "cap": find(first, seen)} | about
    cv2.imwrite(str(folder / "first.jpg"), cv2.cvtColor(cv2.resize(first, (320, 240), interpolation=cv2.INTER_AREA), cv2.COLOR_RGB2BGR))
    signals = {"fps": RATE, "joints": JOINTS, "units": ["degrees"] * 5 + ["percent"], "time": [round(float(t), 4) for t in times],
               **{name: rows[name] for name in ("action", "state", "leader", "who") if name in rows}, "pictures": {camera: rows[camera] for camera in CAMERAS}}
    write_json(folder / "signals.json", signals, None)
    files = {file.name: {"bytes": file.stat().st_size, "sha256": file_hash(file)} for file in sorted(folder.iterdir())}
    write_json(folder / "info.json", info | {"facts": facts, "kept": False, "files": files})


def corrections(who, shortest=RATE):
    """[first row, row after the last] of every part that a person has led. The first row is even: there a picture of the video stands on its own, see CODEC."""
    marks = np.flatnonzero(np.diff([0, *(np.array(who) == 2).astype(int), 0]))
    found = [(int(a) + int(a) % 2, int(b)) for a, b in zip(marks[::2], marks[1::2])]
    return [(a, b) for a, b in found if b - a >= shortest]


def cut(source, target, first, last, info, seen=None):
    """The rows from first to last of a record become an episode of their own. The pictures are copied, not packed once more."""
    source, target, videos = Path(source), Path(target), {}
    target.mkdir(parents=True)
    for camera in CAMERAS:
        videos[camera] = count = 0
        with av.open(str(source / f"{camera}.mp4")) as old, av.open(str(target / f"{camera}.mp4"), "w") as new:
            stream = old.streams.video[0]
            copy, begin = new.add_stream_from_template(stream), None
            for packet in old.demux(stream):
                if packet.pts is None or not first <= round(float(packet.pts * packet.time_base) * RATE) < last:
                    continue
                if begin is None:
                    if not packet.is_keyframe:
                        raise OSError(f"picture {first} of {camera} does not stand on its own")
                    begin = packet.pts
                packet.pts, packet.dts, packet.stream, count = packet.pts - begin, packet.dts - begin, copy, count + 1
                new.mux(packet)
        videos[camera] = count
    if set(videos.values()) != {last - first}:
        raise OSError(f"{last - first} pictures were expected: {videos}")
    signals = read_json(source / "signals.json")
    rows = {name: signals[name][first:last] for name in ("action", "state", "leader")} | {camera: signals["pictures"][camera][first:last] for camera in CAMERAS}
    rows["time"] = [t - signals["time"][first] for t in signals["time"][first:last]]
    picture = Pictures(target / "front.mp4")
    try:
        start = picture.at(0.0)
    finally:
        picture.close()
    write_record(target, info, rows, start, {"old": 0, "lost": dict.fromkeys(CAMERAS, 0), "ended": "you", "why": {}}, seen)
