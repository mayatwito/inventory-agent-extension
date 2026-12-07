# Supabase migration versions

For the extension assignment, use only the separately approved blank `inventory-agent-extension` project. Apply every migration below in ascending filename/version order. The six baseline entries recreate the original schema and seed fixtures; the four pending entries extend that isolated database. Do not apply the pending entries to the original `inventory-agent` project.

Fill this ledger with the exact `version` returned by Supabase `apply_migration`, then rename each local migration file so its filename starts with that returned version.

| Local migration | Returned Supabase version |
|---|---|
| 20261130101602_stage1_inventory_schema.sql | 20261130101602 |
| 20261130105222_stage1_inventory_fixtures.sql | 20261130105222 |
| 20261130191915_stage1_inventory_api.sql | 20261130191915 |
| 20261130201123_langgraph_checkpoint_postgres_3_2_1.sql | 20261130201123 |
| 20261130224027_stage3_checkpoint_runtime_access.sql | 20261130224027 |
| 20261201101817_stage3_demo_state_lock_privilege.sql | 20261201101817 |
| 20261207090000_correct_inventory_baseline.sql | Pending; prepared locally and not applied to Supabase |
| 20261207160000_sales_clock.sql | Pending; prepared locally and not applied to Supabase |
| 20261207170000_seeded_supplier_messages.sql | Pending; prepared locally and not applied to Supabase |
| 20261207180000_cancel_delayed_purchase_order.sql | Pending; prepared locally and not applied to Supabase |

Project advisors (after checkpoint migration): security INFO `rls_enabled_no_policy` on 15 tables (11 inventory, 4 checkpoint); intentional deny-by-default, with no anon/authenticated or service_role checkpoint access. Performance INFO `unused_index` on 10 secondary indexes (fresh, unused demo workload; includes the 3 checkpoint thread indexes). Health: no lints.
