"""Vercel FastAPI entrypoint. No paid work is performed at import or health check."""

import argparse
import asyncio
import hmac
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

import budget
import reports
import sales

app = FastAPI(title="Agent 2", docs_url=None, redoc_url=None, openapi_url=None)


class ResearchRequest(BaseModel):
    marketplace: str = Field(default="Etsy", min_length=1, max_length=80)
    niche: str = Field(default="original cat art and fine art prints", min_length=1, max_length=150)
    count: int = Field(default=1, ge=1, le=3)


@app.get("/")
@app.get("/health")
def health():
    status = budget.health()
    budget_ready = status["month_spent_usd"] is not None
    return {
        "service": "agent2",
        "status": "ok",
        "research_enabled": os.getenv("AGENT2_RESEARCH_ENABLED") == "true",
        **status,
        "search_configured": bool(os.getenv("BRAVE_SEARCH_API_KEY") or os.getenv("BRAVE_SEARCH_API")),
        "model_configured": bool(os.getenv("ANTHROPIC_API_KEY")),
        "auth_configured": bool(os.getenv("AGENT2_API_TOKEN")),
        "persistent_storage": bool(os.getenv("KV_REST_API_READ_ONLY_TOKEN") and budget_ready),
    }


@app.post("/research")
async def research(request: ResearchRequest, authorization: str = Header(default="")):
    token = os.getenv("AGENT2_API_TOKEN", "")
    if not token or not hmac.compare_digest(authorization.encode(), ("Bearer " + token).encode()):
        raise HTTPException(401, "Unauthorized")
    if os.getenv("AGENT2_RESEARCH_ENABLED") != "true":
        raise HTTPException(503, "Research disabled")
    if not (os.getenv("BRAVE_SEARCH_API_KEY") or os.getenv("BRAVE_SEARCH_API")):
        raise HTTPException(503, "Research credentials missing")
    if not os.getenv("ANTHROPIC_API_KEY"):
        raise HTTPException(503, "Research credentials missing")
    # Lazy import keeps health independent of the model provider.
    from run_research import run

    try:
        hit = reports.cached(request)
        if hit:
            hit["sales_context"] = await asyncio.to_thread(sales.summary, bridge=True)
            return hit
        with TemporaryDirectory() as directory:
            state = Path(directory) / "state.json"
            output = Path(directory) / "report.json"
            await run(argparse.Namespace(
                marketplace=request.marketplace, niche=request.niche,
                count=request.count, state=str(state), output=str(output),
            ))
            result = json.loads(output.read_text(encoding="utf-8"))
            try:
                reports.save(request, result)
            except budget.BudgetUnavailable:
                result["history_warning"] = "Report storage unavailable"
            if os.getenv("KV_REST_API_READ_ONLY_TOKEN"):
                result["sales_context"] = await asyncio.to_thread(sales.summary, bridge=True)
            return result
    except budget.BudgetUnavailable:
        raise HTTPException(503, "Research budget unavailable") from None
    except Exception:
        # Provider errors may contain credentials or request metadata.
        raise HTTPException(502, "Research failed") from None


@app.get("/intelligence")
@app.get("/research/history")
def intelligence(request: Request, authorization: str = Header(default="")):
    token = os.getenv("AGENT2_API_TOKEN", "")
    if not token or not hmac.compare_digest(authorization.encode(), ("Bearer " + token).encode()):
        raise HTTPException(401, "Unauthorized")
    try:
        data = reports.history() if request.url.path.endswith("/history") else sales.summary()
        return JSONResponse(data, headers={"Cache-Control": "private, no-store"})
    except Exception:
        raise HTTPException(503, "Data unavailable") from None


@app.get("/research/audit/{run_id}")
def research_audit(run_id: str, authorization: str = Header(default="")):
    token = os.getenv("AGENT2_API_TOKEN", "")
    if not token or not hmac.compare_digest(authorization.encode(), ("Bearer " + token).encode()):
        raise HTTPException(401, "Unauthorized")
    from run_audit import retrieve

    try:
        record = retrieve(run_id)
    except Exception:
        raise HTTPException(503, "Audit storage unavailable") from None
    if record is None:
        raise HTTPException(404, "Audit not found")
    return JSONResponse(record, headers={"Cache-Control": "private, no-store"})
