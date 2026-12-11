"""Tests for the provider-neutral tool-calling client (Stage 1, Milestone 3).

No network: schema/message translation is tested on the static helpers, and
response normalization is tested with fake provider responses.
"""

import json

import pytest

from src.agent import list_tools
from src.agent.llm_tools import (
    _OPENAI_MAX_RETRIES,
    _OPENAI_TIMEOUT_SECONDS,
    _TRIM_KEEP_LAST_TOOL_RESULTS,
    _TRIM_STUB,
    AgentLLMClient,
    LLMToolResponse,
    trim_conversation,
)
from src.agent.messages import Message, ToolCall


# --------------------------------------------------------------------------- #
# Schema translation
# --------------------------------------------------------------------------- #

class TestToolSchemaTranslation:
    def test_every_tool_translates_to_function_schema(self):
        for spec in list_tools():
            schema = AgentLLMClient._tool_to_schema(spec)
            assert schema["type"] == "function"
            fn = schema["function"]
            assert fn["name"] == spec.name
            assert fn["description"] == spec.description
            assert fn["parameters"]["type"] == "object"

    def test_schema_shape_is_provider_neutral(self):
        # The same shape is sent to both OpenAI and Ollama.
        spec = next(s for s in list_tools() if s.name == "edit_paragraph")
        schema = AgentLLMClient._tool_to_schema(spec)
        props = schema["function"]["parameters"]["properties"]
        assert "para_id" in props and "new_text" in props


# --------------------------------------------------------------------------- #
# Message translation
# --------------------------------------------------------------------------- #

class TestMessageTranslation:
    def test_openai_system_becomes_instructions_and_user_a_message(self):
        client = AgentLLMClient(provider="openai", api_key="test-key", model="gpt-6.2-sol")
        instructions, items = client._openai_input([Message.system("Be terse."), Message.user("hi")])
        assert instructions == "Be terse."
        assert items == [{"role": "user", "content": "hi"}]

    def test_openai_assistant_tool_calls_become_function_call_items(self):
        client = AgentLLMClient(provider="openai", api_key="test-key", model="gpt-6.2-sol")
        msg = Message.assistant("Checking.", [ToolCall(id="c1", name="list_comments", arguments={"comment_filter": "open"})])
        _instructions, items = client._openai_input([msg])
        assert items[0] == {"role": "assistant", "content": "Checking."}
        assert items[1]["type"] == "function_call"
        assert items[1]["call_id"] == "c1" and items[1]["name"] == "list_comments"
        # Responses wants arguments as a JSON string.
        assert json.loads(items[1]["arguments"]) == {"comment_filter": "open"}

    def test_openai_tool_result_keyed_by_call_id(self):
        client = AgentLLMClient(provider="openai", api_key="test-key", model="gpt-6.2-sol")
        _instructions, items = client._openai_input([Message.tool("c1", "list_comments", "{}")])
        assert items == [{"type": "function_call_output", "call_id": "c1", "output": "{}"}]

    def test_ollama_assistant_tool_calls_keep_dict_args(self):
        msg = Message.assistant("", [ToolCall(id="c1", name="list_comments", arguments={"comment_filter": "open"})])
        out = AgentLLMClient._message_to_ollama(msg)
        # Ollama wants arguments as a dict (not a string).
        assert out["tool_calls"][0]["function"]["arguments"] == {"comment_filter": "open"}

    def test_ollama_tool_result_keyed_by_tool_name(self):
        out = AgentLLMClient._message_to_ollama(Message.tool("c1", "list_comments", "{}"))
        assert out == {"role": "tool", "tool_name": "list_comments", "content": "{}"}


# --------------------------------------------------------------------------- #
# OpenAI (Responses API) payload + normalization — H6
# --------------------------------------------------------------------------- #

class _Item:
    def __init__(self, **fields):
        self.__dict__.update(fields)

    def model_dump(self, exclude_none=True):
        return {k: v for k, v in self.__dict__.items() if not (exclude_none and v is None)}


def _function_call(call_id, name, arguments):
    return _Item(type="function_call", call_id=call_id, name=name, arguments=arguments)


def _text(text):
    return _Item(type="message", content=[_Item(type="output_text", text=text)])


def _reasoning(rid):
    return _Item(type="reasoning", id=rid, encrypted_content="opaque", summary=[])


class _FakeResponse:
    def __init__(self, *items):
        self.output = list(items)


def _openai_client(monkeypatch, *responses, model="gpt-6.2-sol"):
    client = AgentLLMClient(provider="openai", api_key="test-key", model=model)
    sent = []

    def create(**kwargs):
        sent.append(kwargs)
        return responses[min(len(sent) - 1, len(responses) - 1)]

    monkeypatch.setattr(client._client.responses, "create", create)
    return client, sent


class TestOpenAIResponses:
    def test_payload_shape_for_gpt6(self, monkeypatch):
        client, sent = _openai_client(monkeypatch, _FakeResponse(_text("ok")))
        client.complete([Message.system("Be terse."), Message.user("hi")], list_tools())
        params = sent[0]
        assert params["model"] == "gpt-6.2-sol"
        assert params["instructions"] == "Be terse."
        assert params["input"] == [{"role": "user", "content": "hi"}]
        assert params["store"] is False
        assert params["tool_choice"] == "auto"
        assert params["include"] == ["reasoning.encrypted_content"]
        assert "temperature" not in params and "reasoning" not in params
        tool = next(t for t in params["tools"] if t["name"] == "edit_paragraph")
        assert tool["type"] == "function" and tool["strict"] is False
        assert tool["parameters"]["type"] == "object"

    def test_temperature_sent_for_model_that_supports_it(self, monkeypatch):
        client, sent = _openai_client(monkeypatch, _FakeResponse(_text("ok")), model="gpt-4o")
        client.complete([Message.user("hi")], list_tools())
        assert sent[0]["temperature"] == client.temperature
        assert "include" not in sent[0]

    def test_parses_tool_calls_with_string_arguments(self, monkeypatch):
        client, _ = _openai_client(
            monkeypatch, _FakeResponse(_function_call("c1", "list_comments", '{"comment_filter": "open"}'))
        )
        resp = client.complete([Message.user("hi")], list_tools())
        assert resp.text == ""
        assert len(resp.tool_calls) == 1
        assert resp.tool_calls[0].id == "c1"
        assert resp.tool_calls[0].name == "list_comments"
        assert resp.tool_calls[0].arguments == {"comment_filter": "open"}

    def test_plain_text_response_has_no_tool_calls(self, monkeypatch):
        client, _ = _openai_client(monkeypatch, _FakeResponse(_text("All "), _text("done.")))
        resp = client.complete([Message.user("hi")], list_tools())
        assert resp.text == "All done."
        assert resp.tool_calls == []

    @pytest.mark.parametrize("arguments", ["not json", "[1, 2]"])
    def test_malformed_arguments_default_to_empty(self, monkeypatch, arguments):
        client, _ = _openai_client(monkeypatch, _FakeResponse(_function_call("c1", "list_comments", arguments)))
        resp = client.complete([Message.user("hi")], list_tools())
        assert resp.tool_calls[0].arguments == {}

    def test_reasoning_items_replayed_within_a_run_only(self, monkeypatch):
        first = _FakeResponse(_reasoning("rs_1"), _function_call("c1", "list_comments", "{}"))
        client, sent = _openai_client(monkeypatch, first, _FakeResponse(_text("Done.")))
        messages = [Message.user("hi")]
        resp = client.complete(messages, list_tools())
        messages += [Message.assistant(resp.text, resp.tool_calls), Message.tool("c1", "list_comments", "{}")]
        client.complete(messages, list_tools())
        second_input = sent[1]["input"]
        assert [i.get("type") for i in second_input] == [None, "reasoning", "function_call", "function_call_output"]
        assert second_input[1] == {"type": "reasoning", "id": "rs_1", "encrypted_content": "opaque", "summary": []}
        assert "opaque" not in json.dumps([m.to_dict() for m in messages])
        fresh, fresh_sent = _openai_client(monkeypatch, _FakeResponse(_text("ok")))
        fresh.complete(messages, list_tools())
        assert all(i.get("type") != "reasoning" for i in fresh_sent[0]["input"])

    def test_retired_model_resolves_to_replacement(self):
        assert AgentLLMClient(provider="openai", api_key="test-key", model="gpt-5-mini").model == "gpt-6.1-terra"
        assert AgentLLMClient(provider="openai", api_key="test-key").model == "gpt-6.2-sol"


# --------------------------------------------------------------------------- #
# Ollama response normalization
# --------------------------------------------------------------------------- #

class _FakeHTTPResponse:
    def __init__(self, payload):
        self._payload = payload

    def raise_for_status(self):
        pass

    def json(self):
        return self._payload


class TestOllamaNormalization:
    def test_parses_tool_calls_with_dict_arguments(self, monkeypatch):
        client = AgentLLMClient(provider="ollama", model="llama3.1")
        payload = {
            "message": {
                "content": "",
                "tool_calls": [
                    {"function": {"name": "list_comments", "arguments": {"comment_filter": "open"}}}
                ],
            }
        }
        monkeypatch.setattr("src.agent.llm_tools.requests.post", lambda *a, **k: _FakeHTTPResponse(payload))
        resp = client.complete([Message.user("hi")], list_tools())
        assert len(resp.tool_calls) == 1
        assert resp.tool_calls[0].name == "list_comments"
        assert resp.tool_calls[0].arguments == {"comment_filter": "open"}
        # Ollama may omit an id; the client synthesizes one.
        assert resp.tool_calls[0].id

    def test_plain_text_response(self, monkeypatch):
        client = AgentLLMClient(provider="ollama", model="llama3.1")
        payload = {"message": {"content": "Finished.", "tool_calls": []}}
        monkeypatch.setattr("src.agent.llm_tools.requests.post", lambda *a, **k: _FakeHTTPResponse(payload))
        resp = client.complete([Message.user("hi")], list_tools())
        assert resp.text == "Finished."
        assert resp.tool_calls == []


# --------------------------------------------------------------------------- #
# Conversation trim (M9c-prep)
# --------------------------------------------------------------------------- #

def _trim_fixture(tool_results=10, size=4_000):
    """System + user + ``tool_results`` assistant/tool pairs of ``size`` chars."""
    msgs = [Message.system("You are Stet."), Message.user("Address all comments.")]
    for i in range(tool_results):
        msgs.append(Message.assistant("", [ToolCall(id=f"c{i}", name="read_file", arguments={})]))
        msgs.append(Message.tool(f"c{i}", "read_file", "x" * size))
    return msgs


class TestConversationTrim:
    def test_under_budget_passes_through_identical(self):
        msgs = _trim_fixture(tool_results=2)
        out = trim_conversation(msgs, budget=100_000)
        assert out == msgs
        assert all(o is m for o, m in zip(out, msgs))  # same objects, no copies

    def test_over_budget_stubs_oldest_protects_tail(self):
        msgs = _trim_fixture(tool_results=10, size=4_000)  # ~10k tokens of tool results
        out = trim_conversation(msgs, budget=5_000)

        tool_msgs = [m for m in out if m.role == "tool"]
        assert tool_msgs[0].content == _TRIM_STUB  # oldest trimmed first
        # The protected tail is intact.
        for m in tool_msgs[-_TRIM_KEEP_LAST_TOOL_RESULTS:]:
            assert m.content != _TRIM_STUB
        # System / user / assistant messages are never touched.
        assert out[0].content == "You are Stet."
        assert out[1].content == "Address all comments."
        assert all(m.content == "" for m in out if m.role == "assistant")

    def test_input_messages_not_mutated(self):
        msgs = _trim_fixture(tool_results=10, size=4_000)
        trim_conversation(msgs, budget=5_000)
        assert all(m.content == "x" * 4_000 for m in msgs if m.role == "tool")

    def test_complete_trims_provider_copy_only(self, monkeypatch):
        captured = {}

        def fake_call(self, messages, tool_payload):
            captured["messages"] = messages
            return LLMToolResponse(text="ok")

        monkeypatch.setattr(AgentLLMClient, "_call_ollama", fake_call)
        client = AgentLLMClient(provider="ollama", model="llama3.1", context_token_budget=5_000)
        msgs = _trim_fixture(tool_results=10, size=4_000)
        client.complete(msgs, list_tools())

        assert any(m.content == _TRIM_STUB for m in captured["messages"])
        # The caller's (persisted) history keeps the full results.
        assert all(m.content == "x" * 4_000 for m in msgs if m.role == "tool")


# --------------------------------------------------------------------------- #
# Bounded OpenAI calls (M9c-prep)
# --------------------------------------------------------------------------- #

class TestOpenAIClientConfig:
    def test_timeout_and_retries_are_bounded(self):
        client = AgentLLMClient(provider="openai", api_key="test-key", model="gpt-4o")
        assert client._client.timeout == _OPENAI_TIMEOUT_SECONDS == 120
        # Bounded (not the library default of 2) but non-zero so a transient
        # connection drop is retried rather than killing the run (post-M9c-prep).
        assert client._client.max_retries == _OPENAI_MAX_RETRIES == 3
