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
    monkeypatch.setattr(budget, "warnings", list)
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


def test_bridge(monkeypatch):
    monkeypatch.setattr(sales, "crm", lambda: {"total": 2, "pieces": {
        "a": {"open_interest": 1, "responded": 1}, "b": {"open_interest": 0, "responded": 0}}})
    monkeypatch.setattr(sales, "inventory", lambda: [{"id": "b"}, {"id": "a"}])
    result = sales.summary(bridge=True)
    assert result["linked_outcomes"][0]["id"] == "a"
    assert result["pipeline"] == {"total": 2}


def test_integrations(monkeypatch):
    for key in ("APOLLO_API_KEY", "STUDIO_ASSISTANT_READ_TOKEN", "GOOGLE_REFRESH_TOKEN",
                "GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "GA4_PROPERTY_ID"):
        monkeypatch.setenv(key, "123")
    data = {"schemaVersion": 1, "currency": "USD", "month": budget.month_key().split(":")[-1],
            "stripe": "partial", "budget": {"spent": 10, "earned": 500}, "economics": {"pieces": []}}
    fake = Mock(side_effect=[data, {"people": [{"id": "abc", "email": "private"}]},
                             {"access_token": "test"}, {"rows": [{"clicks": 1}]},
                             {"access_token": "test"}, {"rows": []}])
    monkeypatch.setattr(sales, "fetch", fake)
    assert sales.profit()["earned_usd"] is None
    assert "private" not in json.dumps(sales.discovery())
    assert sales.google(True)[0]["clicks"] == 1
    assert sales.google(False)["rows"] == []


def test_gallery(monkeypatch):
    data = {"paintings": [{"id": 1, "title": "Big Buffalo", "status": "available"},
                          {"id": 2, "title": "Cat", "status": "sold"}],
            "sculptures": [{"id": 3, "title": "Bird", "status": "available", "price": "850"}]}
    monkeypatch.setattr(sales, "fetch", Mock(return_value=data))
    assert [r["id"] for r in sales.inventory()] == ["3"]
