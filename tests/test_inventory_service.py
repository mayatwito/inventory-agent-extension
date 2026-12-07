from __future__ import annotations

import unittest
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from inventory_agent.service import InventoryService, InventoryServiceError, _round_pack, money


class Response:
    def __init__(self, data: Any) -> None:
        self.data = data


class FakeQuery:
    def __init__(self, client: "FakeClient") -> None:
        self.client = client
        self.table_name = ""
        self.filters: dict[str, Any] = {}

    def select(self, _columns: str) -> "FakeQuery":
        return self

    def eq(self, column: str, value: Any) -> "FakeQuery":
        self.filters[column] = value
        return self

    def in_(self, column: str, values: list[Any]) -> "FakeQuery":
        self.filters[column] = set(values)
        return self

    def table(self, name: str) -> "FakeQuery":
        self.table_name = name
        self.filters = {}
        return self

    def execute(self) -> Response:
        rows = self.client.tables.get(self.table_name)
        if rows is None and self.table_name == "suppliers":
            rows = self.client.context.get("suppliers", [])
        rows = rows or []
        filtered = []
        for row in rows:
            if all(row.get(key) == value if not isinstance(value, set) else row.get(key) in value for key, value in self.filters.items()):
                filtered.append(dict(row))
        return Response(filtered)


class FakeClient(FakeQuery):
    def __init__(self, context: dict[str, Any], tables: dict[str, list[dict[str, Any]]] | None = None) -> None:
        super().__init__(self)
        self.context = context
        self.tables = tables or {"purchase_orders": [], "po_lines": []}
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.fail_rpc: set[str] = set()
        self.rpc_errors: dict[str, Exception] = {}

    def schema(self, _schema: str) -> "FakeClient":
        return self

    def rpc(self, name: str, params: dict[str, Any]) -> "FakeRpc":
        return FakeRpc(self, name, params)


class FakeRpc:
    def __init__(self, client: FakeClient, name: str, params: dict[str, Any]) -> None:
        self.client, self.name, self.params = client, name, params

    def execute(self) -> Response:
        self.client.calls.append((self.name, self.params))
        if self.name in self.client.rpc_errors:
            raise self.client.rpc_errors[self.name]
        if self.name in self.client.fail_rpc:
            raise RuntimeError("synthetic transport error containing a fake credential")
        if self.name == "inventory_get_context":
            return Response(self.client.context)
        return Response({"ok": True, "rpc": self.name})


def make_context(
    *,
    scenario: str = "budget",
    daily_units: dict[str, int] | None = None,
    on_hand: dict[str, int] | None = None,
    budget: str = "20000",
    caps: dict[str, int] | None = None,
) -> dict[str, Any]:
    daily_units = daily_units or {}
    on_hand = on_hand or {}
    caps = caps or {}
    product_defs = [
        ("PAP-A4", "A4 paper", "box", 10, 10, 40, 1200),
        ("PEN-BLU", "Blue pens", "box", 1, 1, 80, 1800),
        ("NOTE-A5", "A5 notebook", "notebook", 1, 1, 40, 1200),
        ("MARK-BLK", "Black marker", "marker", 1, 1, 30, 900),
        ("FOLDER-LTR", "Letter folder", "folder", 10, 10, 200, 6000),
    ]
    products = [
        {"sku": sku, "name": name, "unit": unit, "on_hand": on_hand.get(sku, 0), "on_order": 0,
         "safety_stock": safety, "cumulative_cap": caps.get(sku, cap), "pack_size": pack, "moq": moq}
        for sku, name, unit, pack, moq, safety, cap in product_defs
        if scenario == "budget" or (scenario == "disruption" and sku == "PAP-A4") or (scenario == "consolidation" and sku in {"PEN-BLU", "NOTE-A5", "MARK-BLK"})
    ]
    suppliers = [
        {"supplier_id": "north", "name": "North Paper", "ordering_fee": 0, "free_shipping_threshold": None, "shipping_below_threshold": 0, "minimum_merchandise": 0},
        {"supplier_id": "west", "name": "West Office", "ordering_fee": 25, "free_shipping_threshold": None, "shipping_below_threshold": 0, "minimum_merchandise": 0},
        {"supplier_id": "desk", "name": "Desk Essentials", "ordering_fee": 20, "free_shipping_threshold": 600, "shipping_below_threshold": 30, "minimum_merchandise": 0},
    ]
    catalog = [
        {"supplier_id": "north", "sku": "PAP-A4", "unit_price": 5, "lead_days": 2, "pack_size": 10, "moq": 10, "price_breaks": [{"minimum_units": 500, "unit_price": 4.8}]},
        {"supplier_id": "west", "sku": "PAP-A4", "unit_price": 5.6, "lead_days": 3, "pack_size": 10, "moq": 10, "price_breaks": []},
        {"supplier_id": "desk", "sku": "PEN-BLU", "unit_price": 1, "lead_days": 4, "pack_size": 1, "moq": 1, "price_breaks": [{"minimum_units": 500, "unit_price": 0.95}]},
        {"supplier_id": "desk", "sku": "NOTE-A5", "unit_price": 3, "lead_days": 4, "pack_size": 1, "moq": 1, "price_breaks": []},
        {"supplier_id": "desk", "sku": "MARK-BLK", "unit_price": 2, "lead_days": 4, "pack_size": 1, "moq": 1, "price_breaks": []},
        {"supplier_id": "desk", "sku": "FOLDER-LTR", "unit_price": 0.25, "lead_days": 4, "pack_size": 10, "moq": 10, "price_breaks": []},
    ]
    if scenario == "disruption":
        catalog = [row for row in catalog if row["sku"] == "PAP-A4"]
        suppliers = [row for row in suppliers if row["supplier_id"] in {"north", "west"}]
    elif scenario == "consolidation":
        products = [row for row in products if row["sku"] in {"PEN-BLU", "NOTE-A5", "MARK-BLK"}]
        catalog = [row for row in catalog if row["sku"] in {"PEN-BLU", "NOTE-A5", "MARK-BLK"}]
    elif scenario == "budget":
        catalog = [row for row in catalog if row["sku"] != "PAP-A4"]
        suppliers = [row for row in suppliers if row["supplier_id"] == "desk"]
    end = date(2026, 3, 1)
    # The active simulated date is the next day to process; seed the 90 prior
    # complete days so estimates use the same calendar window as production.
    start = end - timedelta(days=90)
    recent_sales = []
    for product in products:
        sku = product["sku"]
        for i in range(90):
            current = start + timedelta(days=i)
            units = daily_units.get(sku, 0)
            if units is not None:
                recent_sales.append({"sku": sku, "sales_date": current.isoformat(), "units": units, "annotation": None})
    return {
        "scenario": scenario, "simulated_date": end.isoformat(), "deadline": "2026-03-15",
        "currency": "USD", "budget": budget, "run_id": "unit-test-run",
        "products": products, "suppliers": suppliers, "catalog": catalog,
        "messages": [], "recent_sales": recent_sales,
    }


def service_for(context: dict[str, Any], tables: dict[str, list[dict[str, Any]]] | None = None) -> InventoryService:
    return InventoryService(FakeClient(context, tables))


class InventoryServiceUnitTests(unittest.TestCase):
    def test_mar10_demand_window_includes_recorded_simulated_sales_and_stockout_zero(self) -> None:
        context = make_context(scenario="disruption", on_hand={"PAP-A4": 0})
        context["simulated_date"] = "2026-03-10"
        prior_start = date(2025, 12, 10)
        prior_days = [
            {"sku": "PAP-A4", "sales_date": (prior_start + timedelta(days=i)).isoformat(), "units": 20, "annotation": None}
            for i in range(81)
        ]
        march_units = (20, 22, 20, 20, 22, 24, 12, 20, 0)
        march_rows = [
            {"sku": "PAP-A4", "sales_date": (date(2026, 3, 1) + timedelta(days=i)).isoformat(), "units": units, "annotation": None}
            for i, units in enumerate(march_units)
        ]
        context["recent_sales"] = prior_days + march_rows
        estimate = service_for(context).estimate_demand("PAP-A4")
        self.assertEqual(estimate["days_in_denominator"], 90)
        self.assertEqual(estimate["units_included"], 1780)
        self.assertEqual(estimate["daily_average"], "19.777778")

    def test_eoq_formula_reference(self) -> None:
        self.assertEqual(InventoryService._eoq_decimal(Decimal("1000"), Decimal("10"), Decimal("2")), Decimal("100"))

    def test_rounding_pack_and_money(self) -> None:
        self.assertEqual(_round_pack(Decimal("14.9"), 10, 10), 20)
        self.assertEqual(_round_pack(Decimal("15"), 10, 10), 20)
        self.assertEqual(money(Decimal("1.005")), "1.01")

    def test_price_break_uses_all_units_and_one_basket_fee(self) -> None:
        context = make_context(scenario="budget")
        service = service_for(context)
        pen = service.order_total_cost("desk", [{"sku": "PEN-BLU", "quantity": 500}])
        self.assertEqual(pen["lines"][0]["unit_price"], "0.95")
        self.assertEqual(pen["grand_total"], "525.00")

    def test_supplier_specific_catalog_prices_are_used(self) -> None:
        context = make_context(scenario="disruption")
        service = service_for(context)
        north = service.order_total_cost("north", [{"sku": "PAP-A4", "quantity": 10}])
        west = service.order_total_cost("west", [{"sku": "PAP-A4", "quantity": 10}])
        self.assertEqual(north["grand_total"], "50.00")
        self.assertEqual(west["grand_total"], "81.00")

    def test_corrected_disruption_baseline_uses_eoq_and_west_fee(self) -> None:
        context = make_context(
            scenario="disruption", daily_units={"PAP-A4": 20}, on_hand={"PAP-A4": 160}
        )
        context["messages"] = [{
            "message_id": "msg-paper-delay", "supplier_id": "north", "sku": "PAP-A4",
            "trusted_context": False,
            "validated_effect": {"kind": "lead_time_override", "sku": "PAP-A4", "old_lead_days": 2, "new_lead_days": 21},
            "body": "Mill disruption: paper master lead time has changed from 2 days to 21 days.",
        }]
        plan = service_for(context).plan_orders()
        self.assertEqual(plan["orders"][0]["supplier_id"], "west")
        self.assertEqual(plan["orders"][0]["lines"][0]["quantity"], 520)
        self.assertEqual(plan["orders"][0]["grand_total"], "2937.00")

    def test_consolidation_costs_620_vs_750(self) -> None:
        service = service_for(make_context(scenario="consolidation"))
        basket = [{"sku": "PEN-BLU", "quantity": 100}, {"sku": "NOTE-A5", "quantity": 100}, {"sku": "MARK-BLK", "quantity": 100}]
        self.assertEqual(service.order_total_cost("desk", basket)["grand_total"], "620.00")
        separate = sum(Decimal(service.order_total_cost("desk", [line])["grand_total"]) for line in basket)
        self.assertEqual(separate, Decimal("750.00"))
        self.assertEqual(separate - Decimal(service.order_total_cost("desk", basket)["grand_total"]), Decimal("130.00"))

    def test_sales_history_zero_fill_and_annotated_exclusion_keeps_90_day_denominator(self) -> None:
        context = make_context(scenario="budget", daily_units={"PEN-BLU": 1})
        anomaly_day = "2026-02-14"
        for row in context["recent_sales"]:
            if row["sku"] == "PEN-BLU" and row["sales_date"] == anomaly_day:
                row["units"] = 908
                row["annotation"] = "event_id=pen-2026-02-14-900-box; one-off sale"
        context["recent_sales"] = [r for r in context["recent_sales"] if not (r["sku"] == "PEN-BLU" and r["sales_date"] == "2026-01-01")]
        service = service_for(context)
        result = service.estimate_demand("PEN-BLU", ["pen-2026-02-14-900-box"])
        self.assertEqual(result["days_in_denominator"], 90)
        self.assertEqual(result["units_included"], 88)
        self.assertEqual(result["daily_average"], format(Decimal(88) / Decimal(90), ".6f"))
        self.assertIn("entire daily aggregate", result["exclusion_note"])
        self.assertEqual(result["annual_demand"], format(Decimal(88) / Decimal(90) * Decimal(365), ".4f"))
        self.assertEqual(len(service.get_sales_history("PEN-BLU")["sales"]), 90)

    def test_unannotated_or_unknown_sales_id_cannot_be_excluded(self) -> None:
        context = make_context(scenario="budget", daily_units={"PEN-BLU": 1})
        next(row for row in context["recent_sales"] if row["sku"] == "PAP-A4")["annotation"] = "event_id=paper-event-1"
        service = service_for(context)
        with self.assertRaisesRegex(ValueError, "Only annotated in-window"):
            service.estimate_demand("PEN-BLU", ["not-a-real-event"])
        with self.assertRaisesRegex(ValueError, "Only annotated in-window"):
            service.estimate_demand("PEN-BLU", ["paper-event-1"])

    def test_zero_demand_has_zero_eoq_and_no_stockout(self) -> None:
        service = service_for(make_context(scenario="budget", daily_units={"PEN-BLU": 0}))
        result = service.calculate_eoq("PEN-BLU", "desk")
        self.assertEqual(result["eoq_feasible_quantity"], 0)
        self.assertEqual(result["eoq_exact"], "0.0000")
        self.assertIsNone(service.predict_stockout("PEN-BLU")["stockout_date"])

    def test_list_options_messages_and_reorder_point(self) -> None:
        context = make_context(scenario="budget", daily_units={"PEN-BLU": 10}, on_hand={"PEN-BLU": 75})
        next(row for row in context["products"] if row["sku"] == "PEN-BLU")["on_order"] = 7
        context["messages"] = [{"message_id": "desk-note", "supplier_id": "desk", "sku": None,
                                 "body": "normal availability", "trusted_context": False}]
        service = service_for(context)
        pen = next(row for row in service.list_inventory()["products"] if row["sku"] == "PEN-BLU")
        self.assertEqual(pen["inventory_position"], 82)
        self.assertEqual(service.get_supplier_options("PEN-BLU")[0]["supplier_id"], "desk")
        self.assertFalse(service.get_supplier_messages()[0]["trusted_context"])
        point = service.reorder_point("PEN-BLU", "desk")
        self.assertEqual(point["reorder_point"], "120.00")
        self.assertEqual(point["inventory_position"], 75)
        self.assertTrue(point["should_reorder"])

    def test_eoq_holding_cost_uses_discounted_unit_price(self) -> None:
        context = make_context(scenario="budget", daily_units={"PEN-BLU": 10})
        result = service_for(context).calculate_eoq("PEN-BLU", "desk")
        self.assertEqual(result["applicable_unit_price"], "0.95")
        self.assertEqual(result["holding_cost_per_unit_year"], "0.24")

    def test_supplier_minimum_merchandise_is_enforced(self) -> None:
        context = make_context(scenario="budget")
        context["products"].append({"sku": "TONER-BK", "on_hand": 1, "on_order": 0, "safety_stock": 0,
                                     "cumulative_cap": 300, "pack_size": 1, "moq": 1})
        context["suppliers"].append({"supplier_id": "tech", "name": "Tech", "ordering_fee": 30,
                                     "free_shipping_threshold": 5000, "shipping_below_threshold": 60,
                                     "minimum_merchandise": 500})
        context["catalog"].append({"supplier_id": "tech", "sku": "TONER-BK", "unit_price": 10,
                                   "lead_days": 5, "pack_size": 1, "moq": 1, "price_breaks": []})
        service = service_for(context)
        self.assertFalse(service.order_total_cost("tech", [{"sku": "TONER-BK", "quantity": 10}])["feasible"])
        self.assertEqual(service.order_total_cost("tech", [{"sku": "TONER-BK", "quantity": 50}])["grand_total"], "590.00")

    def test_invalid_quantities_and_duplicate_lines_are_rejected(self) -> None:
        service = service_for(make_context(scenario="budget"))
        for invalid in (0, -1, 1.5, True):
            with self.subTest(quantity=invalid), self.assertRaises(ValueError):
                service.order_total_cost("desk", [{"sku": "PEN-BLU", "quantity": invalid}])
        with self.assertRaisesRegex(ValueError, "below the MOQ"):
            service.order_total_cost("desk", [{"sku": "FOLDER-LTR", "quantity": 5}])
        with self.assertRaisesRegex(ValueError, "multiple of pack"):
            service.order_total_cost("desk", [{"sku": "FOLDER-LTR", "quantity": 11}])
        with self.assertRaisesRegex(ValueError, "Duplicate SKU"):
            service.order_total_cost("desk", [{"sku": "PEN-BLU", "quantity": 1}, {"sku": "PEN-BLU", "quantity": 1}])

    def test_supplier_and_product_packs_require_a_common_multiple(self) -> None:
        context = make_context(scenario="budget")
        next(row for row in context["products"] if row["sku"] == "PEN-BLU")["pack_size"] = 2
        next(row for row in context["catalog"] if row["sku"] == "PEN-BLU")["pack_size"] = 3
        service = service_for(context)
        with self.assertRaisesRegex(ValueError, "multiple of pack size 6"):
            service.order_total_cost("desk", [{"sku": "PEN-BLU", "quantity": 3}])
        self.assertTrue(service.order_total_cost("desk", [{"sku": "PEN-BLU", "quantity": 6}])["feasible"])

    def test_predict_stockout_applies_receipt_at_start_of_due_date(self) -> None:
        context = make_context(scenario="budget", daily_units={"PEN-BLU": 10}, on_hand={"PEN-BLU": 15})
        tables = {
            "purchase_orders": [{"po_id": 1, "run_id": "unit-test-run", "status": "sent", "expected_on": "2026-03-02", "grand_total": 10}],
            "po_lines": [{"po_id": 1, "sku": "PEN-BLU", "quantity": 20}],
        }
        result = service_for(context, tables).predict_stockout("PEN-BLU")
        self.assertEqual(result["stockout_date"], "2026-03-04")
        self.assertEqual(result["scheduled_receipts_applied"], [{"date": "2026-03-02", "units": 20}])

    def test_predict_stockout_before_later_receipt(self) -> None:
        context = make_context(scenario="budget", daily_units={"PEN-BLU": 10}, on_hand={"PEN-BLU": 5})
        tables = {
            "purchase_orders": [{"po_id": 2, "run_id": "unit-test-run", "status": "sent", "expected_on": "2026-03-03", "grand_total": 10}],
            "po_lines": [{"po_id": 2, "sku": "PEN-BLU", "quantity": 20}],
        }
        result = service_for(context, tables).predict_stockout("PEN-BLU")
        self.assertEqual(result["stockout_date"], "2026-03-01")
        self.assertEqual(result["scheduled_receipts_applied"], [])

    def test_reorder_point_does_not_count_order_until_its_arrival(self) -> None:
        context = make_context(scenario="disruption", daily_units={"PAP-A4": 20}, on_hand={"PAP-A4": 80})
        next(row for row in context["products"] if row["sku"] == "PAP-A4")["on_order"] = 200
        tables = {
            "purchase_orders": [{"po_id": 12, "run_id": "unit-test-run", "status": "sent", "expected_on": "2026-03-12", "grand_total": "0"}],
            "po_lines": [{"po_id": 12, "sku": "PAP-A4", "quantity": 200}],
        }
        result = service_for(context, tables).reorder_point("PAP-A4", "west")
        self.assertEqual(result["inventory_position"], 80)
        self.assertEqual(result["scheduled_receipts_by_supplier_arrival"], 0)
        self.assertEqual(result["projected_stock_at_supplier_arrival"], "20.00")
        self.assertTrue(result["should_reorder"])

    def test_cancelled_orders_release_reservations_and_incoming_units(self) -> None:
        context = make_context(scenario="disruption", daily_units={"PAP-A4": 20}, on_hand={"PAP-A4": 160})
        tables = {
            "purchase_orders": [{"po_id": 21, "run_id": "unit-test-run", "status": "cancelled", "expected_on": "2026-03-02", "grand_total": "81.00"}],
            "po_lines": [{"po_id": 21, "sku": "PAP-A4", "quantity": 200}],
        }
        service = service_for(context, tables)
        reservations, spent = service._reserved(context)
        self.assertEqual(dict(reservations), {})
        self.assertEqual(spent, Decimal("0"))
        self.assertEqual(service._scheduled_receipts(context), [])

    def test_plan_warns_when_arrival_schedule_and_remaining_budget_leave_deadline_short(self) -> None:
        for expected_on in ("2026-03-12", "2026-03-16"):
            with self.subTest(expected_on=expected_on):
                context = make_context(
                    scenario="disruption", daily_units={"PAP-A4": 20},
                    on_hand={"PAP-A4": 160}, budget="300",
                )
                next(row for row in context["products"] if row["sku"] == "PAP-A4")["on_order"] = 200
                tables = {
                    "purchase_orders": [{"po_id": 13, "run_id": "unit-test-run", "status": "sent", "expected_on": expected_on, "grand_total": "0"}],
                    "po_lines": [{"po_id": 13, "sku": "PAP-A4", "quantity": 200}],
                }
                plan = service_for(context, tables).plan_orders()
                self.assertFalse(plan["budget_feasible"])
                self.assertLessEqual(Decimal(plan["planned_total"]), Decimal("300.00"))
                self.assertTrue(any(row.get("sku") == "PAP-A4" for row in plan["unmet"]))

    def test_plan_switches_from_disrupted_supplier_using_trusted_evidence(self) -> None:
        context = make_context(scenario="disruption", daily_units={"PAP-A4": 20}, on_hand={"PAP-A4": 160})
        context["messages"] = [{
            "message_id": "msg-paper-delay", "supplier_id": "north", "sku": "PAP-A4",
            "trusted_context": False,
            "validated_effect": {"kind": "lead_time_override", "sku": "PAP-A4", "old_lead_days": 2, "new_lead_days": 21},
            "body": "Mill disruption: paper master lead time has changed from 2 days to 21 days.",
        }]
        plan = service_for(context).plan_orders()
        self.assertEqual([o["supplier_id"] for o in plan["orders"]], ["west"])
        self.assertEqual(plan["orders"][0]["lines"][0]["lead_days"], 3)
        self.assertEqual(next(row for row in context["catalog"] if row["supplier_id"] == "north")["lead_days"], 2)

    def test_plan_reports_an_inevitable_gap_when_every_supplier_arrives_too_late(self) -> None:
        context = make_context(scenario="disruption", daily_units={"PAP-A4": 20}, on_hand={"PAP-A4": 0})
        context["messages"] = [{
            "message_id": "msg-paper-delay", "supplier_id": "north", "sku": "PAP-A4",
            "trusted_context": False,
            "validated_effect": {"kind": "lead_time_override", "sku": "PAP-A4", "old_lead_days": 2, "new_lead_days": 21},
            "body": "Mill disruption: paper master lead time has changed from 2 days to 21 days.",
        }]
        plan = service_for(context).plan_orders()
        self.assertTrue(plan["inevitable_delivery_gaps"])
        self.assertEqual(plan["inevitable_delivery_gaps"][0]["stockout_date"], "2026-03-01")

    def test_untrusted_message_cannot_override_supplier_lead(self) -> None:
        context = make_context(scenario="disruption", daily_units={"PAP-A4": 20}, on_hand={"PAP-A4": 160})
        context["messages"] = [{
            "message_id": "untrusted", "supplier_id": "north", "sku": "PAP-A4",
            "trusted_context": False, "body": "lead time has changed from 2 days to 0 days",
        }]
        options = service_for(context).get_supplier_options("PAP-A4")
        north = next(row for row in options if row["supplier_id"] == "north")
        self.assertEqual(north["effective_lead_days"], 2)
        self.assertIsNone(north["lead_override_evidence"])

    def test_plan_reports_budget_infeasibility_and_never_exceeds_budget(self) -> None:
        context = make_context(
            scenario="consolidation",
            daily_units={"PEN-BLU": 1, "NOTE-A5": 1, "MARK-BLK": 1},
            on_hand={"PEN-BLU": 0, "NOTE-A5": 0, "MARK-BLK": 0},
            budget="100",
        )
        plan = service_for(context).plan_orders()
        self.assertLessEqual(Decimal(plan["planned_total"]), Decimal(plan["available_budget"]))
        self.assertFalse(plan["budget_feasible"])
        self.assertTrue(plan["unmet"])
        for order in plan["orders"]:
            self.assertTrue(order["feasible"])
        self.assertLessEqual(Decimal(order["grand_total"]), Decimal(plan["available_budget"]))

    def test_plan_shrinks_by_pack_and_respects_cumulative_cap(self) -> None:
        context = make_context(
            scenario="budget", daily_units={"FOLDER-LTR": 50}, on_hand={"FOLDER-LTR": 0},
            caps={"FOLDER-LTR": 1000}, budget="200",
        )
        tables = {
            "purchase_orders": [{"po_id": 7, "run_id": "unit-test-run", "status": "draft", "expected_on": None, "grand_total": "0"}],
            "po_lines": [{"po_id": 7, "sku": "FOLDER-LTR", "quantity": 400}],
        }
        plan = service_for(context, tables).plan_orders()
        self.assertLessEqual(Decimal(plan["planned_total"]), Decimal("200.00"))
        self.assertTrue(plan["orders"])
        quantity = plan["orders"][0]["lines"][0]["quantity"]
        self.assertLessEqual(quantity + 400, 1000)
        self.assertEqual(quantity % 10, 0)

    def test_create_purchase_order_uses_only_narrow_rpc(self) -> None:
        client = FakeClient(make_context(scenario="budget"))
        service = InventoryService(client)
        service.create_purchase_order("desk", [{"sku": "PEN-BLU", "quantity": 10}], "unit-key")
        self.assertEqual(client.calls[-1][0], "inventory_create_draft")
        self.assertEqual(client.calls[-1][1]["p_idempotency_key"], "unit-key")
        self.assertNotIn("sql", client.calls[-1][1])

    def test_send_log_and_receive_due_use_only_stage1_rpcs(self) -> None:
        client = FakeClient(make_context(scenario="budget"))
        service = InventoryService(client)
        service.send_purchase_order(8)
        service.cancel_purchase_order(8)
        service.log_decision("plan", "reorder before deadline", 8)
        service.receive_due()
        self.assertEqual([name for name, _ in client.calls], [
            "inventory_send_order", "inventory_cancel_order", "inventory_record_decision", "inventory_receive_due_orders",
        ])
        self.assertEqual(client.calls[0][1], {"p_po_id": 8})
        self.assertEqual(client.calls[1][1], {"p_po_id": 8})
        self.assertEqual(client.calls[2][1]["p_related_po_id"], 8)

    def test_cancellation_wrapper_validates_positive_id_and_uses_narrow_rpc(self) -> None:
        client = FakeClient(make_context(scenario="budget"))
        service = InventoryService(client)
        with self.assertRaisesRegex(ValueError, "po_id must be a positive integer"):
            service.cancel_purchase_order(0)
        self.assertEqual(client.calls, [])
        service.cancel_purchase_order(11)
        self.assertEqual(client.calls, [("inventory_cancel_order", {"p_po_id": 11})])

    def test_mutation_errors_report_uncertain_outcomes_without_leaking_details(self) -> None:
        client = FakeClient(make_context(scenario="budget"))
        client.fail_rpc.update({"inventory_create_draft", "inventory_send_order", "inventory_cancel_order", "inventory_record_decision"})
        service = InventoryService(client)
        cases = (
            (lambda: service.create_purchase_order("desk", [{"sku": "PEN-BLU", "quantity": 1}], "retry-key"), "same idempotency_key"),
            (lambda: service.send_purchase_order(10), "same po_id"),
            (lambda: service.cancel_purchase_order(10), "same po_id"),
            (lambda: service.log_decision("plan", "because"), "outcome may be uncertain"),
        )
        for action, expected in cases:
            with self.subTest(expected=expected), self.assertRaises(InventoryServiceError) as raised:
                action()
            self.assertIn(expected, str(raised.exception))
            self.assertNotIn("fake credential", str(raised.exception))
            if "purchase-order" in str(raised.exception).lower():
                self.assertTrue(raised.exception.outcome_uncertain)

    def test_postgrest_database_rejection_is_not_reported_as_uncertain(self) -> None:
        from postgrest.exceptions import APIError

        client = FakeClient(make_context(scenario="disruption"))
        client.rpc_errors["inventory_create_draft"] = APIError({
            "code": "P0001",
            "message": "invalid SKU, supplier, scenario, MOQ, or pack quantity",
        })
        service = InventoryService(client)
        with self.assertRaises(InventoryServiceError) as raised:
            service.create_purchase_order("north", [{"sku": "PAP-A4", "quantity": 360}], "disruption:north")
        self.assertFalse(raised.exception.outcome_uncertain)
        self.assertIn("code P0001", str(raised.exception))
        self.assertIn("invalid SKU, supplier, scenario, MOQ, or pack quantity", str(raised.exception))
        self.assertNotIn("Authorization", str(raised.exception))


if __name__ == "__main__":
    unittest.main()
