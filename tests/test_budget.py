from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock

import fakeredis
import pytest
import requests
from fastapi.testclient import TestClient

import budget
from app import app

client = TestClient(app)
headers = {"Authorization": "Bearer test"}


@pytest.fixture
def redis(monkeypatch):
    db = fakeredis.FakeRedis(decode_responses=True)
    for key in ("AGENT2_API_TOKEN", "KV_REST_API_TOKEN", "BRAVE_SEARCH_API_KEY", "ANTHROPIC_API_KEY"):
        monkeypatch.setenv(key, "test")
    monkeypatch.setenv("AGENT2_RESEARCH_ENABLED", "true")
    monkeypatch.setenv("KV_REST_API_URL", "https://redis.invalid")
    monkeypatch.setenv("AGENT2_MONTHLY_BUDGET_USD", "1")
    monkeypatch.setattr(requests, "get", Mock(side_effect=AssertionError("unexpected Brave")))

    def post(url, **kwargs):
        assert url == "https://redis.invalid"
        response = Mock(status_code=200)
        response.json.return_value = {"result": db.execute_command(*kwargs["json"])}
        return response

    monkeypatch.setattr(requests, "post", post)
    return db


def test_atomic(redis):
    def attempt(_):
        try:
            budget.reserve(50000)
            return True
        except budget.BudgetUnavailable:
            return False

    with ThreadPoolExecutor(10) as pool:
        assert sum(pool.map(attempt, range(50))) == 20
    assert budget.warnings() == ["50%", "75%", "90%"]
    assert int(redis.get(budget.month_key())) == 1000000


def test_rollover(redis, monkeypatch):
    old = budget.month_key()
    hold = budget.reserve(budget.BOUND)
    usage = {"input_tokens": 100, "output_tokens": 20}
    budget.settle(hold, budget.price({"model": "unknown", "usage": usage}))
    assert int(redis.get(old)) == budget.BOUND
    monkeypatch.setattr(budget, "month_key", lambda: "agent2:spend:2099-01")
    budget.settle(hold, budget.price({"model": budget.MODEL, "usage": usage}))
    assert int(redis.get(old)) == 200
    budget.reserve(500000)
    data = client.get("/health").json()
    assert data["research_enabled"] and data["budget_configured"]
    assert data["month_cap_usd"] == 1 and data["month_spent_usd"] == 0.5
    assert budget.warnings() == ["50%"]


@pytest.mark.parametrize("mode", ["missing", "offline", "full"])
def test_blocked(redis, monkeypatch, mode):
    if mode == "missing":
        monkeypatch.delenv("AGENT2_MONTHLY_BUDGET_USD")
    elif mode == "offline":
        monkeypatch.setattr(requests, "post", Mock(side_effect=requests.ConnectionError()))
    else:
        budget.reserve(1000000)
    response = client.post("/research", json={}, headers=headers)
    assert response.status_code == 503
    assert response.json() == {"detail": "Research budget unavailable"}
    requests.get.assert_not_called()


def test_research(redis, monkeypatch):
    import run_research

    monkeypatch.setattr(run_research, "upload_workdrive", lambda _: None)
    url = "https://example.org/item"
    search = Mock()
    search.json.return_value = {"web": {"results": [{"url": url}]}}
    monkeypatch.setattr(requests, "get", Mock(return_value=search))
    original = requests.post

    def post(endpoint, **kwargs):
        if endpoint == "https://redis.invalid":
            return original(endpoint, **kwargs)
        assert int(redis.get(budget.month_key())) == 15000 + budget.BOUND
        result = dict.fromkeys(("estimated_cost_range", "realistic_selling_price_range",
                                "rough_margin_potential", "main_risks"), "unknown")
        result.update(product_idea="cat print", category="art", demand_signals="unknown",
                      data_sources=[url], competition_level="Low", recommendation="Watch", confidence=0.3)
        response = Mock()
        response.json.return_value = {
            "stop_reason": "tool_use", "model": budget.MODEL,
            "usage": {"input_tokens": 100, "output_tokens": 10},
            "content": [{"type": "tool_use", "name": "assessment", "input": result}],
        }
        return response

    monkeypatch.setattr(requests, "post", post)
    response = client.post("/research", json={}, headers=headers)
    assert response.status_code == 200
    assert response.json()["recommendations"][0]["data_sources"] == [url]
    assert response.json()["budget_warnings"] == []
    assert int(redis.get(budget.month_key())) == 15150
    audit = response.json()["audit"]
    assert audit["capture_status"] == "captured"
    assert len(audit["search_calls"]) == 3
    call, = audit["model_calls"]
    assert call["microusd"] == 150 and not call["estimated"]
    assert call["tool_use"][0]["input"]["product_idea"] == "cat print"
    assert url in call["prompt"] and url in call["evidence_urls"]
    assert call["stop_reason"] == "tool_use"
    assert call["usage"]["input_tokens"] == 100
    assert call["started_at"] <= call["finished_at"]
    rid = audit["run_id"]
    assert 7775900 < redis.ttl("agent2:audit:" + rid) <= 7776000
    assert redis.lindex("agent2:audit:recent", 0) == rid
    path = "/research/audit/" + rid
    assert client.get(path).status_code == 401
    assert client.get(path, headers=headers).json() == audit
    assert client.get("/research/audit/bad", headers=headers).status_code == 404


def test_cli_exit(redis, monkeypatch, tmp_path):
    import run_research

    monkeypatch.delenv("AGENT2_MONTHLY_BUDGET_USD")
    monkeypatch.setattr("sys.argv", ["run_research.py", "--output", str(tmp_path / "report.json")])
    with pytest.raises(SystemExit) as error:
        run_research.main()
    assert error.value.code == 1
    requests.get.assert_not_called()


@pytest.mark.parametrize("offline", [False, True])
def test_rejected_citation_audit(redis, monkeypatch, offline):
    import run_research

    monkeypatch.setattr(run_research, "upload_workdrive", lambda _: None)
    search = Mock()
    search.json.return_value = {"web": {"results": [{"url": "https://example.org/evidence"}]}}
    monkeypatch.setattr(requests, "get", Mock(return_value=search))
    original = requests.post
    calls = []

    def post(url, **kwargs):
        if url == "https://redis.invalid":
            if offline and "agent2:audit:recent" in kwargs["json"]:
                raise requests.ConnectionError()
            return original(url, **kwargs)
        calls.append(url)
        result = dict.fromkeys(("estimated_cost_range", "realistic_selling_price_range",
                                "rough_margin_potential", "main_risks"), "unknown")
        result.update(product_idea="print", category="art", demand_signals="unknown",
                      data_sources=["https://example.org/invented"], competition_level="Low",
                      recommendation="Watch", confidence=0.3)
        response = Mock()
        response.json.return_value = {
            "model": budget.MODEL, "stop_reason": "tool_use",
            "content": [{"type": "tool_use", "name": "assessment", "input": result}],
        }
        return response

    monkeypatch.setattr(requests, "post", post)
    budget.reserve(500000)
    data = client.post("/research", json={}, headers=headers).json()
    assert len(calls) == 1
    assert data["audit_storage"] == ("unavailable" if offline else "saved")
    assert data["recommendations"] == []
    audit = data["audit"]
    assert audit["model_calls"][0]["estimated"]
    rejected = next(d for d in audit["decisions"] if d["reason"] == "citation_not_in_evidence")
    assert rejected["skipped"] and rejected["rejected"] == ["https://example.org/invented"]
    assert audit["decisions"][-1]["thresholds"] == ["50%", "75%"]
