"""Colab-only secret loading and live runtime construction."""

from __future__ import annotations

import os
import sys
from typing import Any
from urllib.parse import urlparse

from .client import create_supabase_client
from .service import InventoryService
from .stage3_agent import build_inventory_graph, read_existing_orders, validate_model_tool_support
from .stage3_checkpoint import EXPECTED_SUPABASE_REF, open_checkpoint_store
from .tools import build_model_tools


REQUIRED_COLAB_SECRETS = (
    "OPENAI_API_KEY",
    "OPENAI_MODEL",
    "SUPABASE_URL",
    "SUPABASE_KEY",
    "SUPABASE_DB_URI",
)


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


def load_colab_secrets() -> dict[str, str]:
    if sys.version_info[:2] != (3, 12):
        raise RuntimeError("Select a Python 3.12 Colab runtime before starting Stage 3")
    values = {name: get_colab_secret(name) for name in REQUIRED_COLAB_SECRETS}
    try:
        hostname = (urlparse(values["SUPABASE_URL"]).hostname or "").lower()
    except Exception:
        hostname = ""
    if hostname != f"{EXPECTED_SUPABASE_REF}.supabase.co":
        raise RuntimeError("SUPABASE_URL must identify the inventory-agent project")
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


def initialize_colab_runtime() -> dict[str, Any]:
    """Load secrets, validate DB/model access, then return the live graph runtime."""
    secrets = load_colab_secrets()
    supabase_client = create_supabase_client()
    service = InventoryService(
        supabase_client,
        # reset_scenario consults this only when its explicit notebook cell runs.
        admin_dsn_provider=lambda: get_colab_secret("SUPABASE_ADMIN_DATABASE_URL"),
    )

    # Validate production-data access via an existing read-only context RPC.
    context = service._context()
    scenario = str(context.get("scenario", ""))
    if scenario not in {"disruption", "anomaly", "consolidation", "budget", "injection"}:
        raise RuntimeError("Supabase returned an unsupported Stage 1 scenario")
    validate_inventory_data_api(supabase_client)
    snapshot = read_existing_orders(supabase_client, service)

    # Validate the pre-applied PostgresSaver 3.2.1 migration and dedicated role;
    # this check does not call PostgresSaver.setup() or modify database objects.
    checkpoint_pool, checkpointer = open_checkpoint_store(secrets["SUPABASE_DB_URI"])
    try:
        model = create_chat_model(secrets)
        tools = build_model_tools(service)
    except Exception:
        checkpoint_pool.close()
        raise
    expected = {
        "list_inventory", "get_sales_history", "get_supplier_options", "get_supplier_messages",
        "estimate_demand", "calculate_eoq", "reorder_point", "predict_stockout",
        "order_total_cost", "plan_orders", "create_purchase_order", "send_purchase_order", "log_decision",
    }
    if len(tools) != 13 or {tool.name for tool in tools} != expected:
        checkpoint_pool.close()
        raise RuntimeError("The Stage 2 tool list differs from the reviewed 13-tool contract")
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
    }
