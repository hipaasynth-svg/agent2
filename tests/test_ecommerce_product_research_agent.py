"""
Tests for EcommerceProductResearchAgent.

Requires Python 3.12+ (nooa's own constraint) and a real `nooa` install --
LLM calls are stubbed with nooa.unifiedllm.fake.FakeLLMClient, so no network
access or API key is needed to run these.

    python3.12 -m venv .venv && .venv/bin/pip install -r requirements.txt pytest pytest-asyncio
    .venv/bin/pytest tests/
"""

import json

import pytest
from nooa.unifiedllm.fake import FakeLLMClient
from nooa.unifiedllm.unifiedllm import LLMResponse
from pydantic import ValidationError

from ecommerce_product_research_agent import (
    EcommerceProductResearchAgent,
    ProductResearch,
    ResearchOutcome,
)

VALID = {
    "product_idea": "Bamboo cutting board",
    "category": "Kitchen",
    "demand_signals": "Steady search volume, top-100 best seller in category",
    "data_sources": ["Amazon best-sellers rank #88 in Kitchen, retrieved 2026-08-05"],
    "competition_level": "Medium",
    "estimated_cost_range": "$4-6",
    "realistic_selling_price_range": "$18-24",
    "rough_margin_potential": "60-70%",
    "main_risks": "Commoditized, thin differentiation",
    "recommendation": "Pursue",
    "positioning_angle": "eco-friendly-bundle",
    "confidence": 0.6,
}

UNGROUNDED_PURSUE = dict(VALID, data_sources=[])


def _resp(content) -> LLMResponse:
    body = content if isinstance(content, str) else json.dumps(content)
    return LLMResponse(
        raw_response=None,
        content=body,
        tool_calls=[],
        finish_reason="stop",
        assistant_message={"role": "assistant", "content": body},
        reasoning=None,
        usage=None,
    )


def _agent(*responses) -> EcommerceProductResearchAgent:
    fake = FakeLLMClient(scripted_responses=[_resp(r) for r in responses])
    agent = EcommerceProductResearchAgent(llm=fake)
    agent.set_focus("Amazon", "kitchen gadgets")
    return agent


def test_instances_do_not_share_state():
    fake = FakeLLMClient()
    a = EcommerceProductResearchAgent(llm=fake)
    b = EcommerceProductResearchAgent(llm=fake)
    a.research_history["x"] = "poison"
    a.metrics_by_focus["x"] = "poison"
    assert b.research_history == {}
    assert b.metrics_by_focus == {}


def test_set_focus_reports_fresh_state():
    agent = _agent()
    msg = agent.set_focus("Amazon", "kitchen gadgets")
    assert "starting fresh" in msg
    assert agent.get_recent_accuracy() == 0.0


def test_product_research_rejects_ungrounded_pursue_at_construction():
    with pytest.raises(ValidationError):
        ProductResearch(**UNGROUNDED_PURSUE)


def test_product_research_allows_avoid_without_sources():
    research = ProductResearch(**dict(VALID, recommendation="Avoid", data_sources=[]))
    assert research.recommendation == "Avoid"


def test_register_research_rejects_ungrounded_pursue_as_defense_in_depth():
    agent = _agent()
    bypassed = ProductResearch.model_construct(
        id="bad1",
        recommendation="Pursue",
        data_sources=[],
        product_idea="x",
        category="y",
        demand_signals="z",
        competition_level="Low",
        estimated_cost_range="$1",
        realistic_selling_price_range="$2",
        rough_margin_potential="50%",
        main_risks="none",
        confidence=0.5,
    )
    with pytest.raises(ValueError):
        agent.register_research(bypassed)


@pytest.mark.asyncio
async def test_generate_research_end_to_end():
    agent = _agent(VALID)
    research = await agent.generate_research()
    assert research.product_idea == "Bamboo cutting board"
    assert research.id in agent.research_history


@pytest.mark.asyncio
async def test_predict_strategy_auto_retries_ungrounded_output():
    agent = _agent(UNGROUNDED_PURSUE, VALID)
    research = await agent.generate_research()
    assert research.data_sources
    assert agent._llm.call_count == 2


@pytest.mark.asyncio
async def test_find_opportunities_skips_exhausted_candidate_keeps_others():
    agent = _agent(
        VALID,
        UNGROUNDED_PURSUE, UNGROUNDED_PURSUE, UNGROUNDED_PURSUE, UNGROUNDED_PURSUE,
        VALID,
    )
    opportunities = await agent.find_opportunities(count=3)
    assert len(opportunities) == 2
    assert agent._last_find_opportunities_skipped == 1


@pytest.mark.asyncio
async def test_find_opportunities_respects_max_research_per_call_cap():
    agent = _agent(*([VALID] * 20))
    agent.max_research_per_call = 3
    opportunities = await agent.find_opportunities(count=10)
    assert len(opportunities) == 3


def test_record_outcome_promotes_and_demotes_patterns():
    agent = _agent()
    research = agent.register_research(ProductResearch(**VALID))
    angle = research.positioning_angle

    agent.record_outcome(
        ResearchOutcome(
            research_id=research.id, product_idea=research.product_idea,
            was_pursued=True, actual_result="profitable",
        )
    )
    assert angle in agent._current_metrics().winning_patterns

    for _ in range(3):
        failing = agent.register_research(ProductResearch(**dict(VALID, product_idea="another one")))
        agent.record_outcome(
            ResearchOutcome(
                research_id=failing.id, product_idea=failing.product_idea,
                was_pursued=True, actual_result="failed",
            )
        )
    assert angle in agent._current_metrics().losing_patterns
    assert angle not in agent._current_metrics().winning_patterns


def test_record_outcome_ignores_unknown_research_id():
    agent = _agent()
    agent.record_outcome(
        ResearchOutcome(research_id="does-not-exist", product_idea="x", was_pursued=False)
    )
    assert agent._current_metrics().outcome_history  # stored, just not attributed to a pattern


def test_export_import_state_round_trip_preserves_research_and_patterns():
    agent = _agent()
    research = agent.register_research(ProductResearch(**VALID))
    agent.record_outcome(
        ResearchOutcome(
            research_id=research.id, product_idea=research.product_idea,
            was_pursued=True, actual_result="profitable",
        )
    )
    blob = agent.export_state()

    restored = _agent()
    restored.import_state(blob)
    assert restored.research_history.keys() == agent.research_history.keys()
    assert (
        research.positioning_angle
        in restored._current_metrics().winning_patterns
    )


def test_normalize_trends_summarizes_series_and_citation():
    agent = _agent()
    # steadily rising series -> "rising"; citation ready for data_sources.
    signals = agent._normalize_trends("air fryer liner", "today 12-m", list(range(1, 40)), ["rising term"])
    assert len(signals) == 1
    sig = signals[0]
    assert sig["available"] is True
    assert sig["source"] == "Google Trends"
    assert sig["latest_interest"] == 39
    assert sig["trend"] == "rising"
    assert sig["rising_related_queries"] == ["rising term"]
    assert "Google Trends search interest" in sig["citation"]


def test_normalize_trends_empty_series_reports_unavailable():
    agent = _agent()
    signals = agent._normalize_trends("obscure thing", "today 12-m", [], [])
    assert signals[0]["available"] is False
    assert signals[0]["source"] == "Google Trends"


def test_trend_direction_classifies_falling_and_flat():
    agent = _agent()
    assert agent._trend_direction(list(range(40, 0, -1))) == "falling"
    assert agent._trend_direction([50] * 30) == "flat"
    assert agent._trend_direction([1, 2]) == "insufficient-data"


def test_normalize_ebay_computes_price_spread_and_competition():
    agent = _agent()
    payload = {
        "total": 1500,
        "itemSummaries": [
            {"price": {"value": "19.99", "currency": "USD"}},
            {"price": {"value": "9.50", "currency": "USD"}},
            {"price": {"value": "40.00", "currency": "USD"}},
            {"title": "no price here"},
        ],
    }
    sig = agent._normalize_ebay("silicone spatula", payload)[0]
    assert sig["available"] is True
    assert sig["active_listing_count"] == 1500
    assert sig["competition_hint"] == "High"
    assert sig["sampled_listings"] == 3
    assert sig["price_low"] == 9.5
    assert sig["price_high"] == 40.0
    assert sig["currency"] == "USD"
    assert "eBay active listings" in sig["citation"]


def test_normalize_ebay_handles_no_prices():
    agent = _agent()
    sig = agent._normalize_ebay("nothing", {"total": 5, "itemSummaries": []})[0]
    assert sig["available"] is True  # count is still a real signal
    assert sig["sampled_listings"] == 0
    assert sig["competition_hint"] == "Low"
    assert "price_low" not in sig
    assert "no prices in sample" in sig["citation"]


def test_ebay_signals_unavailable_without_credentials(monkeypatch):
    monkeypatch.delenv("EBAY_CLIENT_ID", raising=False)
    monkeypatch.delenv("EBAY_CLIENT_SECRET", raising=False)
    agent = _agent()
    signals = agent._ebay_signals("anything")  # returns before any network call
    assert len(signals) == 1
    assert signals[0]["available"] is False
    assert "EBAY_CLIENT_ID" in signals[0]["reason"]


def test_niche_metrics_are_scoped_per_focus():
    agent = _agent()
    agent.set_focus("Amazon", "kitchen gadgets")
    research = agent.register_research(ProductResearch(**VALID))
    agent.record_outcome(
        ResearchOutcome(
            research_id=research.id, product_idea=research.product_idea,
            was_pursued=True, actual_result="profitable",
        )
    )
    assert research.positioning_angle in agent._current_metrics().winning_patterns

    agent.set_focus("Amazon", "pet supplies")
    assert agent._current_metrics().winning_patterns == []


@pytest.mark.asyncio
async def test_research_from_evidence_uses_structured_prediction():
    url = "https://example.com/listing"
    agent = _agent({**VALID, "data_sources": [url], "recommendation": "Watch"})
    result = await agent.research_from_evidence(
        "Etsy", "cat art", [{"url": url, "snippet": "Advertised print price $18"}]
    )
    assert result.recommendation == "Watch"
    assert result.data_sources == [url]
