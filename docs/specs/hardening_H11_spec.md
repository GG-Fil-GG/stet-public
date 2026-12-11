# Hardening H11 Spec: Decode `\uXXXX` escapes the model writes as text

**Status:** Approved 2026-11-27
**Plan:** [Post-Stage-1 hardening plan](../hardening_plan.md) (fix milestone after the track closed) · **Depends on:** H10
**Origin:** First local-model pilot, 2026-11-27 (roadmap [order of work](../agentic_stet_roadmap.md#order-of-work-after-stage-1-and-hardening),
step 1). Owner request 2026-11-27: "let's make the escape code a small fix spec".

---

## 1. Goal

When a model writes a special character as a JSON-style escape sequence in plain text (`\u2265` instead of `≥`),
Stet turns it back into the character before it reaches the document, a reply or the chat.

## 2. Findings (verified 2026-11-27)

### 2.1 The pilot

- Model `qwen3.5:9b` via Ollama (32k context variant), on the synthetic test document `Stet test/Editorial/test.docx`
  (6 comments). Run log `Stet test/.stet/runs/20261127-113832-84f5af.jsonl`; output `test_qwen.docx`.
- Results: 4 of 6 comments handled correctly (marketing tone, remove "age", LS mean difference and p-value, the one
  table cell that differs in `adsl.xlsx`); the Discussion split was not reached (20-step limit, last steps looping on
  reads). The file is well-formed and all changes are tracked.
- **Defect:** re-typing the Methods paragraph (step 8), the model wrote `aged \u226518 years` and
  `\u2265140 mmHg` — a literal backslash, `u`, and four hex digits — where the original had `≥`. The saved file has
  a tracked deletion of `≥` and a tracked insertion of the text `\u2265`, twice.

### 2.2 Cause

- The agent boundary (`src/agent/unicode_protection.py`, M9a/M9d/M9f) swaps special characters for
  `__UNICODE_*__` placeholders on the way to the model and back (`restore` / `restore_arguments`, called for every
  model response on both the OpenAI and the Ollama path in `src/agent/llm_tools.py`).
- `restore` only recognises its own placeholders and stray control characters. The model wrote neither: it chose a
  third spelling, the JSON escape, inside an already-decoded string. Nothing turns it back.
- The cloud model (gpt-6.2-sol) has not shown this in any pilot; it appeared with the first local model.

## 3. Scope

### 3.1 `restore` decodes escape sequences

- In `unicode_protection.restore` (so it applies to tool arguments via `restore_arguments` and to assistant text, on
  both providers), replace each `\uXXXX` sequence (one backslash, `u`, exactly four hex digits, either case) with the
  character it encodes.
- **Only characters from U+00A0 upwards are decoded.** Escapes for ASCII and control characters (`\u0041`,
  `\u0013`) are left as written: models have no reason to escape them, and decoding control characters would undo
  the M9f guard.
- **Surrogate pairs** (`\ud83d\ude00`) are decoded to the one character they encode; a lone surrogate escape is left
  as written.
- Decoding runs before the existing placeholder restoration and control-character scrub, so their behaviour is
  unchanged.

### 3.2 Tests

New tests in `tests/test_agent_unicode.py`, alongside the existing classes:

- `restore("aged \\u226518 years")` returns `"aged ≥18 years"`; upper- and lower-case hex both work.
- Several escapes in one string, and an escape next to a placeholder, both restore.
- ASCII/control escapes (`\u0041`, `\u0013`) and malformed sequences (`\u22`, `\u22G5`) are left unchanged.
- A surrogate pair decodes to one character; a lone surrogate is left unchanged.
- `restore_arguments` decodes inside nested dicts and lists.
- Ollama path: a mocked `/api/chat` response whose tool-call `new_text` contains `\u2265` yields a `ToolCall` with
  `≥` (pattern: `TestInboundRestoration`).

## 4. Out of scope

- **The legacy card UI** (`src/llm_transport.py` has its own restore). Its baseline stays untouched.
- **Other escape forms**: `\U0001F600`, `\x..`, HTML entities (`&ge;`), LaTeX (`\geq`). Not seen; add only if a pilot
  shows them.
- **Double-escaped sequences** (`\\u2265`, two backslashes). Not seen.
- **Other local-pilot observations**: the per-workspace step limit and context budget, the model looping on reads, the
  unfinished Discussion comment, laptop heat. Recorded in the report as observations, not fixed here.
- No system prompt or tool description change.

## 5. Risks

- **A manuscript that really contains the text `\u2265`** (e.g. a methods section quoting code) would have it turned
  into `≥` if the model re-types that paragraph. Judged negligible for medical manuscripts; the change would still be
  a visible tracked change.

## 6. Acceptance

- New tests pass; they fail on the current code.
- Full suite green, 0 warnings (baseline 1119 passed, 7 skipped).
- Re-running the pilot is not required for acceptance (owner may re-run the local check at the next checkpoint).

## 7. Deliverables

- `src/agent/unicode_protection.py` (decode step in `restore`; module docstring line noting H11).
- Tests as in §3.2.
- `docs/specs/hardening_H11_report.md`; glossary row for `unicode_protection` updated if it exists; decision log
  entry; hardening plan row H11.
