"""Private per-run audit of model message spans and WorkDrive upload.

Raw spans stay in process memory. Export only allowlisted model fields, never
arbitrary HTTP headers, tool arguments or hidden reasoning fields.
"""
import json
import os
import re
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
from uuid import uuid4

import requests
from opentelemetry.sdk.trace.export import SpanExporter, SpanExportResult

ACTIVE = ContextVar("active_research_audit", default=None)
PRIVATE = re.compile(
    r"(?i)^(?:(?:buyer|customer|contact|shipping|billing)(?:_.*)?|email|phone|address|name|"
    r"first_name|last_name|full_name|mobile|street|postal_code|apiKey|access_token|refresh_token|"
    r"authorization|password|secret|api_key|token|headers|reasoning|thinking|crm|sales_context)$"
)
SAVE = """
redis.call('SET', KEYS[1], ARGV[1], 'EX', 7776000)
redis.call('LREM', KEYS[2], 0, ARGV[2])
redis.call('LPUSH', KEYS[2], ARGV[2])
redis.call('LTRIM', KEYS[2], 0, 99)
redis.call('EXPIRE', KEYS[2], 7776000)
return 1
"""


def now():
    return datetime.now(UTC).isoformat()


def decision(reason, **details):
    audit = ACTIVE.get()
    if audit is not None:
        audit.decisions.append({"at": now(), "reason": reason, **details})


@contextmanager
def capture(provider, **fields):
    event = {"provider": provider, "started_at": now(), **fields}
    audit = ACTIVE.get()
    if audit is not None:
        target = audit.calls if provider == "anthropic" else audit.searches
        target.append(event)
    try:
        yield event
        event["status"] = "ok"
    except Exception as exc:
        event.update(status="failed", error_type=type(exc).__name__)
        raise
    finally:
        event["finished_at"] = now()


def persist(record):
    import budget

    try:
        rid = record["run_id"]
        budget.command("EVAL", SAVE, 2, "agent2:audit:" + rid, "agent2:audit:recent",
                       json.dumps(record), rid)
        return "saved"
    except budget.BudgetUnavailable:
        return "unavailable"


def retrieve(rid):
    import budget

    if not re.fullmatch("[a-f0-9]{32}", rid):
        return None
    url, token = budget.credentials()
    response = requests.post(url, json=["GET", "agent2:audit:" + rid],
                             headers={"Authorization": "Bearer " + token}, timeout=5, allow_redirects=False)
    if response.status_code != 200:
        raise ValueError
    body = response.json()
    if "error" in body:
        raise ValueError
    if body["result"] is None:
        return None
    record = json.loads(body["result"])
    if record["run_id"] != rid:
        raise ValueError
    return record


def clean_url(match):
    url = re.split(r"[?#]", match.group())[0]
    if "@" in url or re.search(r"/(?:people|profile|in|contacts|buyers)/", url, re.I):
        return "[PRIVATE_URL]"
    return url


def redact(value):
    if isinstance(value, dict):
        result = {redact(k): redact(v) for k, v in value.items() if not PRIVATE.match(str(k))}
        if value.get("type") == "tool_use" and value.get("name") == "assessment":
            result["name"] = "assessment"
        return result
    if isinstance(value, (list, tuple)):
        return [redact(v) for v in value]
    if not isinstance(value, str):
        return value
    value = re.sub(r'(?i)"(?:buyer|name|address|phone|email|token|password)"\s*:\s*"[^"]*"',
                   '"private":"[REDACTED]"', value)
    value = re.sub(r"""https?://[^\s"'<>]+""", clean_url, value)
    value = re.sub(r"[\w.+%-]+@[\w.-]+\.\w+", "[EMAIL]", value)
    value = re.sub(r"(?<!\w)(?:\+?1[ .-]?)?\(?\d{3}\)?[ .-]?\d{3}[ .-]?\d{4}(?!\w)", "[PHONE]", value)
    value = re.sub(r"(?i)\b(?:buyer|contact|customer|name|address)\s*[:=]\s*[^,;\n]+", "[PRIVATE]", value)
    value = re.sub(r"(?i)\b(?:sk-|xox[baprs]-)[\w-]{8,}", "[SECRET]", value)
    value = re.sub(r"(?i)\b(?:api[_-]?key|password|token|secret)\s*[:=]\s*[^\s,;]+", "[SECRET]", value)
    value = re.sub(r"(?i)\b\d{1,6} [\w .-]{1,55} (?:street|st|ave|road|rd|blvd|lane|ln)\b",
                   "[ADDRESS]", value)
    for key, secret in os.environ.items():
        if len(secret) >= 4 and re.search(r"KEY|TOKEN|SECRET|PASSWORD|CREDENTIAL|BRAVE_SEARCH_API$",
                                          key, re.I):
            value = value.replace(secret, "[REDACTED]")
    return re.sub(r"(?i)(bearer\s+|zoho-oauthtoken\s+)[^\s\"']+", r"\1[REDACTED]", value)


class RunAudit(SpanExporter):
    def __init__(self, agent):
        self.agent = agent
        self.run_id = uuid4().hex
        self.started_at = datetime.now(UTC).isoformat()
        self.calls = []
        self.searches = []
        self.decisions = []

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
        self.token = ACTIVE.set(self)

    def finish(self, report, status):
        ACTIVE.reset(self.token)
        return redact({
            "schema_version": 2,
            "agent": self.agent,
            "run_id": self.run_id,
            "started_at": self.started_at,
            "finished_at": datetime.now(UTC).isoformat(),
            "status": status,
            "commit": os.getenv("VERCEL_GIT_COMMIT_SHA") or os.getenv("GITHUB_SHA"),
            "model_calls": self.calls,
            "search_calls": self.searches,
            "decisions": self.decisions,
            "capture_status": "captured" if self.calls or self.searches else "no_calls",
            "report": {k: report[k] for k in ("status", "budget_warnings", "diagnostics", "skipped_count",
                                               "error_type", "evidence_summary") if k in report},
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
