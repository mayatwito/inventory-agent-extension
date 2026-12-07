from pathlib import Path


MIGRATION = (Path(__file__).parents[1] / "migrations" / "20261207180000_cancel_delayed_purchase_order.sql").read_text(encoding="utf-8")


def test_cancellation_rpc_is_narrow_invoker_and_role_scoped():
    assert "inventory_cancel_order(p_po_id bigint)" in MIGRATION
    assert "returns jsonb language plpgsql security invoker" in MIGRATION
    assert "revoke all on function public.inventory_cancel_order(bigint) from public, anon, authenticated" in MIGRATION
    assert "grant execute on function public.inventory_cancel_order(bigint) to service_role" in MIGRATION
    assert "execute immediate" not in MIGRATION.lower()
    assert "p_sql" not in MIGRATION.lower()


def test_cancellation_requires_current_run_structured_delay_and_sent_state():
    assert "if po.status='cancelled'" in MIGRATION
    assert "if po.status<>'sent'" in MIGRATION
    assert "m.run_id=st.run_id" in MIGRATION
    assert "m.supplier_id=po.supplier_id" in MIGRATION
    assert "m.received_on>=po.sent_on" in MIGRATION
    assert "m.received_on<=st.simulated_date" in MIGRATION
    assert "e.new_lead_days-e.old_lead_days>=7" in MIGRATION
    assert "set status='cancelled'" in MIGRATION
    assert "m.body" not in MIGRATION
