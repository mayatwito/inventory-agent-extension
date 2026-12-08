from pathlib import Path
from types import SimpleNamespace

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from inventory_agent.gradio_app import _checkpoint_history, _session


class _Graph:
    def get_state(self, config):
        assert config["configurable"]["thread_id"] == "thread-id-123456"
        return SimpleNamespace(values={"messages": [
            HumanMessage(content="Hi"),
            AIMessage(content="", tool_calls=[{"name": "list_inventory", "args": {}, "id": "call-1"}]),
            ToolMessage(content="tool output", name="list_inventory", tool_call_id="call-1"),
            AIMessage(content="Hello from the checkpoint."),
        ]})


def test_browser_session_keeps_existing_thread_and_reloads_saved_chat():
    session = {"scenario": "disruption", "thread_id": "thread-id-123456"}
    assert _session(session, "disruption") == session
    assert _checkpoint_history(_Graph(), session["thread_id"]) == [
        {"role": "user", "content": "Hi"},
        {"role": "assistant", "content": "Hello from the checkpoint."},
    ]


def test_reset_scenario_session_can_survive_page_reload():
    session = {"scenario": "anomaly", "thread_id": "thread-id-123456"}
    assert _session(session, "disruption") == session


def test_gradio_interface_uses_browser_state_and_human_only_controls():
    source = (Path(__file__).parents[1] / "inventory_agent" / "gradio_app.py").read_text()
    assert "gr.BrowserState" in source
    assert "gr.Chatbot" in source
    assert "run_agent_request(graph, text, active[\"thread_id\"])" in source
    assert "service.reset_scenario(name)" in source
    assert "advance_scenario_clock(" in source
    assert "def prepare_clock_request" in source
    assert "pending_clock" in source
    assert "idempotency_key=active[\"pending_clock\"][\"request_id\"]" in source
    assert '"seed": seed' in source
    assert 'pending.get("seed", active_runtime.get("supplier_message_seed", 2026))' in source
    assert ").then(\n            advance_clock" in source
    assert "build_model_tools" not in source


def test_gradio_6_chatbot_configuration_uses_supported_constructor():
    import gradio as gr

    assert int(gr.__version__.split(".", 1)[0]) >= 6
    source = (Path(__file__).parents[1] / "inventory_agent" / "gradio_app.py").read_text()
    assert "gr.Chatbot(label=\"Conversation\", height=480)" in source
    chatbot = gr.Chatbot(label="Conversation", height=480)
    assert isinstance(chatbot, gr.Chatbot)


