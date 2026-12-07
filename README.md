# agent2

## E-commerce Product Research Agent

`ecommerce_product_research_agent.py` defines a [NOOA](https://pypi.org/project/nooa/)
agent that researches e-commerce product opportunities (marketplace demand,
competition, cost/margin) for one marketplace and niche at a time.

Every "Pursue" or "Watch" recommendation must cite at least one data source
in `ProductResearch.data_sources`. This is enforced at the schema level (a
`model_validator` on `ProductResearch`), not just in `register_research()`
as a runtime check — NOOA's PREDICT strategy automatically retries a draft
that fails this, with the error fed back to the model, instead of the
mistake only surfacing after generation already "succeeded." `register_research()`
re-checks it as defense in depth for objects that reach it some other way.

**Requires Python >=3.12** — that's what `nooa` itself requires.

Before running it for real:

1. Set an API key for whatever model `get_llm_client(...)` is configured for.
2. Implement `search_market_signals()` against a real market-data source
   (marketplace search/best-sellers API, a licensed keyword/trends tool, or
   another feed you have the legal/ToS right to use — this file intentionally
   does not hardcode a scraper).
3. Call `agent.export_state()` / `agent.import_state()` around runs if you
   want learned patterns and history to persist across sessions.

```bash
pip install -r requirements.txt
```

```python
import asyncio
from ecommerce_product_research_agent import EcommerceProductResearchAgent

async def main():
    agent = EcommerceProductResearchAgent()
    print(agent.set_focus("Amazon", "kitchen gadgets"))
    report = await agent.daily_cycle()
    print(report)

asyncio.run(main())
```

### Development

```bash
pip install -r requirements-dev.txt
ruff check .
pytest tests/ -v
```

CI (`.github/workflows/ci.yml`) runs lint + the full test suite on every
push/PR, including `tests/test_ecommerce_product_research_agent.py`, which
exercises the real `EcommerceProductResearchAgent` NOOA class end to end
using `nooa.unifiedllm.fake.FakeLLMClient` — constructing it needs no
network access or model credentials (`get_llm_client()` only builds routing
config), so there's no reason to skip testing it for real.

## Grounded research runner

Set `BRAVE_SEARCH_API_KEY` and the configured model provider key in your environment (never commit keys). Run:

```bash
python run_research.py --marketplace Etsy --niche "original cat art and fine art prints"
```

The runner retrieves bounded live search evidence, records source URLs and retrieval timestamps, rejects citations outside that evidence, caps search-only recommendations at Watch, and writes local research state and a JSON report. Search snippets are not verified sales volume or margins. The original agent's direct search hook is still a placeholder; use the runner for this first integration. Keep the state and report outside version control if they include private business information. No purchases or outreach are initiated. Scheduling and marketplace-specific demand/cost integrations are future work.
