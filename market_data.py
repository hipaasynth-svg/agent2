"""Bounded Brave Search evidence retrieval; search results are not sales data."""

import hashlib
import json
import os
from datetime import UTC, datetime

import requests

import budget
import sales
from run_audit import capture


def search_signals(query: str, *, count: int = 8) -> list[dict]:
    key = os.environ.get("BRAVE_SEARCH_API_KEY") or os.environ.get("BRAVE_SEARCH_API")
    if not key:
        raise ValueError("BRAVE_SEARCH_API_KEY is required for live research")
    query = query.strip()[:400]
    if not query:
        raise ValueError("Search query must not be empty")
    cache_key = "agent2:brave:v1:" + hashlib.sha256(json.dumps([query, count, key]).encode()).hexdigest()
    use_cache = bool(os.getenv("KV_REST_API_READ_ONLY_TOKEN"))
    if use_cache:
        try:
            raw = sales.read("GET", cache_key)
            if raw:
                with capture("brave", query=query, cached=True, paid=False, microusd=0,
                             estimated=False) as event:
                    rows = json.loads(raw)
                    event["result_urls"] = [r["url"] for r in rows]
                    return rows
        except Exception:
            raise budget.BudgetUnavailable() from None
    hold = budget.reserve(budget.BRAVE)
    with capture("brave", query=query, cached=False, paid=True, microusd=budget.BRAVE,
                 estimated=True, result_urls=[]) as event:
        response = requests.get(
            "https://api.search.brave.com/res/v1/web/search",
            params={"q": query, "count": max(1, min(count, 10)), "country": "US"},
            headers={"Accept": "application/json", "X-Subscription-Token": key},
            timeout=20, allow_redirects=False,
        )
        response.raise_for_status()
        budget.settle(hold, budget.BRAVE)
        if budget.USAGE.get() is not None:
            budget.USAGE.get().append({"provider": "brave", "microusd": budget.BRAVE})
        data = response.json()
        retrieved = datetime.now(UTC).isoformat()
        results = []
        for item in data.get("web", {}).get("results", [])[:10]:
            url = item.get("url", "")
            if not url.startswith(("https://", "http://")):
                continue
            results.append({
                "source_id": hashlib.sha256(url.encode()).hexdigest()[:16],
                "url": url,
                "title": str(item.get("title", ""))[:300],
                "snippet": str(item.get("description", ""))[:1500],
                "retrieved_at": retrieved,
                "kind": "web_search_result",
                "query": query,
            })
        event.update(result_urls=[r["url"] for r in results], estimated=False)
        if results and use_cache:
            script = "redis.call('SET', KEYS[1], ARGV[1], 'EX', 3600) return 1"
            budget.command("EVAL", script, 1, cache_key, json.dumps(results))
        return results
