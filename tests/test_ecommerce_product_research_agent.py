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
