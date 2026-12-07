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

## Extension database setup verification — 2026-12-07

The new `inventory-agent-extension` project (`uaipjupgerdppzwhlgjo`) received all ten migrations in order. Exact returned migration versions are recorded in [migrations/versions.md](migrations/versions.md). Read-only verification observed:

- Fixture counts: 13 products (12 active), 4 suppliers, 20 supplier-product links (18 active), and 2,160 sales-history rows.
- Corrected paper fixture: 180 `PAP-A4` rows, 3,598 units, 2025-09-02 through 2026-02-28; active stock 160; legacy `PAPER-A4` inactive with no history.
- Extension ledgers: 84 demand-profile rows; 0 simulated sales, unmet-demand, or clock-advance rows; 5 seeded supplier messages and 1 structured effect.
- Run state: disruption, 2026-03-01, $20,000 budget; 0 orders and 0 decisions.
- RLS: enabled on all 16 inventory tables and all 4 checkpoint tables. All five extension tables have RLS enabled and no `anon` or `authenticated` SELECT grants. Service-role SELECT grants match the migration design; clock and demand-profile tables remain unavailable to that role.
- RPCs: all eight reviewed inventory RPCs are `SECURITY INVOKER`; none is executable by `anon` or `authenticated`. Reset and clock advancement are not executable by `service_role`; the cancellation RPC is executable by `service_role` and accepts only a purchase-order ID.
- Deployed clock function uses the three-argument signature, includes the run UUID in generated message IDs, preserves prior effects, and has no message-ID conflict update. The legacy two-argument clock signature is absent.

These are database setup checks, not a live application test. No scenario reset, order, clock advance, cancellation, decision log, or model call has been executed on the extension project. No live scenario was run on the original project.

## Extension tasks

- **Task 2 — sales clock:** migration is applied to the extension project. Runtime sales and unmet-demand tracking have not been exercised.
- **Task 3 — supplier messages:** migration is applied to the extension project. Run-specific ID and no-overwrite SQL were verified from the deployed function definition. No generated messages have been produced by advancing the clock. The transactional PostgreSQL regression remains skipped without `TEST_DATABASE_URL`.
- **Task 4 — arrival-aware planning:** local tests cover the March 12 receipt, the $300 budget warning, a receipt after March 15, and the no-order West / 520 units / $2,937 baseline. No live model/database planning result is claimed.
- **Task 5 — cancellation:** migration is applied to the extension project. Cancellation behavior has not been exercised against a live order.

## Planned combined Colab and Gradio verification

**Not yet executed.** Use `notebooks/stage3_inventory_agent_extension.ipynb` and upload `inventory_agent_extension_submission.zip`. The notebook is pinned to project ref `uaipjupgerdppzwhlgjo`, installs pinned Python 3.12 dependencies including Gradio, loads the packaged app source, and launches a private iframe (`share=False`).

Before running, add these values privately to Colab Secrets; do not paste them into notebook cells or output:

- `OPENAI_API_KEY`, `OPENAI_MODEL`
- `SUPABASE_URL`, `SUPABASE_PROJECT_REF` (`uaipjupgerdppzwhlgjo`), `SUPABASE_KEY`
- `SUPABASE_DB_URI` for the dedicated `inventory_checkpoint_writer` session-pooler role
- `SUPABASE_ADMIN_DATABASE_URL` for the human-only clock control

The migration created the restricted checkpoint role and policies but did not set a role password. Configure its password through the project’s secure administrative workflow, then store its session-pooler URI only in Colab Secrets. The admin URI is needed for the human clock button; reset is not needed for this fresh project.

Planned single run, without reset: confirm read-only startup and private Gradio UI; send an analysis turn and reload to verify the same thread restores; create and send one feasible disruption order using the stable `disruption:west` idempotency key; advance one day using the human-only clock control with seed `0`; verify the March 1 sales row and seeded West delay (`3` to `11` days); ask the agent to cancel the sent order; then compare orders, sales, messages/effect, cancellation, and decision log with read-only database state. Seed 0 produces the planned West delay from the current seed/date formula; this is a deterministic expectation, not live evidence. Record actual observations here only after the run.

## Latest local validation

Python 3.12 `python -m pytest -q`: **57 passed, 6 skipped, 10 subtests passed**. The skipped checks require an isolated `TEST_DATABASE_URL`; the database-level repeat-run regression was not executed locally. The extension notebook has 41 cells, cleared outputs, and passed its builder check. The extension archive contains 59 files, including `scenarios.md`, all 15 numbered prompts, Gradio source, and requirements; it excludes the original notebook. Local tests do not establish live Gradio or agent success.
