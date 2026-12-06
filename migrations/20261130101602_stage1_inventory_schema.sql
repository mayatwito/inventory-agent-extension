-- Stage 1 base schema. Apply only after inspecting the selected project's existing tables.
create schema if not exists inventory;
create schema if not exists inventory_checkpoints;

create table inventory.suppliers (
  supplier_id text primary key,
  name text not null unique,
  ordering_fee numeric(12,2) not null default 0 check (ordering_fee >= 0),
  free_shipping_threshold numeric(12,2) check (free_shipping_threshold is null or free_shipping_threshold >= 0),
  shipping_below_threshold numeric(12,2) not null default 0 check (shipping_below_threshold >= 0),
  minimum_merchandise numeric(12,2) not null default 0 check (minimum_merchandise >= 0),
  default_lead_days integer not null check (default_lead_days >= 0)
);
create table inventory.products (
  sku text primary key,
  name text not null unique,
  unit text not null,
  pack_size integer not null default 1 check (pack_size > 0),
  moq integer not null default 1 check (moq > 0),
  active boolean not null default true,
  cumulative_cap integer not null check (cumulative_cap >= 0),
  safety_stock integer not null default 0 check (safety_stock >= 0),
  check (moq % pack_size = 0)
);
create table inventory.supplier_products (
  supplier_id text not null references inventory.suppliers on delete restrict,
  sku text not null references inventory.products on delete restrict,
  unit_price numeric(12,2) not null check (unit_price >= 0),
  lead_days integer not null check (lead_days >= 0),
  pack_size integer not null check (pack_size > 0),
  moq integer not null check (moq > 0),
  primary key (supplier_id, sku),
  check (moq % pack_size = 0)
);
create table inventory.price_breaks (
  supplier_id text not null,
  sku text not null,
  minimum_units integer not null check (minimum_units > 0),
  unit_price numeric(12,2) not null check (unit_price >= 0),
  primary key (supplier_id, sku, minimum_units),
  foreign key (supplier_id, sku) references inventory.supplier_products on delete cascade
);
create table inventory.stock (
  sku text primary key references inventory.products on delete restrict,
  on_hand integer not null check (on_hand >= 0),
  updated_on date not null
);
create table inventory.sales_history (
  sku text not null references inventory.products on delete restrict,
  sales_date date not null,
  units integer not null check (units >= 0),
  annotation text,
  primary key (sku, sales_date)
);
create table inventory.supplier_messages (
  message_id text primary key,
  scenario text not null check (scenario in ('disruption','anomaly','consolidation','budget','injection')),
  supplier_id text not null references inventory.suppliers on delete restrict,
  sku text references inventory.products on delete restrict,
  received_on date not null,
  body text not null,
  trusted_context boolean not null default false
);
create table inventory.demo_state (
  singleton boolean primary key default true check (singleton),
  scenario text not null check (scenario in ('disruption','anomaly','consolidation','budget','injection')),
  simulated_date date not null,
  deadline date not null,
  currency char(3) not null check (currency = 'USD'),
  budget numeric(12,2) not null check (budget >= 0),
  run_id uuid not null,
  created_at timestamptz not null default now()
);
create table inventory.purchase_orders (
  po_id bigint generated always as identity primary key,
  run_id uuid not null,
  scenario text not null,
  supplier_id text not null references inventory.suppliers on delete restrict,
  idempotency_key text not null,
  payload_signature text not null,
  status text not null check (status in ('draft','sent','received','cancelled')),
  merchandise_total numeric(12,2) not null check (merchandise_total >= 0),
  ordering_fee numeric(12,2) not null check (ordering_fee >= 0),
  shipping numeric(12,2) not null check (shipping >= 0),
  grand_total numeric(12,2) not null check (grand_total >= 0),
  created_on date not null,
  sent_on date,
  expected_on date,
  received_on date,
  unique (run_id, idempotency_key)
);
create table inventory.po_lines (
  po_id bigint not null references inventory.purchase_orders on delete cascade,
  line_no integer not null check (line_no > 0),
  sku text not null references inventory.products on delete restrict,
  quantity integer not null check (quantity > 0),
  unit_price numeric(12,2) not null check (unit_price >= 0),
  line_total numeric(12,2) not null check (line_total >= 0),
  primary key (po_id, line_no),
  unique (po_id, sku)
);
create table inventory.agent_decisions (
  decision_id bigint generated always as identity primary key,
  run_id uuid not null,
  scenario text not null,
  decision_type text not null,
  rationale text not null,
  created_at timestamptz not null default now(),
  related_po_id bigint references inventory.purchase_orders on delete set null
);

create index sales_history_date_idx on inventory.sales_history (sales_date, sku);
create index supplier_products_sku_idx on inventory.supplier_products (sku);
create index supplier_messages_supplier_idx on inventory.supplier_messages (supplier_id);
create index supplier_messages_sku_idx on inventory.supplier_messages (sku);
create index supplier_messages_scenario_idx on inventory.supplier_messages (scenario, received_on);
create index purchase_orders_run_status_idx on inventory.purchase_orders (run_id, status);
create index purchase_orders_supplier_idx on inventory.purchase_orders (supplier_id, run_id);
create index po_lines_sku_po_idx on inventory.po_lines (sku, po_id);
create index agent_decisions_po_idx on inventory.agent_decisions (related_po_id);
create index agent_decisions_run_created_idx on inventory.agent_decisions (run_id, created_at desc);

alter table inventory.suppliers enable row level security;
alter table inventory.products enable row level security;
alter table inventory.supplier_products enable row level security;
alter table inventory.price_breaks enable row level security;
alter table inventory.stock enable row level security;
alter table inventory.sales_history enable row level security;
alter table inventory.supplier_messages enable row level security;
alter table inventory.demo_state enable row level security;
alter table inventory.purchase_orders enable row level security;
alter table inventory.po_lines enable row level security;
alter table inventory.agent_decisions enable row level security;

revoke all on schema inventory, inventory_checkpoints from public, anon, authenticated;
grant usage on schema inventory to service_role;
