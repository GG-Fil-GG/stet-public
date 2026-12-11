"""Agent Unicode-protection tests (Stage 1, Milestone 9a).

Covers the pure protect/restore transforms, the ``AgentLLMClient`` transport
seam (outbound protection + inbound restoration for both providers), and an
end-to-end loop run proving ``edit_paragraph`` preserves a special character the
model only ever saw as a placeholder.
"""

import json

from src.agent import AgentLoop
from src.agent import unicode_protection as up
from src.agent.llm_tools import AgentLLMClient
from src.agent.messages import Message, ToolCall
from src.agent.prompts import get_agent_system_prompt
from src.document_model import parse_docx
from tests.test_support import TEST_DOCX


# --------------------------------------------------------------------------- #
# Pure transforms
# --------------------------------------------------------------------------- #

class TestProtectRestore:
    def test_round_trip_with_several_mapped_chars(self):
        s = "n ≥ 75 ± 2 (p ≠ 0.05), Δ ≈ 3°"
        protected = up.protect(s)
        assert "≥" not in protected and "±" not in protected
        assert "__UNICODE_GTE__" in protected
        assert up.restore(protected) == s

    def test_only_known_chars_are_mapped(self):
        s = "高齢者 subanalysis café"  # Japanese + accented latin: not in the map
        assert up.protect(s) == s
        assert up.restore(s) == s

    def test_empty_and_none_safe(self):
        assert up.protect("") == ""
        assert up.restore("") == ""

    def test_map_is_superset_of_card_ui(self):
        # M9d relaxed exact parity to a superset: the agent map carries every
        # card-UI entry verbatim, plus agent-only additions (dashes etc.).
        from src.llm_transport import LLMTransportMixin

        card = LLMTransportMixin.UNICODE_PROTECTION_MAP
        assert card.items() <= up.UNICODE_PROTECTION_MAP.items()  # every card entry intact
        # The agent map adds exactly the agent-only punctuation (M9d + M9f) and
        # nothing else.
        assert set(up.UNICODE_PROTECTION_MAP) - set(card) == set(up.AGENT_ONLY_ADDITIONS)

    def test_dashes_round_trip(self):
        # M9d: en/em dash, ellipsis, non-breaking hyphen are protected agent-side.
        s = "2013\u20132017; a\u2014b; wait\u2026; non\u2011breaking"
        protected = up.protect(s)
        for ch in ("\u2013", "\u2014", "\u2026", "\u2011"):
            assert ch not in protected
        assert "__UNICODE_NDASH__" in protected and "__UNICODE_MDASH__" in protected
        assert up.restore(protected) == s

    def test_dash_additions_not_in_card_ui(self):
        from src.llm_transport import LLMTransportMixin

        for ch in ("\u2013", "\u2014", "\u2026", "\u2011"):
            assert ch not in LLMTransportMixin.UNICODE_PROTECTION_MAP


class TestPromptSafeguard:
    def test_prompt_instructs_token_preservation(self):
        prompt = get_agent_system_prompt()
        assert "__UNICODE_" in prompt
        # Names a concrete token and demands exact preservation.
        assert "__UNICODE_GTE__" in prompt
        assert "EXACTLY" in prompt

    def test_prompt_does_not_leak_real_symbols(self):
        # Real symbols in the prompt would themselves be protected before sending,
        # making the guidance circular. The prompt must describe tokens in words.
        prompt = get_agent_system_prompt()
        for char in up.UNICODE_PROTECTION_MAP:
            assert char not in prompt


class TestArgumentRecursion:
    def test_nested_dict_and_list_protected_and_restored(self):
        obj = {"new_text": "x ≥ y", "items": ["a ≤ b", {"deep": "± 1"}], "n": 3, "ok": True}
        protected = up.protect_arguments(obj)
        assert protected["new_text"] == "x __UNICODE_GTE__ y"
        assert protected["items"][0] == "a __UNICODE_LTE__ b"
        assert protected["items"][1]["deep"] == "__UNICODE_PM__ 1"
        # Non-strings untouched.
        assert protected["n"] == 3 and protected["ok"] is True
        assert up.restore_arguments(protected) == obj

    def test_keys_are_not_transformed(self):
        # A (pathological) key containing a mapped char stays literal; only the
        # string value is protected.
        obj = {"a≥b": "v ≥ w"}
        protected = up.protect_arguments(obj)
        assert list(protected.keys()) == ["a≥b"]
        assert protected["a≥b"] == "v __UNICODE_GTE__ w"


# --------------------------------------------------------------------------- #
# Outbound protection (message → provider payload)
# --------------------------------------------------------------------------- #

class TestOutboundProtection:
    def _openai_items(self, *messages):
        client = AgentLLMClient(provider="openai", api_key="test-key", model="gpt-6.2-sol")
        return client._openai_input(list(messages))

    def test_openai_user_content_protected(self):
        _instructions, items = self._openai_items(Message.user("require n ≥ 75"))
        assert items[0]["content"] == "require n __UNICODE_GTE__ 75"

    def test_openai_system_instructions_protected(self):
        instructions, _items = self._openai_items(Message.system("keep ≤ intact"))
        assert instructions == "keep __UNICODE_LTE__ intact"

    def test_openai_tool_result_content_protected(self):
        _instructions, items = self._openai_items(Message.tool("c1", "read_paragraph", "value ± 2"))
        assert items[0]["output"] == "value __UNICODE_PM__ 2"

    def test_openai_assistant_tool_call_arguments_protected(self):
        msg = Message.assistant("", [ToolCall(id="c1", name="edit_paragraph",
                                              arguments={"new_text": "x ≥ y"})])
        _instructions, items = self._openai_items(msg)
        args = json.loads(items[0]["arguments"])
        assert args["new_text"] == "x __UNICODE_GTE__ y"

    def test_ollama_content_and_args_protected(self):
        msg = Message.assistant("note ≤ here",
                                [ToolCall(id="c1", name="edit_paragraph",
                                          arguments={"new_text": "a ≠ b"})])
        out = AgentLLMClient._message_to_ollama(msg)
        assert out["content"] == "note __UNICODE_LTE__ here"
        assert out["tool_calls"][0]["function"]["arguments"]["new_text"] == "a __UNICODE_NEQ__ b"


# --------------------------------------------------------------------------- #
# Inbound restoration (provider response → normalized) — fakes reused below
# --------------------------------------------------------------------------- #

class _Item:
    def __init__(self, **fields):
        self.__dict__.update(fields)


class _FakeResponse:
    """Responses-API shaped fake: optional text message, then function calls."""

    def __init__(self, content, tool_calls):
        self.output = []
        if content:
            self.output.append(_Item(type="message", content=[_Item(type="output_text", text=content)]))
        for call_id, name, arguments in tool_calls or []:
            self.output.append(_Item(type="function_call", call_id=call_id, name=name, arguments=arguments))


class _FakeHTTPResponse:
    def __init__(self, payload):
        self._payload = payload

    def raise_for_status(self):
        pass

    def json(self):
        return self._payload


class TestInboundRestoration:
    def test_openai_tool_call_argument_restored(self, monkeypatch):
        from src.agent import list_tools

        client = AgentLLMClient(provider="openai", api_key="test-key", model="gpt-6.2-sol")
        fake = _FakeResponse(
            content="result is __UNICODE_GTE__ done",
            tool_calls=[("c1", "edit_paragraph", '{"new_text": "x __UNICODE_GTE__ y"}')],
        )
        monkeypatch.setattr(client._client.responses, "create", lambda **kw: fake)
        resp = client.complete([Message.user("hi")], list_tools())
        assert resp.text == "result is ≥ done"
        assert resp.tool_calls[0].arguments["new_text"] == "x ≥ y"

    def test_ollama_tool_call_argument_restored(self, monkeypatch):
        from src.agent import list_tools

        client = AgentLLMClient(provider="ollama", model="llama3.1")
        payload = {
            "message": {
                "content": "note __UNICODE_PM__ 2",
                "tool_calls": [
                    {"function": {"name": "edit_paragraph",
                                  "arguments": {"new_text": "a __UNICODE_LTE__ b"}}}
                ],
            }
        }
        monkeypatch.setattr("src.agent.llm_tools.requests.post",
                            lambda *a, **k: _FakeHTTPResponse(payload))
        resp = client.complete([Message.user("hi")], list_tools())
        assert resp.text == "note ± 2"
        assert resp.tool_calls[0].arguments["new_text"] == "a ≤ b"


# --------------------------------------------------------------------------- #
# Literal \uXXXX escapes written by the model (H11)
# --------------------------------------------------------------------------- #

class TestEscapeDecoding:
    def test_pilot_case_restores_gte(self):
        assert up.restore("aged \\u226518 years") == "aged ≥18 years"

    def test_hex_digits_either_case(self):
        assert up.restore("\\u2265 and \\u00B1 and \\u00b1") == "≥ and ± and ±"

    def test_several_escapes_and_next_to_placeholder(self):
        s = "\\u2265140 mmHg, \\u03b1 \\u2264 __UNICODE_GTE__0.05"
        assert up.restore(s) == "≥140 mmHg, α ≤ ≥0.05"

    def test_ascii_and_control_escapes_left_as_written(self):
        assert up.decode_unicode_escapes("\\u0041 \\u0013 \\u009f") == "\\u0041 \\u0013 \\u009f"
        assert up.restore("x \\u0013 y") == "x \\u0013 y"

    def test_malformed_sequences_left_as_written(self):
        for s in ("\\u22", "\\u22G5", "\\U2265", "u2265"):
            assert up.decode_unicode_escapes(s) == s

    def test_surrogate_pair_decodes_to_one_character(self):
        assert up.decode_unicode_escapes("ok \\ud83d\\ude00") == "ok \U0001F600"

    def test_lone_surrogate_left_as_written(self):
        assert up.decode_unicode_escapes("a \\ud83d b") == "a \\ud83d b"
        assert up.decode_unicode_escapes("a \\ude00 b") == "a \\ude00 b"

    def test_plain_text_unchanged(self):
        s = "path C:\\users and 高齢者 café"
        assert up.decode_unicode_escapes(s) == s

    def test_restore_arguments_decodes_nested(self):
        obj = {"new_text": "n \\u2265 75", "items": ["\\u00b1 2", {"deep": "\\u2212 1"}], "n": 3}
        assert up.restore_arguments(obj) == {
            "new_text": "n ≥ 75", "items": ["± 2", {"deep": "− 1"}], "n": 3,
        }

    def test_ollama_tool_call_escape_decoded(self, monkeypatch):
        from src.agent import list_tools

        client = AgentLLMClient(provider="ollama", model="qwen3.5-9b-32k")
        payload = {
            "message": {
                "content": "",
                "tool_calls": [
                    {"function": {"name": "edit_paragraph",
                                  "arguments": {"para_id": "P1",
                                                "new_text": "SBP \\u2265140 mmHg"}}}
                ],
            }
        }
        monkeypatch.setattr("src.agent.llm_tools.requests.post",
                            lambda *a, **k: _FakeHTTPResponse(payload))
        resp = client.complete([Message.user("hi")], list_tools())
        assert resp.tool_calls[0].arguments["new_text"] == "SBP ≥140 mmHg"


# --------------------------------------------------------------------------- #
# End-to-end loop integration (real AgentLLMClient, mocked provider)
# --------------------------------------------------------------------------- #

class TestLoopIntegration:
    def test_edit_paragraph_preserves_special_char(self, monkeypatch):
        from src.agent import list_tools

        model = parse_docx(TEST_DOCX)
        para_id = next(p.para_id for p in model.body.iter_paragraphs() if p.plain_text.strip())

        client = AgentLLMClient(provider="openai", api_key="test-key", model="gpt-6.2-sol")

        # The model only ever sees/echoes the placeholder — never a corruptible ≥.
        responses = [
            _FakeResponse(
                content=None,
                tool_calls=[(
                    "c1", "edit_paragraph",
                    '{"para_id": "%s", "new_text": "Threshold __UNICODE_GTE__ 75 years.", '
                    '"track_changes": false}' % para_id,
                )],
            ),
            _FakeResponse(content="Done.", tool_calls=None),
        ]
        calls = {"n": 0}

        def fake_create(**kw):
            resp = responses[min(calls["n"], len(responses) - 1)]
            calls["n"] += 1
            return resp

        monkeypatch.setattr(client._client.responses, "create", fake_create)

        loop = AgentLoop(client, model=model, workspace_root=None)
        result = loop.run("Set the age threshold.")

        assert result.status == "completed"
        # The applied edit carries the real character, not the placeholder.
        text = model.get_paragraph(para_id).plain_text
        assert "≥ 75" in text
        assert "__UNICODE_GTE__" not in text


# --------------------------------------------------------------------------- #
# Tool results reach the model as placeholders, not \uXXXX escapes (H12)
# --------------------------------------------------------------------------- #

DASH_DOCX = TEST_DOCX.parent / "dash_family.docx"
DASH_PARA = "7E000002"  # "Follow-up spanned 2018–2024 in all study arms."


def _openai_loop_payloads(monkeypatch, tool_calls):
    """Run the loop with scripted OpenAI tool calls; return the stored messages and each request's input."""
    model = parse_docx(DASH_DOCX)
    client = AgentLLMClient(provider="openai", api_key="test-key", model="gpt-6.2-sol")
    responses = [_FakeResponse(content=None, tool_calls=tool_calls),
                 _FakeResponse(content="Done.", tool_calls=None)]
    requests_seen: list[list] = []

    def fake_create(**kw):
        requests_seen.append(kw["input"])
        return responses[min(len(requests_seen) - 1, len(responses) - 1)]

    monkeypatch.setattr(client._client.responses, "create", fake_create)
    loop = AgentLoop(client, model=model, workspace_root=None)
    result = loop.run("Read it.")
    return result, requests_seen


class TestToolResultsUsePlaceholders:
    def test_openai_tool_result_has_placeholder_not_escape(self, monkeypatch):
        result, requests_seen = _openai_loop_payloads(
            monkeypatch, [("c1", "read_paragraph", '{"para_id": "%s"}' % DASH_PARA)])
        assert result.status == "completed"
        outputs = [i["output"] for i in requests_seen[1] if i.get("type") == "function_call_output"]
        assert len(outputs) == 1
        assert "2018__UNICODE_NDASH__2024" in outputs[0]
        assert "\\u" not in outputs[0]

    def test_stored_tool_message_keeps_real_character(self, monkeypatch):
        result, _ = _openai_loop_payloads(
            monkeypatch, [("c1", "read_paragraph", '{"para_id": "%s"}' % DASH_PARA)])
        tool_messages = [m for m in result.messages if m.role == "tool"]
        assert "2018\u20132024" in tool_messages[0].content

    def test_ollama_tool_result_has_placeholder_not_escape(self, monkeypatch):
        model = parse_docx(DASH_DOCX)
        client = AgentLLMClient(provider="ollama", model="qwen3.5-9b-32k")
        replies = [
            {"message": {"content": "", "tool_calls": [
                {"function": {"name": "read_paragraph", "arguments": {"para_id": DASH_PARA}}}]}},
            {"message": {"content": "Done.", "tool_calls": []}},
        ]
        bodies: list[dict] = []

        def fake_post(*a, **k):
            bodies.append(k["json"])
            return _FakeHTTPResponse(replies[min(len(bodies) - 1, 1)])

        monkeypatch.setattr("src.agent.llm_tools.requests.post", fake_post)
        result = AgentLoop(client, model=model, workspace_root=None).run("Read it.")
        assert result.status == "completed"
        tool_contents = [m["content"] for m in bodies[1]["messages"] if m["role"] == "tool"]
        assert "2018__UNICODE_NDASH__2024" in tool_contents[0]
        assert "\\u" not in tool_contents[0]

    def test_tool_error_and_unknown_tool_keep_real_characters(self, monkeypatch):
        result, requests_seen = _openai_loop_payloads(monkeypatch, [
            ("c1", "read_paragraph", '{"para_id": "\u2265X"}'),
            ("c2", "no_such_tool\u2265", "{}"),
        ])
        stored = [m.content for m in result.messages if m.role == "tool"]
        assert "Paragraph not found: \u2265X" in stored[0]
        assert "Unknown tool: no_such_tool\u2265" in stored[1]
        outputs = [i["output"] for i in requests_seen[1] if i.get("type") == "function_call_output"]
        assert all("\\u" not in o for o in outputs)
        assert "__UNICODE_GTE__X" in outputs[0]

    def test_openai_replay_of_tool_call_arguments_has_no_escape(self):
        client = AgentLLMClient(provider="openai", api_key="test-key", model="gpt-6.2-sol")
        msg = Message.assistant("", [ToolCall(id="c1", name="add_comment_reply",
                                              arguments={"thread_id": "1", "text": "高齢者 café ≥ 75"})])
        _instructions, items = client._openai_input([msg])
        raw = items[0]["arguments"]
        assert "\\u" not in raw
        assert "高齢者 café __UNICODE_GTE__ 75" in raw
