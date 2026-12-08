"""PostgresSaver runtime checks for the pre-applied Stage 1 checkpoint schema."""

from __future__ import annotations

import re
from typing import Any, Callable


EXPECTED_SUPABASE_REF = "wdzedqbsglllnzigsvie"
EXPECTED_CHECKPOINT_SCHEMA = "inventory_checkpoints"
CHECKPOINT_SEARCH_PATH = "inventory_checkpoints,public"
LEGACY_CHECKPOINT_ROLE = "inventory_checkpoint_writer"
V2_CHECKPOINT_ROLE = "inventory_checkpoint_writer_v2"
ALLOWED_CHECKPOINT_ROLES = frozenset({LEGACY_CHECKPOINT_ROLE, V2_CHECKPOINT_ROLE})


def validate_checkpoint_uri(
    db_uri: str,
    expected_project_ref: str = EXPECTED_SUPABASE_REF,
    expected_role: str = LEGACY_CHECKPOINT_ROLE,
) -> None:
    """Validate routing and TLS without ever echoing the connection URI."""
    try:
        from psycopg.conninfo import conninfo_to_dict

        options = conninfo_to_dict(db_uri)
    except Exception:
        raise ValueError("Dedicated checkpoint URI is not a valid PostgreSQL connection URI") from None

    if expected_role not in ALLOWED_CHECKPOINT_ROLES:
        raise ValueError("Checkpoint database role is not an approved dedicated writer")
    if not re.fullmatch(r"[a-z0-9]{20}", expected_project_ref):
        raise ValueError("SUPABASE_PROJECT_REF must be a valid Supabase project reference")
    host = str(options.get("host", "")).lower()
    port = str(options.get("port", ""))
    sslmode = str(options.get("sslmode", "")).lower()
    username = str(options.get("user", ""))
    database = str(options.get("dbname", ""))
    if not host.endswith(".pooler.supabase.com"):
        raise ValueError("Dedicated checkpoint URI must use the Supabase session pooler host")
    if port != "5432":
        raise ValueError("Dedicated checkpoint URI must use session pooler port 5432")
    if sslmode not in {"require", "verify-ca", "verify-full"}:
        raise ValueError("Dedicated checkpoint URI must require SSL")
    if database != "postgres":
        raise ValueError("Dedicated checkpoint URI must connect to the postgres database")
    if username != f"{expected_role}.{expected_project_ref}":
        raise ValueError("Dedicated checkpoint URI must use the expected role and project reference")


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


def _normalize_policy_roles(roles: Any) -> set[str]:
    if isinstance(roles, str):
        value = roles.strip().strip("{}")
        return {role.strip().strip('"') for role in value.split(",") if role.strip()}
    return {str(role) for role in (roles or [])}


def _validate_checkpoint_role_and_migrations(
    connection: Any, saver_type: Any, expected_role: str
) -> None:
    expected_version = len(saver_type.MIGRATIONS) - 1
    if expected_version != 9:
        raise RuntimeError("Pinned PostgresSaver migration sequence differs from the reviewed Stage 1 schema")

    current_schema = connection.execute("select current_schema()").fetchone()[0]
    if current_schema != EXPECTED_CHECKPOINT_SCHEMA:
        raise RuntimeError("Checkpoint connection search_path is not inventory_checkpoints first")

    role_row = connection.execute(
        """select r.rolname, r.rolcanlogin, r.rolsuper, r.rolcreatedb,
                  r.rolcreaterole, r.rolinherit, r.rolreplication, r.rolbypassrls,
                  exists (
                    select 1 from pg_class c join pg_namespace n on n.oid=c.relnamespace
                    where n.nspname=%s and c.relowner=r.oid
                  ) as owns_checkpoint_objects,
                  exists (select 1 from pg_auth_members m where m.member=r.oid) as has_role_memberships
           from pg_roles r where r.rolname=current_user""",
        (EXPECTED_CHECKPOINT_SCHEMA,),
    ).fetchone()
    if not role_row:
        raise RuntimeError("Could not verify the checkpoint database role")
    (role_name, can_login, is_superuser, can_create_db, can_create_role,
     can_inherit, can_replicate, bypasses_rls, owns_objects, has_memberships) = role_row
    if (
        role_name != expected_role
        or not can_login
        or is_superuser
        or can_create_db
        or can_create_role
        or can_inherit
        or can_replicate
        or bypasses_rls
        or owns_objects
        or has_memberships
    ):
        raise RuntimeError("Checkpoint role is not the approved unprivileged, non-owner writer")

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
             has_schema_privilege(current_user, 'inventory_checkpoints', 'USAGE'),
             has_schema_privilege(current_user, 'inventory_checkpoints', 'CREATE'),
             has_schema_privilege(current_user, 'inventory', 'USAGE'),
             has_table_privilege(current_user, 'inventory_checkpoints.checkpoint_migrations', 'SELECT'),
             has_table_privilege(current_user, 'inventory_checkpoints.checkpoints', 'SELECT'),
             has_table_privilege(current_user, 'inventory_checkpoints.checkpoints', 'INSERT'),
             has_table_privilege(current_user, 'inventory_checkpoints.checkpoints', 'UPDATE'),
             has_table_privilege(current_user, 'inventory_checkpoints.checkpoint_blobs', 'SELECT'),
             has_table_privilege(current_user, 'inventory_checkpoints.checkpoint_blobs', 'INSERT'),
             has_table_privilege(current_user, 'inventory_checkpoints.checkpoint_blobs', 'UPDATE'),
             has_table_privilege(current_user, 'inventory_checkpoints.checkpoint_writes', 'SELECT'),
             has_table_privilege(current_user, 'inventory_checkpoints.checkpoint_writes', 'INSERT'),
             has_table_privilege(current_user, 'inventory_checkpoints.checkpoint_writes', 'UPDATE'),
             has_table_privilege(current_user, 'inventory_checkpoints.checkpoint_migrations', 'INSERT'),
             has_table_privilege(current_user, 'inventory_checkpoints.checkpoint_migrations', 'UPDATE'),
             has_table_privilege(current_user, 'inventory_checkpoints.checkpoint_migrations', 'DELETE'),
             has_table_privilege(current_user, 'inventory_checkpoints.checkpoint_migrations', 'TRUNCATE'),
             has_table_privilege(current_user, 'inventory_checkpoints.checkpoint_migrations', 'REFERENCES'),
             has_table_privilege(current_user, 'inventory_checkpoints.checkpoint_migrations', 'TRIGGER'),
             has_table_privilege(current_user, 'inventory_checkpoints.checkpoints', 'DELETE'),
             has_table_privilege(current_user, 'inventory_checkpoints.checkpoints', 'TRUNCATE'),
             has_table_privilege(current_user, 'inventory_checkpoints.checkpoints', 'REFERENCES'),
             has_table_privilege(current_user, 'inventory_checkpoints.checkpoints', 'TRIGGER'),
             has_table_privilege(current_user, 'inventory_checkpoints.checkpoint_blobs', 'DELETE'),
             has_table_privilege(current_user, 'inventory_checkpoints.checkpoint_blobs', 'TRUNCATE'),
             has_table_privilege(current_user, 'inventory_checkpoints.checkpoint_blobs', 'REFERENCES'),
             has_table_privilege(current_user, 'inventory_checkpoints.checkpoint_blobs', 'TRIGGER'),
             has_table_privilege(current_user, 'inventory_checkpoints.checkpoint_writes', 'DELETE'),
             has_table_privilege(current_user, 'inventory_checkpoints.checkpoint_writes', 'TRUNCATE'),
             has_table_privilege(current_user, 'inventory_checkpoints.checkpoint_writes', 'REFERENCES'),
             has_table_privilege(current_user, 'inventory_checkpoints.checkpoint_writes', 'TRIGGER')"""
    ).fetchone()
    if not privilege_checks:
        raise RuntimeError("Could not verify checkpoint role privileges")
    if privilege_checks[0] is not True or privilege_checks[1] or privilege_checks[2]:
        raise RuntimeError("Checkpoint role has an unexpected schema grant")
    if not all(privilege_checks[3:13]):
        raise RuntimeError("Checkpoint role lacks the minimum privileges required by PostgresSaver")
    if any(privilege_checks[13:]):
        raise RuntimeError("Checkpoint role has excess checkpoint table privileges")

    policies = connection.execute(
        """select tablename, roles, cmd from pg_policies
           where schemaname=%s""",
        (EXPECTED_CHECKPOINT_SCHEMA,),
    ).fetchall()
    policy_commands: dict[tuple[str, str], set[str]] = {}
    for table, roles, command in policies:
        policy_roles = _normalize_policy_roles(roles)
        if len(policy_roles) != 1 or not policy_roles.issubset(ALLOWED_CHECKPOINT_ROLES):
            raise RuntimeError("Checkpoint RLS policies must be scoped only to a dedicated writer role")
        policy_role = next(iter(policy_roles))
        policy_commands.setdefault((table, policy_role), set()).add(command.upper())
    needed = {
        "checkpoint_migrations": {"SELECT"},
        "checkpoints": {"SELECT", "INSERT", "UPDATE"},
        "checkpoint_blobs": {"SELECT", "INSERT", "UPDATE"},
        "checkpoint_writes": {"SELECT", "INSERT", "UPDATE"},
    }
    if any(not all(required in policy_commands.get((table, role_name), set())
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
    expected_role: str = LEGACY_CHECKPOINT_ROLE,
    pool_factory: Callable[..., Any] | None = None,
    saver_type: Any | None = None,
) -> tuple[Any, Any]:
    """Open a persistent session pool and verify migration state without setup()."""
    validate_checkpoint_uri(db_uri, expected_project_ref, expected_role)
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
            _validate_checkpoint_role_and_migrations(connection, saver_type, expected_role)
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
