"""Intake for raw mesh chunk lines.

Each raw line is checked against the documented shape before it becomes a record:

* exactly six ``|`` separated segments,
* a chunk name matching ``[a-z][a-z0-9_-]{1,15}``,
* a family that normalises (strip + lower case) to one of :data:`KINDS`,
* four integers within their documented range.

A line that fails any check is dropped and counted under a short reason code; it
never reaches a later stage.  Ids are assigned in acceptance order starting at 0.

Work accounting: one unit per raw line examined plus one unit per record filed.
"""

from __future__ import annotations

import re

from . import Meter

KINDS = ("static", "skinned", "terrain", "prop")

# (field, low, high, must_be_even) -- mirrors the documented record shape.
FIELDS = (
    ("tris", 100, 2000000, False),
    ("kbytes", 10, 8000, False),
    ("verts", 100, 9000000, False),
    ("ms", 500, 120000, False),
)

NAME_PATTERN = re.compile(r"[a-z][a-z0-9_-]{1,15}\Z")
NUMBER_PATTERN = re.compile(r"-?[0-9]{1,7}\Z")


def clean_kind(kind):
    """Normalise a family spelling."""
    return kind.strip().lower()


def _bump(reasons, code):
    reasons[code] = reasons.get(code, 0) + 1


def check_line(line):
    """Return ``(record_without_id, "")`` or ``(None, reason_code)``."""
    parts = line.strip().split("|")
    if len(parts) != 6:
        return None, "bad_fields"
    name, kind, t1, t2, t3, t4 = parts
    if not NAME_PATTERN.match(name):
        return None, "bad_name"
    family = clean_kind(kind)
    if family not in KINDS:
        return None, "bad_family"
    values = {}
    for text, (field, low, high, even) in zip((t1, t2, t3, t4), FIELDS):
        if not NUMBER_PATTERN.match(text):
            return None, "bad_number"
        value = int(text)
        if even and value % 2:
            return None, "bad_number"
        if not low <= value <= high:
            return None, "bad_range"
        values[field] = value
    payload = {"chunk": name, "family": family}
    payload.update(values)
    return payload, ""


def parse_lines(lines, meter=None):
    """Split raw lines into records.

    Returns ``(records, reasons)``.  ``reasons`` maps a short code to the number
    of lines dropped for it; ids are assigned in acceptance order starting at 0.
    """
    meter = meter if meter is not None else Meter()
    records = []
    reasons = {}
    for line in lines:
        meter.charge(1)
        payload, code = check_line(line)
        if payload is None:
            _bump(reasons, code)
            continue
        meter.charge(1)
        payload["id"] = len(records)
        records.append(payload)
    return records, reasons
