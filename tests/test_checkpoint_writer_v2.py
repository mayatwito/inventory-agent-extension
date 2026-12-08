from __future__ import annotations

from pathlib import Path
import pytest

from inventory_agent import stage3_colab
from inventory_agent.stage3_checkpoint import (
    ALLOWED_CHECKPOINT_ROLES,
    LEGACY_CHECKPOINT_ROLE,
    V2_CHECKPOINT_ROLE,
    _validate_checkpoint_role_and_migrations,
    validate_checkpoint_uri,
)


ROOT = Path(__file__).parents[1]
PROJECT_REF = "uaipjupgerdppzwhlgjo"
POOLER_HOST = "aws-1-ap-northeast-1.pooler.supabase.com"
PG_URI_PREFIX = "postgresql" + "://"


class _Result:
    def __init__(self, *, one=None, many=None):
        self.one = one
        self.many = many or []

    def fetchone(self):
        return self.one

    def fetchall(self):
        return self.many


class _CheckpointConnection:
    def __init__(
        self, role: str, *, broad_policy: bool = False, extra_grant: bool = False,
        elevated: bool = False, has_membership: bool = False, rls_disabled: bool = False,
    ):
        self.role = role
        self.broad_policy = broad_policy
        self.extra_grant = extra_grant
        self.elevated = elevated
        self.has_membership = has_membership
        self.rls_disabled = rls_disabled

    def execute(self, query, params=None):
        sql = " ".join(query.lower().split())
        if "select current_schema()" in sql:
            return _Result(one=("inventory_checkpoints",))
        if "from pg_roles r" in sql:
            return _Result(one=(
                self.role, True, self.elevated, False, False, False, False,
                False, False, self.has_membership,
            ))
        if "from pg_class c join pg_namespace" in sql:
            return _Result(many=[
                ("checkpoint_migrations", not self.rls_disabled),
                ("checkpoints", True),
                ("checkpoint_blobs", True),
                ("checkpoint_writes", True),
            ])
        if "has_table_privilege" in sql:
            forbidden = [False] * 18
            if self.extra_grant:
                forbidden[0] = True
            return _Result(one=(True, False, False, *([True] * 10), *forbidden))
        if "from pg_policies" in sql:
            rows = []
            for policy_role in ALLOWED_CHECKPOINT_ROLES:
                rows.append(("checkpoint_migrations", [policy_role], "SELECT"))
                for table in ("checkpoints", "checkpoint_blobs", "checkpoint_writes"):
                    rows.extend((table, [policy_role], command) for command in ("SELECT", "INSERT", "UPDATE"))
            if self.broad_policy:
                rows.append(("checkpoints", ["public"], "SELECT"))
            return _Result(many=rows)
        if "from checkpoint_migrations" in sql:
            return _Result(many=[(version,) for version in range(10)])
        raise AssertionError("Unexpected checkpoint verification query")


class _Saver:
    MIGRATIONS = ["version"] * 10


def _uri(role: str, ref: str = PROJECT_REF) -> str:
    return f"{PG_URI_PREFIX}{role}.{ref}@{POOLER_HOST}:5432/postgres?sslmode=require"


@pytest.mark.parametrize("role", [LEGACY_CHECKPOINT_ROLE, V2_CHECKPOINT_ROLE])
def test_checkpoint_uri_requires_the_exact_dedicated_role_for_the_project(role):
    validate_checkpoint_uri(_uri(role), PROJECT_REF, role)

    with pytest.raises(ValueError, match="expected role and project"):
        validate_checkpoint_uri(_uri(role), "wdzedqbsglllnzigsvie", role)

    if role == V2_CHECKPOINT_ROLE:
        with pytest.raises(ValueError, match="expected role and project"):
            validate_checkpoint_uri(_uri(LEGACY_CHECKPOINT_ROLE), PROJECT_REF, V2_CHECKPOINT_ROLE)

    with pytest.raises(ValueError, match="approved dedicated writer"):
        validate_checkpoint_uri(_uri(role), PROJECT_REF, "postgres")


def test_v2_role_validation_accepts_coexisting_scoped_legacy_and_v2_policies():
    _validate_checkpoint_role_and_migrations(
        _CheckpointConnection(V2_CHECKPOINT_ROLE), _Saver, V2_CHECKPOINT_ROLE
    )


def test_v2_role_validation_rejects_non_dedicated_policy_roles():
    with pytest.raises(RuntimeError, match="scoped only to a dedicated writer role"):
        _validate_checkpoint_role_and_migrations(
            _CheckpointConnection(V2_CHECKPOINT_ROLE, broad_policy=True), _Saver, V2_CHECKPOINT_ROLE
        )


def test_v2_role_validation_rejects_excess_table_privileges():
    with pytest.raises(RuntimeError, match="excess checkpoint table privileges"):
        _validate_checkpoint_role_and_migrations(
            _CheckpointConnection(V2_CHECKPOINT_ROLE, extra_grant=True), _Saver, V2_CHECKPOINT_ROLE
        )


def test_v2_role_validation_requires_exact_current_role():
    with pytest.raises(RuntimeError, match="unprivileged, non-owner writer"):
        _validate_checkpoint_role_and_migrations(
            _CheckpointConnection(LEGACY_CHECKPOINT_ROLE), _Saver, V2_CHECKPOINT_ROLE
        )


@pytest.mark.parametrize(
    "connection",
    [_CheckpointConnection(V2_CHECKPOINT_ROLE, elevated=True),
     _CheckpointConnection(V2_CHECKPOINT_ROLE, has_membership=True),
     _CheckpointConnection(V2_CHECKPOINT_ROLE, rls_disabled=True)],
)
def test_v2_role_validation_rejects_elevated_or_insecure_role_state(connection):
    with pytest.raises(RuntimeError):
        _validate_checkpoint_role_and_migrations(connection, _Saver, V2_CHECKPOINT_ROLE)


def test_v2_colab_secret_is_preferred_without_reading_legacy_secret(monkeypatch):
    monkeypatch.setenv("SUPABASE_EXPECTED_PROJECT_REF", PROJECT_REF)
    values = {
        "OPENAI_API_KEY": "test-openai-key",
        "OPENAI_MODEL": "test-model",
        "SUPABASE_URL": f"https://{PROJECT_REF}.supabase.co",
        "SUPABASE_PROJECT_REF": PROJECT_REF,
        "SUPABASE_KEY": "test-supabase-key",
        stage3_colab.V2_CHECKPOINT_URI_SECRET: _uri(V2_CHECKPOINT_ROLE),
    }
    calls = []

    def secret(name):
        calls.append(name)
        if name not in values:
            raise RuntimeError("missing optional secret")
        return values[name]

    monkeypatch.setattr(stage3_colab, "get_colab_secret", secret)
    loaded = stage3_colab.load_colab_secrets()

    assert stage3_colab.V2_CHECKPOINT_URI_SECRET in loaded
    assert stage3_colab.LEGACY_CHECKPOINT_URI_SECRET not in loaded
    assert stage3_colab.LEGACY_CHECKPOINT_URI_SECRET not in calls


def test_v2_migration_is_additive_and_contains_no_password_or_data_mutation():
    sql = (ROOT / "migrations" / "20261208061644_stage3_checkpoint_writer_v2.sql").read_text()
    normalized = " ".join(sql.lower().split())

    assert "create role inventory_checkpoint_writer_v2 login nosuperuser nocreatedb nocreaterole noinherit noreplication nobypassrls" in normalized
    assert "grant usage on schema inventory_checkpoints to inventory_checkpoint_writer_v2" in normalized
    assert "grant select on inventory_checkpoints.checkpoint_migrations to inventory_checkpoint_writer_v2" in normalized
    assert normalized.count("create policy checkpoint_writer_v2_") == 10
    assert "password '" not in normalized and "password =" not in normalized
    assert not any(statement in normalized for statement in ("alter table", "truncate ", "delete from", "drop policy", "drop table"))
    assert "inventory.purchase_orders" not in normalized
    assert "inventory.agent_decisions" not in normalized


def test_admin_fallback_remains_disabled_by_default(monkeypatch):
    monkeypatch.delenv(stage3_colab.DEBUG_ADMIN_CHECKPOINT_FALLBACK_ENV, raising=False)
    assert not stage3_colab._debug_admin_checkpoint_fallback_enabled()
