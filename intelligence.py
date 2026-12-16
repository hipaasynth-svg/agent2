"""Read-only, deterministic workflows over operator-provisioned private snapshots."""
import hashlib
import json
from collections import Counter, defaultdict
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path

SOURCES = {
    "buyer": ("crm", "email", "discovery"),
    "market": ("market",),
    "performance": ("analytics", "search_console"),
    "opportunity": ("inventory", "market"),
    "profit": ("inventory",),
}
FIELDS = {
    "crm": ("qualified", "converted", "opt_out"),
    "email": ("replied", "opt_out"),
    "discovery": (),
    "analytics": ("sessions", "orders"),
    "search_console": ("impressions", "clicks"),
    "inventory": ("available", "revenue_cents", "cost_cents", "fees_cents"),
    "market": ("kind", "price_cents", "currency"),
}


def snapshot(root, source):
    path = root / f"{source}.json"
    if path.is_symlink() or path.stat().st_size > 2_000_000:
        raise ValueError
    data = json.loads(path.read_bytes())
    stamp = datetime.fromisoformat(data["as_of"])
    if stamp.tzinfo is None or stamp > datetime.now(UTC) or not isinstance(data["rows"], list):
        raise ValueError
    rows = {}
    for raw in data["rows"]:
        key = raw["id"]
        segment = raw.get("segment", "unknown")
        if not all(isinstance(v, str) and 0 < len(v) <= 120 for v in (key, segment)):
            raise ValueError
        row = {"id": key, "segment": segment}
        for field in FIELDS[source]:
            value = raw[field]
            if field in ("qualified", "converted", "opt_out", "replied", "available"):
                if type(value) is not bool:
                    raise ValueError
            elif field == "kind":
                if value not in ("active_listing", "verified_transaction", "web_search_result"):
                    raise ValueError
            elif field == "currency":
                if value != "USD":
                    raise ValueError
            elif type(value) is not int or value < 0:
                raise ValueError
            row[field] = value
        if rows.setdefault(key, row) != row:
            raise ValueError
    return {"as_of": stamp.isoformat(), "rows": list(rows.values())}


def analyze(workflow, inputs):
    if workflow == "buyer":
        people = defaultdict(dict)
        for source, rows in inputs.items():
            for row in rows:
                people[row["id"]][source] = row
        return [{"id": key, "qualified": refs["crm"]["qualified"],
                 "converted": refs["crm"]["converted"],
                 "replied": refs.get("email", {}).get("replied")}
                for key, refs in people.items() if "crm" in refs
                and not any(v.get("opt_out") for v in refs.values())]
    if workflow == "performance":
        return {s: {k: sum(r[k] for r in rows) for k in FIELDS[s]} for s, rows in inputs.items()}
    if workflow == "profit":
        return [{"id": r["id"], "contribution_cents": r["revenue_cents"] - r["cost_cents"]
                 - r["fees_cents"]} for r in inputs["inventory"]]
    groups = defaultdict(list)
    for r in inputs["market"]:
        groups[r["segment"], r["kind"]].append(r["price_cents"])
    if workflow == "market":
        return [{"segment": segment, "kind": kind, "records": len(prices),
                 "usd_cents": sorted(prices) if kind != "web_search_result" else []}
                for (segment, kind), prices in groups.items()]
    stock = Counter(r["segment"] for r in inputs["inventory"] if r["available"])
    return [{"segment": s, "available": count,
             "comparable_transactions": len(groups[s, "verified_transaction"])}
            for s, count in stock.items() if s != "unknown"]


@lru_cache(maxsize=16)
def cached_analysis(workflow, serialized):
    return json.dumps(analyze(workflow, json.loads(serialized)))


def report(workflow, directory):
    sources = {}
    for source in SOURCES[workflow]:
        try:
            if not directory or not Path(directory).is_absolute():
                raise ValueError
            sources[source] = snapshot(Path(directory), source)
        except (OSError, ValueError, TypeError, KeyError, OverflowError, RecursionError):
            sources[source] = None
    missing = [s for s, value in sources.items() if value is None]
    digest = hashlib.sha256(json.dumps([workflow, sources], sort_keys=True).encode()).hexdigest()
    return {"workflow": workflow, "unavailable": missing, "snapshot_sha256": digest,
            "sources": {s: {"as_of": v["as_of"], "records": len(v["rows"])}
                        for s, v in sources.items() if v},
            "research_cost_microusd": 0, "status": "unavailable" if missing else "complete",
            "results": None if missing else json.loads(cached_analysis(
                workflow, json.dumps({s: v["rows"] for s, v in sources.items()}, sort_keys=True)
            ))}
