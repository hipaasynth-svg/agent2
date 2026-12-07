"""Private per-run audit of model message spans and WorkDrive upload.

Raw spans stay in process memory. Export only allowlisted model fields, never
arbitrary HTTP headers, tool arguments or hidden reasoning fields.
"""
import json
import os
import re
from datetime import UTC, datetime
from uuid import uuid4

import requests
from opentelemetry.sdk.trace.export import SpanExporter, SpanExportResult


def redact(value):
    if isinstance(value, dict):
        return {k: redact(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact(v) for v in value]
    if not isinstance(value, str):
        return value
    for key, secret in os.environ.items():
        if len(secret) >= 8 and re.search(r"KEY|TOKEN|SECRET|PASSWORD|CREDENTIAL", key, re.I):
            value = value.replace(secret, "[REDACTED]")
    return re.sub(r"(?i)(bearer\s+|zoho-oauthtoken\s+)[^\s\"']+", r"\1[REDACTED]", value)


class RunAudit(SpanExporter):
    def __init__(self, agent):
        self.agent = agent
        self.run_id = uuid4().hex
        self.started_at = datetime.now(UTC).isoformat()
        self.calls = []

    def export(self, spans):
        for span in spans:
            attrs = dict(span.attributes or {})
            if attrs.get("openinference.span.kind") != "LLM" or attrs.get("session.id") != self.run_id:
                continue
            allowed = {}
            for key, value in attrs.items():
                if key in ("llm.model_name", "llm.provider", "llm.token_count.prompt",
                           "llm.token_count.completion", "llm.token_count.total"):
                    allowed[key] = value
                elif re.fullmatch(
                    r"llm\.(input|output)_messages\.\d+\.message\.(role|content)", key
                ):
                    allowed[key] = value
            self.calls.append(redact({
                "span_id": format(span.context.span_id, "016x"),
                "start_ns": span.start_time,
                "end_ns": span.end_time,
                "status": span.status.status_code.name,
                "messages": allowed,
            }))
        return SpanExportResult.SUCCESS

    def shutdown(self):
        pass

    def start(self):
        from nooa.tracing import enable_tracing, set_session
        enable_tracing(exporters=[self])
        set_session(self.run_id)

    def finish(self, report, status):
        from nooa.tracing import flush_traces
        flush_traces()
        return redact({
            "schema_version": 1,
            "agent": self.agent,
            "run_id": self.run_id,
            "started_at": self.started_at,
            "finished_at": datetime.now(UTC).isoformat(),
            "status": status,
            "commit": os.getenv("VERCEL_GIT_COMMIT_SHA") or os.getenv("GITHUB_SHA"),
            "model_calls": self.calls,
            "capture_status": "captured" if self.calls else "no_llm_spans_observed",
            "report": report,
        })


def upload_workdrive(record):
    required = ["WORKDRIVE_CLIENT_ID", "WORKDRIVE_CLIENT_SECRET",
                "WORKDRIVE_REFRESH_TOKEN", "WORKDRIVE_FOLDER_ID"]
    missing = [name for name in required if not os.getenv(name)]
    if missing:
        return {"status": "not_configured", "missing": missing}
    try:
        with requests.Session() as session:
            auth = session.post("https://accounts.zoho.com/oauth/v2/token", data={
                "grant_type": "refresh_token",
                "client_id": os.environ["WORKDRIVE_CLIENT_ID"],
                "client_secret": os.environ["WORKDRIVE_CLIENT_SECRET"],
                "refresh_token": os.environ["WORKDRIVE_REFRESH_TOKEN"],
            }, timeout=15, allow_redirects=False)
            auth.raise_for_status()
            token = auth.json()["access_token"]
            name = f"{record['agent']}-{record['run_id']}.json"
            payload = json.dumps(record, ensure_ascii=False, indent=2).encode("utf-8")
            response = session.post(
                "https://www.zohoapis.com/workdrive/api/v1/upload",
                headers={"Authorization": "Zoho-oauthtoken " + token},
                data={"parent_id": os.environ["WORKDRIVE_FOLDER_ID"],
                      "override-name-exist": "false"},
                files={"content": (name, payload, "application/json")},
                timeout=25, allow_redirects=False,
            )
            response.raise_for_status()
            if not response.json().get("data"):
                return {"status": "failed", "reason": "upload_receipt_missing"}
            return {"status": "uploaded", "filename": name}
    except (requests.RequestException, ValueError, KeyError) as exc:
        return {"status": "failed", "error_type": type(exc).__name__}
