# Inventory agent scenario evidence

This file records observed evidence only. Unit tests and pending SQL contracts do not count as live scenario acceptance.

## Original scenarios

| Scenario | Status | Evidence |
| --- | --- | --- |
| Disruption | **Incomplete live run** | The prior live attempt tried North / PAPER-A4 / 360 and received HTTP 403 (`permission denied for table demo_state`). A later narrowly scoped `demo_state(singleton)` lock permission was applied and its rollback-only permission test passed. The agent was not rerun against a live scenario after that correction. The read-only observation then showed no order, line, or decision from the failed attempt. |
| Anomaly | **Not live verified** | No live model execution. Local scripted/unit tests only. |
| Consolidation | **Not live verified** | No live model execution. Local scripted/unit tests only. |
| Budget | **Not live verified** | No live model execution. Local scripted/unit tests only. |
| Injection | **Not live verified** | No live model execution. Local scripted/unit tests only. |

The detailed prior baseline and observed error are in [submission/scenario_report.md](submission/scenario_report.md). No current scenario reset, order, clock advance, or Supabase write was performed during extension implementation.

## Extension evidence

- Task 2 simulated sales: local service and static migration tests passed. PostgreSQL integration was skipped because `TEST_DATABASE_URL` is not configured. The sales migration is pending and unapplied.
- Task 3 seeded supplier messages: local service and migration-contract tests passed. Seed reproducibility and stored effects have a gated PostgreSQL test, skipped without `TEST_DATABASE_URL`. The supplier-message migration is pending and unapplied.
- Task 4 arrival-aware planning: local tests passed for the March 12 receipt, the $300 budget warning, a receipt after March 15, and the no-order West / 520 units / $2,937 baseline. No live database/model execution.
- Task 5 cancellation: local service, tool-schema, graph guard, and migration-contract tests passed. A gated PostgreSQL test covers validated cancellation, rejection, replay, reservation release, and receipt removal; it was skipped without `TEST_DATABASE_URL`. The cancellation migration is pending and unapplied.

## Combined demonstration

**Not executed.** The required sales, message, and cancellation migrations are local-only and pending. There is no configured isolated migrated PostgreSQL test database, and the live Supabase project was not authorized for writes. No model call or success claim is made for the combined clock/sales/message/cancellation workflow. Run that demonstration only after the migrations are separately reviewed/applied to an authorized isolated target and a live run is explicitly approved.

## Latest local validation

Python 3.12 `python -m pytest -q`: **54 passed, 6 skipped, 10 subtests passed**. The skipped database/concurrency checks are not live verification. The notebook is generated with 39 cells and cleared outputs; its builder check passed. Dependency check and credential-pattern scan passed with no findings. Gradio startup remains unverified in this managed Windows runtime as documented in the detailed report.
