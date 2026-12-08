from __future__ import annotations

import ast
import builtins
import contextlib
import io
import json
import subprocess
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch

from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import InMemorySaver
from inventory_agent.stage3_checkpoint import (
    LEGACY_CHECKPOINT_ROLE,
    V2_CHECKPOINT_ROLE,
    validate_checkpoint_uri,
)


PG_URI_PREFIX = "postgresql" + "://"
ROOT = Path(__file__).resolve().parents[1]
NOTEBOOK = ROOT / "notebooks" / "stage3_inventory_agent.ipynb"


class FakeQueryResult:
    def __init__(self, rows):
        self.rows = rows

    def fetchone(self):
        return self.rows[0] if self.rows else None

    def fetchall(self):
        return self.rows


class FakeCheckpointConnection:
    def execute(self, query, params=None):
        sql = " ".join(query.lower().split())
        if "select current_schema()" in sql:
            return FakeQueryResult([("inventory_checkpoints",)])
        if "from pg_roles r" in sql:
            # This test executes the immutable previously submitted notebook,
            # whose internal validator predates the extension role contract.
            return FakeQueryResult([("checkpoint_writer", False, False, False)])
        if "from pg_class c join pg_namespace" in sql:
            return FakeQueryResult([
                ("checkpoint_migrations", True),
                ("checkpoints", True),
                ("checkpoint_blobs", True),
                ("checkpoint_writes", True),
            ])
        if "has_table_privilege" in sql:
            return FakeQueryResult([(True,) * 10])
        if "from pg_policies" in sql:
            return FakeQueryResult([
                ("checkpoint_migrations", ["checkpoint_writer"], "SELECT"),
                ("checkpoints", ["checkpoint_writer"], "SELECT"),
                ("checkpoints", ["checkpoint_writer"], "INSERT"),
                ("checkpoints", ["checkpoint_writer"], "UPDATE"),
                ("checkpoint_blobs", ["checkpoint_writer"], "SELECT"),
                ("checkpoint_blobs", ["checkpoint_writer"], "INSERT"),
                ("checkpoint_blobs", ["checkpoint_writer"], "UPDATE"),
                ("checkpoint_writes", ["checkpoint_writer"], "SELECT"),
                ("checkpoint_writes", ["checkpoint_writer"], "INSERT"),
                ("checkpoint_writes", ["checkpoint_writer"], "UPDATE"),
            ])
        if "from checkpoint_migrations" in sql:
            return FakeQueryResult([(v,) for v in range(10)])
        raise AssertionError("Unexpected checkpoint validation query")


class FakeCheckpointPool:
    instances = []

    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.opened = False
        self.closed = False
        type(self).instances.append(self)

    def open(self, *, wait, timeout):
        self.opened = wait and timeout == 15

    def connection(self, *, timeout):
        self.connection_timeout = timeout

        class Context:
            def __enter__(_self):
                return FakeCheckpointConnection()

            def __exit__(_self, *_args):
                return False

        return Context()

    def close(self):
        self.closed = True


class FakeSaver:
    MIGRATIONS = ["fake"] * 10

    def __init__(self, pool):
        self.pool = pool


class FakeService:
    def __init__(self):
        self.created = []
        self.cancelled = []
        self.plan_result = {"orders": [], "budget_feasible": True}

    def list_inventory(self):
        return {"scenario": "budget", "products": []}

    def get_sales_history(self, sku, exclude_sales_ids=()):
        return {"sku": sku, "sales": []}

    def get_supplier_options(self, sku=None):
        return []

    def get_supplier_messages(self):
        return []

    def estimate_demand(self, sku, exclude_sales_ids=()):
        return {"sku": sku, "daily_average": "0"}

    def calculate_eoq(self, sku, supplier_id=None):
        return {"sku": sku, "eoq_feasible_quantity": 0}

    def reorder_point(self, sku, supplier_id=None):
        return {"sku": sku, "reorder_point": "0"}

    def predict_stockout(self, sku):
        return {"sku": sku, "stockout_date": None}

    def order_total_cost(self, supplier_id, lines):
        return {"supplier_id": supplier_id, "grand_total": "0.00", "feasible": True}

    def plan_orders(self):
        return self.plan_result

    def create_purchase_order(self, supplier_id, lines, idempotency_key):
        normalized = [line.model_dump() if hasattr(line, "model_dump") else dict(line) for line in lines]
        self.created.append((supplier_id, normalized, idempotency_key))
        return {"po_id": 1}

    def send_purchase_order(self, po_id):
        return {"po_id": po_id, "status": "sent"}

    def cancel_purchase_order(self, po_id):
        self.cancelled.append(po_id)
        return {"po_id": po_id, "status": "cancelled"}

    def log_decision(self, decision_type, rationale, related_po_id=None):
        return 1


class ScriptedToolModel:
    def __init__(self, responses):
        self.responses = list(responses)
        self.seen_messages = []

    def bind_tools(self, tools, **kwargs):
        self.tools = tools
        self.bind_kwargs = kwargs
        return self

    def invoke(self, messages):
        self.seen_messages.append(messages)
        return self.responses.pop(0)


class Stage3NotebookTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        notebook = json.loads(NOTEBOOK.read_text(encoding="utf-8"))
        cls.cells = notebook["cells"]
        cls.code_cells = ["".join(c["source"]) for c in cls.cells if c["cell_type"] == "code"]

    def test_notebook_structure_syntax_and_cleared_outputs(self):
        notebook = json.loads(NOTEBOOK.read_text(encoding="utf-8"))
        self.assertEqual(notebook["nbformat"], 4)
        self.assertTrue(notebook["cells"])
        for index, cell in enumerate(notebook["cells"]):
            if cell["cell_type"] != "code":
                continue
            self.assertEqual(cell["outputs"], [], f"cell {index} must have cleared outputs")
            self.assertIsNone(cell["execution_count"], f"cell {index} must have no execution count")
            source = "".join(cell["source"])
            if source.startswith("%pip "):
                continue
            ast.parse(source, filename=f"notebook-cell-{index}")
        runtime = "\n".join(self.code_cells)
        self.assertNotIn("from inventory_agent", runtime)
        self.assertNotIn("import inventory_agent", runtime)
        self.assertIn("langchain-openai==1.8.5", runtime)
        self.assertIn("PostgresSaver.setup()", "\n".join("".join(c["source"]) for c in notebook["cells"] if c["cell_type"] == "markdown"))

    def test_session_id_is_generated_uniquely_and_restart_instructions_preserve_it(self):
        session_cell = next(
            "".join(cell["source"])
            for cell in self.cells
            if cell["cell_type"] == "code" and "THREAD_ID = new_thread_id(SCENARIO)" in "".join(cell["source"])
        )
        self.assertIn("After a runtime restart, replace this expression with the saved ID", session_cell)
        session_markdown = next(
            "".join(cell["source"])
            for cell in self.cells
            if cell["cell_type"] == "markdown" and "first time you run it" in "".join(cell["source"])
        )
        self.assertIn("After a runtime restart, replace the generator expression with that exact saved ID", session_markdown)

    def test_checkpoint_resume_followup_is_analysis_only(self):
        followup = next(
            "".join(cell["source"])
            for cell in self.cells
            if cell["cell_type"] == "code" and "FOLLOWUP_RESULT = run_agent_request" in "".join(cell["source"])
        )
        self.assertIn("FOLLOWUP_ANALYSIS_ONLY = True", followup)

    def test_inline_graph_scripted_model_without_local_modules_and_same_thread_resume(self):
        inline_module = types.ModuleType("inline_stage3_notebook_test")
        sys.modules[inline_module.__name__] = inline_module
        namespace = inline_module.__dict__
        real_import = builtins.__import__

        def deny_project_import(name, *args, **kwargs):
            if name == "inventory_agent" or name.startswith("inventory_agent."):
                raise AssertionError("Notebook runtime tried to import a repository-local module")
            return real_import(name, *args, **kwargs)

        # Run the inlined source cells; deliberately skip installs and live-secret/bootstrap cells.
        source_cells = self.code_cells[1:]
        blocked = False
        with patch("builtins.__import__", side_effect=deny_project_import), contextlib.redirect_stdout(io.StringIO()):
            for source in source_cells:
                if source.startswith("%pip ") or "RUNTIME = initialize_colab_runtime()" in source:
                    continue
                if "def verify_checkpoint_reconnection" in source:
                    continue
                if "if CHECKPOINT_POOL is not None" in source:
                    continue
                # Notebook session cells reference live runtime variables; definitions and
                # scenario prompt cells are safe, while invocation cells are intentionally skipped.
                if "SCENARIO = ACTIVE_SCENARIO" in source or "PROMPT = SCENARIO_PROMPTS" in source or "OUTCOME = check_database_outcome" in source or "FOLLOWUP_TEXT =" in source or "RESET_TO_SCENARIO =" in source or "ADVANCE_DAYS =" in source or "RECEIVED_COUNT =" in source:
                    continue
                exec(compile(source, "<inline-notebook-cell>", "exec"), namespace)
            blocked = True

            first = AIMessage(
                content="I will read the current inventory.",
                tool_calls=[{"name": "list_inventory", "args": {}, "id": "call-inventory-1", "type": "tool_call"}],
            )
            final = AIMessage(content="Inventory read; no order changes were requested.")
            service = FakeService()
            saver = InMemorySaver()
            model = ScriptedToolModel([first, final])
            order_reads = []
            graph = namespace["build_inventory_graph"](
                service,
                model,
                saver,
                order_snapshot_provider=lambda: order_reads.append({"scenario": "budget", "orders": []}) or order_reads[-1],
            )
            with contextlib.redirect_stdout(io.StringIO()) as captured:
                result = namespace["run_agent_request"](graph, "Analyze inventory only.", "stage3-test-thread-001", analysis_only=True)
            output = captured.getvalue()
            self.assertIn("[assistant] I will read the current inventory.", output)
            self.assertIn("[tool call] list_inventory", output)
            self.assertIn("[tool result] list_inventory", output)
            self.assertGreaterEqual(len(order_reads), 2)
            report = namespace["check_run_acceptance"](result, analysis_only=True)
            self.assertEqual(report["analysis_only_order_rule"], "PASS")
            self.assertEqual(service.created, [])

            # Even a scripted model that ignores instructions cannot write in an
            # analysis-only turn: the graph node blocks the tool before ToolNode.
            service2 = FakeService()
            write_model = ScriptedToolModel([
                AIMessage(content="", tool_calls=[{
                    "name": "create_purchase_order",
                    "args": {"supplier_id": "north", "lines": [{"sku": "PAP-A4", "quantity": 2}], "idempotency_key": "budget:north"},
                    "id": "call-blocked-write",
                    "type": "tool_call",
                }]),
                AIMessage(content="Analysis completed without changing orders."),
            ])
            guarded_graph = namespace["build_inventory_graph"](
                service2, write_model, InMemorySaver(),
                order_snapshot_provider=lambda: {"scenario": "budget", "orders": []},
            )
            with contextlib.redirect_stdout(io.StringIO()) as guarded_output:
                guarded = namespace["run_agent_request"](
                    guarded_graph, "Please analyze inventory only.", "stage3-test-thread-guard", analysis_only=True
                )
            self.assertIn("[BLOCKED: analysis-only]", guarded_output.getvalue())
            self.assertEqual(service2.created, [])
            self.assertEqual(namespace["check_run_acceptance"](guarded, analysis_only=True)["analysis_only_order_rule"], "PASS")

            cancel_service = FakeService()
            cancel_model = ScriptedToolModel([
                AIMessage(content="", tool_calls=[{
                    "name": "cancel_purchase_order", "args": {"po_id": 42},
                    "id": "call-blocked-cancel", "type": "tool_call",
                }]),
                AIMessage(content="Analysis completed without cancelling the order."),
            ])
            cancel_graph = namespace["build_inventory_graph"](
                cancel_service, cancel_model, InMemorySaver(),
                order_snapshot_provider=lambda: {"scenario": "disruption", "orders": [{"po_id": 42, "status": "sent"}]},
            )
            with contextlib.redirect_stdout(io.StringIO()) as cancel_output:
                namespace["run_agent_request"](
                    cancel_graph, "Analyze only.", "stage3-test-thread-cancel", analysis_only=True
                )
            self.assertIn("[BLOCKED: analysis-only]", cancel_output.getvalue())
            self.assertEqual(cancel_service.cancelled, [])

            # The graph also rejects a new, model-invented idempotency key on a
            # replenishment request; database budget/cap rules remain authoritative.
            service3 = FakeService()
            key_model = ScriptedToolModel([
                AIMessage(content="", tool_calls=[{
                    "name": "create_purchase_order",
                    "args": {"supplier_id": "north", "lines": [{"sku": "PAP-A4", "quantity": 2}], "idempotency_key": "invented-retry-key"},
                    "id": "call-wrong-key",
                    "type": "tool_call",
                }]),
                AIMessage(content="I could not create an order with a non-stable key."),
            ])
            key_graph = namespace["build_inventory_graph"](
                service3, key_model, InMemorySaver(),
                order_snapshot_provider=lambda: {"scenario": "budget", "orders": []},
            )
            with contextlib.redirect_stdout(io.StringIO()) as key_output:
                namespace["run_agent_request"](key_graph, "Please replenish the urgent stock.", "stage3-test-thread-key")
            self.assertIn("[BLOCKED: idempotency]", key_output.getvalue())
            self.assertEqual(service3.created, [])

            # A model cannot bypass the deterministic disruption plan by choosing
            # North or inventing an oversized quantity. The planned West basket is
            # still allowed through the narrow create tool.
            service4 = FakeService()
            service4.plan_result = {"orders": [{
                "supplier_id": "west",
                "lines": [{"sku": "PAP-A4", "quantity": 229, "lead_days": 3}],
                "feasible": True,
            }]}
            wrong_supplier_model = ScriptedToolModel([
                AIMessage(content="", tool_calls=[{
                    "name": "create_purchase_order",
                    "args": {"supplier_id": "north", "lines": [{"sku": "PAP-A4", "quantity": 360}], "idempotency_key": "disruption:north"},
                    "id": "call-unplanned-north",
                    "type": "tool_call",
                }]),
                AIMessage(content="I will use the current deterministic plan."),
            ])
            disruption_graph = namespace["build_inventory_graph"](
                service4, wrong_supplier_model, InMemorySaver(),
                order_snapshot_provider=lambda: {"scenario": "disruption", "orders": [], "lines": []},
            )
            with contextlib.redirect_stdout(io.StringIO()) as plan_output:
                namespace["run_agent_request"](
                    disruption_graph, "Replenish PAP-A4 before the deadline.", "stage3-test-thread-plan"
                )
            self.assertIn("[BLOCKED: deterministic plan]", plan_output.getvalue())
            self.assertEqual(service4.created, [])

            service5 = FakeService()
            service5.plan_result = service4.plan_result
            correct_supplier_model = ScriptedToolModel([
                AIMessage(content="", tool_calls=[{
                    "name": "create_purchase_order",
                    "args": {"supplier_id": "west", "lines": [{"sku": "PAP-A4", "quantity": 229}], "idempotency_key": "disruption:west"},
                    "id": "call-planned-west",
                    "type": "tool_call",
                }]),
                AIMessage(content="West matches the current plan."),
            ])
            correct_graph = namespace["build_inventory_graph"](
                service5, correct_supplier_model, InMemorySaver(),
                order_snapshot_provider=lambda: {"scenario": "disruption", "orders": [], "lines": []},
            )
            namespace["run_agent_request"](
                correct_graph, "Replenish PAP-A4 before the deadline.", "stage3-test-thread-west"
            )
            self.assertEqual(service5.created, [("west", [{"sku": "PAP-A4", "quantity": 229}], "disruption:west")])

            # A fresh graph instance using the same saver and explicit thread ID resumes.
            followup_model = ScriptedToolModel([AIMessage(content="Resumed prior conversation.")])
            resumed_graph = namespace["build_inventory_graph"](
                service,
                followup_model,
                saver,
                order_snapshot_provider=lambda: {"scenario": "budget", "orders": []},
            )
            resumed = namespace["run_agent_request"](resumed_graph, "Continue.", "stage3-test-thread-001")
            self.assertGreaterEqual(len(resumed["messages"]), len(result["messages"]) + 2)
            self.assertIn("Resumed prior conversation.", resumed["messages"][-1].content)
        self.assertTrue(blocked)

    def test_checkpoint_uri_and_mocked_pool_reopen(self):
        inline_module = types.ModuleType("inline_checkpoint_test")
        sys.modules[inline_module.__name__] = inline_module
        namespace = inline_module.__dict__
        for source in self.code_cells:
            if "%pip " in source or "RUNTIME = initialize_colab_runtime()" in source:
                continue
            if "def verify_checkpoint_reconnection" in source:
                continue
            if "SCENARIO = ACTIVE_SCENARIO" in source or "PROMPT = SCENARIO_PROMPTS" in source or "OUTCOME = check_database_outcome" in source or "FOLLOWUP_TEXT =" in source or "RESET_TO_SCENARIO =" in source or "ADVANCE_DAYS =" in source or "RECEIVED_COUNT =" in source or "if CHECKPOINT_POOL is not None" in source:
                continue
            try:
                exec(compile(source, "<inline-checkpoint-cell>", "exec"), namespace)
            except ImportError:
                # Skip the optional OpenAI runtime or Colab bindings if encountered.
                continue
        namespace["FakeCheckpointPool"] = FakeCheckpointPool
        namespace["FakeSaver"] = FakeSaver
        uri = f"{PG_URI_PREFIX}{LEGACY_CHECKPOINT_ROLE}.wdzedqbsglllnzigsvie@aws-0-us-east-1.pooler.supabase.com:5432/postgres?sslmode=require"
        FakeCheckpointPool.instances.clear()
        first_pool, first_saver = namespace["open_checkpoint_store"](
            uri, pool_factory=FakeCheckpointPool, saver_type=FakeSaver
        )
        second_pool, second_saver = namespace["open_checkpoint_store"](
            uri, pool_factory=FakeCheckpointPool, saver_type=FakeSaver
        )
        self.assertIs(first_saver.pool, first_pool)
        self.assertIs(second_saver.pool, second_pool)
        self.assertTrue(first_pool.opened and second_pool.opened)
        self.assertIn("search_path=inventory_checkpoints,public", first_pool.kwargs["kwargs"]["options"])
        self.assertFalse(first_pool.closed)
        self.assertFalse(second_pool.closed)
        first_pool.close()
        second_pool.close()

        extension_ref = "abcdefghijklmnopqrst"
        extension_uri = (
            f"{PG_URI_PREFIX}{LEGACY_CHECKPOINT_ROLE}.abcdefghijklmnopqrst@"
            "aws-0-us-east-1.pooler.supabase.com:5432/postgres?sslmode=require"
        )
        validate_checkpoint_uri(extension_uri, extension_ref)
        v2_extension_uri = extension_uri.replace(LEGACY_CHECKPOINT_ROLE, V2_CHECKPOINT_ROLE)
        validate_checkpoint_uri(v2_extension_uri, extension_ref, V2_CHECKPOINT_ROLE)
        with self.assertRaisesRegex(ValueError, "approved dedicated writer"):
            validate_checkpoint_uri(extension_uri, extension_ref, "postgres")
        with self.assertRaisesRegex(ValueError, "expected role and project"):
            validate_checkpoint_uri(extension_uri, "uvwxyzabcdefghijklmn")

    def test_notebook_builder_is_current(self):
        result = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "build_stage3_notebook.py"), "--check"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_extension_notebook_is_separate_private_and_self_contained_for_gradio(self):
        extension_path = ROOT / "notebooks" / "stage3_inventory_agent_extension.ipynb"
        extension = json.loads(extension_path.read_text(encoding="utf-8"))
        code = "\n".join("".join(cell.get("source", [])) for cell in extension["cells"] if cell["cell_type"] == "code")
        markdown = "\n".join("".join(cell.get("source", [])) for cell in extension["cells"] if cell["cell_type"] == "markdown")
        self.assertIn("SUPABASE_PROJECT_REF", markdown)
        self.assertIn("SUPABASE_CHECKPOINT_DB_URI_V2", markdown)
        self.assertIn("failure does not fall back to the old role or admin", markdown)
        self.assertIn("uaipjupgerdppzwhlgjo", code)
        self.assertIn("SUPABASE_EXPECTED_PROJECT_REF", code)
        self.assertIn("EXTENSION_MESSAGE_SEED = 0", code)
        self.assertIn("RUNTIME['supplier_message_seed'] = EXTENSION_MESSAGE_SEED", code)
        self.assertIn("files.upload()", code)
        self.assertIn("from inventory_agent.gradio_app import create_app", code)
        self.assertIn("share=False", code)
        self.assertIn("expected_project_ref=RUNTIME['secrets']['SUPABASE_PROJECT_REF']", code)
        self.assertIn("expected_role=RUNTIME['checkpoint_role']", code)
        self.assertIn("# os.environ['INVENTORY_CHECKPOINT_DEBUG_ADMIN_FALLBACK'] = '1'", code)
        self.assertTrue(all(not cell.get("outputs") for cell in extension["cells"] if cell["cell_type"] == "code"))
        self.assertTrue(NOTEBOOK.exists(), "the previously submitted notebook remains present")


if __name__ == "__main__":
    unittest.main()
