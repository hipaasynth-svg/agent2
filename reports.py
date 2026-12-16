"""Bounded private report history and one-hour exact request cache."""
import hashlib
import json
import os
from datetime import UTC, datetime

import budget
import sales

HISTORY = "agent2:research:history:v1"
SAVE = """
redis.call('LPUSH', KEYS[1], ARGV[1])
redis.call('LTRIM', KEYS[1], 0, 99)
redis.call('EXPIRE', KEYS[1], 7776000)
redis.call('SET', KEYS[2], ARGV[1], 'EX', 3600)
return 1
"""


def key(request):
    raw = json.dumps([budget.MODEL, "v1", request.model_dump(), os.getenv("AGENT2_API_TOKEN")],
                     sort_keys=True).encode()
    return "agent2:research:cache:" + hashlib.sha256(raw).hexdigest()


def cached(request):
    if not os.getenv("KV_REST_API_READ_ONLY_TOKEN"):
        return None
    try:
        raw = sales.read("GET", key(request))
    except Exception:
        raise budget.BudgetUnavailable() from None
    if not raw:
        return None
    record = json.loads(raw)
    report = record["report"]
    report["cache_hit"] = True
    report["cached_at"] = record["saved_at"]
    report["budget_warnings"] = budget.warnings()
    report["usage"] = []
    return report


def save(request, report):
    if report.get("status") != "complete" or not os.getenv("KV_REST_API_READ_ONLY_TOKEN"):
        return
    entry = {"saved_at": datetime.now(UTC).isoformat(),
             "report": {k: v for k, v in report.items() if k not in ("audit", "workdrive_archive")}}
    budget.command("EVAL", SAVE, 2, HISTORY, key(request), json.dumps(entry))


def history():
    return [json.loads(raw) for raw in sales.read("LRANGE", HISTORY, 0, 9)]
