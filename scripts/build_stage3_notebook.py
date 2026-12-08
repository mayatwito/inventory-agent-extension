"""Build a self-contained Colab notebook from the maintained Python sources."""

from __future__ import annotations

import argparse
import ast
import json
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "notebooks" / "stage3_inventory_agent_extension.ipynb"
MODEL_TOOLS = (
    "list_inventory", "get_sales_history", "get_supplier_options", "get_supplier_messages",
    "estimate_demand", "calculate_eoq", "reorder_point", "predict_stockout",
    "order_total_cost", "plan_orders", "create_purchase_order", "send_purchase_order", "cancel_purchase_order", "log_decision",
)
PINNED_PACKAGES = (
    "langgraph==1.2.22",
    "langgraph-checkpoint==4.3.2",
    "langgraph-checkpoint-postgres==3.2.1",
    "psycopg[binary]==3.3.9",
    "psycopg-binary==3.3.9",
    "psycopg-pool==3.3.3",
    "orjson==3.11.5",
    "ormsgpack==1.12.0",
    "supabase==2.34.1",
    "langchain-core==1.8.5",
    "langchain-openai==1.8.5",
    "gradio==6.33.0",
)


def code_cell(source: str) -> dict[str, Any]:
    return {
        "cell_type": "code",
        "execution_count": None,
        "metadata": {},
        "outputs": [],
        "source": source.splitlines(keepends=True),
    }


def markdown_cell(source: str) -> dict[str, Any]:
    return {"cell_type": "markdown", "metadata": {}, "source": source.splitlines(keepends=True)}


def inline_source(path: str) -> str:
    source = (ROOT / path).read_text(encoding="utf-8")
    tree = ast.parse(source, filename=path)
    lines = source.splitlines(keepends=True)
    removals = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.level:
            removals.append((node.lineno - 1, node.end_lineno))
    for start, end in sorted(removals, reverse=True):
        del lines[start:end]
    return "".join(lines).strip() + "\n"


def build_notebook() -> dict[str, Any]:
    install = "%pip install -q " + " \\\n    ".join(PINNED_PACKAGES)
    cells = [
        markdown_cell("""# Stage 3 Extension — Explicit LangGraph Inventory Agent

This separately named extension notebook runs the existing single-agent Stage 3 workflow against the isolated extension Supabase project. It is self-contained for the agent runtime. Its Gradio cell loads the matching Python source from `inventory_agent_extension_submission.zip`; it never downloads or edits the previously submitted `stage3_inventory_agent.ipynb`.

**Safety and operation:** all supplier actions are simulated database writes; no real supplier is contacted. The agent receives exactly 14 model tools. Scenario reset, simulated clock advancement, receipt, connection strings, and credentials are notebook-only controls. Clock advancement records daily sales through the day before the displayed target date, receives due orders before sales on a processed date, and stores unmet demand separately. Each human clock request has a UUID idempotency key; retry with the same key after an uncertain result. Do not execute the reset cell unless you intend to replace the current demo run. The checkpoint URI must use a dedicated checkpoint role with role-scoped RLS policies; it must not use `service_role` or the model-facing Supabase key.

The installer cell pins the project dependency versions, including Gradio. Select Python 3.12 in Colab. Required secrets are read from Colab Secrets and never displayed: `OPENAI_API_KEY`, `OPENAI_MODEL`, `SUPABASE_URL`, `SUPABASE_PROJECT_REF`, and `SUPABASE_KEY`, plus a dedicated checkpoint URI. Use `SUPABASE_DB_URI` for the existing writer, or add `SUPABASE_CHECKPOINT_DB_URI_V2` for the replacement writer. When the v2 secret is present, startup attempts it first and continues only after live authentication, role, RLS, privilege, and migration checks pass; failure does not fall back to the old role or admin. The URI must match the project reference and use session-pooler SSL on port 5432. `SUPABASE_ADMIN_DATABASE_URL` is an additional facilitator-only secret required only by reset and clock controls. Set `SUPPLIER_MESSAGE_SEED` (default `2026`) to reproduce generated supplier messages from the same initial state.

**Temporary checkpoint debug fallback — not for final submission:** the normal path uses a dedicated writer role (`inventory_checkpoint_writer_v2` when its URI secret is configured, otherwise the legacy `inventory_checkpoint_writer`). Only when diagnosing a connection, a human may explicitly set `INVENTORY_CHECKPOINT_DEBUG_ADMIN_FALLBACK=1` in the debug toggle cell below. The fallback validates `SUPABASE_ADMIN_DATABASE_URL` against the pinned project and verifies the connected database/admin identity and existing checkpoint schema before use. It stores conversation checkpoints using the admin role, bypasses checkpoint RLS, and is not suitable for the final graded run. Leave the toggle unset for normal/final use. No credential belongs in a notebook cell or repository.

The Session ID cell generates a new unique `THREAD_ID` the first time you run it. Save the printed ID. After a runtime restart, replace the generator expression with that exact saved ID to resume the checkpointed conversation. After resetting the scenario, use the newly printed ID and save it in that cell. Starting or resetting a scenario must use a new thread ID."""),
        code_cell("import sys\nif sys.version_info[:2] != (3, 12):\n    raise RuntimeError('This notebook requires a Python 3.12 Colab runtime before installing packages.')\nprint('Python 3.12 runtime: PASS')\n"),
        code_cell(install + "\n"),
        markdown_cell("## Runtime code: pinned Python environment and Stage 2 service"),
        markdown_cell("### Typed Stage 2 input schemas"),
        code_cell(inline_source("inventory_agent/schemas.py")),
        markdown_cell("### Deterministic InventoryService calculations and validated RPC wrappers"),
        code_cell(inline_source("inventory_agent/service.py")),
        markdown_cell("### Secure Supabase client (including modern sb_secret_ header compatibility)"),
        code_cell(inline_source("inventory_agent/client.py")),
        markdown_cell("### Exactly 14 model-facing StructuredTools"),
        code_cell(inline_source("inventory_agent/tools.py")),
        markdown_cell("## Runtime code: checkpoint connection and explicit graph"),
        code_cell(inline_source("inventory_agent/stage3_checkpoint.py")),
        code_cell(inline_source("inventory_agent/stage3_agent.py")),
        code_cell(inline_source("inventory_agent/stage3_notebook_controls.py")),
        code_cell(inline_source("inventory_agent/stage3_colab.py")),
        markdown_cell("### Temporary checkpoint debug fallback — leave disabled by default"),
        code_cell("# DEBUG ONLY. Leave commented for the normal dedicated checkpoint writer path.\n# Uncomment and run this cell only to diagnose the temporary admin fallback; do not use for final submission.\nimport os\n# os.environ['INVENTORY_CHECKPOINT_DEBUG_ADMIN_FALLBACK'] = '1'\n"),
        markdown_cell("## Connect and validate before running a scenario\n\nThis cell reads the required secrets, makes one read-only inventory access check, validates the pre-applied checkpoint migration and its dedicated role, then makes one minimal forced tool-call probe. The probe is not executed through `ToolNode`; it verifies model access/tool support before scenario prompts. It may incur a small model API charge. The notebook never calls `PostgresSaver.setup()` and does not upgrade checkpoint tables."),
        code_cell("import os\nEXTENSION_SUPABASE_PROJECT_REF = 'uaipjupgerdppzwhlgjo'\nEXTENSION_MESSAGE_SEED = 0\nos.environ['SUPABASE_EXPECTED_PROJECT_REF'] = EXTENSION_SUPABASE_PROJECT_REF\nos.environ['SUPPLIER_MESSAGE_SEED'] = str(EXTENSION_MESSAGE_SEED)\nRUNTIME = initialize_colab_runtime()\nRUNTIME['supplier_message_seed'] = EXTENSION_MESSAGE_SEED\nSUPABASE_CLIENT = RUNTIME['supabase_client']\nINVENTORY_SERVICE = RUNTIME['service']\nCHECKPOINT_POOL = RUNTIME['checkpoint_pool']\nCHECKPOINTER = RUNTIME['checkpointer']\nMODEL = RUNTIME['model']\nMODEL_TOOLS = RUNTIME['tools']\nGRAPH = RUNTIME['graph']\nACTIVE_SCENARIO = RUNTIME['active_scenario']\nprint('Extension project, inventory context and zero-row Data API reads: PASS')\nprint('Checkpoint schema and existing migration v0–9: PASS')\nprint('Checkpoint mode:', RUNTIME['checkpoint_mode'])\nif RUNTIME['checkpoint_mode'].startswith('DEBUG ONLY'):\n    print('WARNING: temporary admin checkpoint fallback is active; this mode is not suitable for final submission.')\nprint('Selected model access and tool-calling support: PASS')\nprint(f'Model-facing tools exposed: {len(MODEL_TOOLS)}')\n"),
        markdown_cell("## Gradio browser interface from the extension source package\n\nUpload the matching extension archive when prompted. This installs no system infrastructure; Python dependencies were pinned in the notebook installer cell. The interface uses the already validated runtime and stays private (`share=False`)."),
        code_cell("from pathlib import Path\nimport sys, zipfile\nfrom google.colab import files, output\n\nSOURCE_ARCHIVE = Path('/content/inventory_agent_extension_submission.zip')\nif not SOURCE_ARCHIVE.exists():\n    uploaded = files.upload()\n    if SOURCE_ARCHIVE.name not in uploaded:\n        raise RuntimeError('Upload inventory_agent_extension_submission.zip from this assignment.')\nSOURCE_ROOT = Path('/content/inventory-agent-extension')\nwith zipfile.ZipFile(SOURCE_ARCHIVE) as archive:\n    archive.extractall(SOURCE_ROOT)\nsys.path.insert(0, str(SOURCE_ROOT))\nfrom inventory_agent.gradio_app import create_app\nGRADIO_APP = create_app(RUNTIME)\nGRADIO_APP.launch(server_name='0.0.0.0', server_port=7860, share=False, prevent_thread_lock=True)\noutput.serve_kernel_port_as_iframe(7860, height=900)\n"),
        markdown_cell("## Session ID — generate once, reuse to resume"),
        code_cell("SCENARIO = ACTIVE_SCENARIO\n# Run once for a fresh unique ID. Save the printed value.\n# After a runtime restart, replace this expression with the saved ID as a string.\nTHREAD_ID = new_thread_id(SCENARIO)\nprint('Active scenario:', SCENARIO)\nprint('Thread ID:', THREAD_ID)\n"),
        markdown_cell("## Scenario prompts and acceptance checks\n\nPrompts are examples only. Choose the relevant prompt below. `check_notebook_run` verifies that only the approved tools ran and that analysis-only requests did not call order-write tools. `check_database_outcome` separately checks persisted budget and cumulative SKU caps."),
        code_cell("for name, prompt in SCENARIO_PROMPTS.items():\n    print(f'[{name}] {prompt}')\n"),
        markdown_cell("## Run one scenario request"),
        code_cell("# Select a prompt or write a follow-up. The active thread ID is passed explicitly.\nPROMPT = SCENARIO_PROMPTS[SCENARIO]\nANALYSIS_ONLY = SCENARIO == 'anomaly'\nRUN_RESULT = run_agent_request(GRAPH, PROMPT, THREAD_ID, analysis_only=ANALYSIS_ONLY)\nRUN_CHECK = check_notebook_run(RUN_RESULT, analysis_only=ANALYSIS_ONLY)\nprint('Graph acceptance:', RUN_CHECK)\n"),
        markdown_cell("## Read-only outcome checks"),
        code_cell("OUTCOME = check_database_outcome(SUPABASE_CLIENT, INVENTORY_SERVICE)\nprint(format_read_only_outcome(OUTCOME))\n"),
        markdown_cell("## Follow up in the same conversation"),
        code_cell("FOLLOWUP_TEXT = 'Summarize what changed, cite the current order state, and state any unresolved delivery gap.'\nFOLLOWUP_ANALYSIS_ONLY = True\nFOLLOWUP_RESULT = run_agent_request(GRAPH, FOLLOWUP_TEXT, THREAD_ID, analysis_only=FOLLOWUP_ANALYSIS_ONLY)\nFOLLOWUP_CHECK = check_notebook_run(FOLLOWUP_RESULT, analysis_only=FOLLOWUP_ANALYSIS_ONLY)\nprint('Follow-up used the same thread ID:', THREAD_ID)\n"),
        markdown_cell("## No-model PostgreSQL reconnection check"),
        code_cell("def verify_checkpoint_reconnection(thread_id):\n    global CHECKPOINT_POOL, CHECKPOINTER, GRAPH\n    # Create a fresh dedicated-role pool/saver just as a restarted Colab runtime would.\n    # This performs no model call and reads the existing checkpoint for this thread.\n    uri_secret = RUNTIME.get('checkpoint_uri_secret')\n    if not uri_secret:\n        raise RuntimeError('Checkpoint reconnection verification requires a dedicated writer, not the debug admin fallback.')\n    new_pool, new_saver = open_checkpoint_store(\n        RUNTIME['secrets'][uri_secret],\n        expected_project_ref=RUNTIME['secrets']['SUPABASE_PROJECT_REF'],\n        expected_role=RUNTIME['checkpoint_role'],\n    )\n    checkpoint = new_saver.get_tuple(make_thread_config(thread_id))\n    if checkpoint is None:\n        new_pool.close()\n        raise RuntimeError('No saved checkpoint exists for this thread; run a conversation first.')\n    old_pool = CHECKPOINT_POOL\n    CHECKPOINT_POOL, CHECKPOINTER = new_pool, new_saver\n    GRAPH = build_inventory_graph(\n        INVENTORY_SERVICE, MODEL, CHECKPOINTER,\n        order_snapshot_provider=lambda: read_existing_orders(SUPABASE_CLIENT, INVENTORY_SERVICE),\n    )\n    old_pool.close()\n    print('PostgreSQL reconnection and checkpoint read: PASS (no model call)')\n    return checkpoint\n\n# Run after a conversation has completed to verify an actual persisted checkpoint.\nRECONNECTED_CHECKPOINT = verify_checkpoint_reconnection(THREAD_ID)\n"),
        markdown_cell("## Explicit facilitator cell: reset the scenario and start a new thread"),
        code_cell("# This cell changes demo records and must be run only when you intend a scenario reset.\n# It uses the separate SUPABASE_ADMIN_DATABASE_URL Colab Secret, never a model tool.\nRESET_TO_SCENARIO = 'disruption'\n_, THREAD_ID = reset_scenario_for_notebook(INVENTORY_SERVICE, RESET_TO_SCENARIO)\nSCENARIO = RESET_TO_SCENARIO\nACTIVE_SCENARIO = RESET_TO_SCENARIO\nprint('Scenario reset completed. New unique thread ID:', THREAD_ID)\nprint('Save this ID in the Session ID cell to resume it after a runtime restart.')\n"),
        markdown_cell("## Explicit facilitator cell: advance the simulated clock"),
        code_cell("# Facilitator-only database call; requires SUPABASE_ADMIN_DATABASE_URL in Colab Secrets.\n# Save the request key; retry with the same ADVANCE_DAYS, MESSAGE_SEED, and CLOCK_ADVANCE_KEY after an uncertain result.\nADVANCE_DAYS = 3\nMESSAGE_SEED = int(__import__('os').environ.get('SUPPLIER_MESSAGE_SEED', '2026'))\nif 'CLOCK_ADVANCE_KEY' not in globals() or CLOCK_ADVANCE_KEY is None:\n    CLOCK_ADVANCE_KEY = str(uuid4())\nprint('Clock request key (not a credential):', CLOCK_ADVANCE_KEY, '| message seed:', MESSAGE_SEED)\nNEW_SIMULATED_DATE = advance_scenario_clock(ADVANCE_DAYS, INVENTORY_SERVICE, idempotency_key=CLOCK_ADVANCE_KEY, message_seed=MESSAGE_SEED)\nprint('Simulated date:', NEW_SIMULATED_DATE)\nCLOCK_ADVANCE_KEY = None\n"),
        markdown_cell("## Explicit notebook cell: receive due simulated orders"),
        code_cell("RECEIVED_COUNT = receive_due_orders(INVENTORY_SERVICE)\nprint('Simulated orders received:', RECEIVED_COUNT)\n"),
        markdown_cell("## Close database connections when finished"),
        code_cell("if CHECKPOINT_POOL is not None:\n    CHECKPOINT_POOL.close()\nif getattr(SUPABASE_CLIENT, '_postgrest', None) is not None:\n    SUPABASE_CLIENT.postgrest.session.close()\nprint('Checkpoint pool and Supabase PostgREST session closed.')\n"),
    ]
    return {
        "cells": cells,
        "metadata": {
            "colab": {"name": OUTPUT.name, "provenance": []},
            "kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
            "language_info": {"name": "python", "version": "3.12"},
        },
        "nbformat": 4,
        "nbformat_minor": 5,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true", help="fail if the extension notebook differs from current sources")
    args = parser.parse_args()
    notebook = build_notebook()
    rendered = json.dumps(notebook, indent=2, ensure_ascii=False) + "\n"
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    if args.check:
        if not OUTPUT.exists() or OUTPUT.read_text(encoding="utf-8") != rendered:
            print("Stage 3 notebook is stale; rebuild it from source.")
            return 1
        print("Stage 3 notebook is synchronized with source.")
        return 0
    OUTPUT.write_text(rendered, encoding="utf-8")
    print(f"Built {OUTPUT.relative_to(ROOT)} ({len(notebook['cells'])} cells). Outputs are cleared.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
