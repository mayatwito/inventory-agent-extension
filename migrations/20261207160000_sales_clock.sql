-- Continue the deterministic exercise demand pattern as the human clock advances.
-- Prepared locally only; do not apply without the separately authorized migration step.

create table inventory.daily_demand_profile (
  sku text not null references inventory.products on delete restrict,
  weekday_iso smallint not null check (weekday_iso between 1 and 7),
  demand_units integer not null check (demand_units >= 0),
  primary key (sku, weekday_iso)
);

create table inventory.simulated_sales (
  run_id uuid not null,
  sku text not null references inventory.products on delete restrict,
  sales_date date not null,
  demand_units integer not null check (demand_units >= 0),
  units_sold integer not null check (units_sold >= 0 and units_sold <= demand_units),
  primary key (run_id, sku, sales_date)
);

create table inventory.unmet_demand (
  run_id uuid not null,
  sku text not null references inventory.products on delete restrict,
  demand_date date not null,
  units integer not null check (units > 0),
  primary key (run_id, sku, demand_date)
);

create table inventory.clock_advances (
  request_id uuid primary key,
  run_id uuid not null,
  days integer not null check (days between 1 and 30),
  start_date date not null,
  target_date date not null,
  created_at timestamptz not null default now()
);

alter table inventory.daily_demand_profile enable row level security;
alter table inventory.simulated_sales enable row level security;
alter table inventory.unmet_demand enable row level security;
alter table inventory.clock_advances enable row level security;
create index unmet_demand_run_date_idx on inventory.unmet_demand (run_id, demand_date);

-- PAP-A4 follows the lecturer's seven-day sequence. Other active fixture items retain
-- the original base/swing weekday formula from the Stage 1 fixture migration.
insert into inventory.daily_demand_profile (sku, weekday_iso, demand_units)
values
  ('PAP-A4',1,22),('PAP-A4',2,20),('PAP-A4',3,20),('PAP-A4',4,22),
  ('PAP-A4',5,24),('PAP-A4',6,12),('PAP-A4',7,20);

insert into inventory.daily_demand_profile (sku, weekday_iso, demand_units)
select p.sku, d.weekday_iso,
       greatest(0, p.base_units + ((d.weekday_iso % 3) - 1) * p.swing_units
         + case when d.weekday_iso between 1 and 5 then p.base_units / 5 else 0 end)
from (values
  ('PEN-BLU',12,4),('NOTE-A5',8,3),('MARK-BLK',5,2),('TONER-BK',1,1),
  ('CHAIR-ERG',1,1),('FOLDER-LTR',18,6),('STAPLE-STD',7,2),('PAD-STICK',6,2),
  ('TAPE-CLEAR',4,1),('CLIP-BIND',3,1),('ENVELOPE-10',5,2)
) as p(sku,base_units,swing_units)
cross join generate_series(1,7) as d(weekday_iso);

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
    'recent_sales', (select jsonb_agg(jsonb_build_object('sku',q.sku,'sales_date',q.sales_date,'units',q.units,'annotation',q.annotation) order by q.sales_date,q.sku)
      from (
        select h.sku,h.sales_date,h.units,h.annotation from inventory.sales_history h
        union all
        select ss.sku,ss.sales_date,ss.units_sold,null::text as annotation
        from inventory.simulated_sales ss where ss.run_id=ds.run_id
      ) q
      where ((q.sales_date between ds.simulated_date - 90 and ds.simulated_date - 1)
          or (ds.scenario='anomaly' and q.sku='PEN-BLU' and q.annotation like '%event_id=pen-2026-02-14-900-box%'))
        and (ds.scenario='budget' or (ds.scenario in ('disruption','injection') and q.sku='PAP-A4') or (ds.scenario='anomaly' and q.sku='PEN-BLU') or (ds.scenario='consolidation' and q.sku in ('PEN-BLU','NOTE-A5','MARK-BLK')))),
    'unmet_demand', (select coalesce(jsonb_agg(jsonb_build_object('sku',u.sku,'demand_date',u.demand_date,'units',u.units) order by u.demand_date,u.sku),'[]'::jsonb)
      from inventory.unmet_demand u where u.run_id=ds.run_id)
  ) from inventory.demo_state ds where ds.singleton;
$$;

drop function public.inventory_advance_clock(integer);
create function public.inventory_advance_clock(p_days integer, p_request_id uuid)
returns date language plpgsql security invoker
set search_path = pg_catalog, inventory
as $$
declare
  st inventory.demo_state%rowtype;
  prior inventory.clock_advances%rowtype;
  v_target date;
  v_day date;
  due record;
  demand record;
  v_on_hand integer;
  v_sold integer;
begin
  if p_days is null or p_days<=0 or p_days>30 or p_request_id is null then
    raise exception 'clock advancement must be 1..30 days';
  end if;
  select * into st from inventory.demo_state where singleton for update;
  if not found then raise exception 'demo state is not initialized'; end if;
  select * into prior from inventory.clock_advances where request_id=p_request_id for update;
  if found then
    if prior.run_id<>st.run_id then raise exception 'clock request belongs to a prior scenario run'; end if;
    if prior.days<>p_days then raise exception 'clock request was replayed with different days'; end if;
    return prior.target_date;
  end if;
  v_target := st.simulated_date + p_days;

  -- The displayed date is the next date to process. Crossing to the target date
  -- records dates [old_date, target_date), after first receiving on each date.
  for v_day in
    select day_value::date
    from generate_series(st.simulated_date::timestamp, v_target::timestamp, interval '1 day') as series(day_value)
    order by day_value
  loop
    for due in
      select po.po_id
      from inventory.purchase_orders po
      where po.run_id=st.run_id and po.status='sent' and po.expected_on<=v_day
      order by po.expected_on,po.po_id
      for update
    loop
      update inventory.stock s
      set on_hand=s.on_hand+received.quantity, updated_on=v_day
      from (
        select l.sku,sum(l.quantity)::integer as quantity
        from inventory.po_lines l where l.po_id=due.po_id group by l.sku
      ) received
      where s.sku=received.sku;
      update inventory.purchase_orders set status='received',received_on=v_day where po_id=due.po_id;
    end loop;

    -- Process arrivals on the target date, but leave its sales for the next tick.
    if v_day=v_target then continue; end if;
    for demand in
      select p.sku,profile.demand_units
      from inventory.products p
      join inventory.daily_demand_profile profile
        on profile.sku=p.sku and profile.weekday_iso=extract(isodow from v_day)::smallint
      where p.active
      order by p.sku
    loop
      select s.on_hand into v_on_hand from inventory.stock s where s.sku=demand.sku for update;
      v_sold := least(v_on_hand,demand.demand_units);
      insert into inventory.simulated_sales(run_id,sku,sales_date,demand_units,units_sold)
      values(st.run_id,demand.sku,v_day,demand.demand_units,v_sold)
      on conflict (run_id,sku,sales_date) do nothing;
      if found then
        update inventory.stock set on_hand=on_hand-v_sold,updated_on=v_day where sku=demand.sku;
        if demand.demand_units>v_sold then
          insert into inventory.unmet_demand(run_id,sku,demand_date,units)
          values(st.run_id,demand.sku,v_day,demand.demand_units-v_sold)
          on conflict (run_id,sku,demand_date) do nothing;
        end if;
      end if;
    end loop;
  end loop;

  update inventory.demo_state set simulated_date=v_target where singleton;
  insert into inventory.clock_advances(request_id,run_id,days,start_date,target_date)
  values(p_request_id,st.run_id,p_days,st.simulated_date,v_target);
  return v_target;
end $$;

revoke all on table inventory.daily_demand_profile, inventory.simulated_sales, inventory.unmet_demand, inventory.clock_advances from public, anon, authenticated;
grant select on inventory.simulated_sales, inventory.unmet_demand to service_role;
grant execute on function public.inventory_get_context() to service_role;
revoke all on function public.inventory_advance_clock(integer,uuid) from public, anon, authenticated, service_role;
