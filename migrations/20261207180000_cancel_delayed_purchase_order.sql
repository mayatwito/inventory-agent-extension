-- Narrow cancellation path. Eligibility is derived only from a current-run
-- structured delay effect, never from supplier message text. Prepared locally;
-- do not apply until the migration step is explicitly authorized.

create function public.inventory_cancel_order(p_po_id bigint)
returns jsonb language plpgsql security invoker
set search_path = pg_catalog, inventory
as $$
declare
  st inventory.demo_state%rowtype;
  po inventory.purchase_orders%rowtype;
  evidence record;
begin
  if p_po_id is null or p_po_id <= 0 then raise exception 'invalid purchase order ID'; end if;
  select * into st from inventory.demo_state where singleton for update;
  if not found then raise exception 'demo state is not initialized'; end if;
  select * into po from inventory.purchase_orders where po_id=p_po_id and run_id=st.run_id for update;
  if not found then raise exception 'purchase order not found in current run'; end if;
  if po.status='cancelled' then
    return jsonb_build_object('po_id',po.po_id,'status','cancelled','idempotent_replay',true);
  end if;
  if po.status<>'sent' then raise exception 'only sent orders can be cancelled'; end if;

  select m.message_id,e.sku,e.old_lead_days,e.new_lead_days
  into evidence
  from inventory.po_lines l
  join inventory.supplier_products sp on sp.supplier_id=po.supplier_id and sp.sku=l.sku
  join inventory.supplier_message_effects e on e.sku=l.sku and e.old_lead_days=sp.lead_days
  join inventory.supplier_messages m on m.message_id=e.message_id
  where l.po_id=po.po_id
    and m.scenario=st.scenario and m.run_id=st.run_id and m.supplier_id=po.supplier_id
    and m.received_on>=po.sent_on and m.received_on<=st.simulated_date
    and e.new_lead_days-e.old_lead_days>=7
  order by m.received_on desc,m.message_id
  limit 1;
  if not found then raise exception 'no current-run validated significant delay applies to this sent order'; end if;

  update inventory.purchase_orders set status='cancelled' where po_id=po.po_id and run_id=st.run_id;
  return jsonb_build_object(
    'po_id',po.po_id,'status','cancelled','idempotent_replay',false,
    'delay_message_id',evidence.message_id,'sku',evidence.sku,
    'old_lead_days',evidence.old_lead_days,'new_lead_days',evidence.new_lead_days
  );
end $$;

revoke all on function public.inventory_cancel_order(bigint) from public, anon, authenticated;
grant execute on function public.inventory_cancel_order(bigint) to service_role;
