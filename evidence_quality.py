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
        url = row.get("url", "")
        parsed = urlsplit(url)
        if parsed.scheme != "https" or not parsed.hostname:
            continue
        kind = row.get("kind", "web_search_result")
        if kind not in SOURCE_KINDS:
            continue
        key = (url, kind, row.get("research_topic", ""), row.get("snippet", ""))
        if key in seen:
            continue
        seen.add(key)
        result.append({**row, "kind": kind})
    return result


def evidence_summary(rows):
    """Counts are evidence records, never sales counts."""
    counts = {kind: 0 for kind in sorted(SOURCE_KINDS)}
    for row in rows:
        counts[row["kind"]] += 1
    return {"record_counts": counts,
            "has_transaction_evidence": counts["verified_transaction"] > 0}
