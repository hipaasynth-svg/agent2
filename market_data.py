"""Bounded Brave Search evidence retrieval; search results are not sales data."""

import hashlib
import json
import os
from datetime import UTC, datetime
from urllib.parse import urlencode
from urllib.request import Request, urlopen


def search_signals(query: str, *, count: int = 8) -> list[dict]:
    key = os.environ.get("BRAVE_SEARCH_API_KEY") or os.environ.get("BRAVE_SEARCH_API")
    if not key:
        raise ValueError("BRAVE_SEARCH_API_KEY is required for live research")
    query = query.strip()[:400]
    if not query:
        raise ValueError("Search query must not be empty")
    params = urlencode({"q": query, "count": max(1, min(count, 10)), "country": "US"})
    request = Request(
        "https://api.search.brave.com/res/v1/web/search?" + params,
        headers={"Accept": "application/json", "X-Subscription-Token": key},
    )
    with urlopen(request, timeout=20) as response:
        data = json.loads(response.read(2_000_000))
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
    return results
