# Hardening H6 Spec: OpenAI model line-up update (GPT-6.x) and Responses API for the agent

**Status:** Approved 2026-11-19 (all five §7 recommendations)
**Plan:** [Post-Stage-1 hardening plan](../hardening_plan.md) · **Depends on:** H5
**Origin:** Owner request 2026-11-19: "most of OpenAI's models have been updated … we should probably update the
ones we have to their current equivalents." Owner-approved mapping (2026-11-19):

| Current entry | Replacement |
|---|---|
| `gpt-5.2` | `gpt-6.2-sol` (the new default) |
| `gpt-5-mini` | `gpt-6.1-terra` |
| `gpt-5-nano` | `gpt-6-luna` |
| *(new)* | `gpt-6.2-astra` (premium) |

---

## 1. Goal

Replace the GPT-5-era OpenAI entries with their GPT-6.x equivalents, and make every OpenAI call path work with
them:

- the workspace agent;
- the legacy card UI;
- the eval harness.

The agent needs a transport change for this: GPT-6.x does not allow function tools on Chat Completions, so the
agent moves to the Responses API.

Behaviour, prompts, tools and the Ollama path stay as they are.

## 2. Findings (verified 2026-11-19 against the project key, `openai` SDK 2.14.0)

### 2.1 The agent breaks on every GPT-6.x model

`AgentLLMClient._call_openai` sends function tools to `/v1/chat/completions`. All four GPT-6.x models reject this:

> "Function tools with reasoning_effort are not supported for gpt-6.2-sol in /v1/chat/completions. To use
> function tools, use /v1/responses or set reasoning_effort to 'none'."

- The same error is returned for astra, terra and luna.
- On `/v1/responses`, a tool call and the round trip back (the `function_call` item, then `function_call_output`)
  work on all four models and on gpt-5-mini.
- The "set reasoning_effort to 'none'" workaround isn't available on Sol or Astra:

  | Model | `reasoning.effort` values accepted |
  |---|---|
  | gpt-6.2-astra, gpt-6.2-sol | `low`, `medium`, `high`, `xhigh`, `max` (`none` rejected) |
  | gpt-6.1-terra, gpt-6-luna | also accept `none` |

  Turning reasoning off would also defeat the point of the upgrade.

### 2.2 The card UI and eval runner would send `temperature`

- Three code paths decide whether to send `temperature` with `"gpt-5" not in model`:
  - `llm_transport._call_openai`;
  - `llm_transport._call_openai_chat`;
  - `tests/eval/runner.py`.
- `llm_tools._call_openai` has the same check.
- A GPT-6.x model id doesn't contain "gpt-5", so `temperature=0.3` is sent, and every GPT-6.x model rejects it:
  - Chat Completions: "Only the default (1) value is supported";
  - Responses: "Unsupported parameter".
- Without `temperature`, the card UI's Chat Completions JSON mode (`response_format: json_object`, no tools)
  works on all four models. The card UI therefore only needs the temperature fix, not a transport change.

### 2.3 Saved model choices outlive the config

- Both UIs store the chosen model in `localStorage` (`openai_model`) and fall back to the hard-coded
  `"gpt-5-mini"`. That fallback is in:
  - `workspace.js` (×3);
  - `card.html` (×5);
  - `base.html`.
- After the config changes, existing users keep sending `gpt-5-mini`. This is still served, but it isn't in the
  list. The workspace settings dropdown then shows the first listed model while `gpt-5-mini` is still sent.

### 2.4 Data retention differs

- Responses API calls are stored by OpenAI by default (`store` defaults to true).
- Chat Completions, which the agent uses today, does not store them.
- Manuscripts are confidential.

### 2.5 New model facts (from the owner and OpenAI's Models page)

| Model | Input / output, per 1M tokens | Context | Max output |
|---|---|---|---|
| gpt-6.2-astra | $8 / $40 | 1.05M | 128K |
| gpt-6.2-sol | $2 / $10 | 1.05M | 128K |
| gpt-6.1-terra | $1 / $5 | 1.05M | 128K |
| gpt-6-luna | $0.10 / $0.50 | 1.05M | 128K |

- Prompts over 272K input tokens are billed at 2× input and 1.5× output. The agent trims history at a 60K budget,
  so this doesn't apply in normal use.
- **Not yet known:** cached-input prices, rate limits by tier, and knowledge cutoffs. No code reads rate limits or
  knowledge cutoffs (`get_rate_limits` has no callers), and the settings UI shows only the context window and the
  input/output price. These fields are left out until the owner supplies them.
- **Cost:** the new default, Sol, costs about 8× the current default gpt-5-mini on input ($2 vs $0.25) and 5× on
  output ($10 vs $2).

## 3. Scope

### 3.1 Configuration (`config/llm_providers.yaml`)

- Replace the three GPT-5 entries with the four GPT-6.x entries. Fields per entry:
  - `name` and `description`;
  - `context_window: 1050000` and `max_output: 128000`;
  - the `supports_*` flags;
  - `cost_per_1m_input` and `cost_per_1m_output`;
  - **new:** `supports_temperature: false`.
- `default_model: "gpt-6.2-sol"`.
- New `retired_models` map under `openai`:
  - `gpt-5.2: gpt-6.2-sol`;
  - `gpt-5-mini: gpt-6.1-terra`;
  - `gpt-5-nano: gpt-6-luna`.
- `token_counting.openai_encoding`: keep `cl100k_base` unless tiktoken knows the new ids. This is a display
  estimate only.

### 3.2 `src/llm_config.py`

- `supports_temperature(provider, model) -> bool`:
  - returns the config flag;
  - for an unknown OpenAI model it falls back to the old rule (no temperature for ids containing `gpt-5` or
    `gpt-6`);
  - always `True` for Ollama.
- `resolve_model(provider, model) -> str`:
  - maps a retired id to its replacement and logs it once at INFO;
  - passes through every other id (including models not in the list).

### 3.3 Agent transport: Responses API (`src/agent/llm_tools.py`)

`_call_openai` calls `client.responses.create`. The mapping from our `Message` list:

| Our message | Responses API |
|---|---|
| `system` | `instructions` (concatenated if there are several) |
| `user` / plain `assistant` | input message `{role, content}` |
| `assistant` with tool calls | its text (if any) as a message, then one `{type: "function_call", call_id, name, arguments}` per call |
| `tool` | `{type: "function_call_output", call_id, output}` |

**Tools.** `{type: "function", name, description, parameters, strict: false}`. The flat Responses shape, with
`strict` off to keep today's lenient schema behaviour.

**Request settings.**

- **No `temperature`** when `supports_temperature` is false.
- **No `reasoning`** parameter: the model's default effort is used (§7 Q2).
- **`store: false`** (§2.4; §7 Q3).
- **Reasoning items** (§7 Q4):
  - request `include: ["reasoning.encrypted_content"]`;
  - carry the returned reasoning items into the next call *within the same agent run*;
  - drop them at the end of the run (they are not written to `.stet/`).
- **Unicode protection, conversation trim, timeout (120 s) and retries (3)** apply exactly as today.

**Parsing the response.**

- `output_text` becomes `LLMToolResponse.text`.
- Each `function_call` item becomes a `ToolCall(id=call_id, name, arguments=json.loads(arguments))`.
- Malformed arguments become `{}`, as today.

**Model choice.** The client resolves the model through `resolve_model` at construction.

**Unchanged.** Ollama (`/api/chat`) and the `AgentLLMClient` public interface (`complete(messages, tools)`). The
loop does not change.

### 3.4 Card UI and eval runner: temperature only

- The three remaining `"gpt-5" not in model` checks become `llm_config.supports_temperature(...)`:
  - `llm_transport._call_openai`;
  - `llm_transport._call_openai_chat`;
  - `tests/eval/runner.py`.

  The fourth check, in `llm_tools._call_openai`, is replaced by §3.3.
- `LLMHandler` resolves its model through `resolve_model`.
- The card UI stays on Chat Completions.

### 3.5 UI fallbacks

- The hard-coded `"gpt-5-mini"` fallbacks in `workspace.js`, `card.html` and `base.html` become
  `"gpt-6.2-sol"`.
- The workspace settings dropdown selects the provider's default when the stored model isn't listed, and the next
  save stores it.
- The server still resolves retired ids (§3.2), so an un-migrated browser keeps working.

### 3.6 Eval harness

- `DEFAULT_MODEL` in `tests/eval/runner.py` and `agent_runner.py`, and the `campaign2` CLI default, become
  `gpt-6.2-sol`.
- `--model` still overrides it.

## 4. Tests (default suite, offline, mocked)

- **Config:**
  - the four entries are present, with `default_model` = Sol;
  - `retired_models` maps the three old ids;
  - `resolve_model` passes through unknown ids;
  - `supports_temperature` returns false for GPT-6.x, true for Ollama, and uses the fallback rule for unknown
    `gpt-*` ids.
- **Agent transport (Responses mocked on `client.responses.create`):**
  - the payload has `instructions`, input messages, `function_call` / `function_call_output` items, flat tools
    with `strict: false`, `store: false`, and no `temperature`;
  - `function_call` items parse into `ToolCall`s; malformed arguments become `{}`; plain text has no tool calls;
  - reasoning items from one call are sent on the next call in the same run, and are not in `Message.to_dict()`;
  - Unicode protection and restore work end to end. Existing `test_agent_unicode` cases move to the Responses
    mock.
  - Existing `test_llm_tools` OpenAI cases move to the Responses mock. Ollama cases are unchanged.
- **Card UI:** `_call_openai` and `_call_openai_chat` omit `temperature` for GPT-6.x and send it for a model that
  supports it. Mocked.
- **UI assets:** no `"gpt-5-mini"` literal remains in `workspace.js`, `card.html` or `base.html`.
- **Opt-in live smoke test** (`RUN_LIVE_OPENAI=1`, skipped by default like the Ollama test): one real tool round
  trip per configured model.

**Local acceptance (not in the suite; costs money):**

- Run the campaign-2 agent-run eval on Sol and Terra (small n) and compare preservation metrics with the last
  gpt-5-mini run.
- One workspace session on a copy of a pilot manuscript with Sol: a few comment-driven edits and replies, saved
  and opened (read-only LibreOffice QA).

## 5. Out of scope

- Prompt changes or retuning for GPT-6.x. If the acceptance run shows behaviour changes, they go in the report
  and become a follow-up.
- Moving the card UI to the Responses API (it works on Chat Completions).
- Exposing `reasoning.effort` in settings, or per-task model routing.
- Streaming responses.
- Cost tracking or usage display.
- Rate-limit, cached-price and knowledge-cutoff fields (§2.5), until the owner supplies them.
- Ollama changes.

## 6. Risks

- **Behaviour drift.** The new models may follow the prompt differently (citation placeholders, numeric
  preservation, reply discipline). The acceptance eval is the check.
- **Cost.** Sol is ~5–8× gpt-5-mini per token. A long pilot run that cost $X on gpt-5-mini will cost roughly
  $5X–$8X. Terra (~4×/2.5×) or Luna (cheaper than gpt-5-mini) remain selectable.
- **Encrypted reasoning items** add payload size within a run. The 60K trim budget does not count them, because
  they are not part of the conversation. If they grow large, this shows up as latency, not errors.

## 7. Decisions for the owner (recommendations)

1. **Retired models in the list.** *Recommend:* remove the GPT-5 entries from the settings list and silently map
   saved choices to their replacements (§3.2), so nobody keeps using an old model by accident. *Alternative:* keep
   them listed as "(previous generation)" for a release.
2. **Reasoning effort.** *Recommend:* don't send it; use each model's default. *Alternative:* pin `low` for speed
   and cost, or `medium` explicitly. Exposing it in settings is out of scope.
3. **`store: false` on the Responses API.** *Recommend:* yes. It matches today's behaviour (Chat Completions isn't
   stored) and keeps manuscript text out of OpenAI's 30-day response storage.
4. **Reasoning items between tool calls.** *Recommend:* carry the encrypted reasoning items within an agent run
   (OpenAI recommends this for reasoning models with tools: better tool use and cache hits). They are kept in
   memory only. *Alternative:* don't carry them (simpler, but each step re-reasons from scratch).
5. **Default model for the eval harness.** *Recommend:* Sol, matching the product default, so evals measure what
   users run. *Alternative:* keep evals on Terra to contain cost.
