from pathlib import Path


MIGRATION = (Path(__file__).parents[1] / "migrations" / "20261207170000_seeded_supplier_messages.sql").read_text(encoding="utf-8")


def test_messages_are_untrusted_and_effects_are_separate_validated_rows():
    assert "update inventory.supplier_messages set trusted_context=false" in MIGRATION
    assert "create table inventory.supplier_message_effects" in MIGRATION
    assert "grant select on inventory.supplier_message_effects to service_role" in MIGRATION
    assert "validated_effect" in MIGRATION
    assert "new_lead_days<>old_lead_days" in MIGRATION
    assert "where old_lead_days" not in MIGRATION
    assert "update inventory.supplier_products" not in MIGRATION


def test_seeded_messages_are_deterministic_run_scoped_and_replay_safe():
    assert "md5(p_seed::text||'|'||to_char(v_day,'YYYY-MM-DD')||'|'||st.scenario||'|'||supplier.supplier_id)" in MIGRATION
    assert "m.run_id is null or m.run_id=ds.run_id" in MIGRATION
    assert "m.received_on<=ds.simulated_date" in MIGRATION
    assert "prior.seed<>p_seed" in MIGRATION
    assert "trusted_context,run_id)" in MIGRATION
    assert "values(v_message_id,st.scenario,supplier.supplier_id,v_sku,v_day,v_body,false,st.run_id)" in MIGRATION
    assert "replace(st.run_id::text,'-','')" in MIGRATION
    assert "on conflict(message_id) do nothing" in MIGRATION
    assert "if v_type='delay' and found then" in MIGRATION
    assert "delete from inventory.supplier_message_effects where message_id=v_message_id" not in MIGRATION
    assert "on conflict(message_id) do update" not in MIGRATION
    assert "'delay'" in MIGRATION and "'pricing'" in MIGRATION
    assert "'routine'" in MIGRATION and "'malicious'" in MIGRATION
    assert "revoke all on function public.inventory_advance_clock(integer,uuid,integer)" in MIGRATION
