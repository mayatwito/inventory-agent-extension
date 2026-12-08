from contextlib import contextmanager
from unittest.mock import Mock

import pytest

from inventory_agent import stage3_colab
from inventory_agent.stage3_checkpoint import (
    LEGACY_CHECKPOINT_ROLE,
    V2_CHECKPOINT_ROLE,
    open_debug_admin_checkpoint_store,
    validate_debug_admin_checkpoint_uri,
)


PROJECT_REF = "uaipjupgerdppzwhlgjo"
PG_URI_PREFIX = "postgresql" + "://"
DIRECT_ADMIN_URI = f"{PG_URI_PREFIX}postgres@db.{PROJECT_REF}.supabase.co:5432/postgres?sslmode=require"
POOLER_ADMIN_URI = (
    f"{PG_URI_PREFIX}postgres.{PROJECT_REF}@aws-1-ap-northeast-1.pooler.supabase.com:"
    "5432/postgres?sslmode=require"
)


class _FakeConnection:
    def __init__(self, *, database="postgres", role="postgres", bypass=True, schema="inventory_checkpoints"):
        self.identity = (database, role, bypass)
        self.schema = schema

    def execute(self, query, params=None):
        normalized = " ".join(query.lower().split())
        if "select current_database(), current_user" in normalized:
            return Mock(fetchone=Mock(return_value=self.identity))
        if "select current_schema()" in normalized:
            return Mock(fetchone=Mock(return_value=(self.schema,)))
        if "from pg_class c join pg_namespace" in normalized:
            return Mock(fetchall=Mock(return_value=[
                ("checkpoint_migrations", True),
                ("checkpoints", True),
                ("checkpoint_blobs", True),
                ("checkpoint_writes", True),
            ]))
        if "from checkpoint_migrations" in normalized:
            return Mock(fetchall=Mock(return_value=[(v,) for v in range(10)]))
        raise AssertionError("Unexpected debug fallback validation query")


class _FakePool:
    instances = []

    def __init__(self, *, conninfo, **kwargs):
        self.conninfo = conninfo
        self.kwargs = kwargs
        self.opened = False
        self.closed = False
        self.connection_obj = _FakeConnection()
        type(self).instances.append(self)

    def open(self, *, wait, timeout):
        self.opened = wait and timeout == 15

    @contextmanager
    def connection(self, *, timeout):
        assert timeout == 15
        yield self.connection_obj

    def close(self):
        self.closed = True


class _FakeSaver:
    MIGRATIONS = ["migration"] * 10

    def __init__(self, pool):
        self.pool = pool


def test_debug_admin_uri_is_bound_to_expected_project_and_secure_session():
    validate_debug_admin_checkpoint_uri(DIRECT_ADMIN_URI, PROJECT_REF)
    validate_debug_admin_checkpoint_uri(POOLER_ADMIN_URI, PROJECT_REF)

    with pytest.raises(ValueError, match="pinned project admin endpoint"):
        validate_debug_admin_checkpoint_uri(
            f"{PG_URI_PREFIX}postgres@db.wdzedqbsglllnzigsvie.supabase.co:5432/postgres?sslmode=require",
            PROJECT_REF,
        )
    with pytest.raises(ValueError, match="require SSL"):
        validate_debug_admin_checkpoint_uri(
            f"{PG_URI_PREFIX}postgres@db.{PROJECT_REF}.supabase.co:5432/postgres?sslmode=disable",
            PROJECT_REF,
        )
    with pytest.raises(ValueError, match="port 5432"):
        validate_debug_admin_checkpoint_uri(
            f"{PG_URI_PREFIX}postgres@db.{PROJECT_REF}.supabase.co:6543/postgres?sslmode=require",
            PROJECT_REF,
        )


def test_admin_fallback_checks_live_identity_schema_and_existing_migrations():
    _FakePool.instances.clear()
    pool, saver = open_debug_admin_checkpoint_store(
        DIRECT_ADMIN_URI,
        expected_project_ref=PROJECT_REF,
        pool_factory=_FakePool,
        saver_type=_FakeSaver,
    )

    assert pool.opened and not pool.closed
    assert saver.pool is pool
    assert pool.kwargs["kwargs"]["options"] == "-c search_path=inventory_checkpoints,public"
    assert pool.connection_obj.schema == "inventory_checkpoints"


@pytest.mark.parametrize(
    "identity,schema",
    [(("other_db", "postgres", True), "inventory_checkpoints"),
     (("postgres", "inventory_checkpoint_writer", False), "inventory_checkpoints"),
     (("postgres", "postgres", True), "public")],
)
def test_admin_fallback_fails_closed_and_closes_pool_on_wrong_live_target(identity, schema):
    _FakePool.instances.clear()

    class WrongTargetPool(_FakePool):
        def __init__(self, *, conninfo, **kwargs):
            super().__init__(conninfo=conninfo, **kwargs)
            self.connection_obj = _FakeConnection(
                database=identity[0], role=identity[1], bypass=identity[2], schema=schema
            )

    with pytest.raises(RuntimeError):
        open_debug_admin_checkpoint_store(
            DIRECT_ADMIN_URI,
            expected_project_ref=PROJECT_REF,
            pool_factory=WrongTargetPool,
            saver_type=_FakeSaver,
        )
    assert _FakePool.instances[0].closed


def test_debug_fallback_is_off_by_default_and_dedicated_path_is_unchanged(monkeypatch):
    monkeypatch.delenv(stage3_colab.DEBUG_ADMIN_CHECKPOINT_FALLBACK_ENV, raising=False)
    assert not stage3_colab._debug_admin_checkpoint_fallback_enabled()

    dedicated = Mock(return_value=("dedicated-pool", "dedicated-saver"))
    debug = Mock(return_value=("admin-pool", "admin-saver"))
    monkeypatch.setattr(stage3_colab, "open_checkpoint_store", dedicated)
    monkeypatch.setattr(stage3_colab, "open_debug_admin_checkpoint_store", debug)
    runtime_secrets = {"SUPABASE_DB_URI": "dedicated-uri"}

    result = stage3_colab._open_runtime_checkpoint_store(
        runtime_secrets, PROJECT_REF, debug_admin_fallback=False
    )
    assert result == (
        "dedicated-pool", "dedicated-saver", "dedicated checkpoint writer",
        "SUPABASE_DB_URI", LEGACY_CHECKPOINT_ROLE,
    )
    dedicated.assert_called_once_with(
        "dedicated-uri", expected_project_ref=PROJECT_REF, expected_role=LEGACY_CHECKPOINT_ROLE
    )
    debug.assert_not_called()


def test_v2_uri_is_used_only_after_live_authentication_and_authorization_checks(monkeypatch):
    secrets = {
        "SUPABASE_DB_URI": "legacy-uri",
        stage3_colab.V2_CHECKPOINT_URI_SECRET: "v2-uri-secret-value",
    }
    legacy = Mock()
    monkeypatch.setattr(stage3_colab, "open_checkpoint_store", Mock(return_value=("v2-pool", "v2-saver")))
    monkeypatch.setattr(stage3_colab, "open_debug_admin_checkpoint_store", legacy)

    result = stage3_colab._open_runtime_checkpoint_store(
        secrets, PROJECT_REF, debug_admin_fallback=False
    )

    assert result == (
        "v2-pool", "v2-saver", "dedicated checkpoint writer v2",
        stage3_colab.V2_CHECKPOINT_URI_SECRET, V2_CHECKPOINT_ROLE,
    )
    stage3_colab.open_checkpoint_store.assert_called_once_with(
        "v2-uri-secret-value", expected_project_ref=PROJECT_REF, expected_role=V2_CHECKPOINT_ROLE
    )
    legacy.assert_not_called()


def test_v2_auth_or_authorization_failure_does_not_fall_back_to_legacy_or_admin(monkeypatch):
    v2_open = Mock(side_effect=RuntimeError("authorization failed"))
    admin_open = Mock()
    monkeypatch.setattr(stage3_colab, "open_checkpoint_store", v2_open)
    monkeypatch.setattr(stage3_colab, "open_debug_admin_checkpoint_store", admin_open)

    with pytest.raises(RuntimeError, match="authorization failed"):
        stage3_colab._open_runtime_checkpoint_store(
            {stage3_colab.V2_CHECKPOINT_URI_SECRET: "v2-uri-secret-value", "SUPABASE_DB_URI": "legacy"},
            PROJECT_REF,
            debug_admin_fallback=False,
        )

    v2_open.assert_called_once()
    admin_open.assert_not_called()


def test_v2_secret_cannot_be_combined_with_explicit_debug_admin_fallback(monkeypatch):
    v2_open = Mock()
    admin_open = Mock()
    monkeypatch.setattr(stage3_colab, "open_checkpoint_store", v2_open)
    monkeypatch.setattr(stage3_colab, "open_debug_admin_checkpoint_store", admin_open)

    with pytest.raises(RuntimeError, match="Disable the debug admin fallback"):
        stage3_colab._open_runtime_checkpoint_store(
            {stage3_colab.V2_CHECKPOINT_URI_SECRET: "v2-uri-secret-value"},
            PROJECT_REF,
            debug_admin_fallback=True,
        )

    v2_open.assert_not_called()
    admin_open.assert_not_called()


def test_debug_fallback_requires_explicit_flag_and_uses_admin_secret_without_returning_it(monkeypatch):
    monkeypatch.setenv(stage3_colab.DEBUG_ADMIN_CHECKPOINT_FALLBACK_ENV, "1")
    assert stage3_colab._debug_admin_checkpoint_fallback_enabled()
    monkeypatch.setattr(stage3_colab, "open_checkpoint_store", Mock())
    debug = Mock(return_value=("admin-pool", "admin-saver"))
    monkeypatch.setattr(stage3_colab, "open_debug_admin_checkpoint_store", debug)
    monkeypatch.delenv("SUPABASE_ADMIN_DATABASE_URL", raising=False)
    secret_loader = Mock(return_value=DIRECT_ADMIN_URI)
    monkeypatch.setattr(stage3_colab, "get_colab_secret", secret_loader)

    result = stage3_colab._open_runtime_checkpoint_store(
        {"SUPABASE_DB_URI": "dedicated-uri"}, PROJECT_REF, debug_admin_fallback=True
    )

    assert result == (
        "admin-pool", "admin-saver", "DEBUG ONLY: admin checkpoint fallback", None, "postgres"
    )
    debug.assert_called_once_with(DIRECT_ADMIN_URI, expected_project_ref=PROJECT_REF)
    secret_loader.assert_called_once_with("SUPABASE_ADMIN_DATABASE_URL")
    assert "SUPABASE_ADMIN_DATABASE_URL" not in result

