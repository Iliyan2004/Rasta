"""Compact stand-ins for big Python containers: the road network has to fit in an iPhone's memory."""
import numpy as np


class Groups:
    """groups.get(key) -> list of the members of that key (roads leaving a junction, turns out of a road)."""
    def __init__(self, keys, n):
        keys = np.asarray(keys)
        self.member = np.argsort(keys, kind="stable").astype(np.int32)
        self.start = np.searchsorted(keys[self.member], np.arange(n + 1)).astype(np.int32)

    def get(self, k, default=()): return self.member[self.start[k]:self.start[k + 1]].tolist()
