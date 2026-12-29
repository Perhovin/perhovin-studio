"""Reads recorded episodes: a LeRobot v3.0 dataset or one take of this program. Nothing is changed."""
from pathlib import Path

import numpy as np

from .storage import read_json

CAMERAS = ("front", "gripper")


class Episodes:
    def __init__(self, folder):
        import pyarrow.parquet as parquet
        self.folder = Path(folder)
        wanted = ["episode_index", "length", "dataset_from_index", "data/chunk_index", "data/file_index"] + [
            f"videos/observation.images.{camera}/{name}" for camera in CAMERAS for name in ("chunk_index", "file_index", "from_timestamp")]
        rows = [row for file in sorted(self.folder.glob("meta/episodes/chunk-*/*.parquet")) for row in parquet.read_table(file, columns=wanted).to_pylist()]
        self.rows = sorted(rows, key=lambda row: row["episode_index"])
        tables = [parquet.read_table(file, columns=["episode_index", "timestamp", "action", "observation.state"]) for file in sorted(self.folder.glob("data/chunk-*/*.parquet"))]
        self._episode = np.concatenate([t["episode_index"].to_numpy() for t in tables])
        self._times = np.concatenate([t["timestamp"].to_numpy() for t in tables])
        self._action, self._state = (np.concatenate([np.stack(t[name].to_numpy()) for t in tables]).astype(float) for name in ("action", "observation.state"))

    def __len__(self):
        return len(self.rows)

    def signals(self, episode):
        """Commands and measured angles of one episode, 30 rows per second."""
        rows = self._episode == episode
        return self._action[rows], self._state[rows]

    def times(self, episode):
        return self._times[self._episode == episode].astype(float)

    def video(self, episode, camera):
        """The file and the second in it where the episode starts."""
        row, key = self.rows[episode], f"videos/observation.images.{camera}"
        file = self.folder / f"videos/observation.images.{camera}/chunk-{row[f'{key}/chunk_index']:03d}/file-{row[f'{key}/file_index']:03d}.mp4"
        return file, row[f"{key}/from_timestamp"]


class Take:
    """One episode recorded by this program: a video of each camera and signals.json."""

    def __init__(self, folder):
        self.folder, signals = Path(folder), read_json(Path(folder) / "signals.json")
        self._times = np.array(signals["time"], float)
        self._action, self._state = (np.array(signals[name], float) for name in ("action", "state"))

    def __len__(self):
        return 1

    def signals(self, episode):
        return self._action, self._state

    def times(self, episode):
        return self._times

    def video(self, episode, camera):
        return self.folder / f"{camera}.mp4", 0.0


def open_recording(folder):
    """folder: the one of a record, like datasets/1.0 or takes/2026-12-28-1."""
    return Take(folder) if (Path(folder) / "signals.json").exists() else Episodes(Path(folder) / "lerobot")


class Pictures:
    """Pictures of one video file by time. Reads forward, jumps only when it has to."""

    def __init__(self, file):
        import av
        self._file = av.open(str(file))
        self._stream = self._file.streams.video[0]
        self._frames, self._time, self._picture = None, -1.0, None

    def at(self, second):
        half = 0.5 / 30
        if self._frames is None or second < self._time - half or second > self._time + 1.0:
            self._file.seek(int(max(second, 0) / self._stream.time_base), stream=self._stream)
            self._frames, self._time = self._file.decode(self._stream), -1.0
        while self._time < second - half:
            frame = next(self._frames, None)
            if frame is None:
                break
            self._time = float(frame.time)
            if self._time >= second - half:
                self._picture = frame.to_ndarray(format="rgb24")
        return self._picture

    def close(self):
        self._file.close()
