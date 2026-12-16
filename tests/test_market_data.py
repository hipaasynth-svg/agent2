from unittest.mock import patch

import pytest

from market_data import search_signals


def test_missing_key_fails_closed(monkeypatch):
    monkeypatch.delenv("BRAVE_SEARCH_API_KEY", raising=False)
    monkeypatch.delenv("BRAVE_SEARCH_API", raising=False)
    with pytest.raises(ValueError, match="BRAVE_SEARCH_API_KEY"):
        search_signals("cat art")


def test_search_records_provenance(monkeypatch):
    monkeypatch.setenv("BRAVE_SEARCH_API_KEY", "test")
    payload = {"web": {"results": [
        {"url": "https://example.com/art", "title": "Art", "description": "Listing"},
        {"url": "javascript:bad", "title": "Bad"},
    ]}}
    monkeypatch.setenv("AGENT2_MONTHLY_BUDGET_USD", "1")
    with patch("market_data.requests.get") as opened, patch("budget.command", return_value=5000):
        opened.return_value.json.return_value = payload
        results = search_signals("cat art")
    assert len(results) == 1
    assert results[0]["url"] == "https://example.com/art"
    assert results[0]["retrieved_at"]
    assert results[0]["kind"] == "web_search_result"


def test_existing_vercel_alias(monkeypatch):
    monkeypatch.delenv("BRAVE_SEARCH_API_KEY", raising=False)
    monkeypatch.setenv("BRAVE_SEARCH_API", "test")
    monkeypatch.setenv("AGENT2_MONTHLY_BUDGET_USD", "1")
    with patch("market_data.requests.get") as opened, patch("budget.command", return_value=5000):
        opened.return_value.json.return_value = {"web": {"results": []}}
        assert search_signals("cat art") == []
