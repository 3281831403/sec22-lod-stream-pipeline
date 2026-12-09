"""Print the current value of every counted target next to its threshold.

Run from the repository root::

    python tools/bench.py

The batch is generated here, so the numbers move only when the implementation
moves.  Every line is one target: current value, comparison, threshold, verdict.
"""

from __future__ import annotations

import random
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from lodpipe import Meter, cache, index, pipeline, query  # noqa: E402

KINDS = ("static", "skinned", "terrain", "prop")
FIELDS = (('tris', 100, 2000000, False), ('kbytes', 10, 8000, False), ('verts', 100, 9000000, False), ('ms', 500, 120000, False))
FIELD_NAMES = tuple(name for name, _low, _high, _even in FIELDS)
LEVELS = index.LEVELS
LEVEL_BY_NAME = index.LEVEL_BY_NAME
KEY = "chunk"
LEVEL = "lod"
HIT_NUM = "kbytes"
KIND = "family"
CLIPS = "chunks"
TOP = "top_families"

FLOORS = (250, 400, 550, 700)
TIGHT_FLOORS = (0, 60, 120, 180, 240, 300, 360, 420, 480, 540)
LIMITS = (3, 5, 8, 12)

NAME_PATTERN = re.compile(r"[a-z][a-z0-9_-]{1,15}\Z")
NUMBER_PATTERN = re.compile(r"-?[0-9]{1,7}\Z")

TRIS = (200, 2000, 20000, 120000, 500000, 1500000, 2000000)
BYTES = (10, 40, 120, 500, 2000, 8000)
VERTS = (100, 2000, 40000, 400000, 2000000, 8000000)
DURATIONS = (500, 1000, 2000, 4000, 8000, 16000, 60000)


def make_lines(seed, n):
    """Deterministic batch of well formed mesh chunk lines."""
    rng = random.Random(seed)
    lines = []
    for position in range(n):
        kind = rng.choice(KINDS)
        if rng.random() < 0.15:
            kind = kind.upper()
        lines.append(
            "m%04d|%s|%d|%d|%d|%d"
            % (
                position + 1,
                kind,
                rng.choice(TRIS),
                rng.choice(BYTES),
                rng.choice(VERTS),
                rng.choice(DURATIONS),
            )
        )
    return lines


def bad_lines():
    """mesh chunk malformed lines, covering every rejection reason."""
    return ['not-a-m-line', 'm0001|static|1000050|4005|4500050', 'm0001|static|1000050|4005|4500050|60250|extra', '', 'M0001|static|1000050|4005|4500050|60250', '0001|static|1000050|4005|4500050|60250', 'm|static|1000050|4005|4500050|60250', 'm0002|vc1|1000050|4005|4500050|60250', 'm0003||1000050|4005|4500050|60250', 'm0004|staticx|1000050|4005|4500050|60250', 'm90low|static|99|4005|4500050|60250', 'm91low|static|1000050|9|4500050|60250', 'm92low|static|1000050|4005|99|60250', 'm93low|static|1000050|4005|4500050|499', 'm90hgh|static|2000001|4005|4500050|60250', 'm91hgh|static|1000050|8001|4500050|60250', 'm92hgh|static|1000050|4005|9000001|60250', 'm93hgh|static|1000050|4005|4500050|120001', 'm91num|static|1000050|abc|4500050|60250', 'm93num|static|1000050|4005|4500050|abc']


BOUNDARY_LINES = ['mb01|static|100|10|100|500', 'mb02|skinned|2000000|8000|9000000|120000', 'mb03|terrain|100|10|100|500', 'mb04|prop|2000000|8000|9000000|120000']

EDGE_LINES = ['mdup|static|1000050|4005|4500050|60250', 'mdup|static|1000050|4005|4500050|60250', 'mdup|skinned|1000050|4005|4500050|60250', 'mbig|terrain|2000000|8000|9000000|120000', 'msml|prop|100|4005|4500050|60250', 'mbad1|static|99|4005|4500050|60250', 'mbad2|skinned|1000050|8001|4500050|60250', 'mbad3|terrain|1000050|4005|abc|60250']
EDGE_ACCEPTED = 5
EDGE_REJECTED = 3

def make_requests(seed, n, limit=None):
    """Deterministic batch of distinct requests."""
    rng = random.Random(seed)
    floors = FLOORS if limit is None else TIGHT_FLOORS
    specs = []
    seen = set()
    attempts = 0
    while len(specs) < n:
        attempts += 1
        if attempts > 40000:
            raise ValueError("cannot build %d distinct requests" % n)
        spec = {
            LEVEL: rng.choice([level["name"] for level in LEVELS]),
            "min_score": rng.choice(floors),
            "limit": limit if limit is not None else rng.choice(LIMITS),
        }
        key = (spec[LEVEL], spec["min_score"], spec["limit"])
        if key in seen:
            continue
        seen.add(key)
        specs.append(spec)
    return specs


def malformed_six():
    """Six malformed lines covering six different rejection reasons."""
    return bad_lines()[4:10]


def batch_with_rejects(seed, total, bad):
    """A batch of ``total`` lines that carries ``bad`` malformed lines."""
    good = make_lines(seed, total - bad)
    half = len(good) // 2
    noisy = bad_lines() * (bad // len(bad_lines()))
    return good[:half] + noisy + good[half:]


def parse_reference(lines):
    """Independent reading of a batch, used as ground truth."""
    records = []
    for line in lines:
        parts = line.strip().split("|")
        if len(parts) != 6:
            continue
        name, kind, t1, t2, t3, t4 = parts
        if not NAME_PATTERN.match(name):
            continue
        kind = kind.strip().lower()
        if kind not in KINDS:
            continue
        values = {}
        refused = False
        for text, (field, low, high, even) in zip((t1, t2, t3, t4), FIELDS):
            if not NUMBER_PATTERN.match(text):
                refused = True
                break
            value = int(text)
            if even and value % 2:
                refused = True
                break
            if not low <= value <= high:
                refused = True
                break
            values[field] = value
        if refused:
            continue
        record = {"id": len(records), KEY: name, KIND: kind}
        record.update(values)
        records.append(record)
    return records


def ref_score(record, level):
    """Ground truth score, worked out without asking the implementation."""
    tri_use = record["tris"] * 1000 // level["tris"]
    byte_use = record["kbytes"] * 1000 // level["kbytes"]
    score = 350 + (tri_use + byte_use) // 3
    if score < 0:
        return 0
    if score > 1000:
        return 1000
    return score


def ref_feeds(record, level):
    """Ground truth: can this record serve this level at all."""
    return record["tris"] <= level["tris"] and record["kbytes"] <= level["kbytes"] and record["ms"] <= level["ms"]


def reference_hits(records, spec):
    """What a request must return, as plain hit dicts."""
    level = LEVEL_BY_NAME[spec[LEVEL]]
    rows = []
    for record in records:
        if not ref_feeds(record, level):
            continue
        score = ref_score(record, level)
        if score < spec["min_score"]:
            continue
        rows.append((score, record))
    rows.sort(key=lambda pair: (-pair[0], pair[1][KEY]))
    return [
        {"id": record[KEY], LEVEL: level["name"], "score": score, HIT_NUM: record[HIT_NUM]}
        for score, record in rows[: spec["limit"]]
    ]


def expected_indexed(records):
    total = 0
    for record in records:
        for level in LEVELS:
            if ref_feeds(record, level):
                total += 1
    return total


def top_kinds(records, top=3):
    counts = {}
    for record in records:
        name = record[KIND]
        counts[name] = counts.get(name, 0) + 1
    ranked = sorted(counts.items(), key=lambda pair: (-pair[1], pair[0]))[:top]
    return [[name, count] for name, count in ranked]


def f1(got, want):
    got_ids = {hit["id"] for hit in got}
    want_ids = {hit["id"] for hit in want}
    if not want_ids:
        return 1.0 if not got_ids else 0.0
    if not got_ids:
        return 0.0
    common = len(got_ids & want_ids)
    if not common:
        return 0.0
    precision = common / len(got_ids)
    recall = common / len(want_ids)
    return 2 * precision * recall / (precision + recall)


def ids(hits):
    return [hit["id"] for hit in hits]


def tuples(hits):
    return [(hit["id"], hit[LEVEL], hit["score"], hit[HIT_NUM]) for hit in hits]


CORPUS = 240
BAD = 20
REQUESTS = 36
CAPACITY = 8
SCALE_CORPUS = 2400
SCALE_BAD = 200

BUILD_OPS_MAX = 485
PLAN_OPS_MAX = 531
TIGHT_OPS_MAX = 76
BYTES_MAX = 4252
SCALE_BUILD_OPS_MAX = 4843
SCALE_BYTES_MAX = 42549
WARM_RATIO_MAX = 0.05
ACC_MIN = 0.95
SCORE_MAX = 1000
ACCEPTED_EXPECT = CORPUS - BAD
SCALE_ACCEPTED_EXPECT = SCALE_CORPUS - SCALE_BAD


def rows():
    out = []
    lines = batch_with_rejects(49, CORPUS, BAD)

    build_meter = Meter()
    state = pipeline.build(lines, capacity=CAPACITY, meter=build_meter)
    out.append(("intake ops", build_meter.ops, "<=", BUILD_OPS_MAX))

    report = pipeline.summarize(state)
    out.append(("records accepted", report.get(CLIPS), "==", ACCEPTED_EXPECT))
    out.append(("lines rejected", report.get("rejected"), "==", BAD))
    out.append(("filed records", len(state["records"]), "==", ACCEPTED_EXPECT))

    payload_lines = batch_with_rejects(48, CORPUS, BAD)
    payload_state = pipeline.build(payload_lines, capacity=CAPACITY)
    out.append(("serialized bytes", len(index.serialize(payload_state["index"])), "<=", BYTES_MAX))

    plan_lines = batch_with_rejects(44, CORPUS, BAD)
    plan_records = parse_reference(plan_lines)
    plan_state = pipeline.build(plan_lines, capacity=CAPACITY)
    requests = make_requests(103, REQUESTS)
    scores = []
    for spec in requests:
        got = pipeline.plan(plan_state, spec)["hits"]
        scores.append(f1(got, reference_hits(plan_records, spec)))
    out.append(("mean score f1", round(sum(scores) / len(scores), 4), ">=", ACC_MIN))
    out.append(("request ops (%d)" % REQUESTS, plan_state["meter"].ops, "<=", PLAN_OPS_MAX))

    tight_lines = batch_with_rejects(45, CORPUS, BAD)
    tight_records = parse_reference(tight_lines)
    tight_state = pipeline.build(tight_lines, capacity=CAPACITY)
    for spec in make_requests(111, REQUESTS, limit=1):
        pipeline.plan(tight_state, spec)
    out.append(("request ops (limit 1)", tight_state["meter"].ops, "<=", TIGHT_OPS_MAX))

    warm_lines = batch_with_rejects(46, CORPUS, BAD)
    warm_records = parse_reference(warm_lines)
    warm_state = pipeline.build(warm_lines, capacity=CAPACITY)
    warm_specs = [
        {LEVEL: LEVELS[position % len(LEVELS)]["name"], "min_score": FLOORS[position % len(FLOORS)], "limit": 5}
        for position in range(8)
    ]
    before = warm_state["meter"].ops
    pipeline.plan(warm_state, warm_specs[0])
    first = [pipeline.plan(warm_state, spec)["hits"] for spec in warm_specs]
    first_cost = warm_state["meter"].ops - before
    before = warm_state["meter"].ops
    second = [pipeline.plan(warm_state, spec)["hits"] for spec in warm_specs]
    second_cost = warm_state["meter"].ops - before
    ratio = 1.0 if not first_cost else second_cost / first_cost
    out.append(("warm/cold ops ratio", round(ratio, 3), "<=", WARM_RATIO_MAX))
    warm_wrong = sum(
        1
        for spec, hits in zip(warm_specs, second)
        if f1(hits, reference_hits(warm_records, spec)) < 1.0
    )
    out.append(("warm requests wrong", warm_wrong, "==", 0))

    cold = pipeline.build(plan_lines, capacity=CAPACITY)
    mismatches = 0
    for spec in requests[:12]:
        want = reference_hits(plan_records, spec)
        a = pipeline.plan(cold, spec)["hits"]
        b = pipeline.plan(cold, spec)["hits"]
        if a != b or f1(a, want) < 1.0:
            mismatches += 1
    out.append(("consistency mismatches", mismatches, "==", 0))

    capacity_wrong = 0
    for capacity in (0, 1, 3, 8):
        probe = pipeline.build(plan_lines, capacity=capacity)
        for spec in requests[:8]:
            if pipeline.plan(probe, spec)["hits"] != reference_hits(plan_records, spec):
                capacity_wrong += 1
    out.append(("answers vs capacity", capacity_wrong, "==", 0))

    zero = pipeline.build(plan_lines, capacity=0)
    for spec in requests[:6]:
        pipeline.plan(zero, spec)
    out.append(("store size at cap 0", zero["cache"].stats()["size"], "<=", 0))

    store = pipeline.build(plan_lines, capacity=4)
    for spec in make_requests(33, 20):
        pipeline.plan(store, spec)
    out.append(("store size at cap 4", store["cache"].stats()["size"], "<=", 4))

    highest = 0
    for level in LEVELS:
        for record in plan_state["records"]:
            value = index.score_of(record, level)
            if value > highest:
                highest = value
    out.append(("highest score", highest, "<=", SCORE_MAX))

    poisoned_lines = (
        make_lines(24, CORPUS - BAD)[:90]
        + ["zzclip|static|1|1|1|1"]
        + make_lines(24, CORPUS - BAD)[90:]
    )
    poisoned = pipeline.build(poisoned_lines, capacity=CAPACITY)
    out.append(("records kept", pipeline.summarize(poisoned).get(CLIPS), "==", ACCEPTED_EXPECT))

    probe = pipeline.build(plan_lines, capacity=CAPACITY)
    pipeline.plan(probe, requests[0])
    before_text = pipeline.text(probe)
    before_bytes = index.serialize(probe["index"])
    leaked = 0
    for spec in (
        {LEVEL: LEVELS[-1]["name"], "min_score": FLOORS[0], "limit": 5, "extra": 1},
        {LEVEL: "nope", "min_score": FLOORS[0], "limit": 5},
        {LEVEL: LEVELS[-1]["name"], "min_score": -1, "limit": 5},
        {LEVEL: LEVELS[-1]["name"], "min_score": 1001, "limit": 5},
        {LEVEL: LEVELS[-1]["name"], "min_score": FLOORS[0], "limit": 0},
        {LEVEL: LEVELS[-1]["name"], "min_score": FLOORS[0], "limit": 99},
        {LEVEL: LEVELS[-1]["name"], "min_score": True, "limit": 5},
        {LEVEL: LEVELS[-1]["name"], "min_score": FLOORS[0], "limit": "5"},
        {LEVEL: 7, "min_score": FLOORS[0], "limit": 5},
        {LEVEL: LEVELS[-1]["name"], "min_score": FLOORS[0]},
        "not a request",
    ):
        try:
            answer = pipeline.plan(probe, spec)
            if answer.get("ok"):
                leaked += 1
        except Exception:
            leaked += 1
    if pipeline.text(probe) != before_text or index.serialize(probe["index"]) != before_bytes:
        leaked += 1
    out.append(("bad requests accepted", leaked, "==", 0))

    malformed_state = pipeline.build(bad_lines(), capacity=CAPACITY)
    out.append(
        ("malformed rejected", pipeline.summarize(malformed_state).get("rejected"), "==", len(bad_lines()))
    )

    one = pipeline.build(plan_lines, capacity=CAPACITY)
    two = pipeline.build(plan_lines, capacity=CAPACITY)
    same_bytes = index.serialize(one["index"]) == index.serialize(two["index"])
    out.append(("identical bytes", 1 if same_bytes else 0, "==", 1))
    same_text = pipeline.text(one) == pipeline.text(two)
    out.append(("identical summary", 1 if same_text else 0, "==", 1))

    scale_lines = batch_with_rejects(71, SCALE_CORPUS, SCALE_BAD)
    scale_records = parse_reference(scale_lines)
    scale_meter = Meter()
    scale_state = pipeline.build(scale_lines, capacity=CAPACITY, meter=scale_meter)
    out.append(("intake ops (x10)", scale_meter.ops, "<=", SCALE_BUILD_OPS_MAX))
    scale_report = pipeline.summarize(scale_state)
    out.append(("records accepted (x10)", scale_report.get(CLIPS), "==", SCALE_ACCEPTED_EXPECT))
    out.append(
        ("serialized bytes (x10)", len(index.serialize(scale_state["index"])), "<=", SCALE_BYTES_MAX)
    )
    out.append(("indexed placements (x10)", scale_report.get("indexed"), "==", expected_indexed(scale_records)))
    for spec in make_requests(72, REQUESTS):
        pipeline.plan(scale_state, spec)
    out.append(("request ops (x10)", scale_state["meter"].ops, "<=", PLAN_OPS_MAX))
    scale_tight = pipeline.build(scale_lines, capacity=CAPACITY)
    for spec in make_requests(73, REQUESTS, limit=1):
        pipeline.plan(scale_tight, spec)
    out.append(("request ops (x10, limit 1)", scale_tight["meter"].ops, "<=", TIGHT_OPS_MAX))
    return out


def main():
    print("%-26s %14s %5s %-10s %s" % ("target", "value", "", "threshold", "verdict"))
    failures = 0
    try:
        measured = rows()
    except Exception as exc:  # pragma: no cover - the shipped build can raise
        print("measurement failed: %r" % (exc,))
        return 1
    for name, value, op, limit in measured:
        if op == "<=":
            ok = value is not None and value <= limit
        elif op == ">=":
            ok = value is not None and value >= limit
        else:
            ok = value == limit
        failures += 0 if ok else 1
        print(
            "%-26s %14s %5s %-10s %s"
            % (name, value, "", op + " " + str(limit), "PASS" if ok else "FAIL")
        )
    print("\n%d/%d targets met" % (len(measured) - failures, len(measured)))
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
