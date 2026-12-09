"""Request validation and result assembly.

A request is valid only when it is a mapping with exactly the three documented
keys, a known lod name, an integer score floor in ``[0, 1000]`` and a positive
integer limit in ``[1, LIMIT_MAX]`` (``bool`` is rejected even though it is an
``int`` subclass).  Invalid requests are rejected by the caller before any
stat, meter or cache state moves.

Assembly reads the level's pre-ranked table (best score first, chunk name as
the tie break), applies the score floor as a prefix condition and trims to the
limit -- exactly the reference ordering ``(score desc, id asc)`` with the floor
applied before the limit.  Work is charged only on a cache miss: one unit for
the assembly pass plus one unit per emitted hit, so a round of requests costs
roughly ``requests + answers`` and stays flat as the corpus grows.
"""

from __future__ import annotations

from . import Meter
from . import index as index_mod

SCORE_MAX = 1000
SCORE_MIN = 0
LIMIT_MAX = 50

_KEYS = ("lod", "min_score", "limit")


def validate(spec):
    """Return ``(ok, reason)`` for a request."""
    if not isinstance(spec, dict):
        return False, "bad_spec"
    if set(spec.keys()) != set(_KEYS):
        return False, "bad_keys"
    name = spec["lod"]
    floor = spec["min_score"]
    limit = spec["limit"]
    if not isinstance(name, str) or name not in index_mod.LEVEL_BY_NAME:
        return False, "bad_lod"
    if isinstance(floor, bool) or not isinstance(floor, int):
        return False, "bad_score"
    if not SCORE_MIN <= floor <= SCORE_MAX:
        return False, "bad_score"
    if isinstance(limit, bool) or not isinstance(limit, int):
        return False, "bad_limit"
    if not 1 <= limit <= LIMIT_MAX:
        return False, "bad_limit"
    return True, ""


def _hit(row, name):
    chunk, score, kbytes = row
    return {
        "id": chunk,
        "lod": name,
        "score": score,
        "kbytes": kbytes,
    }


def run(index, cache, spec, meter=None):
    """Assemble the hits for one valid request; returns a list of hit dicts."""
    meter = meter if meter is not None else Meter()
    name = spec["lod"]
    floor = spec["min_score"]
    limit = spec["limit"]

    cached = cache.get(spec)
    if cached is not None:
        return cached

    table = index["tables"][name]
    hits = []
    meter.charge(1)
    for row in table:
        _chunk, score, _kbytes = row
        if score < floor:
            # The table is ranked by descending score: every later row fails.
            break
        if len(hits) >= limit:
            break
        meter.charge(1)
        hits.append(_hit(row, name))

    cache.put(spec, hits)
    return hits
