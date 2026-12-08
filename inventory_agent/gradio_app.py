"""Human-facing Gradio interface for the existing Stage 3 inventory graph."""

from __future__ import annotations

import os
from decimal import Decimal
from typing import Any, Mapping
from uuid import UUID, uuid4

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
        "unmet_demand": context.get("unmet_demand", []),
    }


def _session(session: Any, scenario: str) -> dict[str, Any]:
    if isinstance(session, dict) and session.get("scenario") in {
        "disruption", "anomaly", "consolidation", "budget", "injection"
    }:
        try:
            make_thread_config(session.get("thread_id", ""))
            active = {"scenario": session["scenario"], "thread_id": session["thread_id"]}
            pending = session.get("pending_clock")
            if (isinstance(pending, dict) and isinstance(pending.get("days"), int)
                    and not isinstance(pending.get("days"), bool) and 1 <= pending["days"] <= 30):
                try:
                    active["pending_clock"] = {
                        "request_id": str(UUID(pending.get("request_id", ""))),
                        "days": pending["days"],
                    }
                except (ValueError, TypeError, AttributeError):
                    pass
            return active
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
                # Gradio 6 uses the messages representation by default and
                # removed the legacy ``type`` constructor argument.
                chat = gr.Chatbot(label="Conversation", height=480)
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

        def prepare_clock_request(days: Any, confirmed: bool, browser_session: Any) -> tuple[Any, str]:
            """Persist the request key in BrowserState before the database write begins."""
            if not confirmed:
                return browser_session, "Select the confirmation checkbox before advancing the clock."
            if isinstance(days, bool) or not isinstance(days, (int, float)) or not float(days).is_integer():
                return browser_session, "Clock advancement must be a whole number of days."
            days = int(days)
            if not 1 <= days <= 30:
                return browser_session, "Clock advancement must be between 1 and 30 days."
            active = _session(browser_session, scenario)
            seed = int(active_runtime.get("supplier_message_seed", 2026))
            pending = active.get("pending_clock")
            if pending and (pending["days"] != days or pending.get("seed", seed) != seed):
                return active, "A previous clock request is unresolved; retry it with the same day count and supplier-message seed."
            if not pending:
                active["pending_clock"] = {"request_id": str(uuid4()), "days": days, "seed": seed}
            return active, "Clock request saved; advancing the simulated date…"

        def advance_clock(
            days: Any, confirmed: bool, browser_session: Any
        ) -> tuple[Any, str, Any, str, bool]:
            if not confirmed:
                return browser_session, gr.skip(), gr.skip(), "Select the confirmation checkbox before advancing the clock.", False
            try:
                if isinstance(days, bool) or not isinstance(days, (int, float)) or not float(days).is_integer():
                    raise ValueError("days must be a whole number")
                days = int(days)
                if not 1 <= days <= 30:
                    raise ValueError("days must be between 1 and 30")
                active = _session(browser_session, scenario)
                pending = active.get("pending_clock")
                if not pending:
                    return active, gr.skip(), gr.skip(), "No persisted clock request key; click advance to prepare one.", False
                if pending and pending["days"] != days:
                    return active, *_dashboard(active_runtime), "A previous clock request is unresolved; retry it with the same day count.", False
                new_date = advance_scenario_clock(
                    days,
                    service,
                    idempotency_key=active["pending_clock"]["request_id"],
                    message_seed=int(pending.get("seed", active_runtime.get("supplier_message_seed", 2026))),
                    admin_dsn_provider=_runtime_admin_secret,
                )
                summary, database_state = _dashboard(active_runtime)
                active.pop("pending_clock", None)
                return active, summary, database_state, f"Simulated date advanced to {new_date}.", False
            except Exception:
                return locals().get("active", browser_session), "Refresh database state after this error.", {}, "Clock advancement failed; retry with the same day count to replay the stable request safely.", False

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
            prepare_clock_request,
            inputs=[advance_days, advance_confirm, session_state],
            outputs=[session_state, control_status],
        ).then(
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
