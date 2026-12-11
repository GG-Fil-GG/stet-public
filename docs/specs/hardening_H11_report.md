# Hardening H11 Report: Decode `\uXXXX` escapes the model writes as text

**Spec:** [hardening_H11_spec.md](hardening_H11_spec.md) (approved 2026-11-27)
**Result:** complete. Full suite **1129 passed, 7 skipped, 0 warnings** (baseline 1119 passed).

---

## 1. What changed

- `src/agent/unicode_protection.py`:
  - new public `decode_unicode_escapes(text)`: replaces `\uXXXX` (one backslash, lower-case `u`, four hex digits in
    either case) with the character, for code points from U+00A0 up. Surrogate pairs decode to one character. ASCII,
    C0/C1 control and lone-surrogate escapes are left as written.
  - `restore` calls it first, before placeholder restoration and the M9f control-character scrub. Because `restore`
    runs on every model response (tool arguments via `restore_arguments`, and assistant text) on both the OpenAI and
    the Ollama path, no change was needed in `src/agent/llm_tools.py`.
  - Module docstring notes H11.

## 2. Tests

`tests/test_agent_unicode.py::TestEscapeDecoding` (10 tests):

- the pilot case (`aged \u226518 years` → `aged ≥18 years`); hex in either case;
- several escapes in one string, next to a `__UNICODE_*__` placeholder;
- ASCII and control escapes left as written (also through `restore`);
- malformed sequences (`\u22`, `\u22G5`, `\U2265`, `u2265`) left as written;
- surrogate pair → one character; lone high or low surrogate left as written;
- plain text with backslashes and non-Latin script unchanged;
- `restore_arguments` decodes inside nested dicts and lists;
- Ollama path: a mocked `/api/chat` tool call with `SBP \u2265140 mmHg` yields `SBP ≥140 mmHg`.

All 10 fail on the pre-H11 code (4 of them because `decode_unicode_escapes` did not exist; the other 6 on the
wrong output).

## 3. Deviations from the spec

None.

## 4. Suite

`.venv/bin/python -m pytest tests/` → 1129 passed, 7 skipped (the opt-in live/local tests), 0 warnings.

## 5. Related observations (not fixed — out of scope)

From the 2026-11-27 local-model pilot (spec §2.1):

- **Settings are per workspace.** The `Stet test` workspace had its own `.stet/config.json` (20 steps, context budget
  60,000 — larger than the model's 32k window). The owner expected settings carried over from the other workspace.
- **The model looped on reads** in its last four steps (re-reading the same two paragraphs) and did not reach the
  Discussion comment before the step limit.
- **Stet does not set Ollama's context window**; the pilot used a 32k model variant created with a Modelfile.
- **Heat:** sustained full-GPU load on a fanless MacBook Air (16 GB) made the owner stop the first attempt. Owner's
  direction: routine tests via API, local checks at major checkpoints on the small test document; better hardware is
  needed for local use at scale.

## 6. What to watch next

- At the next local checkpoint: that `≥` (and similar characters) survive edits by the local model.
