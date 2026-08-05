# agent2

## E-commerce Product Research Agent

`ecommerce_product_research_agent.py` defines a [NOOA](https://pypi.org/project/nooa/)
agent that researches e-commerce product opportunities (marketplace demand,
competition, cost/margin) for one marketplace and niche at a time.

Every "Pursue" or "Watch" recommendation must cite at least one data source
in `ProductResearch.data_sources` — `Agent.register_research()` refuses to
store one that doesn't, so an ungrounded guess can't slip through as
decision-ready research (see `Agent.search_market_signals`).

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
