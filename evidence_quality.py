"""Deterministic evidence classification for research adapters."""
from urllib.parse import urlsplit

SOURCE_KINDS = frozenset({
    "first_party", "verified_transaction", "active_listing",
    "search_interest", "buyer_directory", "review", "web_search_result",
})


def classify_evidence(rows):
    """Deduplicate within a source and topic; never infer transactions from snippets."""
    result = []
    seen = set()
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("url"), str):
            continue
        url = row["url"]
        try:
            parsed = urlsplit(url)
            _ = parsed.port
        except ValueError:
            continue
        if parsed.scheme != "https" or not parsed.hostname:
            continue
        kind = row.get("kind", "web_search_result")
        if not isinstance(kind, str) or kind not in SOURCE_KINDS:
            continue
        if any(not isinstance(row.get(k, ""), str) for k in ("research_topic", "snippet")):
            continue
        key = (url, kind, row.get("research_topic", ""), row.get("snippet", ""))
        if key in seen:
            continue
        seen.add(key)
        result.append({**row, "kind": kind})
    return result


def evidence_summary(rows):
    """Counts are evidence records, never sales counts."""
    counts = dict.fromkeys(sorted(SOURCE_KINDS), 0)
    for row in rows:
        counts[row["kind"]] += 1
    return {"record_counts": counts,
            "has_transaction_evidence": counts["verified_transaction"] > 0}
