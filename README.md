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
2. Provide market-data grounding for `search_market_signals()`. It ships wired
   to two **free** sources (see below); configure at least one, or swap in
   your own feed.
3. Call `agent.export_state()` / `agent.import_state()` around runs if you
   want learned patterns and history to persist across sessions.

### Market-data grounding (`search_market_signals`)

`search_market_signals(query)` returns normalized signal dicts from two free
sources. Each signal carries an `available` flag and a ready-to-use `citation`
string for `ProductResearch.data_sources`. A source that is unconfigured,
rate-limited, or down returns a single `available: False` status signal
instead of raising, so one dead source never aborts research — the model is
expected to see the gap and lower its confidence (or recommend "Avoid")
rather than invent a number.

| Source | Gives | Setup |
| --- | --- | --- |
| **Google Trends** (via `pytrends`) | relative search interest + rising related queries (demand) | none — no key needed |
| **eBay Browse API** | live active-listing counts + price spread (competition / price) | free app keys from [developer.ebay.com](https://developer.ebay.com), exported as env vars |

```bash
# Only needed for the eBay source:
export EBAY_CLIENT_ID=your-app-id
export EBAY_CLIENT_SECRET=your-cert-id
```

`pytrends` is an *unofficial* Google Trends client — fine for research, but
know it can rate-limit or break; those cases surface as an `available: false`
signal, not a crash. Marketplace, timeframe, and eBay/sandbox base URLs are
configurable via the `google_trends_timeframe`, `ebay_marketplace_id`,
`ebay_api_base`, and `ebay_oauth_base` fields on the agent. To add another
compliant feed, write a `_*_signals(query)` helper and append it in
`search_market_signals()`.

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

## Shared executive policy

The agent's system prompt starts with the shared Master Executive Assistant policy
(`executive_policy.py`, a pinned copy of the Art Manager gateway's policy), followed by this
agent's own rules. Where the agent's rules are stricter (for example, never inventing demand
numbers), they win. `tests/test_executive_policy.py` pins the policy version and SHA-256 and
checks that every model request carries it. To update: copy the new file from the Art Manager
repo and change the pinned values in the same commit.

## Grounded research runner

Set `BRAVE_SEARCH_API_KEY` and the configured model provider key in your environment (never commit keys). Run:

```bash
python run_research.py --marketplace Etsy --niche "original cat art and fine art prints"
```

The runner retrieves bounded live search evidence, records source URLs and retrieval timestamps, rejects citations outside that evidence, caps search-only recommendations at Watch, and writes local research state and a JSON report. Search snippets are not verified sales volume or margins. This runner grounds on live Brave Search evidence; the agent's own `search_market_signals()` hook (Google Trends + eBay, see above) is a separate grounding path, so the two can be configured and run independently. Keep the state and report outside version control if they include private business information. No purchases or outreach are initiated. Scheduling and marketplace-specific demand/cost integrations are future work.

## Vercel deployment

Import the repository with root directory `.` and FastAPI framework detection. The root `app.py` exports `app`; no custom build command or output directory is needed. Python 3.12 is selected via `.python-version`. The free health endpoint reports configuration booleans only. `POST /research` requires an `Authorization: Bearer <AGENT2_API_TOKEN>` header, `AGENT2_RESEARCH_ENABLED=true`, `BRAVE_SEARCH_API_KEY`, and `ANTHROPIC_API_KEY`. Set credentials as sensitive Production environment variables on the **agent2** project, not in source. Keep research disabled until authenticated deployment testing and budget controls are complete. The endpoint returns a report and uses temporary files; durable Vercel storage and automated Vercel scheduling are not yet implemented. Do not enable both GitHub and Vercel research schedulers.
