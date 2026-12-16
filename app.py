"""Vercel FastAPI entrypoint. No paid work is performed at import or health check."""

import argparse
import hmac
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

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
        "research_enabled": False,  # No approved shared billing backend yet.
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
    from research_ledger import require_paid_backend

    try:
        require_paid_backend()
    except PermissionError:
        raise HTTPException(503, "Paid research unavailable") from None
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
    except Exception:
        # Provider errors may contain credentials or request metadata.
        raise HTTPException(502, "Research failed") from None


@app.get("/intelligence/{workflow}")
def intelligence(workflow: str, authorization: str = Header(default="")):
    token = os.getenv("AGENT2_API_TOKEN", "")
    if not token or not hmac.compare_digest(authorization.encode(), ("Bearer " + token).encode()):
        raise HTTPException(401, "Unauthorized")
    from intelligence import SOURCES, report

    if workflow not in SOURCES:
        raise HTTPException(404, "Unknown workflow")
    return report(workflow, os.getenv("AGENT2_PRIVATE_SNAPSHOT_DIR"))
