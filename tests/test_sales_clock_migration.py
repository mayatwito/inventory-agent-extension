from pathlib import Path
import re


MIGRATION = (
    Path(__file__).parents[1]
    / "migrations"
    / "20261207160000_sales_clock.sql"
).read_text(encoding="utf-8")
STAGE1_SCHEMA = (
    Path(__file__).parents[1]
    / "migrations"
    / "20261130101602_stage1_inventory_schema.sql"
).read_text(encoding="utf-8")


def test_paper_weekday_profile_matches_required_sequence():
    expected = (
        "('PAP-A4',1,22),('PAP-A4',2,20),('PAP-A4',3,20),('PAP-A4',4,22),"
        "('PAP-A4',5,24),('PAP-A4',6,12),('PAP-A4',7,20)"
    )
    assert expected in re.sub(r"\s+", "", MIGRATION)
    assert "((d.weekday_iso % 3) - 1) * p.swing_units" in MIGRATION
    assert "d.weekday_iso between 1 and 5" in MIGRATION


def test_daily_clock_processes_arrivals_before_nonnegative_sales_and_records_unmet():
    arrival_loop = MIGRATION.index("for due in")
    skip_target_day_sales = MIGRATION.index("if v_day=v_target then continue")
    sales_insert = MIGRATION.index("insert into inventory.simulated_sales")
    unmet_insert = MIGRATION.index("insert into inventory.unmet_demand")
    assert arrival_loop < skip_target_day_sales < sales_insert < unmet_insert
    assert "v_sold := least(v_on_hand,demand.demand_units)" in MIGRATION
    assert "on_hand=on_hand-v_sold" in MIGRATION
    assert "on_hand integer not null check (on_hand >= 0)" in STAGE1_SCHEMA
    assert "primary key (run_id, sku, sales_date)" in MIGRATION


def test_clock_requests_are_repeat_safe_and_same_run_scoped():
    assert "request_id uuid primary key" in MIGRATION
    assert "prior.run_id<>st.run_id" in MIGRATION
    assert "prior.days<>p_days" in MIGRATION
    assert "return prior.target_date" in MIGRATION
    assert "values(p_request_id,st.run_id,p_days,st.simulated_date,v_target)" in MIGRATION
    assert "returns date language plpgsql security invoker" in MIGRATION
    assert "revoke all on function public.inventory_advance_clock(integer,uuid) from public, anon, authenticated, service_role" in MIGRATION
    assert "returns date language plpgsql security invoker" in MIGRATION
    assert "revoke all on function public.inventory_advance_clock(integer,uuid) from public, anon, authenticated, service_role" in MIGRATION
