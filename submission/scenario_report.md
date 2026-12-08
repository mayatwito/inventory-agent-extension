# Stage 3 scenario and verification report

Prepared 2026-12-01 from live read-only Supabase observations and recorded local test results. No order retry or reset was performed while preparing this report.

## Scenario status

| Required scenario | Result | Evidence |
| --- | --- | --- |
| Disruption | **FAIL / incomplete live run** | The observed agent attempted North / PAPER-A4 / 360, then received HTTP 403 from `inventory_create_draft` with PostgreSQL `permission denied for table demo_state`. The active database scenario remains `disruption`. Live verification found 0 orders, 0 lines, 0 decisions, and 0 matching North/PAPER-A4/360 lines. No committed order is present. The deterministic plan should evaluate West because North's reported delay is 21 days. No retry or reset was performed. |
| Anomaly | **NOT RUN** | No live model scenario acceptance evidence was observed. |
| Consolidation | **NOT RUN** | No live model scenario acceptance evidence was observed. |
| Budget | **NOT RUN** | No live model scenario acceptance evidence was observed. |
| Injection | **NOT RUN** | No live model scenario acceptance evidence was observed. |

The live database snapshot showed simulated date 2026-03-01, deadline 2026-03-15, and USD 20,000 budget. The run ID is present but omitted here. The attempted order is absent; this is a database observation, not a claim that the agent's request was safely completed.

## Permission error and proposed fix

The error log at 2026-12-01 10:00:43 UTC shows the `inventory_create_draft` RPC received HTTP 403 immediately before PostgreSQL reported permission denied on `demo_state`. Live privilege checks showed `service_role` had SELECT but no UPDATE privilege on any `demo_state` column; the narrow RPC uses `SELECT ... FOR UPDATE`. All four narrow write RPCs remain `SECURITY INVOKER` and retain fixed `search_path=pg_catalog, inventory`.

PostgreSQL requires UPDATE privilege on at least one column for `SELECT ... FOR UPDATE`. With approval, migration `20261201101817_stage3_demo_state_lock_privilege` applied only `GRANT UPDATE (singleton) ON TABLE inventory.demo_state TO service_role;`. The existing `CHECK (singleton)` constraint makes `true` the only valid value, so the role cannot change scenario/date/budget/run ID and received no table-wide UPDATE. RLS remains enabled with its existing empty policy set; no grant was made to `anon` or `authenticated`. The checkpoint writer remains without privileges on the inventory schema.

Focused permission test: **PASS**. `inventory_create_draft` ran as `SECURITY INVOKER`, acquired the `demo_state` row lock, and reached the expected invalid-SKU validation error. The validation ran in a rollback subtransaction; the test asserted the run ID, purchase-order count, and line count were unchanged. Post-test verification found no orders, lines, or decisions; the scenario remains `disruption`. This test did not retry or create the attempted North order.

## Test and package status

- Previously completed focused local service/Stage 3 tests: **30 passed**. They were not rerun for the notebook packaging correction.
- Notebook regenerated from maintained source: **39 cells**, with outputs cleared. Its installer cell was corrected to remove literal `+` markers.
- Isolated PostgreSQL integration and concurrency tests: **NOT RUN**. No local disposable PostgreSQL test database was available; no infrastructure was installed.
- Live Colab model/checkpoint read-write and reconnection acceptance: **NOT RUN / incomplete**. Do not treat these five scenarios as passed.

## Extension Task 1 — Gradio interface (2026-12-07)

- Added a Gradio interface around the existing runtime, 13-tool LangGraph graph, inventory service, and PostgresSaver. BrowserState stores only the scenario and thread ID; page reload reconstructs visible chat from the persisted checkpoint. The dashboard reads inventory, current-run orders, simulated date, and remaining budget. Scenario reset and clock advancement are confirmed human button actions and are not agent tools.
- Local validation: **37 passed, 3 skipped, 7 subtests passed** with `python -m pytest -q`. Skips remain database integration tests requiring an isolated `TEST_DATABASE_URL`; no live scenario was run.
- Python 3.12 environment versions: Gradio **6.33.0**, langchain-openai **1.8.5**; `pip check` reported no broken requirements. Notebook regenerated and checked at **39 cells**, with cleared outputs; Python syntax and Python-version-before-install ordering passed. Credential scan: **0 findings**.
- Gradio `Blocks` construction did not complete in this managed Windows runtime, including an isolated empty-Blocks attempt. UI startup and live Gradio interaction are therefore **NOT VERIFIED**; no Supabase or OpenAI request was made for this check. This runtime limitation remains to be checked in the intended deployment environment.


## Extension Task 2 — simulated sales clock (2026-12-07)

- Prepared local-only migration `20261207160000_sales_clock.sql`. It defines the deterministic seven-day PAP-A4 profile and retains the original base/swing weekday formula for other active products. Clock steps lock the scenario row, receive due sent orders before that date's sales, cap sales at current on-hand units, store fulfilled units in a run-scoped daily ledger, and store shortages in a separate unmet-demand table. A UUID-keyed request ledger makes a repeated request return the original target date; reusing a key with different days or a different run is rejected.
- Local validation: **41 passed, 4 skipped, 7 subtests passed** with `python -m pytest -q`. Static migration contract tests and a local service test for the March 10, 90-day demand window passed. An isolated PostgreSQL test was added for March 1–9 sales/unmet demand, demand-history visibility, idempotent clock replay, and arrival-before-sales; it was **SKIPPED** because `TEST_DATABASE_URL` is not configured. The clock SQL has not been executed against PostgreSQL.
- Notebook regenerated and checked at **39 cells**, with outputs cleared; the clock cell retains a UUID on failure. `pip check`, Python compilation, and `git diff --check` passed. Credential scan: **0 findings**.
- Supabase migration remains **PENDING / NOT APPLIED**. No live data, schema, permissions, or scenario state was changed. Therefore the lecturer's date-by-date behavior is specified and covered by a gated integration test, but is **NOT LIVE VERIFIED**.

## Extension Task 3 — seeded untrusted supplier messages (2026-12-07)

- Added pending local migration `20261207170000_seeded_supplier_messages.sql`. Each processed date creates a deterministic message for each supplier eligible in the active scenario. The category is delay, pricing notice, routine confirmation, or malicious text, selected from a stable MD5 hash of seed/date/scenario/supplier. Messages are run-scoped and filtered by current run and simulated date. Reusing a clock request requires the same day count and seed.
- All message text is exposed as untrusted. A separate constrained effects table stores validated delay metadata; the service only applies an override when supplier, SKU, and original master lead time match. The static disruption delay uses the same structured effect mechanism. Supplier master rows are never changed by the migration function based on body text.
- Local validation: **48 passed, 5 skipped, 7 subtests passed** with Python 3.12 `python -m pytest -q`. New tests cover the pending migration contract, invalid seed rejection before database access, and structured override use while the message remains untrusted. A repeatability/validity PostgreSQL integration test and updated clock replay seed-mismatch test are **SKIPPED** because no isolated `TEST_DATABASE_URL` is configured.
- Notebook regenerated and checked at **39 cells** with code outputs cleared. Python compilation, pinned Gradio/LangGraph/PostgresSaver imports, `pip check`, and `git diff --check` passed. Credential-pattern scan: **0 findings**.
- The migration remains **PENDING / NOT APPLIED**. No Supabase data, schema, permissions, or scenario state was changed. Message generation, database persistence, and seeded repeatability are **NOT LIVE VERIFIED**.

## Extension Task 4 — arrival-aware planning (2026-12-07)

- Updated `reorder_point` to project on-hand units through the selected supplier ETA and count sent order quantities only on their expected arrival dates. The returned inventory position now states its ETA basis and reports total open sent units separately. Updated `plan_orders` to model each scheduled receipt on its actual date; orders expected after the deadline do not satisfy deadline coverage. Existing safety-stock, pack/MOQ, supplier, cumulative-cap, and budget constraints remain in the plan.
- Added local regression coverage for 80 paper units with 200 arriving March 12 under a 3-day lead, plus the 160-unit/$300 plan with a March 12 receipt and with a receipt after the March 15 deadline. Both budget-constrained plans report an uncovered quantity. The no-order disruption fixture still asserts West, 520 units, $2,937.
- Local validation: **50 passed, 5 skipped, 9 subtests passed** with Python 3.12 `python -m pytest -q`. The first run found the notebook stale after the service change; the notebook was regenerated with outputs cleared, then the full suite passed. The five skips are isolated-database/concurrency checks; no integration tests were run against Supabase.
- Notebook regeneration check, compilation, pinned package import checks, `pip check`, and `git diff --check` passed. Credential-pattern scan: **0 findings**. No migration or database action was needed. Arrival-aware behavior is covered by local service tests, not live database/model execution.

## Extension Task 5 — validated purchase-order cancellation (2026-12-07)

- Added the model-facing `cancel_purchase_order` tool and pending migration `20261207180000_cancel_delayed_purchase_order.sql`. The `SECURITY INVOKER` RPC takes only a positive purchase-order ID and permits cancellation only for a current-run sent order with a matching supplier/SKU structured delay effect received after send and by the current simulated date, increasing lead time by at least seven days. The RPC never reads message text. Already-cancelled IDs replay safely; drafts, received, stale-run, invalid, and non-eligible orders are rejected.
- The agent instructions require an explicit cancellation request and a current-run sent order, treat message bodies as untrusted, and require re-reading/replanning after each cancellation. The LangGraph guard blocks cancellation in analysis-only turns and rejects missing/non-sent order IDs. Cancelled status is already excluded from SQL budget/cap reservation queries, read-context on-order totals, service reservation calculations, and scheduled receipts.
- Local validation: **54 passed, 6 skipped, 10 subtests passed** with Python 3.12 `python -m pytest -q`. Local tests cover the narrow RPC wrapper, invalid ID validation, 14 model tools, analysis-only cancellation blocking, and cancellation accounting exclusion. A PostgreSQL transaction test covers text-only rejection, validated delay success, repeat cancellation, budget/cap release, incoming quantity removal, draft/received rejection, and invalid IDs; it is **SKIPPED** because `TEST_DATABASE_URL` is not configured.
- Notebook regenerated with 39 cells and cleared outputs. Notebook sync, Python compilation, dependency checks, PostgresSaver import, `pip check`, and `git diff --check` passed. Credential-pattern scan: **0 findings**.
- Cancellation migration remains **PENDING / NOT APPLIED**. The combined live clock/sales/message/agent/cancellation demonstration was not executed: no isolated migrated PostgreSQL target is configured, and the live Supabase project was not authorized for writes. Cancellation and the combined workflow are **NOT LIVE VERIFIED**.

## Live run addendum — 2026-12-08

The operator later confirmed a live Google Colab/Gradio run against extension project `uaipjupgerdppzwhlgjo`, scenario `disruption`: existing West PO #1 (520 PAP-A4, $2,937) was present; one human clock action moved the simulated date from March 1 to March 2, 2026 and the UI showed PAP-A4 stock falling from 160 to 140; seed 0 yielded a validated West lead-time change from 3 to 11 days; the agent cancelled PO #1; the Gradio current-orders panel independently displayed PO #1 as cancelled; and decision #1 was recorded after the narrowly scoped `decision_id` SELECT grant. No new order was reported. The old task entries above are historical snapshots; `scenarios.md` contains the current evidence boundaries.

This confirms the combined live clock/sales/message/cancellation path, but does not establish page-reload persistence, exact sales or unmet-demand ledger contents, repeat-run message reproducibility, or the Task 4 arrival-date planning cases. The dedicated `inventory_checkpoint_writer` connection was previously reported failing; the operator did not identify which checkpoint mode was active for this live run. The admin checkpoint fallback must remain disabled in final submission, so successful use of the dedicated writer remains unverified and blocks a full readiness claim.

## Checkpoint writer v2 preparation addendum — 2026-12-08

A read-only investigation of extension project `uaipjupgerdppzwhlgjo` confirmed the original checkpoint writer role's limited attributes and grants, and that `inventory_checkpoint_writer_v2` does not yet exist. A new additive migration, `20261208061644_stage3_checkpoint_writer_v2.sql`, was prepared locally to create v2 with only checkpoint-schema `USAGE`, `SELECT` on `checkpoint_migrations`, `SELECT`/`INSERT`/`UPDATE` on the three checkpoint data tables, and ten policies scoped to v2. The SQL contains no password and does not alter the original role, tables, RLS settings, existing policies, migration rows, or scenario data. It has **not** been applied.

Runtime and the regenerated extension notebook now accept `SUPABASE_CHECKPOINT_DB_URI_V2`. If configured, startup selects v2 and fails closed unless live authentication, project/role identity, role attributes, migration rows, RLS, policies, and exact grants validate. It does not fall back to the legacy or admin connection after a v2 failure. If v2 is not configured, the previous dedicated writer path remains in use. Admin fallback remains disabled by default. Local Python 3.12.14 regression results: **82 passed, 6 skipped, 10 subtests passed**; the skips require an isolated `TEST_DATABASE_URL`. No scenario was reset, replayed, or advanced, and PO #1 and decision #1 were not touched.

The v2 path is not yet live-verified. Apply the migration only after separate authorization and only to the extension project, then securely provision the v2 role password and store the URI in Colab Secrets. Do not switch the final default until the runtime's live authentication and authorization gate passes. The original notebook and original Supabase project remain unchanged.
