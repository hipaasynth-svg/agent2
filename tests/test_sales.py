import json
from unittest.mock import Mock

import fakeredis
from fastapi.testclient import TestClient

import budget
import reports
import sales
from app import ResearchRequest, app


def test_private(monkeypatch):
    monkeypatch.setenv("AGENT2_API_TOKEN", "private")
    client = TestClient(app)
    for path in ("/research/history", "/intelligence"):
        assert client.get(path).status_code == 401
    monkeypatch.setattr(sales, "summary", lambda: {"ok": True})
    response = client.get("/intelligence", headers={"Authorization": "Bearer private"})
    assert response.json() == {"ok": True}
    assert "no-store" in response.headers["cache-control"]


def test_crm(monkeypatch):
    rows = [{"id": "p_123456", "stage": "interested", "last_contacted_at": "a",
             "last_reply_at": "b", "email": "private", "piece_ids": ["cat", "cat"]},
            {"id": "p_234567", "stage": "do_not_contact", "piece_ids": ["cat"]}]
    monkeypatch.setattr(sales, "read", Mock(side_effect=[
        [r["id"] for r in rows], [json.dumps(r) for r in rows]]))
    data = sales.crm()
    assert "private" not in json.dumps(data)
    assert data["pieces"]["cat"]["linked"] == 1
    assert data["reply_pct"] == 100


def test_partial(monkeypatch):
    monkeypatch.setattr(sales, "fetch", Mock(side_effect=ValueError()))
    monkeypatch.setattr(sales, "read", Mock(side_effect=ValueError()))
    data = sales.summary()
    assert len(data["unavailable"]) == 7
    assert data["profit"] is None


def test_cache(monkeypatch):
    db = fakeredis.FakeRedis(decode_responses=True)
    monkeypatch.setenv("KV_REST_API_READ_ONLY_TOKEN", "fake")
    monkeypatch.setattr(sales, "read", db.execute_command)
    monkeypatch.setattr(budget, "command", db.execute_command)
    monkeypatch.setattr(budget, "warnings", lambda: [])
    request = ResearchRequest()
    reports.save(request, {"status": "complete", "audit": "private", "usage": [1]})
    assert reports.cached(request)["usage"] == []
    assert reports.cached(ResearchRequest(niche="different")) is None
    assert "audit" not in reports.history()[0]["report"]
    assert 0 < db.ttl(reports.key(request)) <= 3600
    monkeypatch.setenv("AGENT2_API_TOKEN", "rotated")
    assert reports.cached(request) is None


def test_price():
    usage = {"input_tokens": 10, "output_tokens": 20,
             "cache_creation_input_tokens": 100, "cache_read_input_tokens": 100}
    assert budget.price({"model": budget.MODEL, "usage": usage}) == 245
    assert budget.BOUND >= 250000 + 5 * budget.OUTPUT
