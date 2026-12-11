# Hardening H12 Report: Tool results reach the model with real characters

**Spec:** [hardening_H12_spec.md](hardening_H12_spec.md) (approved 2026-11-27)
**Result:** complete. Full suite **1146 passed, 7 skipped, 0 warnings** (baseline 1141 passed).

---

## 1. What changed

`json.dumps(..., ensure_ascii=False)` at the six places listed in the spec:

- `src/agent/loop.py`: tool result, tool error, unknown-tool error, cancelled-call stub, and the "Confirmed:
  overwrite approved … with result …" message.
- `src/agent/llm_tools.py`: the OpenAI replay of the model's earlier tool-call arguments.

Mapped characters in tool results (`≥`, `±`, dashes, …) now reach the model as `__UNICODE_*__` placeholders; other
non-ASCII text reaches it as real characters. The H11 escape decoding stays as a safety net.

## 2. Tests

`tests/test_agent_unicode.py::TestToolResultsUsePlaceholders` (5 tests), using the real `AgentLLMClient` with a
mocked provider and `read_paragraph` on the en-dash paragraph of `test_data/synthetic/dash_family.docx`:

- OpenAI: the `function_call_output` sent on the next request contains `2018__UNICODE_NDASH__2024` and no `\u`;
- the stored tool message keeps the real en dash;
- Ollama: the tool message in the next `/api/chat` body contains the placeholder and no `\u`;
- a `ToolError` message (`Paragraph not found: ≥X`) and an unknown-tool message keep `≥` when stored, and reach the
  provider as placeholders with no `\u`;
- the OpenAI replay of assistant tool-call arguments with Japanese, accented and mapped characters has no `\u`.

All 5 fail on the pre-H12 code.

## 3. Deviations from the spec

None.

## 4. Suite

`.venv/bin/python -m pytest tests/` → 1146 passed, 7 skipped (the opt-in live/local tests), 0 warnings.

## 5. Related observations (not fixed — out of scope)

None new.

## 6. What to watch next

- At the next local checkpoint (synthetic test document): no `\u` codes in the model's edits or replies.
