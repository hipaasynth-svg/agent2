from fastapi.testclient import TestClient

from app import app

client = TestClient(app)


def test_health_without_credentials(monkeypatch):
    for key in ("BRAVE_SEARCH_API_KEY", "BRAVE_SEARCH_API", "ANTHROPIC_API_KEY",
                "AGENT2_API_TOKEN",
                "AGENT2_RESEARCH_ENABLED"):
        monkeypatch.delenv(key, raising=False)
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["research_enabled"] is False
    assert response.json()["search_configured"] is False


def test_research_requires_auth(monkeypatch):
    monkeypatch.setenv("AGENT2_API_TOKEN", "test-token")
    assert client.post("/research", json={}).status_code == 401


def test_research_disabled_by_default(monkeypatch):
    monkeypatch.setenv("AGENT2_API_TOKEN", "test-token")
    monkeypatch.delenv("AGENT2_RESEARCH_ENABLED", raising=False)
    response = client.post("/research", json={}, headers={"Authorization": "Bearer test-token"})
    assert response.status_code == 503


def test_research_requires_credentials(monkeypatch):
    monkeypatch.setenv("AGENT2_API_TOKEN", "test-token")
    monkeypatch.setenv("AGENT2_RESEARCH_ENABLED", "true")
    monkeypatch.delenv("BRAVE_SEARCH_API_KEY", raising=False)
    monkeypatch.delenv("BRAVE_SEARCH_API", raising=False)
    response = client.post("/research", json={}, headers={"Authorization": "Bearer test-token"})
    assert response.status_code == 503


def test_snapshot_access(monkeypatch):
    monkeypatch.setenv("AGENT2_API_TOKEN", "test-token")
    monkeypatch.delenv("AGENT2_PRIVATE_SNAPSHOT_DIR", raising=False)
    headers = {"Authorization": "Bearer test-token"}
    assert client.get("/intelligence/buyer").status_code == 401
    assert client.get("/intelligence/unknown", headers=headers).status_code == 404
    data = client.get("/intelligence/buyer", headers=headers).json()
    assert data["status"] == "unavailable"
    assert data["research_cost_microusd"] == 0


def test_unmetered_research_blocked(monkeypatch):
    monkeypatch.setenv("AGENT2_API_TOKEN", "test-token")
    monkeypatch.setenv("AGENT2_RESEARCH_ENABLED", "true")
    monkeypatch.setenv("BRAVE_SEARCH_API_KEY", "fake")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fake")
    response = client.post("/research", json={}, headers={"Authorization": "Bearer test-token"})
    assert response.status_code == 503
    assert response.json()["detail"] == "Paid research unavailable"
