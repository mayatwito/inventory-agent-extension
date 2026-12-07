"""Human-facing Gradio interface for the existing Stage 3 inventory graph."""

from __future__ import annotations

import os
from decimal import Decimal
from typing import Any, Mapping

import certifi

os.environ.setdefault("SSL_CERT_FILE", certifi.where())

from .stage3_agent import _as_display_text, make_thread_config, read_existing_orders, run_agent_request
from .stage3_colab import _runtime_admin_secret, initialize_environment_runtime
from .stage3_notebook_controls import advance_scenario_clock, new_thread_id


def _checkpoint_history(graph: Any, thread_id: str) -> list[dict[str, str]]:
    """Rebuild visible chat from the persisted graph checkpoint."""
    try:
        snapshot = graph.get_state(make_thread_config(thread_id))
        messages = (snapshot.values or {}).get("messages", [])
    except Exception:
        return []
    history: list[dict[str, str]] = []
    for message in messages:
        kind = getattr(message, "type", "")
        if kind == "human":
            history.append({"role": "user", "content": _as_display_text(message.content)})
        elif kind == "ai" and not getattr(message, "tool_calls", None) and message.content:
            history.append({"role": "assistant", "content": _as_display_text(message.content)})
    return history


def _dashboard(runtime: Mapping[str, Any]) -> tuple[str, dict[str, Any]]:
    service = runtime["service"]
    client = runtime["supabase_client"]
    inventory = service.list_inventory()
    context = service._context()
    snapshot = read_existing_orders(client, service)
    _, committed = service._reserved(context)
    budget = Decimal(str(context.get("budget", "0")))
    remaining = max(Decimal("0"), budget - committed)
    summary = (
        f"**Scenario:** {snapshot['scenario']}  \n"
        f"**Simulated date:** {inventory.get('simulated_date', 'unknown')}  \n"
        f"**Remaining budget:** ${remaining:,.2f} USD"
    )
    return summary, {
        "orders": snapshot["orders"],
        "order_lines": snapshot["lines"],
        "inventory": inventory.get("products", []),
    }


def _session(session: Any, scenario: str) -> dict[str, str]:
    if isinstance(session, dict) and session.get("scenario") in {
        "disruption", "anomaly", "consolidation", "budget", "injection"
    }:
        try:
            make_thread_config(session.get("thread_id", ""))
            return {"scenario": session["scenario"], "thread_id": session["thread_id"]}
        except (ValueError, TypeError):
            pass
    return {"scenario": scenario, "thread_id": new_thread_id(scenario)}


def create_app(runtime: Mapping[str, Any] | None = None) -> Any:
    """Create the UI around an injected live runtime (or initialize server secrets)."""
    import gradio as gr

    active_runtime = dict(runtime) if runtime is not None else initialize_environment_runtime()
    scenario = str(active_runtime["active_scenario"])
    graph = active_runtime["graph"]
    service = active_runtime["service"]

    with gr.Blocks(title="Inventory Agent", analytics_enabled=False) as app:
        gr.Markdown("# Inventory Agent\nUses the existing LangGraph workflow and simulated inventory database.")
        session_state = gr.BrowserState(default_value=None, storage_key="inventory-agent-stage3-session-v1")
        with gr.Row():
            with gr.Column(scale=2):
                chat = gr.Chatbot(label="Conversation", type="messages", height=480)
                prompt = gr.Textbox(label="Message", placeholder="Ask about inventory or simulated replenishment…")
                send = gr.Button("Send", variant="primary")
            with gr.Column(scale=1):
                dashboard = gr.Markdown()
                orders = gr.JSON(label="Current orders and inventory")
                refresh = gr.Button("Refresh database state")

        gr.Markdown("## Facilitator controls\nThese actions are human-only and are not exposed to the model.")
        with gr.Row():
            reset_choice = gr.Dropdown(
                choices=["disruption", "anomaly", "consolidation", "budget", "injection"],
                value=scenario,
                label="Scenario to reset",
            )
            reset_confirm = gr.Checkbox(label="I confirm replacing the active demo run")
            reset_button = gr.Button("Reset scenario", variant="stop")
        with gr.Row():
            advance_days = gr.Number(value=1, precision=0, minimum=1, maximum=30, label="Advance clock by days")
            advance_confirm = gr.Checkbox(label="I confirm advancing the simulated clock")
            advance_button = gr.Button("Advance clock")
        control_status = gr.Markdown()

        def load_page(browser_session: Any) -> tuple[Any, list[dict[str, str]], str, Any]:
            active = _session(browser_session, scenario)
            history = _checkpoint_history(graph, active["thread_id"])
            summary, database_state = _dashboard(active_runtime)
            return active, history, summary, database_state

        def send_message(text: str, browser_session: Any) -> tuple[Any, list[dict[str, str]], str, Any, str]:
            active = _session(browser_session, scenario)
            if not isinstance(text, str) or not text.strip():
                summary, database_state = _dashboard(active_runtime)
                return active, _checkpoint_history(graph, active["thread_id"]), summary, database_state, "Enter a message first."
            try:
                run_agent_request(graph, text, active["thread_id"])
                history = _checkpoint_history(graph, active["thread_id"])
                summary, database_state = _dashboard(active_runtime)
                return active, history, summary, database_state, ""
            except Exception:
                summary, database_state = _dashboard(active_runtime)
                return active, _checkpoint_history(graph, active["thread_id"]), summary, database_state, "The request failed. Check the server log; credential and database details are omitted."

        def refresh_state(browser_session: Any) -> tuple[Any, str, Any]:
            active = _session(browser_session, scenario)
            summary, database_state = _dashboard(active_runtime)
            return active, summary, database_state

        def reset_run(
            name: str, confirmed: bool, browser_session: Any
        ) -> tuple[Any, list[dict[str, str]], str, Any, str, bool]:
            if not confirmed:
                summary, database_state = _dashboard(active_runtime)
                return browser_session, [], summary, database_state, "Select the confirmation checkbox before resetting.", False
            try:
                run_id = service.reset_scenario(name)
                active = {"scenario": name, "thread_id": new_thread_id(name)}
                summary, database_state = _dashboard(active_runtime)
                return active, [], summary, database_state, f"Scenario reset completed; a new conversation was started for run {run_id}.", False
            except Exception:
                summary, database_state = _dashboard(active_runtime)
                return browser_session, [], summary, database_state, "Scenario reset failed; database details are omitted.", False

        def advance_clock(
            days: Any, confirmed: bool, browser_session: Any
        ) -> tuple[Any, str, Any, str, bool]:
            if not confirmed:
                summary, database_state = _dashboard(active_runtime)
                return browser_session, summary, database_state, "Select the confirmation checkbox before advancing the clock.", False
            try:
                if isinstance(days, bool) or not isinstance(days, (int, float)) or not float(days).is_integer():
                    raise ValueError("days must be a whole number")
                new_date = advance_scenario_clock(
                    int(days), service, admin_dsn_provider=_runtime_admin_secret
                )
                summary, database_state = _dashboard(active_runtime)
                return _session(browser_session, scenario), summary, database_state, f"Simulated date advanced to {new_date}.", False
            except Exception:
                summary, database_state = _dashboard(active_runtime)
                return browser_session, summary, database_state, "Clock advancement failed; database details are omitted.", False

        app.load(load_page, inputs=session_state, outputs=[session_state, chat, dashboard, orders])
        send.click(send_message, inputs=[prompt, session_state], outputs=[session_state, chat, dashboard, orders, control_status])
        prompt.submit(send_message, inputs=[prompt, session_state], outputs=[session_state, chat, dashboard, orders, control_status])
        refresh.click(refresh_state, inputs=session_state, outputs=[session_state, dashboard, orders])
        reset_button.click(
            reset_run,
            inputs=[reset_choice, reset_confirm, session_state],
            outputs=[session_state, chat, dashboard, orders, control_status, reset_confirm],
        )
        advance_button.click(
            advance_clock,
            inputs=[advance_days, advance_confirm, session_state],
            outputs=[session_state, dashboard, orders, control_status, advance_confirm],
        )
    return app


def main() -> None:
    app = create_app()
    app.launch(server_name=os.environ.get("GRADIO_SERVER_NAME", "127.0.0.1"), share=False)


if __name__ == "__main__":
    main()
