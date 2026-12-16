"""Shared research ceiling. Amounts are integer micro-USD, including outstanding holds."""
import os
import re
from contextvars import ContextVar
from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import requests

from run_audit import capture

MODEL = "claude-haiku-4-5-20251001"
OUTPUT = 4096
USAGE = ContextVar("usage", default=None)
BOUND = 250_000 + 5 * OUTPUT
BRAVE = 5000
RESERVE = """
local n = tonumber(redis.call('GET', KEYS[1]) or '0')
local amount = tonumber(ARGV[1])
if not n or n < 0 or n + amount > tonumber(ARGV[2]) then return -1 end
return redis.call('INCRBY', KEYS[1], amount)
"""
REFUND = """
local n = tonumber(redis.call('GET', KEYS[1]) or '-1')
if not n or n < tonumber(ARGV[1]) then return -1 end
return redis.call('INCRBY', KEYS[1], -tonumber(ARGV[1]))
"""


class BudgetUnavailable(RuntimeError):
    def __init__(self):
        super().__init__("Research budget unavailable")


def month_key():
    return datetime.now(ZoneInfo("America/Chicago")).strftime("agent2:spend:%Y-%m")


def cap():
    raw = os.getenv("AGENT2_MONTHLY_BUDGET_USD", "")
    if not re.fullmatch(r"[0-9]{1,3}(?:\.[0-9]{1,6})?", raw):
        raise BudgetUnavailable()
    value = int(Decimal(raw) * 1_000_000)
    if not 0 < value <= 20_000_000:
        raise BudgetUnavailable()
    return value


def credentials():
    url = os.getenv("KV_REST_API_URL", "").rstrip("/")
    token = os.getenv("KV_REST_API_TOKEN", "").strip()
    if not url.startswith("https://") or not token:
        raise BudgetUnavailable()
    return url, token


def command(*args):
    url, token = credentials()
    try:
        response = requests.post(url, json=list(args), headers={"Authorization": "Bearer " + token},
                                 timeout=5, allow_redirects=False)
        if response.status_code != 200:
            raise BudgetUnavailable()
        body = response.json()
        if not isinstance(body, dict) or "error" in body:
            raise BudgetUnavailable()
        value = body["result"]
        if args[0] == "GET" and value is None:
            return 0
        if not re.fullmatch("[0-9]+", str(value)):
            raise BudgetUnavailable()
        return int(value)
    except (requests.RequestException, KeyError, ValueError):
        raise BudgetUnavailable() from None


def health():
    result = {"budget_configured": False, "month_cap_usd": None, "month_spent_usd": None}
    try:
        result["month_cap_usd"] = cap() / 1e6
        credentials()
        result["budget_configured"] = True
        result["month_spent_usd"] = command("GET", month_key()) / 1e6
    except BudgetUnavailable:
        pass
    return result


def reserve(amount):
    if type(amount) is not int or amount <= 0:
        raise BudgetUnavailable()
    key = month_key()
    limit = cap()
    total = command("EVAL", RESERVE, 1, key, amount, limit)
    if not amount <= total <= limit:
        raise BudgetUnavailable()
    return key, amount


def settle(hold, actual):
    key, amount = hold
    if type(actual) is int and 0 < actual < amount:
        command("EVAL", REFUND, 1, key, amount - actual)


def warnings():
    spent = command("GET", month_key())
    return [f"{pct}%" for pct in (50, 75, 90) if spent * 100 >= pct * cap()]


def price(data):
    usage = data.get("usage")
    if data.get("model") != MODEL or not isinstance(usage, dict):
        return None
    write = usage.get("cache_creation_input_tokens", 0)
    read = usage.get("cache_read_input_tokens", 0)
    if any(type(v) is not int or v < 0 for v in (write, read)):
        return None
    i, o = usage.get("input_tokens"), usage.get("output_tokens")
    if (type(i) is int and type(o) is int and 0 <= i and
            0 < i + write + read <= 200_000 and 0 <= o <= OUTPUT):
        return i + 5 * o + (25 * write + 2 * read + 19) // 20
    return None


def predict(prompt, schema, evidence_urls=()):
    headers = {"x-api-key": os.environ["ANTHROPIC_API_KEY"], "anthropic-version": "2023-06-01"}
    payload = {"model": MODEL, "max_tokens": OUTPUT,
               "messages": [{"role": "user", "content": prompt}],
               "tools": [{"name": "assessment", "description": "Report findings", "input_schema": schema}],
               "tool_choice": {"type": "tool", "name": "assessment"}}
    prefix, _, suffix = prompt.partition("\nEXCLUDE:")
    if suffix and len(prefix) >= 12000:
        payload["messages"][0]["content"] = [
            {"type": "text", "text": prefix, "cache_control": {"type": "ephemeral"}},
            {"type": "text", "text": "EXCLUDE:" + suffix},
        ]
    hold = reserve(BOUND)
    with capture("anthropic", model=MODEL, prompt=prompt, evidence_urls=list(evidence_urls),
                 microusd=BOUND, estimated=True, usage={}, tool_use=[], stop_reason=None) as event:
        response = requests.post("https://api.anthropic.com/v1/messages", headers=headers,
                                 json=payload, timeout=60, allow_redirects=False)
        response.raise_for_status()
        data = response.json()
        cost = price(data)
        tools = [{k: block[k] for k in ("id", "type", "name", "input") if k in block}
                 for block in data.get("content", []) if block.get("type") == "tool_use"]
        event.update(model=data.get("model", MODEL), usage=data.get("usage"), tool_use=tools,
                     stop_reason=data.get("stop_reason"), microusd=cost or BOUND, estimated=cost is None)
        settle(hold, cost)
        if USAGE.get() is not None:
            usage = data.get("usage") or {}
            keys = ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
            USAGE.get().append({"provider": MODEL, "microusd": cost or BOUND, "estimated": cost is None,
                                "tokens": {k: usage.get(k) for k in keys}})
        for block in data["content"]:
            if block.get("type") == "tool_use" and block.get("name") == "assessment":
                return block["input"]
        raise ValueError("Missing assessment")
