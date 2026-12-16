# PR 13 completion gate

All Agent 2 upgrade work belongs in this PR. Preserve existing API and authentication. No merge or production changes without owner approval.

- Durable storage with concurrency-safe history, retention and recovery.
- Authorized read-only adapters for inventory, CRM, email, analytics, search console, buyer discovery and market evidence; explicit unavailable states for missing credentials. No assumption that ChatGPT connectors are callable from Vercel.
- Five workflows: buyer, market, performance, opportunity and profit intelligence.
- Evidence provenance, timestamps, deduplication, comparable product segmentation and distinction between transactions and asking prices.
- Provider-native prompt caching, response caching, incremental retrieval and deterministic calculations.
- Enforced $20 monthly research ceiling with atomic reservations, reconciliation, warnings and fail-closed behavior.
- Auditable cost and evidence reports compatible with Art Manager; no autonomous outreach or paid SMS.
- Regression, concurrency, authorization, cache invalidation, provider failure, budget and integration tests; CI green and authorized preview verification before merge recommendation.

Current status: initial evidence classification implemented; other requirements pending. Do not represent this checklist as completed implementation.
