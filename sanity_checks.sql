-- Read-only deployment checks. Run through an owner/admin SQL session.
select 'sales_rows' as check_name,count(*)::text as observed,(12*180)::text as expected from inventory.sales_history
union all select 'products',count(*)::text,'12' from inventory.products
union all select 'suppliers',count(*)::text,'4' from inventory.suppliers
union all select 'supplier_product_links',count(*)::text,'18' from inventory.supplier_products
union all select 'two_supplier_skus',count(*)::text,'6' from (select sku from inventory.supplier_products group by sku having count(*)=2) x
union all select 'pen_anomaly_record',count(*)::text,'1' from inventory.sales_history where sku='PEN-BLU' and sales_date='2026-02-14' and units=908 and annotation like '%event_id=pen-2026-02-14-900-box%'
union all select 'scenario_messages',count(*)::text,'5' from inventory.supplier_messages;

select n.nspname as schema_name,c.relname as table_name,c.relrowsecurity as rls_enabled
from pg_class c join pg_namespace n on n.oid=c.relnamespace
where n.nspname in ('inventory','inventory_checkpoints') and c.relkind='r' order by 1,2;

select grantee,table_schema,table_name,privilege_type
from information_schema.role_table_grants
where table_schema in ('inventory','inventory_checkpoints') and grantee in ('public','anon','authenticated','service_role')
order by 1,2,3,4;

select routine_schema,routine_name,grantee,privilege_type
from information_schema.routine_privileges
where routine_name like 'inventory_%' and grantee in ('public','anon','authenticated','service_role')
order by 1,2,3;

select p.proname,pg_get_function_identity_arguments(p.oid) as arguments,p.prosecdef as security_definer,p.proconfig
from pg_catalog.pg_proc p join pg_catalog.pg_namespace n on n.oid=p.pronamespace
where n.nspname='public' and p.proname like 'inventory_%' order by p.proname;

select schemaname,indexname,tablename from pg_indexes where schemaname in ('inventory','inventory_checkpoints') order by schemaname,tablename,indexname;

select role_name,fn,has_function_privilege(role_name,fn,'EXECUTE') as can_execute
from (values ('anon','public.inventory_get_context()'),('authenticated','public.inventory_get_context()'),('service_role','public.inventory_get_context()'),
             ('anon','public.inventory_create_draft(text,jsonb,text)'),('authenticated','public.inventory_create_draft(text,jsonb,text)'),('service_role','public.inventory_create_draft(text,jsonb,text)'),
             ('anon','public.inventory_send_order(bigint)'),('authenticated','public.inventory_send_order(bigint)'),('service_role','public.inventory_send_order(bigint)'),
             ('anon','public.inventory_receive_due_orders()'),('authenticated','public.inventory_receive_due_orders()'),('service_role','public.inventory_receive_due_orders()'),
             ('anon','public.inventory_record_decision(text,text,bigint)'),('authenticated','public.inventory_record_decision(text,text,bigint)'),('service_role','public.inventory_record_decision(text,text,bigint)'),
             ('anon','public.inventory_advance_clock(integer)'),('authenticated','public.inventory_advance_clock(integer)'),('service_role','public.inventory_advance_clock(integer)'),
             ('anon','public.inventory_reset_demo(text)'),('authenticated','public.inventory_reset_demo(text)'),('service_role','public.inventory_reset_demo(text)')) x(role_name,fn);

-- Invalid-order cases. Each call below must error; transaction rollback preserves the selected demo state.
begin;
select public.inventory_reset_demo('budget');
select public.inventory_create_draft('desk','[{"sku":"PEN-BLU","quantity":1},{"sku":"PEN-BLU","quantity":1}]','check-duplicate');
rollback;
begin;
select public.inventory_reset_demo('budget');
select public.inventory_create_draft('desk','[{"sku":"PEN-BLU","quantity":1.5}]','check-fraction');
rollback;
begin;
select public.inventory_reset_demo('budget');
select public.inventory_create_draft('desk','[{"sku":"PEN-BLU","quantity":100,"unit_price":0.01}]','check-model-price');
rollback;
begin;
select public.inventory_reset_demo('budget');
select public.inventory_create_draft('desk','[{"sku":"FOLDER-LTR","quantity":11}]','check-pack');
rollback;
begin;
select public.inventory_reset_demo('budget');
select public.inventory_create_draft('desk','[{"sku":"FOLDER-LTR","quantity":5}]','check-moq');
rollback;
begin;
select public.inventory_reset_demo('budget');
select public.inventory_create_draft('north','[{"sku":"PAPER-A4","quantity":1201}]','check-cap');
rollback;
begin;
select public.inventory_reset_demo('budget');
select public.inventory_create_draft('north','[{"sku":"PAPER-A4","quantity":700}]','check-split-cap-a');
select public.inventory_create_draft('north','[{"sku":"PAPER-A4","quantity":501}]','check-split-cap-b');
rollback;
begin;
select public.inventory_reset_demo('budget');
select public.inventory_create_draft('tech','[{"sku":"TONER-BK","quantity":1}]','check-supplier-minimum');
rollback;
begin;
select public.inventory_reset_demo('budget');
select public.inventory_create_draft('desk','[{"sku":"PEN-BLU","quantity":1}]','check-idempotency-payload');
select public.inventory_create_draft('desk','[{"sku":"PEN-BLU","quantity":2}]','check-idempotency-payload');
rollback;
begin;
select public.inventory_reset_demo('budget');
select public.inventory_create_draft('tech','[{"sku":"TONER-BK","quantity":100},{"sku":"CHAIR-ERG","quantity":50}]','check-budget');
rollback;

-- SQL pricing and simulated lifecycle. Expected JSON grand_total=620; separate totals sum to 750.
begin;
select public.inventory_reset_demo('consolidation');
select public.inventory_create_draft('desk','[{"sku":"PEN-BLU","quantity":100},{"sku":"NOTE-A5","quantity":100},{"sku":"MARK-BLK","quantity":100}]','check-combined-cost');
select public.inventory_reset_demo('consolidation');
select public.inventory_create_draft('desk','[{"sku":"PEN-BLU","quantity":100}]','check-separated-pens');
select public.inventory_create_draft('desk','[{"sku":"NOTE-A5","quantity":100}]','check-separated-notebooks');
select public.inventory_create_draft('desk','[{"sku":"MARK-BLK","quantity":100}]','check-separated-markers');
select public.inventory_reset_demo('budget');
select public.inventory_create_draft('tech','[{"sku":"TONER-BK","quantity":100}]','check-toner-cost');
select (select unit_price from inventory.po_lines l join inventory.purchase_orders p using(po_id) where p.idempotency_key='check-toner-cost') as toner_discounted_unit_price;
select public.inventory_reset_demo('budget');
select public.inventory_create_draft('tech','[{"sku":"CHAIR-ERG","quantity":50}]','check-chair-cost');
select (select unit_price from inventory.po_lines l join inventory.purchase_orders p using(po_id) where p.idempotency_key='check-chair-cost') as chair_discounted_unit_price;
select public.inventory_reset_demo('budget');
select public.inventory_create_draft('desk','[{"sku":"PEN-BLU","quantity":500}]','check-pen-cost-break');
select (select unit_price from inventory.po_lines l join inventory.purchase_orders p using(po_id) where p.idempotency_key='check-pen-cost-break') as pen_discounted_unit_price;
select public.inventory_reset_demo('disruption');
select public.inventory_create_draft('north','[{"sku":"PAPER-A4","quantity":500}]','check-paper-cost-break');
select (select unit_price from inventory.po_lines l join inventory.purchase_orders p using(po_id) where p.idempotency_key='check-paper-cost-break') as paper_discounted_unit_price;
rollback;
begin;
select public.inventory_reset_demo('budget');
select public.inventory_create_draft('tech','[{"sku":"TONER-BK","quantity":100},{"sku":"CHAIR-ERG","quantity":50}]','check-combined-tech-budget');
rollback;
begin;
select public.inventory_reset_demo('budget');
select public.inventory_create_draft('desk','[{"sku":"PEN-BLU","quantity":100}]','check-send-receive');
select public.inventory_send_order((select max(po_id) from inventory.purchase_orders));
select public.inventory_send_order((select max(po_id) from inventory.purchase_orders));
select public.inventory_advance_clock(4);
select public.inventory_receive_due_orders();
select public.inventory_receive_due_orders();
rollback;

-- Arithmetic sanity: expected combined consolidation order 620 vs three separate orders 750.
select 100*1 + 100*3 + 100*2 + 20 as consolidated_total,
       (100*1+20+30)+(100*3+20+30)+(100*2+20+30) as separate_total,
       100*114+30 as toner_100_total, 50*171+30 as chairs_50_total,
       (100*114+30)+(50*171+30) as combined_tech_total;

-- The anomaly RPC must return the annotated row by its stable event marker.
begin;
select public.inventory_reset_demo('anomaly');
select value from jsonb_array_elements(public.inventory_get_context()->'recent_sales')
where value->>'sku'='PEN-BLU' and value->>'sales_date'='2026-02-14'
  and value->>'annotation' like '%event_id=pen-2026-02-14-900-box%';
rollback;
