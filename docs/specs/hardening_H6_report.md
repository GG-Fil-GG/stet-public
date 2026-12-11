# Hardening H6 Report: OpenAI model line-up update (GPT-6.x) and Responses API for the agent

**Status:** Complete
**Spec:** [hardening_H6_spec.md](hardening_H6_spec.md) (approved 2026-11-19 with all five §7 recommendations)
**Plan:** [Post-Stage-1 hardening plan](../hardening_plan.md)
**Date:** 2026-11-19

---

## 1. What was done

1. **Configuration (`config/llm_providers.yaml`).**
   - The OpenAI list is now `gpt-6.2-sol` (default), `gpt-6.2-astra`, `gpt-6.1-terra`, `gpt-6-luna`.
   - Each entry has a 1.05M context window, 128K max output, owner-supplied prices and `supports_temperature: false`.
   - The GPT-5 entries are gone. A new `retired_models` map sends `gpt-5.2` → Sol, `gpt-5-mini` → Terra and
     `gpt-5-nano` → Luna.
2. **`src/llm_config.py`.**
   - `supports_temperature(provider, model)` reads the per-model flag. Unlisted OpenAI ids containing `gpt-5` or
     `gpt-6` fall back to "no temperature". Ollama always gets temperature.
   - `resolve_model(provider, model)` maps retired ids, logging once per id at INFO, and passes every other id
     through.
3. **Agent transport (`src/agent/llm_tools.py`): Responses API.**
   - `_openai_input` translates the conversation:
     - system messages become `instructions`;
     - tool calls become `function_call` items;
     - tool results become `function_call_output` items;
     - Unicode protection is applied to all of them.
   - Tools are sent flat, with `strict: false`.
   - Requests use `store: false` and send no `reasoning` parameter. `temperature` is sent only when
     `supports_temperature` allows it.
   - Reasoning models request `include: ["reasoning.encrypted_content"]`. The returned reasoning items are kept in
     memory, keyed by the first tool-call id, and replayed before that assistant turn on the next call. A new
     client (a new run, or a confirm/resume) starts empty, and nothing is written to `.stet/`.
   - Timeout (120 s), retries (3), conversation trim and the Ollama path are unchanged.
   - The client resolves retired model ids when it is constructed.
4. **Card UI and eval runner.**
   - The `"gpt-5" not in model` checks in `llm_transport._call_openai`, `_call_openai_chat` and
     `tests/eval/runner.py` now use `supports_temperature`.
   - `LLMHandler` resolves retired ids.
   - The card UI stays on Chat Completions.
5. **UI fallbacks.**
   - The `"gpt-5-mini"` fallbacks are now `"gpt-6.2-sol"`: ×3 in `workspace.js`, ×5 in `card.html`, ×1 in
     `base.html`.
   - The workspace settings dropdown selects the provider's default when the stored model is no longer listed.
6. **Eval defaults.** `runner.DEFAULT_MODEL`, `agent_runner.DEFAULT_MODEL` and the `campaign2 --model` default are
   now `gpt-6.2-sol`.

## 2. Files touched

| File | Change |
|---|---|
| `config/llm_providers.yaml` | Four GPT-6.x entries, default Sol, `retired_models`, `supports_temperature` |
| `src/llm_config.py` | `supports_temperature`, `resolve_model`, module logger |
| `src/agent/llm_tools.py` | Responses API transport (`_call_openai`, `_openai_input`, `_is_reasoning_model`); `_message_to_openai` removed |
| `src/llm_handler.py` | `resolve_model` on the OpenAI model |
| `src/llm_transport.py` | Temperature gated by `supports_temperature` (×2) |
| `static/js/workspace.js`, `templates/base.html`, `templates/partials/card.html` | Fallback ids; dropdown default for unlisted stored models |
| `tests/eval/runner.py`, `agent_runner.py`, `campaign2.py` | Default Sol; temperature via `supports_temperature` |
| `tests/test_llm_tools.py`, `tests/test_agent_unicode.py` | OpenAI cases moved to a Responses mock |
| `tests/test_h6_models.py` (new) | Config, temperature gating, UI-asset and opt-in live tests |
| Docs | This report, glossary, decision log, plan status, spec status |

## 3. Deviations from spec

None in behaviour. Two small specifics:

- Reasoning items are keyed by the first tool-call id of the turn that produced them. A final text-only answer
  has no follow-up call, so its reasoning is simply dropped.
- The opt-in live test's tool round trip uses only `list_comments`, to keep it short and cheap.

## 4. New names added to the glossary

- `llm_config.supports_temperature` / `llm_config.resolve_model` (new row).
- The `AgentLLMClient` and `src/agent/llm_tools.py` rows now mention the Responses transport and the in-memory
  reasoning items.

## 5. Decisions made mid-implementation

- **Detecting a reasoning model** (which decides whether to request encrypted reasoning): the model's
  `supports_reasoning_tokens` flag in the config. For an unlisted id, a model that doesn't support temperature
  counts as a reasoning model. All four GPT-6.x models qualify. A non-reasoning id such as `gpt-4o` doesn't
  request it, so the parameter is never sent to a model that would reject it.

## 6. Test results

- **Full suite:** `.venv/bin/python -m pytest tests/` gives **1066 passed, 7 skipped, 0 warnings** (baseline
  1028 passed, 3 skipped).
- **Skips (all opt-in, none silent):**
  - 1 Ollama (`RUN_OLLAMA_TESTS`);
  - 2 guidance eval (`RUN_EVAL`);
  - 4 new live smoke tests (`RUN_LIVE_OPENAI=1`, one per model).
- **Live smoke test, run once with `RUN_LIVE_OPENAI=1`:** 4/4 pass. A real tool call and round trip work on Sol,
  Astra, Terra and Luna.
- **Earlier live probe:** a reasoning-heavy prompt on Sol and Terra replayed one encrypted reasoning item with
  `store: false` without error; `≥` survived the round trip; `gpt-5-mini` resolved to Terra.

**Local acceptance (not in the suite):**

Campaign-2 eval, baseline prompt, n=2 per case on the new models. The gpt-5-mini comparison is the last
campaign-2 baseline run (n=10, 2026-11-18).

| Model | Agent `task_done` | Agent `scope_adherence` | Rewrite dash / numeric / citation | Rewrite `no_new_quant_claims` | Errors |
|---|---|---|---|---|---|
| gpt-5-mini (previous) | 100% | 33% | 100% / 100% / 100% | 93% | 0 |
| gpt-6.2-sol | 100% | 67% | 100% / 100% / 100% | 100% | 0 |
| gpt-6.1-terra | 100% | 67% | 100% / 100% / 100% | 100% | 0 |

- No preservation regression. Both new models still edit outside the requested scope on `results_comments`
  (0%), as gpt-5-mini did; `intro_comments` improved to 100%. With n=2 these numbers are indicative only.
- **Workspace session with Sol** on a copy of `251219_NIV CUP PMS paper_2nd draft v2_ONO_Tracked.docx` (1384
  paragraphs, 50 threads, 161 existing tracked changes), driven through the API:
  - Turn 1, "address the first wording comment, tracked, keep existing changes": `list_comments`, then
    `find_in_document`, `read_paragraph`, one tracked `edit_paragraph` (addresses thread 1) and an
    `add_comment_reply`.
  - Turn 2, a follow-up that needs turn 1's history: answered correctly, with no tools.
  - Save: all XML parts well-formed. The 94 insertions and 67 deletions from other authors are all intact, plus 8
    insertions and 8 deletions by Stet.
  - The file opens in LibreOffice (read-only PDF export).

## 7. Related issues found (not fixed — out of scope)

- **The confirm/resume path uses the default model.** `POST /agent/confirm` (`src/routes/workspace.py`, about line
  644) calls `_build_loop(session, transcript=transcript)` without the provider, model or key the run started with.
  After a confirmation, the rest of the run uses the configured default (now Sol) and the environment key.
  Pre-existing; the effect is larger now that models differ more in price.
- **`token_counter` prints on a tiktoken error** (`print`, not `logging`). Pre-existing. The new ids fall back to
  `cl100k_base`, which is fine for the display estimate.
- **Historical docs** (`stage1_implementation_plan.md`, `guidance_issues_log.md`) still mention gpt-5-mini. They are
  records of past runs, so they were left as they are.

## 8. What to watch next

- **Cost.** Sol costs about 8× gpt-5-mini on input and 5× on output. Watch the first real pilot's bill. Terra or
  Luna remain selectable.
- **Behaviour drift** on long pilot runs (citation placeholders, reply discipline). The small-n eval showed none.
- **Unknown model facts.** Cached-input prices, rate limits and knowledge cutoffs can be added to the config when
  the owner has them.
