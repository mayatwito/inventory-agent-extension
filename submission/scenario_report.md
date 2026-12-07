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
