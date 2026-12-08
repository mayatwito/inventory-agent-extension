from langchain_core.messages import AIMessage, SystemMessage
from langgraph.checkpoint.memory import InMemorySaver

from inventory_agent.stage3_agent import (
    _text_requests_analysis_only,
    build_inventory_graph,
    run_agent_request,
)


class _Service:
    def __init__(self):
        self.cancelled = []

    def list_inventory(self): return {}
    def get_sales_history(self, sku, exclude_sales_ids=()): return {"sku": sku, "sales": []}
    def get_supplier_options(self, sku=None): return []
    def get_supplier_messages(self): return []
    def estimate_demand(self, sku, exclude_sales_ids=()): return {"sku": sku}
    def calculate_eoq(self, sku, supplier_id=None): return {"sku": sku}
    def reorder_point(self, sku, supplier_id=None): return {"sku": sku}
    def predict_stockout(self, sku): return {"sku": sku}
    def order_total_cost(self, supplier_id, lines): return {"supplier_id": supplier_id}
    def plan_orders(self): return {"orders": []}
    def create_purchase_order(self, supplier_id, lines, idempotency_key): raise AssertionError("not expected")
    def send_purchase_order(self, po_id): raise AssertionError("not expected")
    def cancel_purchase_order(self, po_id):
        self.cancelled.append(po_id)
        return {"po_id": po_id, "status": "cancelled"}
    def log_decision(self, decision_type, rationale, related_po_id=None): return 1


class _ScriptedModel:
    def __init__(self, responses):
        self.responses = list(responses)
        self.seen_messages = []

    def bind_tools(self, tools, **kwargs):
        self.tools = tools
        return self

    def invoke(self, messages):
        self.seen_messages.append(messages)
        return self.responses.pop(0)


def test_cancel_with_no_new_orders_is_not_classified_as_analysis_only():
    assert not _text_requests_analysis_only(
        "Please cancel purchase order #1; do not create or send any new orders."
    )
    assert _text_requests_analysis_only("Analysis only: should purchase order #1 be cancelled?")
    assert _text_requests_analysis_only("Do not create or send any orders; assess the plan only.")


def test_explicit_cancel_is_allowed_after_an_earlier_analysis_only_turn():
    service = _Service()
    cancel_call = AIMessage(content="", tool_calls=[{
        "name": "cancel_purchase_order",
        "args": {"po_id": 1},
        "id": "cancel-existing-po-1",
        "type": "tool_call",
    }])
    model = _ScriptedModel([
        AIMessage(content="Analysis complete; no action taken."),
        cancel_call,
        AIMessage(content="PO #1 was cancelled using the validated tool."),
    ])
    saver = InMemorySaver()
    graph = build_inventory_graph(
        service,
        model,
        saver,
        order_snapshot_provider=lambda: {
            "scenario": "disruption",
            "orders": [{"po_id": 1, "status": "sent"}],
        },
        emit=lambda _line: None,
    )
    thread_id = "stage3-turn-scope-test"

    run_agent_request(graph, "Analysis only: summarize the existing order.", thread_id, analysis_only=True)
    result = run_agent_request(
        graph,
        "Please cancel purchase order #1; do not create or send any new orders.",
        thread_id,
    )

    assert service.cancelled == [1]
    assert result["messages"][-1].content == "PO #1 was cancelled using the validated tool."
    assert any(
        isinstance(message, SystemMessage)
        and "Analysis-only applies only to the current user turn" in message.content
        for message in model.seen_messages[-2]
    )
