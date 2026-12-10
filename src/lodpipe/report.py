"""Run summary.

The summary is the only thing most operators look at, so it stays small and
flat: counters, the busiest families and the rendered store statistics.  It
carries no clock reading, so two runs over the same batch render identical text.
"""

from __future__ import annotations

import json


def build(state):
    """Collect the counters for a run."""
    stats = state["stats"]
    records = state["records"]

    per_family = {}
    for record in records:
        name = record["family"]
        per_family[name] = per_family.get(name, 0) + 1
    ranked = sorted(per_family.items(), key=lambda pair: (-pair[1], pair[0]))[:3]

    cache_stats = state["cache"].stats()
    accepted = int(stats.get("accepted", len(records)))
    rejected = int(stats.get("rejected", 0))
    return {
        "chunks": accepted,
        "rejected": rejected,
        "reject_reasons": dict(stats.get("reject_reasons", {})),
        "total": accepted + rejected,
        "indexed": int(state["index"].get("indexed", 0)),
        "plans": int(stats.get("plans", 0)),
        "candidates": int(stats.get("candidates", 0)),
        "cache_hits": int(cache_stats.get("hits", 0)),
        "cache_misses": int(cache_stats.get("misses", 0)),
        "top_families": [[name, count] for name, count in ranked],
        "version": "1",
    }


def render(report):
    """Render a summary as text."""
    return json.dumps(report, indent=1)
