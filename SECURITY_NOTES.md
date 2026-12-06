# Security review (2026-11-30)

- `langgraph-checkpoint-postgres==3.2.1` and `langgraph-checkpoint==4.3.2` are pinned. The published namespace-boundary advisories for the Postgres saver are patched in 3.1.3 and 3.1.1 respectively; the selected versions are newer. See [GHSA-6hmw-9432-67qq](https://github.com/langchain-ai/langgraph/security/advisories/GHSA-6hmw-9432-67qq) and [GHSA-47pj-3jcm-6whg](https://github.com/langchain-ai/langgraph/security/advisories/GHSA-47pj-3jcm-6whg).
- The checkpoint library's upstream README recommends strict msgpack deserialization. Set `LANGGRAPH_STRICT_MSGPACK=true` in the backend runtime; do not serialize secrets or accept untrusted checkpoint writes.
- The inventory RPC functions are `SECURITY INVOKER`, have a fixed search path, accept constrained data only, compute prices in SQL, and are executable by `service_role` only. Facilitator reset/clock functions are excluded from `service_role` grants.
- Demo tables and checkpoint tables have RLS enabled, no permissive policies, and no `anon`/`authenticated` grants. Checkpoint tables are also not granted to `service_role`.
- Project-level Supabase security, performance, and health advisors must be checked after migrations against the explicitly selected project. Their status is recorded in `migrations/versions.md` after deployment.
