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
