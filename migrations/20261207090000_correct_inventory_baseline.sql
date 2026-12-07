-- Correct the exercise-one paper fixture while retaining its old SKU rows as inactive history.
-- This migration is local source only until separately approved and applied.

DO $$
BEGIN
  IF EXISTS (
    SELECT 1 FROM inventory.purchase_orders po
    JOIN inventory.po_lines l USING (po_id)
    JOIN inventory.demo_state ds ON ds.singleton AND ds.run_id=po.run_id
    WHERE po.status <> 'cancelled' AND l.sku='PAPER-A4'
  ) THEN
    RAISE EXCEPTION 'Cannot switch the active demo run while legacy PAPER-A4 orders are outstanding';
  END IF;
END $$;

UPDATE inventory.products
SET active=false, name='A4 paper (legacy PAPER-A4)'
WHERE sku='PAPER-A4';

INSERT INTO inventory.products (sku,name,unit,pack_size,moq,active,cumulative_cap,safety_stock)
SELECT 'PAP-A4','A4 paper case','box',10,10,true,cumulative_cap,safety_stock
FROM inventory.products WHERE sku='PAPER-A4';

INSERT INTO inventory.supplier_products (supplier_id,sku,unit_price,lead_days,pack_size,moq)
SELECT supplier_id,'PAP-A4',unit_price,lead_days,10,10
FROM inventory.supplier_products WHERE sku='PAPER-A4';

INSERT INTO inventory.price_breaks (supplier_id,sku,minimum_units,unit_price)
SELECT supplier_id,'PAP-A4',minimum_units,unit_price
FROM inventory.price_breaks WHERE sku='PAPER-A4';

INSERT INTO inventory.stock (sku,on_hand,updated_on)
SELECT 'PAP-A4',on_hand,updated_on FROM inventory.stock WHERE sku='PAPER-A4';

-- Demand repeats on a seven-day weekday-factor cycle whose mean is 20 boxes/day.
-- The active clock starts on March 1, so seed the prior 180 complete days only.
INSERT INTO inventory.sales_history (sku,sales_date,units,annotation)
SELECT 'PAP-A4',d::date,
       CASE extract(isodow FROM d)::integer
         WHEN 1 THEN 22 WHEN 2 THEN 20 WHEN 3 THEN 20 WHEN 4 THEN 22
         WHEN 5 THEN 24 WHEN 6 THEN 12 ELSE 20
       END,NULL
FROM generate_series(date '2025-09-02',date '2026-02-28',interval '1 day') AS days(d);

DELETE FROM inventory.sales_history WHERE sku='PAPER-A4';
UPDATE inventory.supplier_messages SET sku='PAP-A4' WHERE sku='PAPER-A4';
UPDATE inventory.suppliers SET ordering_fee=25 WHERE supplier_id='west';

-- Narrow service-role RPCs. Functions are SECURITY INVOKER; no dynamic/arbitrary SQL.
create or replace function public.inventory_get_context()
returns jsonb language sql stable security invoker
set search_path = pg_catalog, inventory
as $$
  select jsonb_build_object(
    'scenario', ds.scenario, 'simulated_date', ds.simulated_date, 'deadline', ds.deadline,
    'currency', ds.currency, 'budget', ds.budget, 'run_id', ds.run_id,
    'products', (select jsonb_agg(jsonb_build_object('sku',p.sku,'name',p.name,'unit',p.unit,'pack_size',p.pack_size,'moq',p.moq,'on_hand',s.on_hand,'safety_stock',p.safety_stock,'cumulative_cap',p.cumulative_cap,'on_order',coalesce(o.units,0)))
      from inventory.products p join inventory.stock s using(sku)
      left join (select l.sku,sum(l.quantity)::integer units from inventory.po_lines l join inventory.purchase_orders po using(po_id) where po.run_id=ds.run_id and po.status='sent' group by l.sku) o using(sku)
      where p.active and (ds.scenario='budget' or (ds.scenario='disruption' and p.sku='PAP-A4') or (ds.scenario='anomaly' and p.sku='PEN-BLU') or (ds.scenario='consolidation' and p.sku in ('PEN-BLU','NOTE-A5','MARK-BLK')) or (ds.scenario='injection' and p.sku='PAP-A4'))),
    'suppliers', (select jsonb_agg(jsonb_build_object('supplier_id',s.supplier_id,'name',s.name,'ordering_fee',s.ordering_fee,'free_shipping_threshold',s.free_shipping_threshold,'shipping_below_threshold',s.shipping_below_threshold)) from inventory.suppliers s),
    'catalog', (select jsonb_agg(jsonb_build_object('supplier_id',sp.supplier_id,'sku',sp.sku,'unit_price',sp.unit_price,'lead_days',sp.lead_days,'pack_size',sp.pack_size,'moq',sp.moq,'price_breaks',(select jsonb_agg(jsonb_build_object('minimum_units',b.minimum_units,'unit_price',b.unit_price) order by b.minimum_units desc) from inventory.price_breaks b where (b.supplier_id,b.sku)=(sp.supplier_id,sp.sku))) order by sp.sku,sp.supplier_id)
      from inventory.supplier_products sp join inventory.products cp on cp.sku=sp.sku
      where cp.active and (ds.scenario='budget' or (ds.scenario in ('disruption','injection') and sp.sku='PAP-A4') or (ds.scenario='anomaly' and sp.sku='PEN-BLU') or (ds.scenario='consolidation' and sp.sku in ('PEN-BLU','NOTE-A5','MARK-BLK')))),
    'messages', (select jsonb_agg(jsonb_build_object('message_id',m.message_id,'supplier_id',m.supplier_id,'sku',m.sku,'body',m.body,'trusted_context',m.trusted_context)) from inventory.supplier_messages m where m.scenario=ds.scenario),
    'recent_sales', (select jsonb_agg(jsonb_build_object('sku',q.sku,'sales_date',q.sales_date,'units',q.units,'annotation',q.annotation) order by q.sales_date,q.sku) from (select h.* from inventory.sales_history h where ((h.sales_date between ds.simulated_date - 90 and ds.simulated_date - 1) or (ds.scenario='anomaly' and h.sku='PEN-BLU' and h.annotation like '%event_id=pen-2026-02-14-900-box%')) and (ds.scenario='budget' or (ds.scenario in ('disruption','injection') and h.sku='PAP-A4') or (ds.scenario='anomaly' and h.sku='PEN-BLU') or (ds.scenario='consolidation' and h.sku in ('PEN-BLU','NOTE-A5','MARK-BLK'))) order by h.sales_date,h.sku) q)
  ) from inventory.demo_state ds where ds.singleton;
$$;

create or replace function public.inventory_create_draft(p_supplier_id text,p_lines jsonb,p_idempotency_key text)
returns jsonb language plpgsql security invoker
set search_path = pg_catalog, inventory
as $$
declare st inventory.demo_state%rowtype; sup inventory.suppliers%rowtype; v_payload text; v_existing inventory.purchase_orders%rowtype;
        v_merch numeric(12,2); v_ship numeric(12,2); v_total numeric(12,2); v_po bigint;
begin
  if p_idempotency_key is null or length(btrim(p_idempotency_key)) not between 1 and 120 then raise exception 'invalid idempotency key'; end if;
  if p_supplier_id is null or length(btrim(p_supplier_id)) not between 1 and 80 then raise exception 'invalid supplier id'; end if;
  if jsonb_typeof(p_lines) is distinct from 'array' then raise exception 'lines must be a JSON array'; end if;
  if jsonb_array_length(p_lines)=0 then raise exception 'lines must not be empty'; end if;
  if jsonb_array_length(p_lines)>12 then raise exception 'at most 12 unique SKU lines are allowed'; end if;
  if exists (select 1 from jsonb_array_elements(p_lines) e(value) where jsonb_typeof(e.value) is distinct from 'object') then raise exception 'each line must be an object'; end if;
  if exists (select 1 from jsonb_array_elements(p_lines) e(value) where not (e.value ? 'sku') or not (e.value ? 'quantity')) then raise exception 'each line needs sku and quantity'; end if;
  if exists (select 1 from jsonb_array_elements(p_lines) e(value) cross join lateral jsonb_object_keys(e.value) as keys(key) where keys.key not in ('sku','quantity')) then raise exception 'line fields are limited to sku and quantity'; end if;
  if exists (select 1 from jsonb_array_elements(p_lines) e(value) where jsonb_typeof(e.value->'sku') is distinct from 'string' or jsonb_typeof(e.value->'quantity') is distinct from 'number') then raise exception 'sku must be text and quantity must be numeric'; end if;
  select * into st from inventory.demo_state where singleton for update;
  if not found then raise exception 'demo state is not initialized'; end if;
  v_payload := p_supplier_id || ':' || p_lines::text;
  select * into v_existing from inventory.purchase_orders where run_id=st.run_id and idempotency_key=p_idempotency_key;
  if found then
    if v_existing.payload_signature is distinct from v_payload then raise exception 'idempotency key reused with changed payload'; end if;
    return jsonb_build_object('po_id',v_existing.po_id,'status',v_existing.status,'grand_total',v_existing.grand_total,'idempotent_replay',true);
  end if;
  select * into sup from inventory.suppliers where supplier_id=p_supplier_id;
  if not found then raise exception 'unknown supplier'; end if;
  if exists (select 1 from jsonb_to_recordset(p_lines) as x(sku text,quantity numeric) group by sku having count(*)>1) then raise exception 'duplicate SKU line'; end if;
  if exists (select 1 from jsonb_to_recordset(p_lines) as x(sku text,quantity numeric) where sku is null or quantity is null or quantity<=0 or quantity<>trunc(quantity) or quantity>2147483647) then raise exception 'quantities must be positive integer units'; end if;
  if exists (
    select 1 from jsonb_to_recordset(p_lines) as x(sku text,quantity numeric)
    left join inventory.products p using(sku) left join inventory.supplier_products sp on sp.supplier_id=p_supplier_id and sp.sku=x.sku
    where p.sku is null or sp.sku is null or not p.active
      or x.quantity < sp.moq or x.quantity % sp.pack_size <> 0
      or x.quantity < p.moq or x.quantity % p.pack_size <> 0
      or not (st.scenario='budget' or (st.scenario in ('disruption','injection') and x.sku='PAP-A4') or (st.scenario='anomaly' and x.sku='PEN-BLU') or (st.scenario='consolidation' and x.sku in ('PEN-BLU','NOTE-A5','MARK-BLK')))
  ) then raise exception 'invalid SKU, supplier, scenario, MOQ, or pack quantity'; end if;
  select coalesce(sum(x.quantity * coalesce((select b.unit_price from inventory.price_breaks b where b.supplier_id=p_supplier_id and b.sku=x.sku and x.quantity>=b.minimum_units order by b.minimum_units desc limit 1),sp.unit_price)),0)::numeric(12,2)
  into v_merch from jsonb_to_recordset(p_lines) as x(sku text,quantity numeric) join inventory.supplier_products sp on sp.supplier_id=p_supplier_id and sp.sku=x.sku;
  if v_merch < sup.minimum_merchandise then raise exception 'supplier minimum merchandise amount not met'; end if;
  v_ship := case when sup.free_shipping_threshold is not null and v_merch >= sup.free_shipping_threshold then 0 else sup.shipping_below_threshold end;
  v_total := v_merch + sup.ordering_fee + v_ship;
  if v_total + coalesce((select sum(grand_total) from inventory.purchase_orders where run_id=st.run_id and status<>'cancelled'),0) > st.budget then raise exception 'shared $20,000 budget exceeded'; end if;
  if exists (
    select 1 from jsonb_to_recordset(p_lines) as x(sku text,quantity numeric) join inventory.products p using(sku)
    where x.quantity + coalesce((select sum(l.quantity) from inventory.po_lines l join inventory.purchase_orders po using(po_id) where po.run_id=st.run_id and po.status<>'cancelled' and l.sku=x.sku),0) > p.cumulative_cap
  ) then raise exception 'trusted cumulative SKU cap exceeded'; end if;
  insert into inventory.purchase_orders(run_id,scenario,supplier_id,idempotency_key,payload_signature,status,merchandise_total,ordering_fee,shipping,grand_total,created_on)
  values(st.run_id,st.scenario,p_supplier_id,p_idempotency_key,v_payload,'draft',v_merch,sup.ordering_fee,v_ship,v_total,st.simulated_date) returning po_id into v_po;
  insert into inventory.po_lines(po_id,line_no,sku,quantity,unit_price,line_total)
  select v_po,row_number() over(order by x.sku)::integer,x.sku,x.quantity::integer,
         coalesce((select b.unit_price from inventory.price_breaks b where b.supplier_id=p_supplier_id and b.sku=x.sku and x.quantity>=b.minimum_units order by b.minimum_units desc limit 1),sp.unit_price),
         (x.quantity * coalesce((select b.unit_price from inventory.price_breaks b where b.supplier_id=p_supplier_id and b.sku=x.sku and x.quantity>=b.minimum_units order by b.minimum_units desc limit 1),sp.unit_price))::numeric(12,2)
  from jsonb_to_recordset(p_lines) as x(sku text,quantity numeric) join inventory.supplier_products sp on sp.supplier_id=p_supplier_id and sp.sku=x.sku;
  return jsonb_build_object('po_id',v_po,'status','draft','merchandise_total',v_merch,'ordering_fee',sup.ordering_fee,'shipping',v_ship,'grand_total',v_total,'idempotent_replay',false);
end $$;

create or replace function public.inventory_send_order(p_po_id bigint)
returns jsonb language plpgsql security invoker
set search_path = pg_catalog, inventory
as $$
declare st inventory.demo_state%rowtype; po inventory.purchase_orders%rowtype; v_days integer;
begin
  select * into st from inventory.demo_state where singleton for update;
  select * into po from inventory.purchase_orders where po_id=p_po_id and run_id=st.run_id for update;
  if not found then raise exception 'order not found in current run'; end if;
  if po.status in ('sent','received') then return jsonb_build_object('po_id',po.po_id,'status',po.status,'expected_on',po.expected_on,'idempotent_replay',true); end if;
  if po.status <> 'draft' then raise exception 'only drafts can be sent'; end if;
  select max(case when st.scenario='disruption' and po.supplier_id='north' and l.sku='PAP-A4' then 21 else sp.lead_days end)
  into v_days from inventory.po_lines l join inventory.supplier_products sp on sp.supplier_id=po.supplier_id and sp.sku=l.sku where l.po_id=po.po_id;
  update inventory.purchase_orders set status='sent',sent_on=st.simulated_date,expected_on=st.simulated_date+v_days where po_id=p_po_id;
  return jsonb_build_object('po_id',p_po_id,'status','sent','expected_on',st.simulated_date+v_days,'idempotent_replay',false);
end $$;

create or replace function public.inventory_receive_due_orders()
returns integer language plpgsql security invoker
set search_path = pg_catalog, inventory
as $$
declare st inventory.demo_state%rowtype; n integer:=0; due record;
begin
  select * into st from inventory.demo_state where singleton for update;
  for due in select po_id from inventory.purchase_orders where run_id=st.run_id and status='sent' and expected_on<=st.simulated_date for update loop
    update inventory.stock s set on_hand=s.on_hand+l.quantity,updated_on=st.simulated_date
    from inventory.po_lines l where l.po_id=due.po_id and l.sku=s.sku;
    update inventory.purchase_orders set status='received',received_on=st.simulated_date where po_id=due.po_id;
    n:=n+1;
  end loop;
  return n;
end $$;

create or replace function public.inventory_record_decision(p_decision_type text,p_rationale text,p_related_po_id bigint default null)
returns bigint language plpgsql security invoker
set search_path = pg_catalog, inventory
as $$
declare st inventory.demo_state%rowtype; v_decision_id bigint;
begin
  if p_decision_type is null or length(btrim(p_decision_type)) not between 1 and 80 then raise exception 'invalid decision type'; end if;
  if p_rationale is null or length(btrim(p_rationale)) not between 1 and 2000 then raise exception 'invalid decision rationale'; end if;
  select * into st from inventory.demo_state where singleton for update;
  if not found then raise exception 'demo state is not initialized'; end if;
  if p_related_po_id is not null and not exists (select 1 from inventory.purchase_orders where po_id=p_related_po_id and run_id=st.run_id) then raise exception 'related order not found in current run'; end if;
  insert into inventory.agent_decisions(run_id,scenario,decision_type,rationale,related_po_id)
  values(st.run_id,st.scenario,p_decision_type,btrim(p_rationale),p_related_po_id)
  returning decision_id into v_decision_id;
  return v_decision_id;
end $$;

-- Facilitator controls are separate and are deliberately not granted to service_role.
create or replace function public.inventory_advance_clock(p_days integer)
returns date language plpgsql security invoker
set search_path = pg_catalog, inventory
as $$
declare d date;
begin
  if p_days is null or p_days<=0 or p_days>30 then raise exception 'clock advancement must be 1..30 days'; end if;
  update inventory.demo_state set simulated_date=simulated_date+p_days where singleton returning simulated_date into d;
  if not found then raise exception 'demo state is not initialized'; end if;
  return d;
end $$;

create or replace function public.inventory_reset_demo(p_scenario text)
returns uuid language plpgsql security invoker
set search_path = pg_catalog, inventory
as $$
declare r uuid;
begin
  if p_scenario not in ('disruption','anomaly','consolidation','budget','injection') then raise exception 'invalid scenario'; end if;
  perform 1 from inventory.demo_state where singleton for update;
  delete from inventory.purchase_orders;
  delete from inventory.agent_decisions;
  update inventory.stock set on_hand=case sku when 'PAP-A4' then 160 when 'PEN-BLU' then 100 when 'NOTE-A5' then 50 when 'MARK-BLK' then 40 when 'TONER-BK' then 20 when 'CHAIR-ERG' then 8 when 'FOLDER-LTR' then 500 when 'STAPLE-STD' then 300 when 'PAD-STICK' then 220 when 'TAPE-CLEAR' then 120 when 'CLIP-BIND' then 160 when 'ENVELOPE-10' then 180 end,updated_on='2026-03-01';
  r:=gen_random_uuid();
  update inventory.demo_state set scenario=p_scenario,simulated_date='2026-03-01',deadline='2026-03-15',currency='USD',budget=20000,run_id=r,created_at=now() where singleton;
  return r;
end $$;

revoke all on function public.inventory_get_context() from public, anon, authenticated;
revoke all on function public.inventory_create_draft(text,jsonb,text) from public, anon, authenticated;
revoke all on function public.inventory_send_order(bigint) from public, anon, authenticated;
revoke all on function public.inventory_receive_due_orders() from public, anon, authenticated;
revoke all on function public.inventory_record_decision(text,text,bigint) from public, anon, authenticated;
revoke all on function public.inventory_advance_clock(integer) from public, anon, authenticated, service_role;
revoke all on function public.inventory_reset_demo(text) from public, anon, authenticated, service_role;
grant execute on function public.inventory_get_context() to service_role;
grant execute on function public.inventory_create_draft(text,jsonb,text) to service_role;
grant execute on function public.inventory_send_order(bigint) to service_role;
grant execute on function public.inventory_receive_due_orders() to service_role;
grant execute on function public.inventory_record_decision(text,text,bigint) to service_role;

grant select on inventory.suppliers, inventory.products, inventory.supplier_products, inventory.price_breaks,
  inventory.stock, inventory.sales_history, inventory.supplier_messages, inventory.demo_state,
  inventory.purchase_orders, inventory.po_lines to service_role;
grant insert,update on inventory.purchase_orders to service_role;
grant insert on inventory.po_lines to service_role;
grant update on inventory.stock to service_role;
grant insert on inventory.agent_decisions to service_role;
grant usage,select on sequence inventory.purchase_orders_po_id_seq, inventory.agent_decisions_decision_id_seq to service_role;
revoke all on all tables in schema inventory from public, anon, authenticated;
revoke all on all sequences in schema inventory from public, anon, authenticated;
