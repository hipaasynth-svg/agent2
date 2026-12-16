"""Private sales analysis. Only aggregate CRM data leaves this module."""
import json
import os
import re
from collections import Counter
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import requests

import budget


def fetch(url, headers, body=None):
    payload = {"data": body} if url == "https://oauth2.googleapis.com/token" else {"json": body}
    response = requests.request("GET" if body is None else "POST", url, headers=headers,
                                timeout=8, allow_redirects=False, **payload)
    if response.status_code != 200:
        raise ValueError("Source unavailable")
    return response.json()


def read(*args):
    if args[0] not in {"SMEMBERS", "MGET", "GET", "LRANGE"}:
        raise ValueError
    url = os.environ["KV_REST_API_URL"].rstrip("/")
    token = os.environ["KV_REST_API_READ_ONLY_TOKEN"]
    if not url.startswith("https://") or not token:
        raise ValueError
    return fetch(url, {"Authorization": "Bearer " + token}, list(args))["result"]


def crm():
    ids = sorted(set(read("SMEMBERS", "prospects")))
    if len(ids) > 2000 or any(not re.fullmatch(r"p_[\w-]{6,40}", i) for i in ids):
        raise ValueError
    stages = Counter()
    pieces = {}
    contacted = replied = 0
    for start in range(0, len(ids), 50):
        batch = ids[start:start + 50]
        rows = read("MGET", *["prospect:" + i for i in batch])
        for key, raw in zip(batch, rows, strict=True):
            row = json.loads(raw)
            stage = row["stage"]
            if row["id"] != key or stage not in (
                "new", "contacted", "replied", "interested", "negotiating", "won", "lost", "do_not_contact"
            ):
                raise ValueError
            stages[stage] += 1
            sent = bool(row.get("last_contacted_at"))
            answered = sent and bool(row.get("last_reply_at"))
            contacted += sent
            replied += answered
            if stage == "do_not_contact":
                continue
            for piece in set(row.get("piece_ids", [])):
                piece = str(piece)
                stats = pieces.setdefault(piece, Counter())
                stats["linked"] += 1
                stats["responded"] += int(answered)
                stats["open_interest"] += int(stage in ("interested", "negotiating"))
                stats["won"] += int(stage == "won")
    return {"total": len(ids), "stages": stages, "contacted_with_timestamp": contacted,
            "contacts_with_reply_timestamp": replied,
            "reply_pct": round(100 * replied / contacted, 2) if contacted else None, "pieces": pieces}


def inventory():
    data = fetch("https://www.codycarlson.art/api/gallery", {})
    return [{"id": str(p["id"]), "title": p["title"], "price": p.get("price"), "kind": kind}
            for kind in ("paintings", "sculptures") for p in data[kind]
            if p.get("status") == "available" and p["title"].strip().casefold() != "big buffalo"]


def profit():
    month = budget.month_key().split(":")[-1]
    data = fetch("https://www.codycarlson.art/api/studio",
                 {"x-studio-assistant-token": os.environ["STUDIO_ASSISTANT_READ_TOKEN"]},
                 {"action": "assistant-summary", "month": month})
    if data["month"] != month or data["currency"] != "USD" or data["schemaVersion"] != 1:
        raise ValueError
    b = data["budget"]
    complete = data["stripe"] == "ok" and b["earned"] is not None and b["spent"] is not None
    return {"month": month, "stripe": data["stripe"], "studio_spending_usd": b["spent"],
            "earned_usd": b["earned"] if complete else None,
            "earned_less_recorded_spend_usd": round(b["earned"] - b["spent"], 2) if complete else None,
            "tracked_pieces": [p for p in data["economics"]["pieces"] if p.get("tracked")]}


def google(search):
    token = fetch("https://oauth2.googleapis.com/token", {}, {
        "grant_type": "refresh_token", "refresh_token": os.environ["GOOGLE_REFRESH_TOKEN"],
        "client_id": os.environ["GOOGLE_CLIENT_ID"], "client_secret": os.environ["GOOGLE_CLIENT_SECRET"],
    })["access_token"]
    headers = {"Authorization": "Bearer " + token}
    if search:
        from datetime import timedelta

        end = datetime.now(ZoneInfo("America/Chicago")).date() - timedelta(days=3)
        return fetch("https://www.googleapis.com/webmasters/v3/sites/sc-domain%3Acodycarlson.art/"
                     "searchAnalytics/query", headers,
                     {"startDate": str(end - timedelta(days=27)), "endDate": str(end),
                      "dimensions": ["query"], "rowLimit": 20}).get("rows", [])
    prop = os.environ["GA4_PROPERTY_ID"]
    if not prop.isdigit():
        raise ValueError
    result = fetch(f"https://analyticsdata.googleapis.com/v1beta/properties/{prop}:runReport", headers,
                   {"dateRanges": [{"startDate": "28daysAgo", "endDate": "yesterday"}],
                    "dimensions": [{"name": "sessionDefaultChannelGroup"}],
                    "metrics": [{"name": n} for n in ("sessions", "ecommercePurchases", "purchaseRevenue")]})
    return {k: result.get(k) for k in ("dimensionHeaders", "metricHeaders", "rows", "metadata")}


def discovery():
    data = fetch("https://api.apollo.io/api/v1/mixed_people/api_search",
                 {"X-Api-Key": os.environ["APOLLO_API_KEY"]},
                 {"person_titles": ["owner", "practice manager", "practice director"],
                  "person_locations": ["United States"], "q_keywords": "veterinary",
                  "page": 1, "per_page": 20})
    return [{"organization": (p.get("organization") or {}).get("name"), "title": p.get("title"),
             "candidate_id": p["id"]} for p in data["people"]]


def market():
    report = json.loads(read("GET", "agent2:latest_report"))
    rows = report["report"]["evidence"]
    return {"saved_at": report["saved_at"], "sales_verified": False,
            "links": list(dict.fromkeys(r["url"] for r in rows if r["url"].startswith("https://")))[:30]}


def summary(bridge=False):
    from concurrent.futures import ThreadPoolExecutor

    sources = {"crm": crm, "inventory": inventory, "studio": profit, "market": market,
               "analytics": lambda: google(False), "search_console": lambda: google(True),
               "apollo": discovery}
    if bridge:
        sources = {k: sources[k] for k in ("crm", "inventory")}
    data = {}
    with ThreadPoolExecutor(max_workers=7) as pool:
        jobs = {k: pool.submit(fn) for k, fn in sources.items()}
        for k, job in jobs.items():
            try:
                data[k] = job.result()
            except Exception:
                data[k] = None
    pipeline = data["crm"]
    pieces = pipeline.pop("pieces") if pipeline else {}
    opportunities = None
    if pipeline and data["inventory"] is not None:
        opportunities = [{**item, "crm": dict(pieces[item["id"]])} for item in data["inventory"]
                         if item["id"] in pieces]
        opportunities.sort(key=lambda p: (p["crm"]["open_interest"], p["crm"]["responded"]), reverse=True)
    if bridge:
        return {"pipeline": pipeline, "linked_outcomes": opportunities,
                "inventory_count": len(data["inventory"]) if data["inventory"] is not None else None,
                "unavailable": [k for k, v in data.items() if v is None]}
    return {"generated_at": datetime.now(UTC).isoformat(),
            "unavailable": [k for k, v in data.items() if v is None],
            "buyer": {"pipeline": pipeline, "unverified_veterinary_candidates": data["apollo"]},
            "market": data["market"], "performance": {"ga4": data["analytics"],
                                                      "search_console": data["search_console"]},
            "opportunity": {"inventory": data["inventory"], "linked_outcomes": opportunities},
            "profit": data["studio"]}
