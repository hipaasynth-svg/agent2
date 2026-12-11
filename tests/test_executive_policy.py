"""Agent 2 runs under the shared Master Executive Assistant policy (vendored, pinned copy)."""

import json

import pytest
from nooa.unifiedllm.fake import FakeLLMClient
from nooa.unifiedllm.unifiedllm import LLMResponse

import executive_policy
from ecommerce_product_research_agent import EcommerceProductResearchAgent

# Pinned to the source of truth in hipaasynth-svg/art-manager (gateway/assistant/executive_policy.py).
# When the policy changes there, copy the file here and update both values in the same change.
PINNED_VERSION = "2026-12-11.1"
PINNED_SHA256 = "c3b06197271c8c53ba347be4c64d416758be1fe9887ab2bdd68ed5c4d271e3d2"

VALID = {
    "product_idea": "Bamboo cutting board", "category": "Kitchen",
    "demand_signals": "Steady search volume",
    "data_sources": ["Amazon best-sellers rank #88, retrieved 2026-08-05"],
    "competition_level": "Medium", "estimated_cost_range": "$4-6", "realistic_selling_price_range": "$18-24",
    "rough_margin_potential": "60-70%", "main_risks": "Commoditized", "recommendation": "Watch",
    "positioning_angle": "eco-friendly-bundle", "confidence": 0.6,
}


def test_vendored_policy_matches_the_pinned_version():
    assert executive_policy.POLICY_VERSION == PINNED_VERSION
    assert executive_policy.POLICY_SHA256 == PINNED_SHA256
    assert executive_policy.HEADER == f"MASTER EXECUTIVE ASSISTANT POLICY (version {PINNED_VERSION})"


def test_policy_comes_first_and_the_agent_hard_rules_stay():
    agent = EcommerceProductResearchAgent(llm=FakeLLMClient())
    prompt = agent._resolve_system_prompt()
    assert prompt.startswith(executive_policy.HEADER)
    assert prompt.index("10. Security and authorization") < prompt.index("AGENT INSTRUCTIONS")
    rules = prompt.split("AGENT INSTRUCTIONS", 1)[1]
    assert "Never invent or estimate demand, sales, or ranking numbers from memory." in rules
    assert "the stricter rule wins" in prompt


@pytest.mark.asyncio
async def test_every_model_request_carries_the_policy():
    body = json.dumps(VALID)
    fake = FakeLLMClient(scripted_responses=[LLMResponse(
        raw_response=None, content=body, tool_calls=[], finish_reason="stop",
        assistant_message={"role": "assistant", "content": body}, reasoning=None, usage=None)])
    agent = EcommerceProductResearchAgent(llm=fake)
    agent.set_focus("Etsy", "original cat art")
    await agent.generate_research()
    assert fake.calls
    sent = json.dumps([dict(m) for m in fake.calls[0].messages], default=str)
    assert executive_policy.HEADER in sent and "Never bypass email approval" in sent
