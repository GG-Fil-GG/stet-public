# Hardening H12 Spec: Tool results reach the model with real characters

**Status:** Approved 2026-11-27
**Plan:** [Post-Stage-1 hardening plan](../hardening_plan.md) (fix milestone after the track closed) · **Depends on:** H11
**Origin:** Found while implementing Stage 2 M1 ([M1 report §5](stage2_M1_report.md)). Owner decision 2026-11-27:
"a small fix spec (H12) before continuing Stage 2".

---

## 1. Goal

Special characters in tool results reach the model as Stet's `__UNICODE_*__` placeholders (as designed in M9a), not
as `\uXXXX` escape codes, so a model never sees, and never copies, an escape code.

## 2. Findings (verified 2026-11-27)

- The agent loop stores each tool result as `json.dumps(result)`. Python's default (`ensure_ascii=True`) writes
  every non-ASCII character as `\uXXXX`: a paragraph `aged ≥18 years` becomes `{"text": "aged \u226518 years"}`.
- `unicode_protection.protect` then looks for `≥` in that text, finds none, and sends the escape code unchanged.
  So the placeholder protection has never applied to tool results, on either provider (checked by running
  `protect` on a stored tool message).
- GPT models decode such codes silently. The local Qwen model copied `\u2265` into its edit (the H11 defect). H11
  repairs escape codes in model output; this spec removes the cause.
- Places that serialise JSON into model-bound text (`src/agent/`):
  - `loop.py:347` tool result; `:354` tool error; `:327` unknown tool; `:317` cancelled-call stub;
    `:218` the "Confirmed: overwrite approved … with result …" user message;
  - `llm_tools.py:288` the OpenAI replay of the model's own earlier tool-call arguments (after
    `protect_arguments`, so mapped characters are already placeholders; other non-ASCII text, e.g. Japanese, is
    escaped).
- JSON control characters (e.g. U+0013) are always escaped by `json.dumps`, whatever the setting, so the M9f
  control-character guard is unaffected.

## 3. Scope

- Pass `ensure_ascii=False` at the six places above. Nothing else changes in the loop or the clients.
- Effect: mapped characters (`≥`, `±`, dashes, …) reach the model as placeholders; other non-ASCII text (accented or
  non-Latin script) reaches it as real characters, as user messages already do.

### Tests

In `tests/test_agent_unicode.py` (loop-integration pattern, real `AgentLLMClient`, mocked provider):

- After the loop runs `read_paragraph` on a paragraph containing a mapped character (e.g. the en dash in
  `test_data/synthetic/dash_family.docx`), the stored tool message contains the real character, and the
  provider-bound payload contains its placeholder and no `\u` escape — for both the OpenAI and the Ollama payload.
- Tool error and unknown-tool messages keep real characters (e.g. a `ToolError` message containing `≥`).
- The OpenAI replay of an assistant tool call whose arguments contain non-ASCII text has no `\u` escape.
- Existing unicode, loop and transcript tests keep passing.

## 4. Out of scope

- `llm_tools.py:66` (token estimate; escapes only inflate the estimate for non-ASCII text).
- Persisted files (`.stet/workspace.json`, working snapshots, config): not model-bound. Conversations saved before
  H12 keep their escaped tool results; they are not rewritten.
- The legacy card UI.
- The H11 decoding stays as a safety net.

## 5. Acceptance

- New tests pass and fail on the current code; full suite green, 0 warnings (baseline 1141 passed, 7 skipped).
- No owner re-run required; the next local check (synthetic test document) should show no `\u` codes.

## 6. Deliverables

- `src/agent/loop.py`, `src/agent/llm_tools.py` (six one-argument changes), tests.
- `docs/specs/hardening_H12_report.md`; decision log entry; hardening plan row H12; glossary unchanged unless a name
  is added.
