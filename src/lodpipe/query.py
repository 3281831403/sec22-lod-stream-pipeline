"""Request validation and result assembly.

Validation is strict: a request must be a dict carrying exactly ``lod``,
``min_score`` and ``limit``; the lod must be a known name, the floor an integer
inside the score range and the limit an integer inside the supported range.  A
request that fails is refused without touching the store, the counters or the
payload.

Assembly walks the presorted postings of the requested lod, skips records that
cannot serve it (they are not in the posting at all), stops at the first record
below the floor and trims to the limit.  Results are ordered best first, ties
broken by chunk name.  A cached list costs nothing and is returned as a copy.

One unit is charged per request answered from the postings plus one per emitted
hit; a cache hit is free.
"""

from __future__ import annotations

from . import Meter
from . import index as index_mod

SCORE_MAX = 1000
LIMIT_MAX = 50

_FIELDS = ("lod", "min_score", "limit")


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def validate(spec):
    """Return ``(ok, reason)`` for a request."""
    if not isinstance(spec, dict):
        return False, "bad_spec"
    if set(spec) != set(_FIELDS):
        return False, "bad_keys"
    name = spec["lod"]
    floor = spec["min_score"]
    limit = spec["limit"]
    if not isinstance(name, str) or name not in index_mod.LEVEL_BY_NAME:
        return False, "bad_lod"
    if not _is_int(floor) or not 0 <= floor <= SCORE_MAX:
        return False, "bad_floor"
    if not _is_int(limit) or not 1 <= limit <= LIMIT_MAX:
        return False, "bad_limit"
    return True, ""


def _hit(record, name, score):
    return {
        "id": record["chunk"],
        "lod": name,
        "score": int(score),
        "kbytes": record["kbytes"],
    }


def run(index, cache, spec, meter=None):
    """Assemble the hits for a request."""
    meter = meter if meter is not None else Meter()
    name = spec["lod"]
    limit = spec["limit"]
    floor = spec["min_score"]
    level = index_mod.LEVEL_BY_NAME[name]

    stored = cache.get(spec)
    if stored is not None:
        return stored

    hits = []
    for record in index["postings"].get(name, ()):
        score = index_mod.score_of(record, level)
        if score < floor:
            break
        hits.append(_hit(record, name, score))
        if len(hits) >= limit:
            break
    meter.charge(1 + len(hits))
    cache.put(spec, hits)
    return hits
