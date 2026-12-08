"""PostgresSaver runtime checks for the pre-applied Stage 1 checkpoint schema."""

from __future__ import annotations

import re
from typing import Any, Callable


EXPECTED_SUPABASE_REF = "wdzedqbsglllnzigsvie"
EXPECTED_CHECKPOINT_SCHEMA = "inventory_checkpoints"
CHECKPOINT_SEARCH_PATH = "inventory_checkpoints,public"


def validate_checkpoint_uri(db_uri: str, expected_project_ref: str = EXPECTED_SUPABASE_REF) -> None:
    """Validate routing and TLS without ever echoing the connection URI."""
    try:
        from psycopg.conninfo import conninfo_to_dict

        options = conninfo_to_dict(db_uri)
    except Exception:
        raise ValueError("SUPABASE_DB_URI is not a valid PostgreSQL connection URI") from None

    if not re.fullmatch(r"[a-z0-9]{20}", expected_project_ref):
        raise ValueError("SUPABASE_PROJECT_REF must be a valid Supabase project reference")
    host = str(options.get("host", "")).lower()
    port = str(options.get("port", ""))
    sslmode = str(options.get("sslmode", "")).lower()
    username = str(options.get("user", ""))
    if not host.endswith(".pooler.supabase.com"):
        raise ValueError("SUPABASE_DB_URI must use the Supabase session pooler host")
    if port != "5432":
        raise ValueError("SUPABASE_DB_URI must use session pooler port 5432")
    if sslmode not in {"require", "verify-ca", "verify-full"}:
        raise ValueError("SUPABASE_DB_URI must require SSL")
    if not username.endswith("." + expected_project_ref):
        raise ValueError("SUPABASE_DB_URI must route to the configured Supabase project")


def validate_debug_admin_checkpoint_uri(
    db_uri: str, expected_project_ref: str
) -> None:
    """Accept only a TLS-protected postgres URI bound to the expected Supabase project."""
    try:
        from psycopg.conninfo import conninfo_to_dict

        options = conninfo_to_dict(db_uri)
    except Exception:
        raise ValueError("SUPABASE_ADMIN_DATABASE_URL is not a valid PostgreSQL connection URI") from None

    if not re.fullmatch(r"[a-z0-9]{20}", expected_project_ref):
        raise ValueError("SUPABASE_PROJECT_REF must be a valid Supabase project reference")
    host = str(options.get("host", "")).lower()
    port = str(options.get("port", ""))
    username = str(options.get("user", ""))
    database = str(options.get("dbname", ""))
    sslmode = str(options.get("sslmode", "")).lower()
    direct_target = host == f"db.{expected_project_ref}.supabase.co" and username == "postgres"
    session_pooler_target = (
        host.endswith(".pooler.supabase.com")
        and username == f"postgres.{expected_project_ref}"
        and port == "5432"
    )
    if not (direct_target or session_pooler_target):
        raise ValueError("SUPABASE_ADMIN_DATABASE_URL does not identify the pinned project admin endpoint")
    if port != "5432" or database != "postgres":
        raise ValueError("SUPABASE_ADMIN_DATABASE_URL must use database postgres on port 5432")
    if sslmode not in {"require", "verify-ca", "verify-full"}:
        raise ValueError("SUPABASE_ADMIN_DATABASE_URL must require SSL")


def _validate_checkpoint_role_and_migrations(connection: Any, saver_type: Any) -> None:
    expected_version = len(saver_type.MIGRATIONS) - 1
    if expected_version != 9:
        raise RuntimeError("Pinned PostgresSaver migration sequence differs from the reviewed Stage 1 schema")

    current_schema = connection.execute("select current_schema()").fetchone()[0]
    if current_schema != EXPECTED_CHECKPOINT_SCHEMA:
        raise RuntimeError("Checkpoint connection search_path is not inventory_checkpoints first")

    role_row = connection.execute(
        """select r.rolname, r.rolsuper, r.rolbypassrls,
                  exists (
                    select 1 from pg_class c join pg_namespace n on n.oid=c.relnamespace
                    where n.nspname=%s and c.relowner=r.oid
                  ) as owns_checkpoint_objects
           from pg_roles r where r.rolname=current_user""",
        (EXPECTED_CHECKPOINT_SCHEMA,),
    ).fetchone()
    if not role_row:
        raise RuntimeError("Could not verify the checkpoint database role")
    role_name, is_superuser, bypasses_rls, owns_objects = role_row
    if role_name in {"service_role", "anon", "authenticated"} or is_superuser or bypasses_rls or owns_objects:
        raise RuntimeError("Use a dedicated non-owner checkpoint role without BYPASSRLS")

    rls_rows = connection.execute(
        """select c.relname, c.relrowsecurity
           from pg_class c join pg_namespace n on n.oid=c.relnamespace
           where n.nspname=%s and c.relkind='r'
             and c.relname = any(%s)""",
        (EXPECTED_CHECKPOINT_SCHEMA, [
            "checkpoint_migrations", "checkpoints", "checkpoint_blobs", "checkpoint_writes"
        ]),
    ).fetchall()
    rls = {name: enabled for name, enabled in rls_rows}
    expected_tables = {"checkpoint_migrations", "checkpoints", "checkpoint_blobs", "checkpoint_writes"}
    if set(rls) != expected_tables or not all(rls.values()):
        raise RuntimeError("Checkpoint tables are missing or RLS is not enabled on all four tables")

    privilege_checks = connection.execute(
        """select
             has_table_privilege(current_user, 'inventory_checkpoints.checkpoint_migrations', 'SELECT'),
             has_table_privilege(current_user, 'inventory_checkpoints.checkpoints', 'SELECT'),
             has_table_privilege(current_user, 'inventory_checkpoints.checkpoints', 'INSERT'),
             has_table_privilege(current_user, 'inventory_checkpoints.checkpoints', 'UPDATE'),
             has_table_privilege(current_user, 'inventory_checkpoints.checkpoint_blobs', 'SELECT'),
             has_table_privilege(current_user, 'inventory_checkpoints.checkpoint_blobs', 'INSERT'),
             has_table_privilege(current_user, 'inventory_checkpoints.checkpoint_blobs', 'UPDATE'),
             has_table_privilege(current_user, 'inventory_checkpoints.checkpoint_writes', 'SELECT'),
             has_table_privilege(current_user, 'inventory_checkpoints.checkpoint_writes', 'INSERT'),
             has_table_privilege(current_user, 'inventory_checkpoints.checkpoint_writes', 'UPDATE')"""
    ).fetchone()
    if not privilege_checks or not all(privilege_checks):
        raise RuntimeError("Checkpoint role lacks the table privileges required by PostgresSaver")

    policies = connection.execute(
        """select tablename, roles, cmd from pg_policies
           where schemaname=%s""",
        (EXPECTED_CHECKPOINT_SCHEMA,),
    ).fetchall()
    policy_commands: dict[str, set[str]] = {}
    for table, roles, command in policies:
        if roles != [role_name]:
            raise RuntimeError("Checkpoint RLS policies must be scoped only to the dedicated checkpoint role")
        policy_commands.setdefault(table, set()).add(command.upper())
    needed = {
        "checkpoint_migrations": {"SELECT"},
        "checkpoints": {"SELECT", "INSERT", "UPDATE"},
        "checkpoint_blobs": {"SELECT", "INSERT", "UPDATE"},
        "checkpoint_writes": {"SELECT", "INSERT", "UPDATE"},
    }
    if any(not all(any(cmd in policy_commands.get(table, set()) for cmd in (required, "ALL"))
                     for required in required_commands)
           for table, required_commands in needed.items()):
        raise RuntimeError("Checkpoint role is missing one or more required table-scoped RLS policies")

    applied = [row[0] for row in connection.execute(
        "select v from checkpoint_migrations order by v"
    ).fetchall()]
    expected = list(range(expected_version + 1))
    if applied != expected:
        raise RuntimeError(
            "Checkpoint migration version does not match pinned PostgresSaver 3.2.1; "
            "runtime migration upgrades are disabled"
        )


def open_checkpoint_store(
    db_uri: str,
    *,
    expected_project_ref: str = EXPECTED_SUPABASE_REF,
    pool_factory: Callable[..., Any] | None = None,
    saver_type: Any | None = None,
) -> tuple[Any, Any]:
    """Open a persistent session pool and verify migration state without setup()."""
    validate_checkpoint_uri(db_uri, expected_project_ref)
    if pool_factory is None:
        from psycopg_pool import ConnectionPool

        pool_factory = ConnectionPool
    if saver_type is None:
        from langgraph.checkpoint.postgres import PostgresSaver

        saver_type = PostgresSaver

    pool = pool_factory(
        conninfo=db_uri,
        kwargs={
            "autocommit": True,
            "prepare_threshold": 0,
            "options": f"-c search_path={CHECKPOINT_SEARCH_PATH}",
        },
        min_size=1,
        max_size=4,
        timeout=15,
        open=False,
    )
    try:
        pool.open(wait=True, timeout=15)
        with pool.connection(timeout=15) as connection:
            _validate_checkpoint_role_and_migrations(connection, saver_type)
        # Do not call saver.setup(): the schema and migration rows are pre-applied.
        return pool, saver_type(pool)
    except (ValueError, RuntimeError):
        pool.close()
        raise
    except Exception:
        pool.close()
        raise RuntimeError(
            "Could not verify checkpoint database access; connection details were omitted"
        ) from None


def _validate_debug_admin_checkpoint_state(connection: Any, saver_type: Any) -> None:
    """Read-only checks for the pre-existing checkpoint schema before debug use."""
    expected_version = len(saver_type.MIGRATIONS) - 1
    if expected_version != 9:
        raise RuntimeError("Pinned PostgresSaver migration sequence differs from the reviewed Stage 1 schema")

    identity = connection.execute(
        """select current_database(), current_user,
                  coalesce((select rolsuper or rolbypassrls from pg_roles where rolname=current_user), false)"""
    ).fetchone()
    if not identity or identity != ("postgres", "postgres", True):
        raise RuntimeError("Debug checkpoint fallback did not connect as the verified project admin")

    current_schema = connection.execute("select current_schema()").fetchone()[0]
    if current_schema != EXPECTED_CHECKPOINT_SCHEMA:
        raise RuntimeError("Checkpoint connection search_path is not inventory_checkpoints first")

    rls_rows = connection.execute(
        """select c.relname, c.relrowsecurity
           from pg_class c join pg_namespace n on n.oid=c.relnamespace
           where n.nspname=%s and c.relkind='r'
             and c.relname = any(%s)""",
        (EXPECTED_CHECKPOINT_SCHEMA, [
            "checkpoint_migrations", "checkpoints", "checkpoint_blobs", "checkpoint_writes"
        ]),
    ).fetchall()
    rls = {name: enabled for name, enabled in rls_rows}
    expected_tables = {"checkpoint_migrations", "checkpoints", "checkpoint_blobs", "checkpoint_writes"}
    if set(rls) != expected_tables or not all(rls.values()):
        raise RuntimeError("Checkpoint tables are missing or RLS is not enabled on all four tables")

    applied = [row[0] for row in connection.execute(
        "select v from checkpoint_migrations order by v"
    ).fetchall()]
    if applied != list(range(expected_version + 1)):
        raise RuntimeError(
            "Checkpoint migration version does not match pinned PostgresSaver 3.2.1; "
            "runtime migration upgrades are disabled"
        )


def open_debug_admin_checkpoint_store(
    db_uri: str,
    *,
    expected_project_ref: str,
    pool_factory: Callable[..., Any] | None = None,
    saver_type: Any | None = None,
) -> tuple[Any, Any]:
    """Temporary debug-only PostgresSaver path using the verified project admin URI."""
    validate_debug_admin_checkpoint_uri(db_uri, expected_project_ref)
    if pool_factory is None:
        from psycopg_pool import ConnectionPool

        pool_factory = ConnectionPool
    if saver_type is None:
        from langgraph.checkpoint.postgres import PostgresSaver

        saver_type = PostgresSaver

    pool = pool_factory(
        conninfo=db_uri,
        kwargs={
            "autocommit": True,
            "prepare_threshold": 0,
            "options": f"-c search_path={CHECKPOINT_SEARCH_PATH}",
        },
        min_size=1,
        max_size=4,
        timeout=15,
        open=False,
    )
    try:
        pool.open(wait=True, timeout=15)
        with pool.connection(timeout=15) as connection:
            _validate_debug_admin_checkpoint_state(connection, saver_type)
        # The schema and migration rows are pre-applied; never call saver.setup().
        return pool, saver_type(pool)
    except (ValueError, RuntimeError):
        pool.close()
        raise
    except Exception:
        pool.close()
        raise RuntimeError(
            "Could not verify debug checkpoint database access; connection details were omitted"
        ) from None
