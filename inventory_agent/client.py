"""Credential loading and construction for the non-LLM inventory client."""

from __future__ import annotations

import os
from typing import Any

from .service import InventoryService, InventoryServiceError


def _secret(name: str) -> str:
    value = os.environ.get(name)
    if value:
        return value
    try:
        from google.colab import userdata  # type: ignore[import-not-found]

        value = userdata.get(name)
    except Exception:
        value = None
    if not value:
        raise InventoryServiceError(f"Required secret {name} is not configured in the environment or Colab Secrets")
    return str(value)


def create_supabase_client() -> Any:
    """Build a Supabase client without displaying or logging credential values."""
    try:
        from supabase import create_client

        url = _secret("SUPABASE_URL")
        key = _secret("SUPABASE_KEY")
        client = create_client(url, key)
        if key.startswith("sb_secret_"):
            # supabase-py 2.34.1 treats every key as a JWT and defaults to
            # Authorization: Bearer <key>. Supabase's modern API keys belong
            # in apikey only. PostgREST reads this shared headers dict lazily.
            client.options.headers.pop("Authorization", None)
        return client
    except InventoryServiceError:
        raise
    except Exception:
        raise InventoryServiceError("Could not initialize the Supabase client; credential values were not shown") from None


def create_inventory_service() -> InventoryService:
    """Construct the service; the admin database secret is loaded only on reset."""
    return InventoryService(
        create_supabase_client(),
        admin_dsn_provider=lambda: _secret("SUPABASE_ADMIN_DATABASE_URL"),
    )
