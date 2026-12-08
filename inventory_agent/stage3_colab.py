"""Colab-only secret loading and live runtime construction."""

from __future__ import annotations

import os
import re
import sys
from typing import Any
from urllib.parse import urlparse

from .client import create_supabase_client
from .service import InventoryService
from .stage3_agent import build_inventory_graph, read_existing_orders, validate_model_tool_support
from .stage3_checkpoint import (
    LEGACY_CHECKPOINT_ROLE,
    V2_CHECKPOINT_ROLE,
    open_checkpoint_store,
    open_debug_admin_checkpoint_store,
)
from .tools import build_model_tools


REQUIRED_COLAB_SECRETS = (
    "OPENAI_API_KEY",
    "OPENAI_MODEL",
    "SUPABASE_URL",
    "SUPABASE_PROJECT_REF",
    "SUPABASE_KEY",
)
LEGACY_CHECKPOINT_URI_SECRET = "SUPABASE_DB_URI"
V2_CHECKPOINT_URI_SECRET = "SUPABASE_CHECKPOINT_DB_URI_V2"
DEBUG_ADMIN_CHECKPOINT_FALLBACK_ENV = "INVENTORY_CHECKPOINT_DEBUG_ADMIN_FALLBACK"


def get_colab_secret(name: str) -> str:
    """Return one Colab Secret or raise a value-free diagnostic."""
    try:
        from google.colab import userdata

        value = userdata.get(name)
    except Exception:
        value = None
    if not value or not str(value).strip():
        raise RuntimeError(f"Required Colab Secret {name} is not configured")
    return str(value).strip()


def _get_optional_colab_secret(name: str) -> str:
    try:
        return get_colab_secret(name)
    except RuntimeError:
        return ""


def _validate_project_binding(url: str, project_ref: str) -> None:
    """Fail closed when a runtime pins an expected project reference."""
    try:
        hostname = (urlparse(url).hostname or "").lower()
    except Exception:
        hostname = ""
    expected_ref = os.environ.get("SUPABASE_EXPECTED_PROJECT_REF", "").strip()
    if not re.fullmatch(r"[a-z0-9]{20}", project_ref) or hostname != f"{project_ref}.supabase.co":
        raise RuntimeError("SUPABASE_URL and SUPABASE_PROJECT_REF must identify the same project")
    if expected_ref and project_ref != expected_ref:
        raise RuntimeError("Supabase project does not match the project pinned for this runtime")


def load_colab_secrets() -> dict[str, str]:
    if sys.version_info[:2] != (3, 12):
        raise RuntimeError("Select a Python 3.12 Colab runtime before starting Stage 3")
    values = {name: get_colab_secret(name) for name in REQUIRED_COLAB_SECRETS}
    v2_uri = _get_optional_colab_secret(V2_CHECKPOINT_URI_SECRET)
    if v2_uri:
        values[V2_CHECKPOINT_URI_SECRET] = v2_uri
    else:
        values[LEGACY_CHECKPOINT_URI_SECRET] = get_colab_secret(LEGACY_CHECKPOINT_URI_SECRET)
    project_ref = values["SUPABASE_PROJECT_REF"]
    _validate_project_binding(values["SUPABASE_URL"], project_ref)
    if not values["OPENAI_MODEL"] or any(char.isspace() for char in values["OPENAI_MODEL"]):
        raise RuntimeError("OPENAI_MODEL must name one model available to this OpenAI account")
    # Stage 2's existing constructor reads these two secrets from environment or
    # Colab Secrets. Keep their values in process memory only; never display them.
    os.environ["SUPABASE_URL"] = values["SUPABASE_URL"]
    os.environ["SUPABASE_KEY"] = values["SUPABASE_KEY"]
    os.environ["LANGGRAPH_STRICT_MSGPACK"] = "true"
    return values


def create_chat_model(secrets: dict[str, str]) -> Any:
    """Create a timeout-bounded model from OPENAI_MODEL, without temperature."""
    try:
        from langchain_openai import ChatOpenAI

        return ChatOpenAI(
            model=secrets["OPENAI_MODEL"],
            api_key=secrets["OPENAI_API_KEY"],
            timeout=45,
            max_retries=2,
        )
    except Exception:
        raise RuntimeError("Could not initialize the configured OpenAI model; no secret values were shown") from None


def validate_inventory_data_api(client: Any) -> None:
    """Verify the three read paths with authorized, zero-row requests."""
    for table in ("suppliers", "purchase_orders", "po_lines"):
        try:
            client.schema("inventory").table(table).select("*").limit(0).execute()
        except Exception:
            raise RuntimeError(
                f"Authorized inventory Data API check failed for inventory.{table}; no response data was shown"
            ) from None


def _debug_admin_checkpoint_fallback_enabled() -> bool:
    value = os.environ.get(DEBUG_ADMIN_CHECKPOINT_FALLBACK_ENV, "").strip().lower()
    if value in {"", "0", "false"}:
        return False
    if value in {"1", "true"}:
        return True
    raise RuntimeError(f"{DEBUG_ADMIN_CHECKPOINT_FALLBACK_ENV} must be unset or set to '1'")


def _admin_database_uri_for_debug_fallback() -> str:
    value = os.environ.get("SUPABASE_ADMIN_DATABASE_URL", "").strip()
    if not value:
        value = get_colab_secret("SUPABASE_ADMIN_DATABASE_URL")
    return value


def _open_runtime_checkpoint_store(
    secrets: dict[str, str], project_ref: str, *, debug_admin_fallback: bool
) -> tuple[Any, Any, str, str | None, str]:
    if debug_admin_fallback:
        if secrets.get(V2_CHECKPOINT_URI_SECRET):
            raise RuntimeError(
                "Disable the debug admin fallback before validating the dedicated v2 checkpoint connection"
            )
        # TEMPORARY DEBUG ONLY. The secret stays local to this call and is not
        # copied into the runtime's returned secrets mapping.
        pool, saver = open_debug_admin_checkpoint_store(
            _admin_database_uri_for_debug_fallback(),
            expected_project_ref=project_ref,
        )
        return pool, saver, "DEBUG ONLY: admin checkpoint fallback", None, "postgres"
    v2_uri = secrets.get(V2_CHECKPOINT_URI_SECRET)
    if v2_uri:
        # Selecting this path is itself a fail-closed authentication and
        # authorization gate; no legacy or admin fallback is attempted on error.
        pool, saver = open_checkpoint_store(
            v2_uri,
            expected_project_ref=project_ref,
            expected_role=V2_CHECKPOINT_ROLE,
        )
        return pool, saver, "dedicated checkpoint writer v2", V2_CHECKPOINT_URI_SECRET, V2_CHECKPOINT_ROLE
    legacy_uri = secrets.get(LEGACY_CHECKPOINT_URI_SECRET)
    if not legacy_uri:
        raise RuntimeError("Configure a dedicated checkpoint writer connection secret")
    pool, saver = open_checkpoint_store(
        legacy_uri,
        expected_project_ref=project_ref,
        expected_role=LEGACY_CHECKPOINT_ROLE,
    )
    return pool, saver, "dedicated checkpoint writer", LEGACY_CHECKPOINT_URI_SECRET, LEGACY_CHECKPOINT_ROLE


def initialize_runtime(secrets: dict[str, str]) -> dict[str, Any]:
    """Build the shared live runtime from server-side secrets."""
    missing = [name for name in REQUIRED_COLAB_SECRETS if not secrets.get(name)]
    if missing:
        raise RuntimeError(f"Required runtime secret {missing[0]} is not configured")
    if not secrets.get(V2_CHECKPOINT_URI_SECRET) and not secrets.get(LEGACY_CHECKPOINT_URI_SECRET):
        raise RuntimeError("Configure a dedicated checkpoint writer connection secret")
    if sys.version_info[:2] != (3, 12):
        raise RuntimeError("Select a Python 3.12 runtime before starting Stage 3")
    project_ref = secrets.get("SUPABASE_PROJECT_REF", "")
    _validate_project_binding(secrets["SUPABASE_URL"], project_ref)
    if any(char.isspace() for char in secrets["OPENAI_MODEL"]):
        raise RuntimeError("OPENAI_MODEL must name one model available to this OpenAI account")
    os.environ["SUPABASE_URL"] = secrets["SUPABASE_URL"]
    os.environ["SUPABASE_KEY"] = secrets["SUPABASE_KEY"]
    os.environ["LANGGRAPH_STRICT_MSGPACK"] = "true"
    supabase_client = create_supabase_client()
    service = InventoryService(
        supabase_client,
        # reset_scenario consults this only when its explicit notebook cell runs.
        admin_dsn_provider=lambda: _runtime_admin_secret(),
    )

    # Validate production-data access via an existing read-only context RPC.
    context = service._context()
    scenario = str(context.get("scenario", ""))
    if scenario not in {"disruption", "anomaly", "consolidation", "budget", "injection"}:
        raise RuntimeError("Supabase returned an unsupported Stage 1 scenario")
    validate_inventory_data_api(supabase_client)
    snapshot = read_existing_orders(supabase_client, service)

    debug_admin_fallback = _debug_admin_checkpoint_fallback_enabled()
    checkpoint_pool, checkpointer, checkpoint_mode, checkpoint_uri_secret, checkpoint_role = _open_runtime_checkpoint_store(
        secrets, project_ref, debug_admin_fallback=debug_admin_fallback
    )
    try:
        model = create_chat_model(secrets)
        tools = build_model_tools(service)
    except Exception:
        checkpoint_pool.close()
        raise
    expected = {
        "list_inventory", "get_sales_history", "get_supplier_options", "get_supplier_messages",
        "estimate_demand", "calculate_eoq", "reorder_point", "predict_stockout",
        "order_total_cost", "plan_orders", "create_purchase_order", "send_purchase_order", "cancel_purchase_order", "log_decision",
    }
    if len(tools) != 14 or {tool.name for tool in tools} != expected:
        checkpoint_pool.close()
        raise RuntimeError("The Stage 3 tool list differs from the reviewed 14-tool contract")
    try:
        validate_model_tool_support(model, tools)
    except Exception:
        checkpoint_pool.close()
        raise

    graph = build_inventory_graph(
        service,
        model,
        checkpointer,
        order_snapshot_provider=lambda: read_existing_orders(supabase_client, service),
    )
    return {
        "secrets": secrets,
        "supabase_client": supabase_client,
        "service": service,
        "checkpoint_pool": checkpoint_pool,
        "checkpointer": checkpointer,
        "model": model,
        "tools": tools,
        "graph": graph,
        "initial_order_snapshot": snapshot,
        "active_scenario": scenario,
        "checkpoint_mode": checkpoint_mode,
        "checkpoint_uri_secret": checkpoint_uri_secret,
        "checkpoint_role": checkpoint_role,
    }


def initialize_colab_runtime() -> dict[str, Any]:
    """Load Colab Secrets, then build the shared notebook runtime."""
    return initialize_runtime(load_colab_secrets())


def _runtime_admin_secret() -> str:
    """Resolve the facilitator URI only when a human control explicitly needs it."""
    value = os.environ.get("SUPABASE_ADMIN_DATABASE_URL")
    if not value:
        raise RuntimeError("SUPABASE_ADMIN_DATABASE_URL is not configured")
    return value


def initialize_environment_runtime() -> dict[str, Any]:
    """Build the same runtime from server environment variables for the web app."""
    if sys.version_info[:2] != (3, 12):
        raise RuntimeError("Select a Python 3.12 runtime before starting Stage 3")
    names = (*REQUIRED_COLAB_SECRETS, "SUPABASE_ADMIN_DATABASE_URL")
    secrets = {name: os.environ.get(name, "").strip() for name in names}
    v2_uri = os.environ.get(V2_CHECKPOINT_URI_SECRET, "").strip()
    legacy_uri = os.environ.get(LEGACY_CHECKPOINT_URI_SECRET, "").strip()
    if v2_uri:
        secrets[V2_CHECKPOINT_URI_SECRET] = v2_uri
    elif legacy_uri:
        secrets[LEGACY_CHECKPOINT_URI_SECRET] = legacy_uri
    # The facilitator URI is optional until reset or clock advancement is used.
    secrets.pop("SUPABASE_ADMIN_DATABASE_URL")
    seed_text = os.environ.get("SUPPLIER_MESSAGE_SEED", "2026").strip()
    try:
        message_seed = int(seed_text)
    except ValueError:
        raise RuntimeError("SUPPLIER_MESSAGE_SEED must be an integer from 0 to 2147483647") from None
    if not 0 <= message_seed <= 2147483647:
        raise RuntimeError("SUPPLIER_MESSAGE_SEED must be an integer from 0 to 2147483647")
    runtime = initialize_runtime(secrets)
    runtime["supplier_message_seed"] = message_seed
    return runtime
