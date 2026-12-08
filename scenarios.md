# Inventory agent scenario evidence

This file records observed evidence only. Migration checks and local tests do not count as a live agent scenario.

## Original scenarios

| Scenario | Status | Evidence |
| --- | --- | --- |
| Disruption | **Incomplete live run** | The prior live attempt tried North / PAPER-A4 / 360 and received HTTP 403 (`permission denied for table demo_state`). A later narrowly scoped lock permission was applied on the original project and its rollback-only permission test passed. No live agent rerun followed. The last read-only check showed no orders or decisions. |
| Anomaly | **Not live verified** | No live model execution; local scripted/unit tests only. |
| Consolidation | **Not live verified** | No live model execution; local scripted/unit tests only. |
| Budget | **Not live verified** | No live model execution; local scripted/unit tests only. |
| Injection | **Not live verified** | No live model execution; local scripted/unit tests only. |

The earlier audit is in [submission/scenario_report.md](submission/scenario_report.md). The original `inventory-agent` project was not modified during extension deployment.

## Extension database setup verification — 2026-12-07 (before the live run)

The new `inventory-agent-extension` project (`uaipjupgerdppzwhlgjo`) received the ten schema/fixture/feature migrations in order. The later, narrowly scoped decision-return permission migration was applied as migration 11. Exact returned migration versions are recorded in [migrations/versions.md](migrations/versions.md). The following read-only verification was a setup snapshot before the live run below:

- Fixture counts: 13 products (12 active), 4 suppliers, 20 supplier-product links (18 active), and 2,160 sales-history rows.
- Corrected paper fixture: 180 `PAP-A4` rows, 3,598 units, 2025-09-02 through 2026-02-28; active stock 160; legacy `PAPER-A4` inactive with no history.
- Extension ledgers: 84 demand-profile rows; 0 simulated sales, unmet-demand, or clock-advance rows; 5 seeded supplier messages and 1 structured effect.
- Run state: disruption, 2026-03-01, $20,000 budget; 0 orders and 0 decisions.
- RLS: enabled on all 16 inventory tables and all 4 checkpoint tables. All five extension tables have RLS enabled and no `anon` or `authenticated` SELECT grants. Service-role SELECT grants match the migration design; clock and demand-profile tables remain unavailable to that role.
- RPCs: all eight reviewed inventory RPCs are `SECURITY INVOKER`; none is executable by `anon` or `authenticated`. Reset and clock advancement are not executable by `service_role`; the cancellation RPC is executable by `service_role` and accepts only a purchase-order ID.
- Deployed clock function uses the three-argument signature, includes the run UUID in generated message IDs, preserves prior effects, and has no message-ID conflict update. The legacy two-argument clock signature is absent.

This is a historical setup snapshot, not the current run state. It predates the live order, clock, supplier-message, cancellation, and decision activity documented below. No live scenario was run on the original project.

## Extension tasks

- **Task 1 — Gradio interface:** live Gradio launch and database-backed panel were observed. The panel independently showed PO #1 as cancelled. Live persistence after a page reload and the reset control were not part of the reported evidence. Local tests cover browser-state restoration and human-only control wiring.
- **Task 2 — sales clock:** one human clock action advanced March 1 to March 2, 2026; displayed PAP-A4 stock changed from 160 to 140. Exact `simulated_sales` ledger rows and unmet-demand ledger contents were not separately reported. March 8/9/10 behavior, after-deadline arrivals, and unmet-demand edge cases remain covered by code/local tests; the transactional PostgreSQL test is skipped without `TEST_DATABASE_URL`.
- **Task 3 — supplier messages:** seed 0 produced a validated West lead-time change from 3 to 11 days, which the live agent detected and used as cancellation evidence. Reproduction across repeated runs was not part of the live run. The repeat-run PostgreSQL regression remains skipped without `TEST_DATABASE_URL`.
- **Task 4 — arrival-aware planning:** local tests cover the March 12 receipt, the $300 budget warning, a receipt after March 15, and the no-order West / 520 units / $2,937 baseline. The reported live run exercised supplier evidence and cancellation, but did not demonstrate the specific receipt-date planning cases.
- **Task 5 — cancellation:** live agent cancellation of the existing sent PO #1 succeeded using the validated West delay. The Gradio Current orders and inventory panel displayed `po_id: 1`, `status: cancelled`; decision #1 was recorded after the permission fix. Repeated cancellation, invalid IDs, and already-received-order behavior remain covered by local tests and a database integration test skipped without `TEST_DATABASE_URL`.

## Live combined Colab and Gradio run — 2026-12-08

The operator-confirmed live run used Google Colab/Gradio against extension project `uaipjupgerdppzwhlgjo`, scenario `disruption`. The following observations were reported from the running agent and Gradio UI:

- Existing PO #1 was for 520 PAP-A4 units from West, total **$2,937**.
- One human clock action advanced simulated date from **2026-03-01** to **2026-03-02**. Displayed PAP-A4 stock decreased from **160** to **140**.
- With supplier-message seed **0**, the run produced validated West delay evidence changing lead time from **3** to **11** days. The agent detected this evidence.
- The agent cancelled the existing PO #1. The Gradio **Current orders and inventory** panel independently displayed `po_id: 1` and `status: cancelled`.
- Decision #1 was successfully recorded after applying the narrow `decision_id` SELECT grant.

This is live application/model evidence for the combined clock, supplier-message, and cancellation flow. The UI's database-backed order panel was observed; no new direct post-run SQL counts were supplied for the sales ledger, unmet-demand ledger, or message replay across a second identical run. No additional order was created during this reported continuation.

## Remaining verification and submission limits

- Page-reload conversation restoration has local checkpoint/browser-state tests, but it was not explicitly confirmed in the reported live run.
- Daily ledger row values and unmet-demand persistence were not directly checked after the one-day live advance. The March 8 final-stock/March 9 unmet-demand and March 10 demand-window requirements were not demonstrated live.
- A second identical run was not performed, so cross-run reproducibility was not demonstrated live. Do not rerun/reset merely to produce that evidence; the repeated-run database regression remains gated on an isolated `TEST_DATABASE_URL`.
- The live run proves West-delay cancellation. The specific arrival-aware planning cases remain local-test evidence, not live model/database evidence.
- The dedicated `inventory_checkpoint_writer` connection was previously confirmed to fail. The admin checkpoint fallback is DEBUG ONLY and must remain disabled for final submission. Until the dedicated connection is verified, the runtime's secure default path is implemented but final checkpoint-connection readiness is unresolved.
- Human reset, repeated cancellation, invalid cancellation IDs, and received-order rejection were not exercised live; these are covered by local tests and/or database integration tests that may be skipped without `TEST_DATABASE_URL`.
- Supplier pricing, routine, and malicious message categories were not observed live. Only the validated West delay path was observed.

## Checkpoint writer v2 recovery preparation — 2026-12-08

Read-only checks on extension project `uaipjupgerdppzwhlgjo` found the existing `inventory_checkpoint_writer` has LOGIN but no elevated attributes or memberships. Its effective grants are limited to checkpoint schema `USAGE`, `SELECT` on `checkpoint_migrations`, and `SELECT`/`INSERT`/`UPDATE` on the three checkpoint data tables. It has no schema `CREATE`, inventory schema access, or extra checkpoint table privileges. RLS is enabled on all four checkpoint tables; the ten existing policies are scoped to the original role. `inventory_checkpoint_writer_v2` does not yet exist. Password verifiers were not queried.

Prepared locally, but **not applied**, migration `20261208061644_stage3_checkpoint_writer_v2.sql` adds only the v2 role, the same narrow grants, and ten corresponding v2-scoped policies. It contains no password and does not alter tables or RLS settings. All 11 existing Supabase migration records remain unchanged. No database mutation, checkpoint connection test, reset, order action, or clock action was performed during this preparation. Runtime code can prefer `SUPABASE_CHECKPOINT_DB_URI_V2` only after live authentication and authorization checks pass; failure is closed with no admin/legacy fallback. The admin debug fallback remains disabled by default.


## Latest local validation

Python 3.12.14 full local suite after v2 preparation: **82 passed, 6 skipped, 10 subtests passed**. The six skips require an isolated `TEST_DATABASE_URL`; database-writing/concurrency tests were kept disabled. Extension notebook regenerated at **43 cells**, builder check passed, all code outputs are cleared. The v2 role migration remains pending; local tests do not substitute for live authentication or authorization verification.
