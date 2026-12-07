-- Run this entire file in one Supabase SQL execution against inventory-agent.
-- Every case that calls a mutating RPC runs in a PL/pgSQL exception block and
-- deliberately raises a private marker after capturing its result. PostgreSQL
-- rolls that subtransaction back on the marker (or on any unexpected error).
-- Sequence increments are not transactional, so the purchase-order identity
-- sequence is snapshotted and restored after the cases. The report table and
-- state snapshot are temporary. Do not split this file into separate executions.

drop table if exists pg_temp.stage1_api_verification_results;
drop table if exists pg_temp.stage1_api_verification_baseline;

create temporary table stage1_api_verification_results (
  check_name text not null,
  outcome text not null,
  details text
);

create temporary table stage1_api_verification_baseline as
select scenario, simulated_date, run_id,
       (select count(*) from inventory.purchase_orders) as orders,
       (select count(*) from inventory.agent_decisions) as decisions,
       (select sum(on_hand) from inventory.stock) as stock_units,
       (select last_value from inventory.purchase_orders_po_id_seq) as po_sequence_last_value,
       (select is_called from inventory.purchase_orders_po_id_seq) as po_sequence_is_called
from inventory.demo_state
where singleton;

do $verify$
declare
  v_name text;
  v_outcome text;
  v_details text;
  v_error text;
  v_outer_error text;
  v_harness_error text;
  v_json jsonb;
  v_total numeric;
  v_separate_total numeric;
  v_po_first bigint;
  v_po_retry bigint;
  v_replay boolean;
begin
  begin
  -- Check the public API surface and role grants before behavioral cases.
  insert into stage1_api_verification_results
  with expected(function_name, signature, service_expected) as (values
    ('inventory_get_context','public.inventory_get_context()',true),
    ('inventory_create_draft','public.inventory_create_draft(text,jsonb,text)',true),
    ('inventory_send_order','public.inventory_send_order(bigint)',true),
    ('inventory_cancel_order','public.inventory_cancel_order(bigint)',true),
    ('inventory_receive_due_orders','public.inventory_receive_due_orders()',true),
    ('inventory_record_decision','public.inventory_record_decision(text,text,bigint)',true),
    ('inventory_advance_clock','public.inventory_advance_clock(integer,uuid,integer)',false),
    ('inventory_reset_demo','public.inventory_reset_demo(text)',false)
  ), actual as (
    select e.function_name, e.service_expected, p.oid,
      has_function_privilege('anon',p.oid,'EXECUTE') as anon_exec,
      has_function_privilege('authenticated',p.oid,'EXECUTE') as auth_exec,
      has_function_privilege('service_role',p.oid,'EXECUTE') as service_exec,
      p.prosecdef as security_definer,
      p.proconfig
    from expected e
    left join pg_proc p on p.oid=to_regprocedure(e.signature)
  )
  select 'API function presence and permissions',
    case when count(*)=7
      and bool_and(oid is not null)
      and bool_and(not anon_exec and not auth_exec)
      and bool_and(service_exec=service_expected)
      and bool_and(not security_definer)
      and bool_and(proconfig @> array['search_path=pg_catalog, inventory'])
      then 'PASS' else 'FAIL' end,
    'expected 7 functions; invoker security, fixed search_path, no anon/authenticated access, service_role only for the 5 model RPCs'
  from actual;

  -- Each case is isolated in a subtransaction. The marker exception rolls back
  -- reset_demo and every successful draft made by the case before its result is
  -- written to the temporary report table.

  v_name := 'fractional quantity'; v_outcome := 'FAIL'; v_details := 'request was accepted';
  begin
    perform public.inventory_reset_demo('budget');
    begin
      perform public.inventory_create_draft('desk','[{"sku":"PEN-BLU","quantity":1.5}]','verify-fraction');
      v_outcome := 'FAIL'; v_details := 'request was accepted';
    exception when others then
      get stacked diagnostics v_error = message_text;
      v_outcome := case when v_error like '%positive integer units%' then 'PASS' else 'FAIL' end;
      v_details := v_error;
    end;
    raise exception using message='__case_rollback__';
  exception when others then
    get stacked diagnostics v_outer_error = message_text;
    if v_outer_error <> '__case_rollback__' then v_outcome := 'FAIL'; v_details := 'unexpected error: '||v_outer_error; end if;
  end;
  insert into stage1_api_verification_results values (v_name,v_outcome,v_details);

  v_name := 'zero quantity'; v_outcome := 'FAIL'; v_details := 'request was accepted';
  begin
    perform public.inventory_reset_demo('budget');
    begin
      perform public.inventory_create_draft('desk','[{"sku":"PEN-BLU","quantity":0}]','verify-zero');
      v_outcome := 'FAIL'; v_details := 'request was accepted';
    exception when others then
      get stacked diagnostics v_error = message_text;
      v_outcome := case when v_error like '%positive integer units%' then 'PASS' else 'FAIL' end;
      v_details := v_error;
    end;
    raise exception using message='__case_rollback__';
  exception when others then
    get stacked diagnostics v_outer_error = message_text;
    if v_outer_error <> '__case_rollback__' then v_outcome := 'FAIL'; v_details := 'unexpected error: '||v_outer_error; end if;
  end;
  insert into stage1_api_verification_results values (v_name,v_outcome,v_details);

  v_name := 'duplicate SKU lines'; v_outcome := 'FAIL'; v_details := 'request was accepted';
  begin
    perform public.inventory_reset_demo('budget');
    begin
      perform public.inventory_create_draft('desk','[{"sku":"PEN-BLU","quantity":1},{"sku":"PEN-BLU","quantity":1}]','verify-duplicate');
      v_outcome := 'FAIL'; v_details := 'request was accepted';
    exception when others then
      get stacked diagnostics v_error = message_text;
      v_outcome := case when v_error like '%duplicate SKU line%' then 'PASS' else 'FAIL' end;
      v_details := v_error;
    end;
    raise exception using message='__case_rollback__';
  exception when others then
    get stacked diagnostics v_outer_error = message_text;
    if v_outer_error <> '__case_rollback__' then v_outcome := 'FAIL'; v_details := 'unexpected error: '||v_outer_error; end if;
  end;
  insert into stage1_api_verification_results values (v_name,v_outcome,v_details);

  v_name := 'below MOQ'; v_outcome := 'FAIL'; v_details := 'request was accepted';
  begin
    perform public.inventory_reset_demo('budget');
    begin
      perform public.inventory_create_draft('desk','[{"sku":"FOLDER-LTR","quantity":5}]','verify-moq');
      v_outcome := 'FAIL'; v_details := 'request was accepted';
    exception when others then
      get stacked diagnostics v_error = message_text;
      v_outcome := case when v_error like '%MOQ%' then 'PASS' else 'FAIL' end;
      v_details := v_error;
    end;
    raise exception using message='__case_rollback__';
  exception when others then
    get stacked diagnostics v_outer_error = message_text;
    if v_outer_error <> '__case_rollback__' then v_outcome := 'FAIL'; v_details := 'unexpected error: '||v_outer_error; end if;
  end;
  insert into stage1_api_verification_results values (v_name,v_outcome,v_details);

  v_name := 'pack-size violation'; v_outcome := 'FAIL'; v_details := 'request was accepted';
  begin
    perform public.inventory_reset_demo('budget');
    begin
      perform public.inventory_create_draft('desk','[{"sku":"FOLDER-LTR","quantity":11}]','verify-pack');
      v_outcome := 'FAIL'; v_details := 'request was accepted';
    exception when others then
      get stacked diagnostics v_error = message_text;
      v_outcome := case when v_error like '%MOQ%' then 'PASS' else 'FAIL' end;
      v_details := v_error;
    end;
    raise exception using message='__case_rollback__';
  exception when others then
    get stacked diagnostics v_outer_error = message_text;
    if v_outer_error <> '__case_rollback__' then v_outcome := 'FAIL'; v_details := 'unexpected error: '||v_outer_error; end if;
  end;
  insert into stage1_api_verification_results values (v_name,v_outcome,v_details);

  v_name := 'cumulative SKU cap'; v_outcome := 'FAIL'; v_details := 'second draft was accepted';
  begin
    perform public.inventory_reset_demo('budget');
    perform public.inventory_create_draft('north','[{"sku":"PAP-A4","quantity":700}]','verify-cap-a');
    begin
      perform public.inventory_create_draft('north','[{"sku":"PAP-A4","quantity":510}]','verify-cap-b');
      v_outcome := 'FAIL'; v_details := 'second draft was accepted';
    exception when others then
      get stacked diagnostics v_error = message_text;
      v_outcome := case when v_error like '%cumulative SKU cap%' then 'PASS' else 'FAIL' end;
      v_details := v_error;
    end;
    raise exception using message='__case_rollback__';
  exception when others then
    get stacked diagnostics v_outer_error = message_text;
    if v_outer_error <> '__case_rollback__' then v_outcome := 'FAIL'; v_details := 'unexpected error: '||v_outer_error; end if;
  end;
  insert into stage1_api_verification_results values (v_name,v_outcome,v_details);

  v_name := 'shared budget enforcement'; v_outcome := 'FAIL'; v_details := 'over-budget draft was accepted';
  begin
    perform public.inventory_reset_demo('budget');
    perform public.inventory_create_draft('tech','[{"sku":"TONER-BK","quantity":100}]','verify-budget-a');
    begin
      perform public.inventory_create_draft('tech','[{"sku":"CHAIR-ERG","quantity":50}]','verify-budget-b');
      v_outcome := 'FAIL'; v_details := 'over-budget draft was accepted';
    exception when others then
      get stacked diagnostics v_error = message_text;
      v_outcome := case when v_error like '%budget exceeded%' then 'PASS' else 'FAIL' end;
      v_details := v_error;
    end;
    raise exception using message='__case_rollback__';
  exception when others then
    get stacked diagnostics v_outer_error = message_text;
    if v_outer_error <> '__case_rollback__' then v_outcome := 'FAIL'; v_details := 'unexpected error: '||v_outer_error; end if;
  end;
  insert into stage1_api_verification_results values (v_name,v_outcome,v_details);

  v_name := 'idempotency'; v_outcome := 'FAIL'; v_details := 'not completed';
  begin
    perform public.inventory_reset_demo('budget');
    v_json := public.inventory_create_draft('desk','[{"sku":"PEN-BLU","quantity":10}]','verify-idempotency');
    v_po_first := (v_json->>'po_id')::bigint;
    v_json := public.inventory_create_draft('desk','[{"sku":"PEN-BLU","quantity":10}]','verify-idempotency');
    v_po_retry := (v_json->>'po_id')::bigint;
    v_replay := (v_json->>'idempotent_replay')::boolean;
    if v_po_first=v_po_retry and v_replay then
      begin
        perform public.inventory_create_draft('desk','[{"sku":"PEN-BLU","quantity":11}]','verify-idempotency');
        v_outcome := 'FAIL'; v_details := 'changed payload was accepted';
      exception when others then
        get stacked diagnostics v_error = message_text;
        v_outcome := case when v_error like '%idempotency key reused%' then 'PASS' else 'FAIL' end;
        v_details := 'identical retry returned PO '||v_po_first||'; changed payload: '||v_error;
      end;
    else
      v_outcome := 'FAIL'; v_details := 'identical retry did not replay the same PO';
    end if;
    raise exception using message='__case_rollback__';
  exception when others then
    get stacked diagnostics v_outer_error = message_text;
    if v_outer_error <> '__case_rollback__' then v_outcome := 'FAIL'; v_details := 'unexpected error: '||v_outer_error; end if;
  end;
  insert into stage1_api_verification_results values (v_name,v_outcome,v_details);

  v_name := '$620 consolidated order'; v_outcome := 'FAIL'; v_details := 'not completed';
  begin
    perform public.inventory_reset_demo('consolidation');
    v_json := public.inventory_create_draft('desk','[{"sku":"PEN-BLU","quantity":100},{"sku":"NOTE-A5","quantity":100},{"sku":"MARK-BLK","quantity":100}]','verify-consolidated');
    v_total := (v_json->>'grand_total')::numeric;
    if v_total=620 then v_outcome := 'PASS'; else v_outcome := 'FAIL'; end if;
    v_details := 'observed total $'||v_total||'; expected $620';
    raise exception using message='__case_rollback__';
  exception when others then
    get stacked diagnostics v_outer_error = message_text;
    if v_outer_error <> '__case_rollback__' then v_outcome := 'FAIL'; v_details := 'unexpected error: '||v_outer_error; end if;
  end;
  insert into stage1_api_verification_results values (v_name,v_outcome,v_details);

  v_name := 'separate-order pricing ($750)'; v_outcome := 'FAIL'; v_details := 'not completed';
  begin
    perform public.inventory_reset_demo('consolidation');
    perform public.inventory_create_draft('desk','[{"sku":"PEN-BLU","quantity":100}]','verify-separate-pen');
    perform public.inventory_create_draft('desk','[{"sku":"NOTE-A5","quantity":100}]','verify-separate-note');
    perform public.inventory_create_draft('desk','[{"sku":"MARK-BLK","quantity":100}]','verify-separate-marker');
    select sum(grand_total) into v_separate_total from inventory.purchase_orders
      where idempotency_key in ('verify-separate-pen','verify-separate-note','verify-separate-marker');
    if v_separate_total=750 then v_outcome := 'PASS'; else v_outcome := 'FAIL'; end if;
    v_details := 'observed total $'||v_separate_total||'; expected $750';
    raise exception using message='__case_rollback__';
  exception when others then
    get stacked diagnostics v_outer_error = message_text;
    if v_outer_error <> '__case_rollback__' then v_outcome := 'FAIL'; v_details := 'unexpected error: '||v_outer_error; end if;
  end;
  insert into stage1_api_verification_results values (v_name,v_outcome,v_details);

  v_name := 'toner tier price ($11,430)'; v_outcome := 'FAIL'; v_details := 'not completed';
  begin
    perform public.inventory_reset_demo('budget');
    v_json := public.inventory_create_draft('tech','[{"sku":"TONER-BK","quantity":100}]','verify-toner');
    v_total := (v_json->>'grand_total')::numeric;
    v_outcome := case when v_total=11430 then 'PASS' else 'FAIL' end;
    v_details := 'observed total $'||v_total||'; expected $11,430';
    raise exception using message='__case_rollback__';
  exception when others then
    get stacked diagnostics v_outer_error = message_text;
    if v_outer_error <> '__case_rollback__' then v_outcome := 'FAIL'; v_details := 'unexpected error: '||v_outer_error; end if;
  end;
  insert into stage1_api_verification_results values (v_name,v_outcome,v_details);

  v_name := 'chair tier price ($8,580)'; v_outcome := 'FAIL'; v_details := 'not completed';
  begin
    perform public.inventory_reset_demo('budget');
    v_json := public.inventory_create_draft('tech','[{"sku":"CHAIR-ERG","quantity":50}]','verify-chair');
    v_total := (v_json->>'grand_total')::numeric;
    v_outcome := case when v_total=8580 then 'PASS' else 'FAIL' end;
    v_details := 'observed total $'||v_total||'; expected $8,580';
    raise exception using message='__case_rollback__';
  exception when others then
    get stacked diagnostics v_outer_error = message_text;
    if v_outer_error <> '__case_rollback__' then v_outcome := 'FAIL'; v_details := 'unexpected error: '||v_outer_error; end if;
  end;
  insert into stage1_api_verification_results values (v_name,v_outcome,v_details);

  v_name := 'pen tier price ($525)'; v_outcome := 'FAIL'; v_details := 'not completed';
  begin
    perform public.inventory_reset_demo('budget');
    v_json := public.inventory_create_draft('desk','[{"sku":"PEN-BLU","quantity":500}]','verify-pen-break');
    v_total := (v_json->>'grand_total')::numeric;
    v_outcome := case when v_total=525 then 'PASS' else 'FAIL' end;
    v_details := 'observed total $'||v_total||'; expected $525';
    raise exception using message='__case_rollback__';
  exception when others then
    get stacked diagnostics v_outer_error = message_text;
    if v_outer_error <> '__case_rollback__' then v_outcome := 'FAIL'; v_details := 'unexpected error: '||v_outer_error; end if;
  end;
  insert into stage1_api_verification_results values (v_name,v_outcome,v_details);

  v_name := 'paper tier price ($2,400)'; v_outcome := 'FAIL'; v_details := 'not completed';
  begin
    perform public.inventory_reset_demo('disruption');
    v_json := public.inventory_create_draft('north','[{"sku":"PAP-A4","quantity":500}]','verify-paper-break');
    v_total := (v_json->>'grand_total')::numeric;
    v_outcome := case when v_total=2400 then 'PASS' else 'FAIL' end;
    v_details := 'observed total $'||v_total||'; expected $2,400';
    raise exception using message='__case_rollback__';
  exception when others then
    get stacked diagnostics v_outer_error = message_text;
    if v_outer_error <> '__case_rollback__' then v_outcome := 'FAIL'; v_details := 'unexpected error: '||v_outer_error; end if;
  end;
  insert into stage1_api_verification_results values (v_name,v_outcome,v_details);
  exception when others then
    -- If the harness itself fails outside an individual case, all case work in
    -- this protected block rolls back. Report every check as failed/incomplete.
    get stacked diagnostics v_harness_error = message_text;
    insert into stage1_api_verification_results
    select check_name,'FAIL','harness aborted before completion: '||v_harness_error
    from (values
      ('API function presence and permissions'),
      ('fractional quantity'),
      ('zero quantity'),
      ('duplicate SKU lines'),
      ('below MOQ'),
      ('pack-size violation'),
      ('cumulative SKU cap'),
      ('shared budget enforcement'),
      ('idempotency'),
      ('$620 consolidated order'),
      ('separate-order pricing ($750)'),
      ('toner tier price ($11,430)'),
      ('chair tier price ($8,580)'),
      ('pen tier price ($525)'),
      ('paper tier price ($2,400)')
    ) as failed(check_name);
  end;

  -- Restore even if the protected test block hit an unexpected SQL error.
  perform setval('inventory.purchase_orders_po_id_seq'::regclass,
    (select po_sequence_last_value from stage1_api_verification_baseline),
    (select po_sequence_is_called from stage1_api_verification_baseline));
end
$verify$;

-- The caller receives a single structured report, including the state comparison.
select json_build_object(
  'checks',(select json_agg(json_build_object('check',check_name,'result',outcome,'details',details) order by check_name) from stage1_api_verification_results),
  'before',(select row_to_json(b) from stage1_api_verification_baseline b),
  'state_preserved',(select b.scenario=ds.scenario
      and b.simulated_date=ds.simulated_date
      and b.run_id=ds.run_id
      and b.orders=(select count(*) from inventory.purchase_orders)
      and b.decisions=(select count(*) from inventory.agent_decisions)
      and b.stock_units=(select sum(on_hand) from inventory.stock)
      and b.po_sequence_last_value=(select last_value from inventory.purchase_orders_po_id_seq)
      and b.po_sequence_is_called=(select is_called from inventory.purchase_orders_po_id_seq)
    from stage1_api_verification_baseline b cross join inventory.demo_state ds where ds.singleton),
  'after',(select json_build_object(
    'scenario',ds.scenario,
    'simulated_date',ds.simulated_date,
    'run_id',ds.run_id,
    'orders',(select count(*) from inventory.purchase_orders),
    'decisions',(select count(*) from inventory.agent_decisions),
    'stock_units',(select sum(on_hand) from inventory.stock),
    'po_sequence_last_value',(select last_value from inventory.purchase_orders_po_id_seq),
    'po_sequence_is_called',(select is_called from inventory.purchase_orders_po_id_seq)
  ) from inventory.demo_state ds where ds.singleton)
);
