"""H6: current OpenAI models, retired-id mapping, temperature gating.

The live smoke test at the bottom is opt-in (RUN_LIVE_OPENAI=1) and costs a
few cents per configured model; it is skipped by default like the Ollama and
RUN_EVAL tests.
"""

import os
from pathlib import Path

import pytest

from src import llm_config
from src.llm_handler import LLMHandler

ROOT = Path(__file__).resolve().parent.parent
CURRENT = ["gpt-6.2-sol", "gpt-6.2-astra", "gpt-6.1-terra", "gpt-6-luna"]


class TestConfig:
    def test_openai_models_are_the_current_four(self):
        assert list(llm_config.get_models("openai")) == CURRENT

    def test_default_is_sol(self):
        assert llm_config.get_default_model("openai") == "gpt-6.2-sol"

    @pytest.mark.parametrize("model", CURRENT)
    def test_model_metadata(self, model):
        assert llm_config.get_context_window("openai", model) == 1050000
        assert llm_config.get_max_output("openai", model) == 128000
        assert llm_config.get_pricing("openai", model)

    @pytest.mark.parametrize("retired, current", [
        ("gpt-5.2", "gpt-6.2-sol"),
        ("gpt-5-mini", "gpt-6.1-terra"),
        ("gpt-5-nano", "gpt-6-luna"),
    ])
    def test_resolve_model_maps_retired_ids(self, retired, current):
        assert llm_config.resolve_model("openai", retired) == current

    @pytest.mark.parametrize("model", CURRENT + ["gpt-4o", None])
    def test_resolve_model_passes_other_ids_through(self, model):
        assert llm_config.resolve_model("openai", model) == model

    def test_resolve_model_ignores_providers_without_mapping(self):
        assert llm_config.resolve_model("ollama", "gpt-5-mini") == "gpt-5-mini"


class TestSupportsTemperature:
    @pytest.mark.parametrize("model", CURRENT)
    def test_configured_gpt6_models_reject_temperature(self, model):
        assert llm_config.supports_temperature("openai", model) is False

    @pytest.mark.parametrize("model, expected", [
        ("gpt-5-mini", False),
        ("gpt-6.9-future", False),
        ("gpt-4o", True),
    ])
    def test_unconfigured_ids_fall_back_to_name_rule(self, model, expected):
        assert llm_config.supports_temperature("openai", model) is expected

    def test_ollama_always_supports_temperature(self):
        assert llm_config.supports_temperature("ollama", "llama3.1") is True


class _FakeCompletions:
    def __init__(self):
        self.sent = []

    def create(self, **params):
        self.sent.append(params)
        message = type("M", (), {"content": '{"chat_response": "ok"}'})()
        return type("R", (), {"choices": [type("C", (), {"message": message})()]})()


def _card_handler(model):
    handler = LLMHandler(provider="openai", api_key="test-key", model=model)
    fake = _FakeCompletions()
    handler.client = type("Client", (), {"chat": type("Chat", (), {"completions": fake})()})()
    return handler, fake


class TestCardUITemperature:
    @pytest.mark.parametrize("method", ["_call_openai", "_call_openai_chat"])
    def test_gpt6_omits_temperature(self, method):
        handler, fake = _card_handler("gpt-6.2-sol")
        getattr(handler, method)("prompt")
        assert "temperature" not in fake.sent[0]
        assert fake.sent[0]["response_format"] == {"type": "json_object"}

    @pytest.mark.parametrize("method", ["_call_openai", "_call_openai_chat"])
    def test_supporting_model_sends_temperature(self, method):
        handler, fake = _card_handler("gpt-4o")
        getattr(handler, method)("prompt")
        assert fake.sent[0]["temperature"] == handler.temperature

    def test_handler_maps_retired_model(self):
        assert LLMHandler(provider="openai", api_key="test-key", model="gpt-5-nano").model == "gpt-6-luna"


class TestUIFallbacks:
    @pytest.mark.parametrize("path", [
        "static/js/workspace.js", "templates/partials/card.html", "templates/base.html",
    ])
    def test_no_retired_model_literals(self, path):
        text = (ROOT / path).read_text(encoding="utf-8")
        assert "gpt-5" not in text
        assert "gpt-6.2-sol" in text


@pytest.mark.skipif(os.environ.get("RUN_LIVE_OPENAI") != "1",
                    reason="opt-in live OpenAI smoke test (set RUN_LIVE_OPENAI=1)")
@pytest.mark.parametrize("model", CURRENT)
def test_live_tool_round_trip(model):
    from dotenv import load_dotenv

    from src.agent import list_tools
    from src.agent.llm_tools import AgentLLMClient
    from src.agent.messages import Message

    load_dotenv(ROOT / ".env")
    client = AgentLLMClient(provider="openai", api_key=os.environ["OPENAI_API_KEY"], model=model)
    tools = [s for s in list_tools() if s.name == "list_comments"]
    messages = [Message.system("Call list_comments once, then answer in one word."),
                Message.user("How many comments are open?")]
    first = client.complete(messages, tools)
    assert first.tool_calls and first.tool_calls[0].name == "list_comments"
    call = first.tool_calls[0]
    messages += [Message.assistant(first.text, first.tool_calls),
                 Message.tool(call.id, call.name, '{"comments": [], "count": 0}')]
    second = client.complete(messages, tools)
    assert second.text.strip()
