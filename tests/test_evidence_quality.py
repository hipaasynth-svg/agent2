from evidence_quality import classify_evidence, evidence_summary


def test_search_results_are_not_transactions():
    row = {"url": "https://example.com/item", "snippet": "sold 100"}
    rows = classify_evidence([row, row])
    assert len(rows) == 1
    assert not evidence_summary(rows)["has_transaction_evidence"]


def test_invalid_urls_and_unknown_kinds_are_rejected():
    assert classify_evidence([
        {"url": "file:///secret"},
        {"url": "https://example.com", "kind": "unknown"},
    ]) == []
