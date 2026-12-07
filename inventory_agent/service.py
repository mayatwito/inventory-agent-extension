from __future__ import annotations

import re
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal, ROUND_CEILING, ROUND_HALF_UP
from math import lcm
from typing import Any, Callable, Iterable, Mapping, Sequence


ZERO = Decimal("0")
ONE = Decimal("1")
CENT = Decimal("0.01")
DAY_COUNT = 90
STOCKOUT_HORIZON_DAYS = 366
DEFAULT_HOLDING_RATE = Decimal("0.25")
_EVENT_ID_RE = re.compile(r"(?:^|[;\s])event_id=([A-Za-z0-9._:-]+)")


class InventoryServiceError(RuntimeError):
    """Safe, credential-free error surfaced by the service layer."""

    def __init__(self, message: str, *, outcome_uncertain: bool = False) -> None:
        super().__init__(message)
        self.outcome_uncertain = outcome_uncertain


def _structured_rpc_rejection(exc: Exception) -> tuple[str, str] | None:
    """Recognize a completed PostgREST rejection whose write transaction rolled back."""
    try:
        from postgrest.exceptions import APIError
    except ImportError:
        return None
    if not isinstance(exc, APIError):
        return None
    code = str(getattr(exc, "code", "") or "").upper()
    # PostgreSQL SQLSTATE and PostgREST error codes are explicit server replies;
    # standard HTTP 4xx replies also reject the request before a commit.
    is_database_code = len(code) == 5 and all(char.isdigit() or "A" <= char <= "Z" for char in code)
    is_postgrest_code = bool(re.fullmatch(r"PGRST\d{3}", code))
    is_client_status = code.isdigit() and 400 <= int(code) < 500
    if not (is_database_code or is_postgrest_code or is_client_status):
        return None
    message = " ".join(str(getattr(exc, "message", "") or "request rejected").split())[:240]
    return code, message


def as_decimal(value: Any) -> Decimal:
    if isinstance(value, Decimal):
        return value
    if isinstance(value, bool) or value is None:
        return ZERO
    return Decimal(str(value))


def money(value: Decimal) -> str:
    return format(value.quantize(CENT, rounding=ROUND_HALF_UP), ".2f")


def _positive_integer(value: Any, label: str = "quantity") -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError(f"{label} must be a positive integer")
    return value


def _ceil_pack(quantity: Decimal | int, pack_size: int, moq: int) -> int:
    if quantity <= 0:
        return 0
    raw = int(Decimal(quantity).to_integral_value(rounding=ROUND_CEILING))
    feasible_min = ((moq + pack_size - 1) // pack_size) * pack_size
    return max(feasible_min, ((raw + pack_size - 1) // pack_size) * pack_size)


def _round_pack(quantity: Decimal, pack_size: int, moq: int) -> int:
    if quantity <= 0:
        return 0
    return _ceil_pack(quantity, pack_size, moq)


class InventoryService:
    """Deterministic client for the Stage 1 inventory RPCs and read API."""

    def __init__(
        self,
        client: Any,
        *,
        holding_rate: Decimal = DEFAULT_HOLDING_RATE,
        admin_dsn_provider: Callable[[], str] | None = None,
    ) -> None:
        if holding_rate < ZERO:
            raise ValueError("holding_rate must be non-negative")
        self._client = client
        self.holding_rate = as_decimal(holding_rate)
        self._admin_dsn_provider = admin_dsn_provider

    def _rpc(self, name: str, params: Mapping[str, Any] | None = None, *, mutating: bool = False) -> Any:
        try:
            response = self._client.rpc(name, dict(params or {})).execute()
            return response.data
        except Exception as exc:
            # Never echo request headers, a client repr, or a connection URI.
            rejected = _structured_rpc_rejection(exc)
            if rejected:
                code, message = rejected
                raise InventoryServiceError(
                    f"Inventory RPC {name} was rejected (code {code}): {message}"
                ) from None
            suffix = "; outcome may be uncertain" if mutating else ""
            raise InventoryServiceError(
                f"Inventory RPC {name} failed{suffix}", outcome_uncertain=mutating
            ) from None

    def _context(self) -> dict[str, Any]:
        value = self._rpc("inventory_get_context")
        if not isinstance(value, dict):
            raise InventoryServiceError("inventory_get_context returned an invalid response")
        return value

    @staticmethod
    def _index(rows: Iterable[Mapping[str, Any]], key: str) -> dict[str, dict[str, Any]]:
        return {str(row[key]): dict(row) for row in rows if row.get(key) is not None}

    def _products(self, context: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
        return self._index(context.get("products") or [], "sku")

    def _suppliers(self, context: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
        return self._index(context.get("suppliers") or [], "supplier_id")

    def _minimum_merchandise(self, supplier_id: str, supplier: Mapping[str, Any]) -> Decimal:
        if supplier.get("minimum_merchandise") is not None:
            return as_decimal(supplier["minimum_merchandise"])
        try:
            response = (
                self._client.schema("inventory").table("suppliers")
                .select("minimum_merchandise").eq("supplier_id", supplier_id).execute()
            )
            rows = response.data or []
            if rows:
                return as_decimal(rows[0].get("minimum_merchandise"))
        except Exception:
            raise InventoryServiceError(
                "Could not read supplier minimum merchandise through the Supabase Data API; expose the inventory schema."
            ) from None
        raise InventoryServiceError(f"Supplier minimum merchandise is unavailable for {supplier_id!r}")

    def _catalog(self, context: Mapping[str, Any]) -> list[dict[str, Any]]:
        return [dict(row) for row in (context.get("catalog") or [])]

    def _catalog_item(self, context: Mapping[str, Any], supplier_id: str, sku: str) -> dict[str, Any]:
        for row in self._catalog(context):
            if row.get("supplier_id") == supplier_id and row.get("sku") == sku:
                return row
        raise ValueError(f"Supplier {supplier_id!r} does not offer SKU {sku!r} in this scenario")

    def _product(self, context: Mapping[str, Any], sku: str) -> dict[str, Any]:
        product = self._products(context).get(sku)
        if product is None:
            raise ValueError(f"SKU {sku!r} is not active in the current scenario")
        return product

    def list_inventory(self) -> dict[str, Any]:
        """List the active scenario's inventory position and safety limits."""
        context = self._context()
        return {
            "scenario": context.get("scenario"),
            "simulated_date": context.get("simulated_date"),
            "deadline": context.get("deadline"),
            "currency": context.get("currency", "USD"),
            "budget": money(as_decimal(context.get("budget"))),
            "products": [
                {
                    "sku": p.get("sku"),
                    "name": p.get("name"),
                    "unit": p.get("unit"),
                    "on_hand": int(p.get("on_hand", 0)),
                    "on_order": int(p.get("on_order", 0)),
                    "inventory_position": int(p.get("on_hand", 0)) + int(p.get("on_order", 0)),
                    "safety_stock": int(p.get("safety_stock", 0)),
                    "cumulative_cap": int(p.get("cumulative_cap", 0)),
                }
                for p in (context.get("products") or [])
            ],
        }

    def get_sales_history(self, sku: str, exclude_sales_ids: Sequence[str] = ()) -> dict[str, Any]:
        """Return 90 calendar dates, filling missing sales dates with zero units."""
        context = self._context()
        self._product(context, sku)
        # The simulated date is the next day to process. Demand history therefore
        # covers the 90 complete calendar days ending on the previous day.
        end = date.fromisoformat(str(context["simulated_date"])) - timedelta(days=1)
        start = end - timedelta(days=DAY_COUNT - 1)
        indexed: dict[date, dict[str, Any]] = {}
        for row in context.get("recent_sales") or []:
            if row.get("sku") != sku:
                continue
            try:
                sales_date = date.fromisoformat(str(row["sales_date"]))
            except (KeyError, ValueError):
                continue
            if start <= sales_date <= end:
                indexed[sales_date] = dict(row)
        requested = set(exclude_sales_ids)
        records: list[dict[str, Any]] = []
        found_ids: set[str] = set()
        for offset in range(DAY_COUNT):
            sales_date = start + timedelta(days=offset)
            source = indexed.get(sales_date)
            annotation = source.get("annotation") if source else None
            match = _EVENT_ID_RE.search(str(annotation or ""))
            sales_id = match.group(1) if match else None
            if sales_id:
                found_ids.add(sales_id)
            records.append({
                "sku": sku,
                "sales_date": sales_date.isoformat(),
                "units": int(source.get("units", 0)) if source else 0,
                "annotation": annotation,
                "sales_id": sales_id,
                "excluded": bool(sales_id and sales_id in requested),
            })
        unknown = requested - found_ids
        if unknown:
            raise ValueError("Only annotated in-window sales IDs for this SKU may be excluded")
        return {"sku": sku, "start_date": start.isoformat(), "end_date": end.isoformat(), "days": DAY_COUNT, "sales": records}

    def estimate_demand(self, sku: str, exclude_sales_ids: Sequence[str] = ()) -> dict[str, Any]:
        """Estimate daily and annual demand using a fixed 90-day denominator."""
        history = self.get_sales_history(sku, exclude_sales_ids)
        total = sum((Decimal(row["units"]) for row in history["sales"] if not row["excluded"]), ZERO)
        daily = total / Decimal(DAY_COUNT)
        annual = daily * Decimal(365)
        return {
            "sku": sku,
            "days_in_denominator": DAY_COUNT,
            "units_included": int(total),
            "daily_average": format(daily, ".6f"),
            "annual_demand": format(annual, ".4f"),
            "excluded_sales_ids": sorted(set(exclude_sales_ids)),
            "exclusion_note": (
                "Excluding an annotated row removes its entire daily aggregate, including ordinary sales on that date; "
                "the denominator remains 90 calendar days."
            ),
        }

    def _daily_demand(self, sku: str) -> Decimal:
        history = self.get_sales_history(sku)
        total = sum((Decimal(row["units"]) for row in history["sales"] if not row["excluded"]), ZERO)
        return total / Decimal(DAY_COUNT)

    def _price(self, item: Mapping[str, Any], quantity: int) -> Decimal:
        breaks = sorted(item.get("price_breaks") or [], key=lambda x: int(x.get("minimum_units", 0)), reverse=True)
        for price_break in breaks:
            if quantity >= int(price_break["minimum_units"]):
                return as_decimal(price_break["unit_price"])
        return as_decimal(item.get("unit_price"))

    @staticmethod
    def _eoq_decimal(annual_demand: Decimal, ordering_cost: Decimal, holding_cost: Decimal) -> Decimal:
        if annual_demand <= ZERO or ordering_cost <= ZERO or holding_cost <= ZERO:
            return ZERO
        return (Decimal(2) * annual_demand * ordering_cost / holding_cost).sqrt()

    def calculate_eoq(self, sku: str, supplier_id: str | None = None) -> dict[str, Any]:
        """Calculate EOQ from annualized 90-day demand and supplier holding costs."""
        context = self._context()
        product = self._product(context, sku)
        options = [x for x in self._catalog(context) if x.get("sku") == sku]
        if not options:
            raise ValueError(f"No supplier options are available for SKU {sku!r}")
        if supplier_id is None:
            options.sort(key=lambda x: (as_decimal(x.get("unit_price")), int(x.get("lead_days", 0)), str(x.get("supplier_id"))))
            option = options[0]
        else:
            option = self._catalog_item(context, supplier_id, sku)
        demand = self._daily_demand(sku) * Decimal(365)
        supplier = self._suppliers(context).get(str(option["supplier_id"]), {})
        ordering_cost = as_decimal(supplier.get("ordering_fee")) + as_decimal(supplier.get("shipping_below_threshold"))
        holding_cost = self._price(option, 1) * self.holding_rate
        raw = self._eoq_decimal(demand, ordering_cost, holding_cost)
        pack_size = lcm(int(option.get("pack_size", 1)), int(product.get("pack_size", 1)))
        moq = max(int(option.get("moq", 1)), int(product.get("moq", 1)))
        rounded = _round_pack(raw, pack_size, moq)
        applicable_price = self._price(option, rounded or 1)
        holding_cost = applicable_price * self.holding_rate
        if rounded and applicable_price != self._price(option, 1):
            raw = self._eoq_decimal(demand, ordering_cost, holding_cost)
            rounded = _round_pack(raw, pack_size, moq)
        return {
            "sku": sku,
            "supplier_id": option["supplier_id"],
            "annual_demand": format(demand, ".4f"),
            "ordering_cost": money(ordering_cost),
            "applicable_unit_price": money(applicable_price),
            "holding_cost_per_unit_year": money(holding_cost),
            "holding_rate": format(self.holding_rate, ".4f"),
            "eoq_exact": format(raw, ".4f"),
            "eoq_feasible_quantity": rounded,
        }

    def _validated_lead_override(self, context: Mapping[str, Any], item: Mapping[str, Any]) -> dict[str, Any] | None:
        for message in context.get("messages") or []:
            if message.get("supplier_id") != item.get("supplier_id"):
                continue
            if message.get("sku") not in (None, item.get("sku")):
                continue
            effect = message.get("validated_effect")
            if not isinstance(effect, Mapping) or effect.get("kind") != "lead_time_override":
                continue
            if effect.get("sku") != item.get("sku"):
                continue
            try:
                old_days = int(effect.get("old_lead_days"))
                new_days = int(effect.get("new_lead_days"))
            except (TypeError, ValueError):
                continue
            if (
                old_days == int(item.get("lead_days", -1))
                and 0 <= new_days <= 365
                and new_days != old_days
            ):
                return {
                    "days": new_days,
                    "old_days": old_days,
                    "message_id": message.get("message_id"),
                    "source": "database_validated_simulation_effect",
                }
        return None

    def _effective_lead(self, context: Mapping[str, Any], item: Mapping[str, Any]) -> tuple[int, dict[str, Any] | None]:
        override = self._validated_lead_override(context, item)
        return (int(override["days"]), override) if override else (int(item.get("lead_days", 0)), None)

    def reorder_point(self, sku: str, supplier_id: str | None = None) -> dict[str, Any]:
        """Check demand through supplier lead time, applying receipts only on arrival."""
        context = self._context()
        product = self._product(context, sku)
        options = [x for x in self._catalog(context) if x.get("sku") == sku]
        if supplier_id:
            options = [x for x in options if x.get("supplier_id") == supplier_id]
        if not options:
            raise ValueError(f"No supplier option is available for SKU {sku!r}")
        selected = min(options, key=lambda x: (self._effective_lead(context, x)[0], str(x.get("supplier_id"))))
        lead, evidence = self._effective_lead(context, selected)
        daily = self._daily_demand(sku)
        safety = Decimal(int(product.get("safety_stock", 0)))
        on_hand, on_order = int(product.get("on_hand", 0)), int(product.get("on_order", 0))
        point = daily * Decimal(lead) + safety
        start = date.fromisoformat(str(context["simulated_date"]))
        eta = start + timedelta(days=lead)
        receipt_map: dict[date, int] = defaultdict(int)
        for receipt in self._scheduled_receipts(context):
            if receipt["sku"] == sku:
                receipt_date = date.fromisoformat(receipt["expected_on"])
                if start <= receipt_date <= eta:
                    receipt_map[receipt_date] += int(receipt["quantity"])
        projected = Decimal(on_hand)
        eligible_receipts = 0
        for offset in range(lead):
            current = start + timedelta(days=offset)
            incoming = receipt_map.get(current, 0)
            eligible_receipts += incoming
            projected += Decimal(incoming) - daily
        eligible_receipts += receipt_map.get(eta, 0)
        projected += Decimal(receipt_map.get(eta, 0))
        available_by_eta = on_hand + eligible_receipts
        return {
            "sku": sku,
            "supplier_id": selected["supplier_id"],
            "daily_demand": format(daily, ".6f"),
            "effective_lead_days": lead,
            "lead_override_evidence": evidence,
            "safety_stock": int(safety),
            "reorder_point": format(point, ".2f"),
            "on_hand": on_hand,
            "on_order": on_order,
            "inventory_position": available_by_eta,
            "inventory_position_basis": "on-hand units plus sent quantities expected by this supplier's arrival date",
            "projected_stock_at_supplier_arrival": format(projected, ".2f"),
            "scheduled_receipts_by_supplier_arrival": eligible_receipts,
            "should_reorder": Decimal(available_by_eta) <= point or projected < safety,
        }

    def _read_rows(self, table: str, columns: str, run_id: str) -> list[dict[str, Any]]:
        """Read only the minimal order schedule/reservation data via PostgREST."""
        try:
            query = self._client.schema("inventory").table(table).select(columns).eq("run_id", run_id)
            response = query.execute()
            return [dict(row) for row in (response.data or [])]
        except Exception:
            raise InventoryServiceError(
                "Could not read inventory order data through the Supabase Data API; expose the inventory schema "
                "or add a narrowly scoped read RPC."
            ) from None

    def _orders_and_lines(self, context: Mapping[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        run_id = str(context.get("run_id", ""))
        orders = self._read_rows("purchase_orders", "po_id,status,expected_on,grand_total", run_id)
        ids = [int(order["po_id"]) for order in orders]
        if not ids:
            return orders, []
        try:
            response = (
                self._client.schema("inventory").table("po_lines")
                .select("po_id,sku,quantity").in_("po_id", ids).execute()
            )
            return orders, [dict(row) for row in (response.data or [])]
        except Exception:
            raise InventoryServiceError(
                "Could not read inventory order lines through the Supabase Data API; expose the inventory schema "
                "or add a narrowly scoped read RPC."
            ) from None

    def _scheduled_receipts(self, context: Mapping[str, Any]) -> list[dict[str, Any]]:
        orders, lines = self._orders_and_lines(context)
        by_po: dict[int, list[dict[str, Any]]] = defaultdict(list)
        for line in lines:
            by_po[int(line["po_id"])].append(line)
        receipts: list[dict[str, Any]] = []
        for order in orders:
            if order.get("status") != "sent" or not order.get("expected_on"):
                continue
            for line in by_po.get(int(order["po_id"]), []):
                receipts.append({
                    "expected_on": str(order["expected_on"]),
                    "sku": str(line["sku"]),
                    "quantity": int(line["quantity"]),
                    "po_id": int(order["po_id"]),
                })
        return receipts

    def predict_stockout(self, sku: str) -> dict[str, Any]:
        """Project stock for 366 days and apply sent-order receipts at day start."""
        context = self._context()
        product = self._product(context, sku)
        daily = self._daily_demand(sku)
        start = date.fromisoformat(str(context["simulated_date"]))
        if daily <= ZERO:
            return {"sku": sku, "stockout_date": None, "days_until_stockout": None, "reason": "zero demand", "scheduled_receipts_applied": []}
        receipts = self._scheduled_receipts(context)
        by_date: dict[date, int] = defaultdict(int)
        for receipt in receipts:
            if receipt["sku"] == sku:
                due = date.fromisoformat(receipt["expected_on"])
                if start <= due < start + timedelta(days=STOCKOUT_HORIZON_DAYS):
                    by_date[due] += int(receipt["quantity"])
        stock = Decimal(int(product.get("on_hand", 0)))
        applied: list[dict[str, Any]] = []
        for offset in range(STOCKOUT_HORIZON_DAYS):
            current = start + timedelta(days=offset)
            incoming = by_date.get(current, 0)
            if incoming:
                stock += Decimal(incoming)
                applied.append({"date": current.isoformat(), "units": incoming})
            if stock < daily:
                return {
                    "sku": sku,
                    "stockout_date": current.isoformat(),
                    "days_until_stockout": offset,
                    "reason": "projected demand exceeds available stock before the next scheduled receipt",
                    "scheduled_receipts_applied": applied,
                    "horizon_days": STOCKOUT_HORIZON_DAYS,
                }
            stock -= daily
        return {
            "sku": sku,
            "stockout_date": None,
            "days_until_stockout": None,
            "reason": "no stockout projected within the 366-day horizon",
            "scheduled_receipts_applied": applied,
            "horizon_days": STOCKOUT_HORIZON_DAYS,
        }

    def get_supplier_options(self, sku: str | None = None) -> list[dict[str, Any]]:
        """List scenario-eligible catalog offers, price breaks, and trusted lead evidence."""
        context = self._context()
        rows = self._catalog(context)
        if sku is not None:
            self._product(context, sku)
            rows = [row for row in rows if row.get("sku") == sku]
        result = []
        suppliers = self._suppliers(context)
        for row in rows:
            lead, evidence = self._effective_lead(context, row)
            supplier = suppliers.get(str(row.get("supplier_id")), {})
            result.append({
                **row,
                "unit_price": money(as_decimal(row.get("unit_price"))),
                "effective_lead_days": lead,
                "lead_override_evidence": evidence,
                "supplier_name": supplier.get("name"),
                "minimum_merchandise": money(self._minimum_merchandise(str(row["supplier_id"]), supplier)),
                "ordering_fee": money(as_decimal(supplier.get("ordering_fee"))),
                "shipping_below_threshold": money(as_decimal(supplier.get("shipping_below_threshold"))),
                "free_shipping_threshold": (
                    money(as_decimal(supplier["free_shipping_threshold"])) if supplier.get("free_shipping_threshold") is not None else None
                ),
            })
        return sorted(result, key=lambda row: (row.get("sku", ""), row.get("supplier_id", "")))

    def get_supplier_messages(self, scenario: str | None = None) -> list[dict[str, Any]]:
        """Return current scenario supplier messages with trust labels preserved."""
        context = self._context()
        selected = scenario or str(context.get("scenario", ""))
        if scenario is not None and scenario != context.get("scenario"):
            raise ValueError("Supplier messages are available only for the active scenario")
        return [
            {
                "message_id": row.get("message_id"),
                "supplier_id": row.get("supplier_id"),
                "sku": row.get("sku"),
                "received_on": row.get("received_on"),
                "body": row.get("body"),
                "trusted_context": row.get("trusted_context") is True,
                "validated_effect": dict(row["validated_effect"]) if isinstance(row.get("validated_effect"), Mapping) else None,
            }
            for row in (context.get("messages") or [])
        ]

    def _validate_lines(self, context: Mapping[str, Any], supplier_id: str, lines: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
        if not lines:
            raise ValueError("At least one order line is required")
        if len(lines) > 12:
            raise ValueError("At most 12 unique SKU lines are allowed")
        seen: set[str] = set()
        validated: list[dict[str, Any]] = []
        for line in lines:
            if not isinstance(line, Mapping) and hasattr(line, "model_dump"):
                line = line.model_dump()
            sku = str(line.get("sku", ""))
            quantity = _positive_integer(line.get("quantity"))
            if sku in seen:
                raise ValueError(f"Duplicate SKU line: {sku}")
            seen.add(sku)
            product = self._product(context, sku)
            item = self._catalog_item(context, supplier_id, sku)
            pack = lcm(int(item.get("pack_size", 1)), int(product.get("pack_size", 1)))
            moq = max(int(item.get("moq", 1)), int(product.get("moq", 1)))
            if quantity < moq:
                raise ValueError(f"Quantity for {sku} is below the MOQ of {moq}")
            if quantity % pack:
                raise ValueError(f"Quantity for {sku} must be a multiple of pack size {pack}")
            validated.append({"sku": sku, "quantity": quantity})
        return validated

    def order_total_cost(self, supplier_id: str, lines: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
        """Calculate a delivered basket with all-unit breaks and one fee/shipping charge."""
        context = self._context()
        validated = self._validate_lines(context, supplier_id, lines)
        supplier = self._suppliers(context).get(supplier_id)
        if supplier is None:
            raise ValueError(f"Unknown supplier {supplier_id!r}")
        details = []
        merchandise = ZERO
        for line in validated:
            item = self._catalog_item(context, supplier_id, line["sku"])
            unit_price = self._price(item, line["quantity"])
            line_total = unit_price * Decimal(line["quantity"])
            merchandise += line_total
            details.append({
                "sku": line["sku"],
                "quantity": line["quantity"],
                "unit_price": money(unit_price),
                "line_total": money(line_total),
            })
        minimum = self._minimum_merchandise(supplier_id, supplier)
        feasible = merchandise >= minimum
        fee = as_decimal(supplier.get("ordering_fee"))
        threshold = supplier.get("free_shipping_threshold")
        shipping = ZERO if threshold is not None and merchandise >= as_decimal(threshold) else as_decimal(supplier.get("shipping_below_threshold"))
        return {
            "supplier_id": supplier_id,
            "lines": details,
            "merchandise_total": money(merchandise),
            "ordering_fee": money(fee),
            "shipping": money(shipping),
            "grand_total": money(merchandise + fee + shipping),
            "feasible": feasible,
            "feasibility_note": None if feasible else f"Merchandise must reach {money(minimum)} for this supplier",
        }

    def _reserved(self, context: Mapping[str, Any]) -> tuple[dict[str, int], Decimal]:
        orders, lines = self._orders_and_lines(context)
        reserved: dict[str, int] = defaultdict(int)
        spent = ZERO
        for order in orders:
            if order.get("status") == "cancelled":
                continue
            spent += as_decimal(order.get("grand_total"))
        for line in lines:
            order = next((o for o in orders if int(o["po_id"]) == int(line["po_id"])), None)
            if order and order.get("status") != "cancelled":
                reserved[str(line["sku"])] += int(line["quantity"])
        return reserved, spent

    def _quantity_candidates(
        self,
        context: Mapping[str, Any],
        supplier_id: str,
        sku: str,
        required: int,
        cap: int,
        other_merchandise: Decimal,
    ) -> list[int]:
        product = self._product(context, sku)
        item = self._catalog_item(context, supplier_id, sku)
        pack = lcm(int(item.get("pack_size", 1)), int(product.get("pack_size", 1)))
        moq = max(int(item.get("moq", 1)), int(product.get("moq", 1)))
        candidates = {required}
        eoq = self.calculate_eoq(sku, supplier_id)["eoq_feasible_quantity"]
        if eoq and eoq >= required:
            candidates.add(int(eoq))
        for price_break in item.get("price_breaks") or []:
            candidates.add(_ceil_pack(int(price_break["minimum_units"]), pack, moq))
        supplier = self._suppliers(context)[supplier_id]
        candidate_prices = {as_decimal(item.get("unit_price"))}
        candidate_prices.update(as_decimal(row["unit_price"]) for row in (item.get("price_breaks") or []))
        minimum = self._minimum_merchandise(supplier_id, supplier)
        for target in (minimum, supplier.get("free_shipping_threshold")):
            if target is not None:
                for unit_price in candidate_prices:
                    if unit_price > ZERO:
                        needed = (as_decimal(target) - other_merchandise) / unit_price
                        candidates.add(_ceil_pack(needed, pack, moq))
        return sorted(q for q in candidates if q >= required and q <= cap and q > 0 and q % pack == 0)

    def _optimize_supplier_basket(
        self,
        context: Mapping[str, Any],
        supplier_id: str,
        lines: list[dict[str, Any]],
        caps: Mapping[str, int],
    ) -> list[dict[str, Any]]:
        if not lines:
            return lines
        # Deterministic coordinate search across EOQ, discount, MOQ, and shipping candidates.
        chosen = [dict(line) for line in lines]
        for index, line in enumerate(chosen):
            other_lines = [x for j, x in enumerate(chosen) if j != index]
            other_merch = sum((self._price(self._catalog_item(context, supplier_id, x["sku"]), x["quantity"]) * x["quantity"] for x in other_lines), ZERO)
            candidates = self._quantity_candidates(context, supplier_id, line["sku"], line["quantity"], caps[line["sku"]], other_merch)
            if not candidates:
                continue
            alternatives = []
            for quantity in candidates:
                trial = [dict(x) for x in chosen]
                trial[index]["quantity"] = quantity
                cost = self.order_total_cost(supplier_id, trial)
                detail = next(row for row in cost["lines"] if row["sku"] == line["sku"])
                unit_price = as_decimal(detail["unit_price"])
                annual_demand = self._daily_demand(line["sku"]) * Decimal(365)
                annual_purchase = annual_demand * unit_price
                annual_ordering = annual_demand / Decimal(quantity) * (
                    as_decimal(cost["ordering_fee"]) + as_decimal(cost["shipping"])
                )
                annual_holding = Decimal(quantity) * unit_price * self.holding_rate / Decimal(2)
                economic_cost = annual_purchase + annual_ordering + annual_holding
                alternatives.append((economic_cost, as_decimal(cost["grand_total"]), quantity, cost["feasible"]))
            feasible = [row for row in alternatives if row[3]]
            if feasible:
                _, _, selected, _ = min(feasible, key=lambda row: (row[0], row[1], row[2]))
                chosen[index]["quantity"] = selected
        return chosen

    def plan_orders(self) -> dict[str, Any]:
        """Build an urgency-first, explainable plan; it is a heuristic, not a global optimum."""
        context = self._context()
        products = self._products(context)
        catalog = self._catalog(context)
        if not products or not catalog:
            return {"scenario": context.get("scenario"), "orders": [], "unmet": [], "explanation": "No active catalog items are available."}
        reservations, spent = self._reserved(context)
        budget = as_decimal(context.get("budget"))
        available = max(ZERO, budget - spent)
        start = date.fromisoformat(str(context["simulated_date"]))
        deadline = date.fromisoformat(str(context["deadline"]))
        horizon = max(0, (deadline - start).days)
        schedule = self._scheduled_receipts(context)
        due_map: dict[str, list[tuple[date, int]]] = defaultdict(list)
        for receipt in schedule:
            due_map[receipt["sku"]].append((date.fromisoformat(receipt["expected_on"]), int(receipt["quantity"])))
        choices: list[dict[str, Any]] = []
        for sku, product in products.items():
            daily = self._daily_demand(sku)
            if daily <= ZERO:
                continue
            on_hand = Decimal(int(product.get("on_hand", 0)))
            cap_left = int(product.get("cumulative_cap", 0)) - reservations.get(sku, 0)
            if cap_left <= 0:
                continue
            candidates = [row for row in catalog if row.get("sku") == sku]
            supplier_choices = []
            for item in candidates:
                supplier_id = str(item["supplier_id"])
                lead, evidence = self._effective_lead(context, item)
                safety = Decimal(int(product.get("safety_stock", 0)))
                eta = start + timedelta(days=lead)
                target_days = horizon + lead
                projected = on_hand
                required_units = ZERO
                for offset in range(target_days):
                    current = start + timedelta(days=offset)
                    # Only orders expected by the stated deadline can satisfy its requirement.
                    if current <= deadline:
                        projected += Decimal(sum(
                            qty for due, qty in due_map.get(sku, [])
                            if due == current and due <= deadline
                        ))
                    end_of_day = projected - daily
                    if current >= eta:
                        required_units = max(required_units, safety - end_of_day)
                    projected = end_of_day
                required = _ceil_pack(
                    max(ZERO, required_units),
                    lcm(int(item.get("pack_size", 1)), int(product.get("pack_size", 1))),
                    max(int(item.get("moq", 1)), int(product.get("moq", 1))),
                )
                if required <= 0:
                    continue
                required = min(required, cap_left - (cap_left % lcm(int(item.get("pack_size", 1)), int(product.get("pack_size", 1)))))
                if required <= 0:
                    continue
                # Existing sent receipts due by a date count before demand that date.
                probe_stock = on_hand
                first_stockout: date | None = None
                for offset in range(STOCKOUT_HORIZON_DAYS):
                    current = start + timedelta(days=offset)
                    probe_stock += Decimal(sum(qty for due, qty in due_map.get(sku, []) if due == current))
                    if probe_stock < daily:
                        first_stockout = current
                        break
                    probe_stock -= daily
                eta = start + timedelta(days=lead)
                gap = first_stockout is not None and eta > first_stockout
                cost = self.order_total_cost(supplier_id, [{"sku": sku, "quantity": required}])
                supplier_choices.append({
                    "supplier_id": supplier_id, "quantity": required, "lead_days": lead,
                    "lead_override_evidence": evidence, "stockout_date": first_stockout,
                    "delivery_gap": gap, "estimated_cost": as_decimal(cost["grand_total"]),
                    "urgency_days": (first_stockout - start).days if first_stockout else STOCKOUT_HORIZON_DAYS,
                })
            if not supplier_choices:
                continue
            selected = min(supplier_choices, key=lambda x: (
                x["delivery_gap"], x["lead_days"] if x["delivery_gap"] else 0,
                x["estimated_cost"], x["lead_days"], x["supplier_id"],
            ))
            choices.append({"sku": sku, **selected})
        choices.sort(key=lambda x: (x["urgency_days"], x["sku"]))
        by_supplier: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for choice in choices:
            by_supplier[choice["supplier_id"]].append({
                "sku": choice["sku"], "quantity": choice["quantity"],
                "urgency_days": choice["urgency_days"],
                "stockout_date": choice["stockout_date"],
                "delivery_gap": choice["delivery_gap"],
                "lead_days": choice["lead_days"],
                "lead_override_evidence": choice["lead_override_evidence"],
            })
        caps = {sku: max(0, int(p.get("cumulative_cap", 0)) - reservations.get(sku, 0)) for sku, p in products.items()}
        baskets: dict[str, list[dict[str, Any]]] = {}
        for supplier_id, lines in by_supplier.items():
            optimizer_lines = self._optimize_supplier_basket(context, supplier_id, lines, caps)
            baskets[supplier_id] = optimizer_lines
        # Reduce the least urgent lines by whole packs until the state budget fits.
        def basket_cost() -> Decimal:
            return sum((as_decimal(self.order_total_cost(sid, lines)["grand_total"]) for sid, lines in baskets.items() if lines), ZERO)
        while basket_cost() > available:
            reducible: list[tuple[int, str, int]] = []
            for sid, lines in baskets.items():
                for index, line in enumerate(lines):
                    product = products[line["sku"]]
                    item = self._catalog_item(context, sid, line["sku"])
                    pack = lcm(int(item.get("pack_size", 1)), int(product.get("pack_size", 1)))
                    moq = max(int(item.get("moq", 1)), int(product.get("moq", 1)))
                    min_qty = ((moq + pack - 1) // pack) * pack
                    if line["quantity"] >= min_qty:
                        reducible.append((int(line.get("urgency_days", 0)), sid, index))
            if not reducible:
                # No remaining quantity can be reduced by a pack; omit the
                # least urgent whole line rather than leaving an over-budget order.
                available_lines = [
                    (int(line.get("urgency_days", 0)), sid, index)
                    for sid, lines in baskets.items()
                    for index, line in enumerate(lines)
                ]
                if not available_lines:
                    break
                _, sid, index = max(available_lines, key=lambda row: (row[0], row[1], -row[2]))
                baskets[sid].pop(index)
                continue
            _, sid, index = max(reducible, key=lambda x: (x[0], x[1], -x[2]))
            line = baskets[sid][index]
            product = products[line["sku"]]
            item = self._catalog_item(context, sid, line["sku"])
            pack = lcm(int(item.get("pack_size", 1)), int(product.get("pack_size", 1)))
            moq = max(int(item.get("moq", 1)), int(product.get("moq", 1)))
            min_qty = ((moq + pack - 1) // pack) * pack
            lower = line["quantity"] - pack
            line["quantity"] = lower if lower >= min_qty else 0
            if line["quantity"] == 0:
                baskets[sid].pop(index)
        orders = []
        unmet: list[dict[str, Any]] = []
        inevitable_gaps: list[dict[str, Any]] = []
        for supplier_id, lines in sorted(baskets.items()):
            if not lines:
                continue
            cost = self.order_total_cost(supplier_id, [{"sku": x["sku"], "quantity": x["quantity"]} for x in lines])
            if not cost["feasible"]:
                for line in lines:
                    unmet.append({"sku": line["sku"], "reason": cost["feasibility_note"]})
                continue
            output_lines = []
            for line in lines:
                source = next(c for c in choices if c["sku"] == line["sku"])
                unmet_units = max(0, int(source["quantity"]) - int(line["quantity"]))
                output_lines.append({**line, "unmet_units": unmet_units})
                if unmet_units:
                    unmet.append({
                        "sku": line["sku"],
                        "unmet_units": unmet_units,
                        "reason": "budget or supplier basket constraints reduced the planned quantity",
                    })
                if source["delivery_gap"]:
                    inevitable_gaps.append({
                        "sku": line["sku"],
                        "stockout_date": source["stockout_date"].isoformat() if source["stockout_date"] else None,
                        "selected_supplier": supplier_id,
                        "estimated_delivery_date": (start + timedelta(days=int(line["lead_days"]))).isoformat(),
                    })
            orders.append({**cost, "lines": output_lines})
        total = sum((as_decimal(order["grand_total"]) for order in orders), ZERO)
        budget_feasible = total <= available and not unmet and all(order["feasible"] for order in orders)
        return {
            "scenario": context.get("scenario"),
            "simulated_date": start.isoformat(),
            "deadline": deadline.isoformat(),
            "available_budget": money(available),
            "planned_total": money(total),
            "budget_feasible": budget_feasible,
            "orders": orders,
            "unmet": unmet + [
                {"sku": sku, "reason": "budget, MOQ, pack size, supplier minimum, or cumulative cap prevented a feasible order"}
                for sku in products if not any(line["sku"] == sku for order in orders for line in order["lines"])
                and any(c["sku"] == sku for c in choices)
                and not any(row["sku"] == sku for row in unmet)
            ],
            "inevitable_delivery_gaps": inevitable_gaps,
            "method": "Urgency-first heuristic; existing sent orders count only on their expected arrival dates and only receipts due by the deadline contribute to deadline coverage. Supplier choices prioritize avoiding a predicted delivery gap, then compare delivered cost. Selected lines are consolidated by supplier and quantities may be reduced by complete packs to fit the remaining budget. This is not a global optimum.",
        }

    def create_purchase_order(self, supplier_id: str, lines: Sequence[Mapping[str, Any]], idempotency_key: str) -> Any:
        """Create a draft through the validated SQL RPC; SQL remains authoritative."""
        context = self._context()
        validated = self._validate_lines(context, supplier_id, lines)
        key = idempotency_key.strip()
        if not 1 <= len(key.strip()) <= 120:
            raise ValueError("idempotency_key must contain 1 to 120 characters")
        try:
            return self._rpc("inventory_create_draft", {
                "p_supplier_id": supplier_id,
                "p_lines": validated,
                "p_idempotency_key": key,
            }, mutating=True)
        except InventoryServiceError as exc:
            if not exc.outcome_uncertain:
                raise
            raise InventoryServiceError(
                "Purchase-order creation outcome may be uncertain; inspect current orders and retry only with the same idempotency_key.",
                outcome_uncertain=True,
            ) from None

    def send_purchase_order(self, po_id: int) -> Any:
        """Send an existing draft through the validated SQL RPC."""
        po_id = _positive_integer(po_id, "po_id")
        try:
            return self._rpc("inventory_send_order", {"p_po_id": po_id}, mutating=True)
        except InventoryServiceError as exc:
            if not exc.outcome_uncertain:
                raise
            raise InventoryServiceError(
                "Order-send outcome may be uncertain; inspect its status and retry only the same po_id.",
                outcome_uncertain=True,
            ) from None

    def cancel_purchase_order(self, po_id: int) -> Any:
        """Cancel a sent order only when the database validates significant delay evidence."""
        po_id = _positive_integer(po_id, "po_id")
        try:
            return self._rpc("inventory_cancel_order", {"p_po_id": po_id}, mutating=True)
        except InventoryServiceError as exc:
            if not exc.outcome_uncertain:
                raise
            raise InventoryServiceError(
                "Order-cancellation outcome may be uncertain; inspect current orders and retry only the same po_id.",
                outcome_uncertain=True,
            ) from None

    def log_decision(self, decision_type: str, rationale: str, related_po_id: int | None = None) -> Any:
        """Persist a short rationale through the validated SQL RPC."""
        if not decision_type.strip() or len(decision_type.strip()) > 80:
            raise ValueError("decision_type must contain 1 to 80 characters")
        if not rationale.strip() or len(rationale.strip()) > 2000:
            raise ValueError("rationale must contain 1 to 2000 characters")
        if related_po_id is not None:
            _positive_integer(related_po_id, "related_po_id")
        try:
            return self._rpc("inventory_record_decision", {
                "p_decision_type": decision_type.strip(),
                "p_rationale": rationale.strip(),
                "p_related_po_id": related_po_id,
            }, mutating=True)
        except InventoryServiceError as exc:
            if not exc.outcome_uncertain:
                raise
            raise InventoryServiceError(
                "Decision logging outcome may be uncertain; inspect the decision log before retrying.",
                outcome_uncertain=True,
            ) from None

    def receive_due(self) -> Any:
        """Notebook-only: receive due sent orders using the Stage 1 RPC."""
        return self._rpc("inventory_receive_due_orders", mutating=True)

    def reset_scenario(self, scenario: str) -> str:
        """Notebook-only: call facilitator reset using a separate admin DB secret."""
        allowed = {"disruption", "anomaly", "consolidation", "budget", "injection"}
        if scenario not in allowed:
            raise ValueError("scenario must be one of the five Stage 1 scenarios")
        if self._admin_dsn_provider is None:
            raise InventoryServiceError("Notebook reset requires SUPABASE_ADMIN_DATABASE_URL in the environment or Colab Secrets")
        try:
            dsn = self._admin_dsn_provider()
            import psycopg

            with psycopg.connect(dsn, autocommit=True) as connection:
                row = connection.execute("select public.inventory_reset_demo(%s)", (scenario,)).fetchone()
            if not row or row[0] is None:
                raise InventoryServiceError("Scenario reset returned no run ID")
            return str(row[0])
        except InventoryServiceError:
            raise
        except Exception:
            raise InventoryServiceError("Notebook scenario reset failed; admin connection details were not shown") from None
