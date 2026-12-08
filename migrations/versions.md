# Supabase migration versions

For the extension assignment, use only the separately approved `inventory-agent-extension` project. The six baseline entries recreate the original schema and seed fixtures; the four core extension entries add the new features. A narrowly scoped follow-up grant migration was applied after the permission failure during decision logging. Do not apply extension migrations to the original `inventory-agent` project.

Supabase returned server-generated history versions for the extension project. Keep the local migration filenames unchanged; the mapping below records the exact returned versions.

## Original `inventory-agent` project

The six baseline migrations below were previously applied to the original project. The four extension migrations remain unapplied there.

| Local migration | Original project version |
|---|---|
| 20261130101602_stage1_inventory_schema.sql | 20261130101602 |
| 20261130105222_stage1_inventory_fixtures.sql | 20261130105222 |
| 20261130191915_stage1_inventory_api.sql | 20261130191915 |
| 20261130201123_langgraph_checkpoint_postgres_3_2_1.sql | 20261130201123 |
| 20261130224027_stage3_checkpoint_runtime_access.sql | 20261130224027 |
| 20261201101817_stage3_demo_state_lock_privilege.sql | 20261201101817 |
| 20261207090000_correct_inventory_baseline.sql | Not applied to original project |
| 20261207160000_sales_clock.sql | Not applied to original project |
| 20261207170000_seeded_supplier_messages.sql | Not applied to original project |
| 20261207180000_cancel_delayed_purchase_order.sql | Not applied to original project |
| 20261207201454_grant_decision_return_column.sql | Not applied to original project |
| 20261208061644_stage3_checkpoint_writer_v2.sql | Not applied to original project |

## Isolated `inventory-agent-extension` project (`uaipjupgerdppzwhlgjo`)

The ten core migrations were applied in filename order on 2026-12-07. The follow-up decision-return grant was applied afterward on 2026-12-08 and recorded by Supabase with server history version `20261207202007`. The v2 checkpoint writer migration below is prepared locally and has **not** been applied.

| Local migration | Extension project version |
|---|---|
| 20261130101602_stage1_inventory_schema.sql | 20261207142447 |
| 20261130105222_stage1_inventory_fixtures.sql | 20261207143613 |
| 20261130191915_stage1_inventory_api.sql | 20261207143951 |
| 20261130201123_langgraph_checkpoint_postgres_3_2_1.sql | 20261207144657 |
| 20261130224027_stage3_checkpoint_runtime_access.sql | 20261207144841 |
| 20261201101817_stage3_demo_state_lock_privilege.sql | 20261207182158 |
| 20261207090000_correct_inventory_baseline.sql | 20261207182241 |
| 20261207160000_sales_clock.sql | 20261207183040 |
| 20261207170000_seeded_supplier_messages.sql | 20261207183205 |
| 20261207180000_cancel_delayed_purchase_order.sql | 20261207183253 |
| 20261207201454_grant_decision_return_column.sql | 20261207202007 |
| 20261208061644_stage3_checkpoint_writer_v2.sql | Pending — not applied |

Project advisors (after checkpoint migration): security INFO `rls_enabled_no_policy` on 15 tables (11 inventory, 4 checkpoint); intentional deny-by-default, with no anon/authenticated or service_role checkpoint access. Performance INFO `unused_index` on 10 secondary indexes (fresh, unused demo workload; includes the 3 checkpoint thread indexes). Health: no lints.
