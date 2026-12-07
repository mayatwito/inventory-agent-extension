from __future__ import annotations

import unittest
from typing import Any

class ModelToolSchemaTests(unittest.TestCase):
    def test_model_tools_are_typed_and_exclude_privileged_controls(self) -> None:
        try:
            from langchain_core.tools import StructuredTool
            from inventory_agent.tools import build_model_tools
            from inventory_agent.schemas import CreateOrderInput, OrderLinesInput
            from pydantic import ValidationError
        except ImportError:
            self.skipTest("langchain-core and pydantic are not installed")

        class StubService:
            def __getattr__(self, name: str) -> Any:
                return lambda *args, **kwargs: {"tool": name}

        tools = build_model_tools(StubService())  # type: ignore[arg-type]
        expected = {
            "list_inventory", "get_sales_history", "get_supplier_options", "get_supplier_messages",
            "estimate_demand", "calculate_eoq", "reorder_point", "predict_stockout", "order_total_cost",
            "plan_orders", "create_purchase_order", "send_purchase_order", "cancel_purchase_order", "log_decision",
        }
        self.assertEqual({tool.name for tool in tools}, expected)
        self.assertTrue(all(isinstance(tool, StructuredTool) for tool in tools))
        self.assertNotIn("reset_scenario", expected)
        self.assertNotIn("receive_due", expected)
        forbidden = {"client_key", "supabase_key", "sql", "budget_override", "quantity_cap_override"}
        for tool in tools:
            fields = set(tool.args_schema.model_fields)
            self.assertFalse(fields & forbidden, (tool.name, fields & forbidden))
            self.assertTrue(tool.description)
            for field_name, field in tool.args_schema.model_fields.items():
                self.assertTrue(field.description, f"{tool.name}.{field_name} needs a useful field description")
        self.assertEqual(set(tools[0].args_schema.model_fields), set())
        with self.assertRaises(ValidationError):
            OrderLinesInput.model_validate({"supplier_id": "desk", "lines": [{"sku": "PEN-BLU", "quantity": "1"}]})
        with self.assertRaises(ValidationError):
            CreateOrderInput.model_validate({
                "supplier_id": "desk", "lines": [{"sku": "PEN-BLU", "quantity": 1}],
                "idempotency_key": "schema-check", "budget_override": 1,
            })


if __name__ == "__main__":
    unittest.main()
