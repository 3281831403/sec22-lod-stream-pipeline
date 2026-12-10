"""Bounded store for assembled request results.

An entry is keyed by the lod, the score floor and the limit: the three inputs
that decide a result list.  A stored list is handed back exactly as stored (a
shallow copy, so callers cannot trim the resident copy in place).

When the store is full the oldest resident is dropped, so a burst of distinct
requests cannot grow it without bound.  Eviction is deterministic and never
changes what a request is answered with: a miss simply recomputes the list.
"""

from __future__ import annotations

class Cache:
    """A small key/value store with a bounded resident count."""

    def __init__(self, capacity=8):
        self.capacity = max(0, int(capacity))
        self._data = {}
        self.hits = 0
        self.misses = 0

    @staticmethod
    def key_of(spec):
        return (spec.get("lod"), spec.get("min_score"), spec.get("limit"))

    def get(self, spec):
        key = self.key_of(spec)
        if key in self._data:
            self.hits += 1
            return list(self._data[key])
        self.misses += 1
        return None

    def put(self, spec, value):
        if self.capacity <= 0:
            return
        key = self.key_of(spec)
        if key not in self._data:
            while len(self._data) >= self.capacity:
                self._data.pop(next(iter(self._data)))
        self._data[key] = list(value)

    def stats(self):
        return {"hits": self.hits, "misses": self.misses, "size": len(self._data)}

    def keys(self):
        return sorted(self._data, key=repr)
