"""Run a grounded, bounded research session and save an auditable report."""

import argparse
import asyncio
import json
import os
import tempfile
from pathlib import Path

from nooa.errors import NemoOOAgentsError

from ecommerce_product_research_agent import EcommerceProductResearchAgent
from evidence_quality import classify_evidence, evidence_summary
from market_data import search_signals
from run_audit import RunAudit, upload_workdrive


def atomic_write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, delete=False
    ) as stream:
        temporary = Path(stream.name)
        stream.write(content)
    try:
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


async def _run(args: argparse.Namespace) -> None:
    from research_ledger import require_paid_backend

    require_paid_backend()
    evidence = []
    for topic in ("listing prices original artwork", "buyer reviews complaints", "demand sold listings"):
        for item in search_signals(f"{args.marketplace} {args.niche} {topic}", count=5):
            evidence.append({**item, "research_topic": topic})
    evidence = classify_evidence(evidence)
    if not evidence:
        raise RuntimeError("No live evidence returned; no recommendations generated")
    agent = EcommerceProductResearchAgent()
    state = Path(args.state)
    if state.exists():
        agent.import_state(state.read_text(encoding="utf-8"))
    agent.set_focus(args.marketplace, args.niche)
    allowed = {item["url"] for item in evidence}
    results = []
    skipped = 0
    diagnostics = []
    for _ in range(max(1, min(args.count, 5))):
        try:
            research = await agent.research_from_evidence(args.marketplace, args.niche, evidence)
        except (NemoOOAgentsError, ValueError) as exc:
            skipped += 1
            diagnostics.append({"reason": "generation_failed", "error_type": type(exc).__name__})
            continue
        if not set(research.data_sources).issubset(allowed):
            skipped += 1
            diagnostics.append({"reason": "citation_not_in_evidence"})
            continue
        # Search snippets alone cannot justify a purchase or launch.
        if research.recommendation == "Pursue":
            research = research.model_copy(update={"recommendation": "Watch"})
        research = research.model_copy(update={"requires_human_review": True})
        agent.register_research(research)
        results.append(research.model_dump(mode="json"))
    report = {
        "marketplace": args.marketplace,
        "niche": args.niche,
        "evidence": evidence,
        "evidence_summary": evidence_summary(evidence),
        "recommendations": results,
        "skipped_count": skipped,
        "diagnostics": diagnostics,
        "status": "complete" if results else "no_valid_candidates",
        "limitations": "Search snippets only; sales, demand volume and margins not independently verified.",
    }
    atomic_write(state, agent.export_state())
    atomic_write(Path(args.output), json.dumps(report, indent=2))
    print(f"Saved {len(results)} research candidates to {args.output}")


async def run(args: argparse.Namespace) -> None:
    audit = RunAudit("agent2")
    audit.start()
    report = {}
    status = "failed"
    try:
        await _run(args)
        report = json.loads(Path(args.output).read_text(encoding="utf-8"))
        status = report.get("status", "unknown")
    except Exception as exc:
        report = {"status": "failed", "recommendations": [], "error_type": type(exc).__name__}
    finally:
        record = audit.finish(report, status)
        archive = upload_workdrive(record)
        # Preserve evidence and audit in the authenticated response / Redis bridge.
        report["audit"] = record
        report["workdrive_archive"] = archive
        atomic_write(Path(args.output), json.dumps(report, indent=2))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--marketplace", default="Etsy")
    parser.add_argument("--niche", default="original cat art and fine art prints")
    parser.add_argument("--count", type=int, default=3)
    parser.add_argument("--state", default="research_state.json")
    parser.add_argument("--output", default="research_report.json")
    asyncio.run(run(parser.parse_args()))


if __name__ == "__main__":
    main()
