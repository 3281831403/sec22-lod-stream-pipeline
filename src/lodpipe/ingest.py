"""Intake for raw mesh chunk lines.

A line is accepted only when it satisfies the same contract the independent
reference reader uses: exactly six ``|``-separated segments, a chunk name of
the form ``[a-z][a-z0-9_-]{1,15}``, a known grid family (case-insensitive),
and four integer measurements inside their documented ranges.  Anything else
is counted once under a stable rejection code and never reaches the index.

Work is accounted in abstract units: one unit per raw line touched and one
unit per accepted record filed by :mod:`lodpipe.index`.
"""

from __future__ import annotations

import re

from . import Meter

KINDS = ("static", "skinned", "terrain", "prop")
KINDS_SET = frozenset(KINDS)

# (field, low, high, parity-must-be-even) -- the bounds are part of the
# intake contract and mirror the measurement harness field table.
FIELD_SPECS = (
    ("tris", 100, 2_000_000, False),
    ("kbytes", 10, 8_000, False),
    ("verts", 100, 9_000_000, False),
    ("ms", 500, 120_000, False),
)

NAME_PATTERN = re.compile(r"[a-z][a-z0-9_-]{1,15}\Z")
NUMBER_PATTERN = re.compile(r"-?[0-9]{1,7}\Z")

REASON_BAD_FIELDS = "bad_fields"
REASON_BAD_NAME = "bad_name"
REASON_BAD_FAMILY = "bad_family"
REASON_BAD_NUMBER = "bad_number"


def clean_kind(kind):
    """Normalise a family spelling: strip surrounding whitespace and lower."""
    return kind.strip().lower()


def _bump(reasons, code):
    reasons[code] = reasons.get(code, 0) + 1


def check_line(line):
    """Validate one raw line.

    Returns ``(record, "")`` when the line is well formed (the record carries
    no ``id`` yet) or ``(None, reason_code)`` when it must be dropped.
    """
    text = line.strip()
    parts = text.split("|")
    if len(parts) != 6:
        return None, REASON_BAD_FIELDS

    name, kind_text, raw_tris, raw_kbytes, raw_verts, raw_ms = parts

    if not NAME_PATTERN.match(name):
        return None, REASON_BAD_NAME

    family = clean_kind(kind_text)
    if family not in KINDS_SET:
        return None, REASON_BAD_FAMILY

    values = {}
    for (field, low, high, must_be_even), raw in zip(
        FIELD_SPECS, (raw_tris, raw_kbytes, raw_verts, raw_ms)
    ):
        if not NUMBER_PATTERN.match(raw):
            return None, REASON_BAD_NUMBER
        value = int(raw)
        if must_be_even and value % 2:
            return None, REASON_BAD_NUMBER
        if not low <= value <= high:
            return None, "%s_range" % field
        values[field] = value

    record = {"chunk": name, "family": family}
    record.update(values)
    return record, ""


def parse_lines(lines, meter=None):
    """Split and validate raw lines into records.

    Returns ``(records, reasons)``.  ``reasons`` maps a short code to the
    number of lines dropped for it; accepted records keep intake order and
    receive sequential ids starting at 0.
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
        payload["id"] = len(records)
        records.append(payload)
    return records, reasons
