from types import SimpleNamespace

from run_audit import RunAudit, redact, upload_workdrive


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
