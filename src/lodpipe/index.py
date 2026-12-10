"""Fit estimates, level-of-detail eligibility and postings.

A record may serve a lod only when its triangle count, payload and decode budget
all fit inside that lod's budget.  Postings hold, per lod, only eligible records
presorted best first, so a request can walk a short list and stop as soon as the
score floor is crossed.

The score is a percentage of the lod budget that reaches the output, clamped to
``[0, SCORE_MAX]``.

Serialisation writes a compact, compressed binary payload built from the records
alone; the postings are derived data and are rebuilt exactly on load.  It carries
no clock reading, so the same index always writes the same bytes.

One unit is charged per raw line and per accepted record at intake; deriving the
postings is bookkeeping over records already paid for and is not charged again.
"""

from __future__ import annotations

import zlib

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

_MAGIC = b"LSP2"
_FAMILY_CODES = {name: code for code, name in enumerate(("static", "skinned", "terrain", "prop"))}
_FAMILY_NAMES = ("static", "skinned", "terrain", "prop")
_FAMILY_ESCAPE = 0xFF
_RECORD_KEYS = ("tris", "kbytes", "verts", "ms")


def score_of(record, level):
    """Predicted score for one record at one lod, as a clamped percentage."""
    tri_use = record["tris"] * 1000 // level["tris"]
    byte_use = record["kbytes"] * 1000 // level["kbytes"]
    value = 350 + (tri_use + byte_use) // 3
    if value < 0:
        return 0
    if value > SCORE_MAX:
        return SCORE_MAX
    return value


def feeds(record, level):
    """True when this record fits the lod's triangle, payload and time budget."""
    return (
        record["tris"] <= level["tris"]
        and record["kbytes"] <= level["kbytes"]
        and record["ms"] <= level["ms"]
    )


def _structure(records):
    postings = {}
    indexed = 0
    for level in LEVELS:
        rows = [record for record in records if feeds(record, level)]
        rows.sort(key=lambda record: (-score_of(record, level), record["chunk"]))
        postings[level["name"]] = rows
        indexed += len(rows)
    return {
        "records": list(records),
        "levels": [dict(level) for level in LEVELS],
        "postings": postings,
        "indexed": indexed,
    }


def build(records, meter=None):
    """File records into the lod postings they can serve."""
    return _structure(records)


def _varint(value):
    out = bytearray()
    while True:
        chunk = value & 0x7F
        value >>= 7
        if value:
            out.append(chunk | 0x80)
        else:
            out.append(chunk)
            return bytes(out)


def _read_varint(body, position):
    value = 0
    shift = 0
    while True:
        byte = body[position]
        position += 1
        value |= (byte & 0x7F) << shift
        if not byte & 0x80:
            return value, position
        shift += 7


def _write_text(body, text):
    raw = str(text).encode("utf-8")
    body += _varint(len(raw))
    body += raw


def _read_text(body, position):
    length, position = _read_varint(body, position)
    return body[position : position + length].decode("utf-8"), position + length


def _write_family(body, family):
    code = _FAMILY_CODES.get(family)
    if code is None:
        body.append(_FAMILY_ESCAPE)
        _write_text(body, family)
    else:
        body.append(code)


def _read_family(body, position):
    code = body[position]
    position += 1
    if code == _FAMILY_ESCAPE:
        return _read_text(body, position)
    return _FAMILY_NAMES[code], position


def serialize(index):
    """Write the index out as deterministic bytes."""
    body = bytearray()
    records = index["records"]
    body += _varint(len(records))
    for record in records:
        body += _varint(int(record["id"]))
        _write_text(body, record["chunk"])
        _write_family(body, record["family"])
        for key in _RECORD_KEYS:
            body += _varint(int(record[key]))
    return _MAGIC + zlib.compress(bytes(body), 9)


def deserialize(data):
    """Rebuild an index from :func:`serialize` output."""
    if not data.startswith(_MAGIC):
        raise ValueError("unknown index payload")
    body = zlib.decompress(data[len(_MAGIC) :])
    count, position = _read_varint(body, 0)
    records = []
    for _ in range(count):
        record_id, position = _read_varint(body, position)
        chunk, position = _read_text(body, position)
        family, position = _read_family(body, position)
        record = {"id": record_id, "chunk": chunk, "family": family}
        for key in _RECORD_KEYS:
            record[key], position = _read_varint(body, position)
        records.append(record)
    if position != len(body):
        raise ValueError("trailing bytes in index payload")
    return _structure(records)
