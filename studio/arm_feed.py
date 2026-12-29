"""The newest picture of a camera and how often it changes."""
from collections import deque

import numpy as np


class Feed:
    """The newest picture of one camera. A repeated picture does not count as new."""

    def __init__(self):
        self.picture, self.number, self.at = None, 0, None
        self._small, self._times, self._since = None, deque(maxlen=90), None

    def put(self, picture, now):
        small = picture[::8, ::8]
        if self._small is not None and np.array_equal(small, self._small):
            return False
        self._small, self.picture = small.copy(), picture
        self.number, self.at = self.number + 1, now
        self._times.append(now)
        if self._since is None:
            self._since = now
        return True

    def restart(self):
        """The camera was opened anew."""
        self._times.clear()
        self._since = None

    def rate(self, now, seconds=2.0):
        """New pictures per second. None in the first second, when it is too early to tell."""
        since = self._since
        if since is None or now - since < 1:
            return None
        return sum(now - t < seconds for t in list(self._times)) / min(seconds, now - since)
