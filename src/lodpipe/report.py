"""Run summary rendering.

The summary is the only thing most operators look at, so it stays small and
flat: counters plus the busiest families as ``[name, count]`` pairs ranked by
descending count and ascending name.  It is fully deterministic: no clock or
random value appears, so two runs over the same batch render identical text
and the rendered JSON parses back to the report itself.
"""

from __future__ import annotations

import json


def build(state):
    """Collect the counters for a run."""
    stats = state["stats"]
    cache_stats = state["cache"].stats()

    per_kind = {}
    for record in state["records"]:
        name = record["family"]
        per_kind[name] = per_kind.get(name, 0) + 1
    ranked = sorted(per_kind.items(), key=lambda item: (-item[1], item[0]))[:3]
    top_families = [[name, count] for name, count in ranked]

    accepted = int(stats.get("accepted", 0))
    rejected = int(stats.get("rejected", 0))
    return {
        "chunks": accepted,
        "rejected": rejected,
        "reject_reasons": dict(stats.get("reject_reasons", {})),
        "total": accepted + rejected,
        "indexed": int(state["index"].get("indexed", 0)),
        "plans": int(stats.get("plans", 0)),
        "candidates": int(stats.get("candidates", 0)),
        "cache_hits": int(cache_stats["hits"]),
        "cache_misses": int(cache_stats["misses"]),
        "top_families": top_families,
        "version": "1",
    }


def render(report):
    """Render a summary as deterministic JSON text."""
    return json.dumps(report, indent=1)
