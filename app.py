"""Vercel FastAPI entrypoint. No paid work is performed at import or health check."""

import argparse
import hmac
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

import budget

app = FastAPI(title="Agent 2", docs_url=None, redoc_url=None, openapi_url=None)


class ResearchRequest(BaseModel):
    marketplace: str = Field(default="Etsy", min_length=1, max_length=80)
    niche: str = Field(default="original cat art and fine art prints", min_length=1, max_length=150)
    count: int = Field(default=1, ge=1, le=3)


@app.get("/")
@app.get("/health")
def health():
    return {
        "service": "agent2",
        "status": "ok",
        "research_enabled": os.getenv("AGENT2_RESEARCH_ENABLED") == "true",
        **budget.health(),
        "search_configured": bool(os.getenv("BRAVE_SEARCH_API_KEY") or os.getenv("BRAVE_SEARCH_API")),
        "model_configured": bool(os.getenv("ANTHROPIC_API_KEY")),
        "auth_configured": bool(os.getenv("AGENT2_API_TOKEN")),
        "persistent_storage": False,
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
        with TemporaryDirectory() as directory:
            state = Path(directory) / "state.json"
            output = Path(directory) / "report.json"
            await run(argparse.Namespace(
                marketplace=request.marketplace, niche=request.niche,
                count=request.count, state=str(state), output=str(output),
            ))
            return json.loads(output.read_text(encoding="utf-8"))
    except budget.BudgetUnavailable:
        raise HTTPException(503, "Research budget unavailable") from None
    except Exception:
        # Provider errors may contain credentials or request metadata.
        raise HTTPException(502, "Research failed") from None
