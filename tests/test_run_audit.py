import json
from types import SimpleNamespace

import fakeredis
import pytest

import budget
import market_data
from run_audit import ACTIVE, RunAudit, capture, decision, persist, redact, upload_workdrive


def test_redact_secret(monkeypatch):
    monkeypatch.setenv("EXAMPLE_API_KEY", "long-secret-value")
    assert redact("hello long-secret-value") == "hello [REDACTED]"


def test_only_current_run_model_messages_are_captured():
    audit = RunAudit("agent2")
    attrs = {
        "openinference.span.kind": "LLM",
        "session.id": audit.run_id,
        "llm.input_messages.0.message.content": "actual prompt",
        "llm.output_messages.0.message.content": "actual response",
        "http.request.header.authorization": "do not capture",
        "llm.output_messages.0.message.reasoning": "do not capture",
    }
    span = SimpleNamespace(
        attributes=attrs, context=SimpleNamespace(span_id=123),
        start_time=1, end_time=2, status=SimpleNamespace(status_code=SimpleNamespace(name="OK")),
    )
    audit.export([span])
    span.attributes = {**attrs, "session.id": "different-run"}
    audit.export([span])
    assert len(audit.calls) == 1
    assert audit.calls[0]["messages"] == {
        "llm.input_messages.0.message.content": "actual prompt",
        "llm.output_messages.0.message.content": "actual response",
    }


def test_workdrive_missing_configuration(monkeypatch):
    monkeypatch.delenv("WORKDRIVE_REFRESH_TOKEN", raising=False)
    assert upload_workdrive({})["status"] == "not_configured"


def test_cached_brave_isolated(monkeypatch):
    monkeypatch.setenv("BRAVE_SEARCH_API_KEY", "secret-search-key")
    monkeypatch.setenv("KV_REST_API_READ_ONLY_TOKEN", "secret-read-token")
    rows = [{"url": "https://example.org/art?token=private"}]
    monkeypatch.setattr(market_data.sales, "read", lambda *_: json.dumps(rows))
    audit = RunAudit("agent2")
    audit.start()
    result = market_data.search_signals("art buyer@example.org")
    assert result == rows
    decision("citation_not_in_evidence", rejected=["https://example.org/private?key=secret"])
    record = audit.finish({"sales_context": {"buyer": "private name"}}, "complete")
    assert ACTIVE.get() is None
    assert record["capture_status"] == "captured"
    assert record["model_calls"] == []
    event, = record["search_calls"]
    assert event["cached"] and not event["paid"]
    assert event["result_urls"] == ["https://example.org/art"]
    assert "buyer@example.org" not in json.dumps(record)
    assert "private name" not in json.dumps(record)
    assert record["decisions"][0]["rejected"] == ["https://example.org/private"]


def test_failed_call_and_privacy(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "secret-model-key")
    audit = RunAudit("agent2")
    audit.start()
    with pytest.raises(ValueError), capture("anthropic", prompt="secret-model-key 701-555-0100") as event:
        event["tool_use"] = [{"input": {"customer": "private name", "headers": "unsafe"}}]
        raise ValueError("do not retain this")
    record = audit.finish({}, "failed")
    assert record["model_calls"][0]["status"] == "failed"
    for private in ("secret-model-key", "701-555-0100", "private name", "unsafe", "do not retain this"):
        assert private not in json.dumps(record)


def test_recent_index(monkeypatch):
    db = fakeredis.FakeRedis(decode_responses=True)
    monkeypatch.setattr(budget, "command", db.execute_command)
    for i in range(101):
        assert persist({"run_id": f"{i:032x}"}) == "saved"
    assert db.llen("agent2:audit:recent") == 100
    assert db.lindex("agent2:audit:recent", 0) == f"{100:032x}"
    assert db.exists("agent2:audit:" + "0" * 32)
