"""Fit estimates, level budgets and ranked LOD tables.

Every accepted record is placed into the lod levels it can actually feed
(its triangle, payload and decode-budget measurements are within the level
table).  Each level keeps its placements already ranked best-first with the
same ordering the reference planner uses: descending score, then chunk name
ascending.  A request therefore walks only the short ranked prefix it needs
instead of scanning the whole record table.

The persisted structure is the compact ranked table itself: ``serialize``
writes deterministic compact JSON (no clock, no randomness, fixed key order)
and ``deserialize`` rebuilds an index that answers queries identically, so
serialise -> deserialize -> serialise yields byte-identical output.

One abstract unit is charged per accepted record during the filing pass.
"""

from __future__ import annotations

import json

from . import Meter

LEVELS = (
    {"name": "lod0", "tris": 2000000, "kbytes": 8000, "ms": 4000},
    {"name": "lod1", "tris": 500000, "kbytes": 2000, "ms": 2000},
    {"name": "lod2", "tris": 120000, "kbytes": 500, "ms": 1000},
    {"name": "lod3", "tris": 30000, "kbytes": 120, "ms": 500},
)

LEVEL_BY_NAME = {level["name"]: level for level in LEVELS}
LEVEL_NAMES = tuple(level["name"] for level in LEVELS)

SCORE_MAX = 1000
SCORE_MIN = 0
SCORE_BASE = 350

_MAGIC = "LSP2"


def score_of(record, level):
    """Ground-truth fit score for one record at one lod.

    Budget utilisation is measured in thousandths with floor division; the
    raw estimate is clamped into ``[0, 1000]``.  Returns an ``int``.
    """
    tri_use = record["tris"] * 1000 // level["tris"]
    byte_use = record["kbytes"] * 1000 // level["kbytes"]
    score = SCORE_BASE + (tri_use + byte_use) // 3
    if score < SCORE_MIN:
        return SCORE_MIN
    if score > SCORE_MAX:
        return SCORE_MAX
    return score


def feeds(record, level):
    """True when this record can serve the lod at all.

    Vertex count is an intake validity bound but not a level feed constraint.
    """
    return (
        record["tris"] <= level["tris"]
        and record["kbytes"] <= level["kbytes"]
        and record["ms"] <= level["ms"]
    )


def _ranked_placements(records, level):
    """Return ``(posting_ids, table_rows)`` ranked by score then chunk name."""
    placed = []
    for record in records:
        if feeds(record, level):
            placed.append(
                (score_of(record, level), record["chunk"], record["id"], record["kbytes"])
            )
    placed.sort(key=lambda item: (-item[0], item[1]))
    posting_ids = [item[2] for item in placed]
    table_rows = [[item[1], item[0], item[3]] for item in placed]
    return posting_ids, table_rows


def _structure(records, postings, tables):
    return {
        "records": list(records),
        "levels": [dict(level) for level in LEVELS],
        "postings": postings,
        "tables": tables,
        "indexed": sum(len(ids) for ids in postings.values()),
    }


def build(records, meter=None):
    """File every record into the levels it feeds and rank the tables."""
    meter = meter if meter is not None else Meter()
    postings = {name: [] for name in LEVEL_NAMES}
    tables = {}
    for _record in records:
        meter.charge(1)
    for level in LEVELS:
        ids, rows = _ranked_placements(records, level)
        postings[level["name"]] = ids
        tables[level["name"]] = rows
    return _structure(records, postings, tables)


def serialize(index):
    """Write the compact ranked structure out as deterministic bytes."""
    payload = {"magic": _MAGIC, "tables": index["tables"]}
    return json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def deserialize(data):
    """Rebuild a query-ready index from :func:`serialize` output."""
    payload = json.loads(data.decode("utf-8"))
    if payload.get("magic") != _MAGIC:
        raise ValueError("unknown index payload")
    raw_tables = payload.get("tables", {})
    tables = {}
    postings = {name: [] for name in LEVEL_NAMES}
    for name in LEVEL_NAMES:
        rows = [[row[0], int(row[1]), int(row[2])] for row in raw_tables.get(name, [])]
        tables[name] = rows
        postings[name] = list(range(len(rows)))
    return _structure([], postings, tables)
