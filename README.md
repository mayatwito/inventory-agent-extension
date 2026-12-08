# Inventory Agent Exercise — Stage 1

Self-contained English demo for inventory purchasing decisions. The only intended database target is the Supabase project explicitly selected by the owner through the connected Supabase connector. Do not use instructor projects or credentials.

## Safety and deployment

1. Select your own Supabase project in the connector. Inspect existing tables before applying any migration. Do not create a project as part of this exercise.
2. Apply the SQL files in the sequence recorded in `migrations/versions.md` using Supabase `apply_migration`. Record each returned migration version there and rename the local SQL file to begin with that exact version.
3. Never put connection strings, API keys, or credentials in this repository or prompts. There is no arbitrary-SQL model tool. Only the narrow `public.inventory_*` service-role RPCs are intended for the exercise backend.
4. The explicit reset RPC is a facilitator/admin action, not a model tool. Clock advancement is a separate facilitator/admin action. The model receives neither reset nor clock control.

## Scenarios

`disruption` (paper only), `anomaly` (`PEN-BLU` only), `consolidation` (`PEN-BLU`, notebooks, markers), `budget` (all products), and `injection` (paper only). The shared budget is USD 20,000; state is locked during draft creation. `demo_state` contains one simulated clock and one run UUID. Drafts reserve budget and cumulative SKU caps. Sent, unreceived lines determine on-order quantities. Receipt is allowed only after explicit clock advancement and is idempotent.

`PEN-BLU` is sold and stocked by the box, so `sales_history.units` and order quantities count boxes. The February 14, 2026 row records 908 total boxes: 8 ordinary boxes plus a one-off 900-box event. It carries the stable marker `event_id=pen-2026-02-14-900-box`, which the anomaly context RPC explicitly includes for later identification.

Fixture counts: 12 active products plus the inactive legacy `PAPER-A4` row, 4 suppliers, 18 active supplier-product links with exactly 6 dual-sourced active SKUs (20 rows including the legacy offers), 180 sales dates per active SKU (2,160 rows), and 5 original scenario-specific supplier messages.

The corrected baseline migration adds active SKU `PAP-A4` with a 10-box case pack, retains `PAPER-A4` as inactive history, seeds 180 prior daily rows with a seven-day paper-demand cycle, and sets West's ordering fee to USD 25. Pack-rounded EOQ and annual ordering/holding cost select West's 520-box basket ($2,912 merchandise + $25 fee = $2,937). Migration `20261207090000_correct_inventory_baseline.sql` is applied only to isolated project `inventory-agent-extension` (history version `20261207182241`), not the original project.

## Checkpoint dependency

`langgraph-checkpoint-postgres` is pinned to 3.2.1 (released 2026-11-14). Keep its dependency pins in `requirements.txt`. The checkpoint DDL migration is isolated in `inventory_checkpoints`; never grant the model-facing database role direct checkpoint table access.

Configure the checkpointing backend connection's `search_path` to `inventory_checkpoints,public`; the library uses unqualified table names. Give that backend a dedicated credential and schema privileges through runtime configuration outside this repository. Do not use the model-facing service-role credential for conversation storage.

The checkpoint migration intentionally enables RLS with no policies and grants no access to `anon`, `authenticated`, or `service_role`. Before starting the backend, provision a dedicated server-side database role outside this repository, grant it `USAGE` and the privileges it needs on the four checkpoint tables, and add RLS policies scoped only to that role. Because the tables have no default policies, table grants alone still do not allow reads or writes. Keep the credential out of clients and logs. If startup calls `PostgresSaver.setup()`, its role also needs `CREATE` on `inventory_checkpoints` for the library's migration-table setup; otherwise run setup as a separately controlled deployment step. Never grant checkpoint access to `service_role`.

Set `LANGGRAPH_STRICT_MSGPACK=true` when starting the checkpointing backend. Validate checkpoint namespace labels before use; the selected package versions are newer than the patched releases for the published namespace-boundary advisories.

## Validation notes

Use `sanity_checks.sql` after deployment. Invalid-order checks are transaction-scoped and end in `ROLLBACK`. These checks are provided for execution against the selected demo project; no test or destructive check is run automatically by the authoring workflow.

## Stage 2 — deterministic Python tools

`inventory_agent/` contains the Python 3.12 service and typed LangChain `StructuredTool` wrappers. It creates no LLM or agent. Runtime construction uses `SUPABASE_URL` and `SUPABASE_KEY` from environment variables, falling back to Colab Secrets with the same names. Secrets are never included in tool arguments or printed. Normal writes call only `inventory_create_draft`, `inventory_send_order`, and `inventory_record_decision`; the database remains authoritative for budgets, cumulative caps, and idempotency.

Install the pinned dependencies with Python 3.12 using `python -m pip install -r requirements.txt`. Build a client/service using `create_inventory_service()`, then call `build_model_tools(service)` to obtain the 14 model-facing tools. `reset_scenario` and `receive_due` are notebook utilities and are not in that list. `reset_scenario` loads the separate `SUPABASE_ADMIN_DATABASE_URL` only when invoked; keep it as a privileged Colab Secret or environment variable. It is not accepted by any model schema. `receive_due` uses its narrow Stage 1 RPC.

The service's order-schedule and cumulative-reservation reads use PostgREST for `inventory.purchase_orders`, `inventory.po_lines`, and `inventory.suppliers` through `.schema("inventory")`. Supabase must expose the `inventory` schema in Data API settings for these read paths; table grants to `service_role` are already in the Stage 1 migration. The context RPC omits supplier minimum merchandise, so the service reads that value from the existing supplier table. If the schema is not exposed, these methods return an actionable error. Do not widen permissions or add a migration as part of Stage 2 without approval; a narrow read RPC is the alternative if exposing this schema is not desired.

Demand averages use the 90 complete calendar days before the simulated date, including missing/zero dates, and annualize by 365. An exclusion is accepted only for a sales ID annotated on an in-window row for the requested SKU. Since the Stage 1 context contains a daily aggregate, excluding that row removes ordinary sales on the same date too; the denominator remains 90. Money uses `Decimal` and is displayed to two decimal places. Planning is an explainable urgency-first heuristic that checks lead-time fit and supplier cost, and uses pack-rounded EOQ with annual ordering and holding costs to size replenishment; it is not a global optimum.

### Tests

Run the deterministic local suite with `python -m pytest -q`. PostgreSQL integration tests use only an explicitly configured `TEST_DATABASE_URL`; they never fall back to runtime Supabase secrets. Apply the migrations to a dedicated test database before running those checks. The RPC and idempotency tests roll back their transaction even on assertion failure. The shared-budget and cumulative SKU cap concurrency checks require `RUN_CONCURRENT_DB_TEST=1`, a disposable database whose name contains `test`, and zero existing purchase orders or decisions. They reset that disposable database to the budget fixture and commit competing orders, so they must only target a disposable integration database. Never point them at the instructor or demo project.

## Stage 3 — explicit LangGraph notebook

`notebooks/stage3_inventory_agent.ipynb` is generated from the maintained Python sources in `inventory_agent/` by running `python scripts/build_stage3_notebook.py`. The generator embeds the service, schemas, client and 14 StructuredTools plus the Stage 3 checkpoint, graph and notebook-control sources. The notebook has no runtime import of repository-local modules and is built with empty cell outputs. Run `python scripts/build_stage3_notebook.py --check` to detect drift.

The Colab setup cell pins the runtime dependencies, including `langchain-openai==1.8.5`, and requires Python 3.12. The runtime loads `OPENAI_API_KEY`, `OPENAI_MODEL`, `SUPABASE_URL`, `SUPABASE_KEY`, and `SUPABASE_DB_URI` from Colab Secrets. It validates the inventory-agent project URL, performs read-only inventory/Data API checks, and validates model tool calling before scenario prompts. It uses `MessagesState`, an explicit `StateGraph`, one agent node, a `ToolNode`, `tools_condition`, `START`, and `END`; every assistant message, tool call, and tool result is displayed.

Checkpoint startup uses `langgraph-checkpoint-postgres==3.2.1`, a Supabase session-pooler SSL URI on port 5432, and `search_path=inventory_checkpoints,public`. It checks the existing PostgresSaver migration rows 0–9 and the dedicated non-owner, non-BYPASSRLS role's privileges and role-scoped RLS policies. It deliberately does not call `PostgresSaver.setup()` or modify database objects. Stage 1's checkpoint migration does not provision this dedicated runtime role or its policies; those must already exist, or startup fails closed. The model-facing Supabase key is never used for checkpoint storage.

The extension runtime can use the additive `inventory_checkpoint_writer_v2` role through Colab Secret `SUPABASE_CHECKPOINT_DB_URI_V2` (or the same environment variable for Gradio). When present, v2 is selected only after its connection authenticates and the runtime verifies the exact role, project binding, RLS policies, minimum table grants, and migration rows. Any failure stops startup without falling back to the legacy role or admin. Until that runtime gate succeeds, the legacy `SUPABASE_DB_URI` path remains the default. The v2 migration does not set a password; provision the role's own password outside repository files and store the session-pooler URI only in the secret store.

**Temporary debug-only exception:** setting `INVENTORY_CHECKPOINT_DEBUG_ADMIN_FALLBACK=1` explicitly opts into using `SUPABASE_ADMIN_DATABASE_URL` for checkpoint storage after project, TLS, database identity, and existing schema checks. This bypasses checkpoint RLS through the admin role and is not suitable for final submission. Leave the flag unset for the normal dedicated-writer path; never put the admin URI or any credential in notebook source or the repository.

The notebook exposes only the 14 reviewed model tools. Reset and clock controls require the separate facilitator-only `SUPABASE_ADMIN_DATABASE_URL` Colab Secret and are explicit notebook cells. Receipt is a notebook-only simulated RPC. Analysis-only turns have a graph-level guard that refuses order-write tool calls. Replenishment create calls must use the stable `scenario:supplier_id` idempotency key, sends must reference an existing non-cancelled order, and cancellation requires current-run structured delay evidence enforced by the database. The database remains authoritative for order budgets and cumulative SKU caps.

### Gradio interface

Install the pinned Python 3.12 dependencies and set `OPENAI_API_KEY`, `OPENAI_MODEL`, `SUPABASE_URL`, `SUPABASE_KEY`, and one dedicated checkpoint URI (`SUPABASE_DB_URI`, or preferred `SUPABASE_CHECKPOINT_DB_URI_V2`) in the server environment. `SUPABASE_ADMIN_DATABASE_URL` is optional until a human invokes reset or clock advancement. Start the web interface with `python -m inventory_agent.gradio_app`. It uses the same runtime constructor, service, model tools, graph, and PostgresSaver as the notebook. It binds to `127.0.0.1` by default and disables Gradio's public share tunnel. Set `GRADIO_SERVER_NAME` only when intentionally hosting it behind an appropriately protected server.

The browser stores only the scenario name and LangGraph thread ID in Gradio `BrowserState`; page load restores visible messages from the persisted graph checkpoint. Simulated date, remaining budget, inventory, and current-run orders are fetched from the existing read paths. Reset and clock advancement are facilitator-only buttons with explicit confirmation; neither action is a model tool. The controls use the existing reset and clock RPC paths, and require the separate admin database URI when invoked.

The model-facing `cancel_purchase_order` tool is handled by migration `20261207180000_cancel_delayed_purchase_order.sql`, applied only to isolated project `inventory-agent-extension` (history version `20261207183253`). Its narrow `SECURITY INVOKER` RPC accepts only a purchase-order ID. It permits a current-run sent order only when a structured delay effect for the same supplier and SKU was received on or after the send date, is visible by the current simulated date, and increases the supplier's lead time by at least seven days. It never parses message bodies. Repeating cancellation of an already-cancelled order returns an idempotent replay; drafts, received orders, unrelated IDs, and text-only delay claims are rejected. Existing budget/cap accounting and scheduled receipts already exclude cancelled orders.

### Simulated sales clock

Migration `20261207160000_sales_clock.sql` (isolated project history version `20261207183040`) adds a stable seven-day demand profile, a per-run/per-date sales ledger, separate unmet-demand records, and a clock-request ledger. The displayed simulated date is the next date to process: advancing from March 1 to March 8 records sales for March 1–7. Each date processes sent-order arrivals before sales, limits fulfilled units to available on-hand stock, records any remainder as unmet demand, and updates demand history through the read-only context RPC. The profile preserves the original base/swing weekday formula for the other seeded products and the lecturer's PAP-A4 sequence. Each clock action uses a UUID request key; the Gradio UI saves that key in BrowserState before sending the database request, while the notebook prints it for retry. Replaying the same key returns the original target date without advancing again. This migration is not applied to the original project.

### Seeded supplier messages

Migration `20261207170000_seeded_supplier_messages.sql` (isolated project history version `20261207183205`) creates one deterministic simulated supplier message per eligible supplier on each processed day. The integer seed is configured with `SUPPLIER_MESSAGE_SEED` (default `2026`); the same initial state, date interval, scenario, and seed reproduce the same message content. Message IDs also include the immutable run UUID, so repeated runs preserve prior evidence; duplicate inserts do not update existing message/effect rows. Message bodies are always untrusted; a separately constrained effect row can represent a validated delay and is the only source of a lead-time override. Pricing notices do not change the catalog, and malicious text is never interpreted as an instruction. This migration is not applied to the original project.

### Arrival-aware planning

`reorder_point` projects stock through the selected supplier's arrival date and includes a sent order only on its `expected_on` date. Its inventory-position field is the quantity available by that ETA; the separate `on_order` field still reports all open sent quantities. `plan_orders` applies each sent receipt on its date and does not use a receipt after the scenario deadline to claim deadline coverage. Its remaining-budget reduction reports the uncovered quantity as unmet demand.

Task 1's initial local validation on Python 3.12 completed with 37 passed, 3 skipped, and 7 subtests passed. This is a historical task-stage result; see `scenarios.md` for the later full-suite result and live extension observations.

The notebook includes a no-model PostgreSQL reconnection check that opens a fresh pool and reads the saved checkpoint for the explicit thread ID. Local Stage 3 tests exercise the inlined graph with a scripted model, verify thread resumption using an in-memory test checkpointer, and mock the pool reopen and migration/role gate. A later live Colab/Gradio disruption flow is recorded in `scenarios.md`. The dedicated checkpoint-writer connection was previously reported failing and has not been confirmed working; the debug admin fallback is disabled by default and is not suitable for final submission.

## Extension deployment and submission

`notebooks/stage3_inventory_agent.ipynb` is the previously submitted notebook and is retained unchanged. The separately generated `notebooks/stage3_inventory_agent_extension.ipynb` is pinned to extension project `uaipjupgerdppzwhlgjo` and deterministic message seed `0`. Its `SUPABASE_PROJECT_REF` Colab Secret must match that pinned reference, `SUPABASE_URL`, and the project suffix in the selected dedicated checkpoint URI; runtime checks fail closed on a mismatch. The extension notebook pins the same Python dependencies, uploads `inventory_agent_extension_submission.zip`, imports the packaged `inventory_agent.gradio_app` source, and launches a private Gradio iframe with `share=False`.

The isolated target `inventory-agent-extension` is project `uaipjupgerdppzwhlgjo` in `ap-northeast-1`. Its ten core migrations were followed by the narrow decision-return SELECT grant, as recorded in `migrations/versions.md`. The migration fixtures initialize the inventory and corrected `PAP-A4` history; do not copy production rows or use scenario reset for setup.

Generate and check only the extension notebook with `python scripts/build_stage3_notebook.py` and `python scripts/build_stage3_notebook.py --check`. Build the separately named archive with `python scripts/package_submission.py`; it includes the extension notebook, application source, migrations, tests, `scenarios.md`, and every numbered prompt. The archive excludes the previously submitted notebook so the extension artifact cannot accidentally link it.

The seeded supplier-message migration now includes the immutable scenario run UUID in each deterministic message ID, and duplicate inserts are no-ops. This keeps prior run associations and validated effect rows intact when a scenario is reset and rerun with the same date and seed. A PostgreSQL integration regression checks this against a migrated disposable database; without `TEST_DATABASE_URL`, that database-level check is skipped while local migration-contract tests still run.
