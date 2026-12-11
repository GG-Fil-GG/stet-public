# Stage 2 M3 Spec: Guidance for external models

**Status:** Approved 2026-11-27 (description fixes in the MCP listing only)
**Plan:** [Stage 2 implementation plan](../stage2_implementation_plan.md) · **Depends on:** M2

---

## 1. Goal

A Claude or ChatGPT model that has never seen Stet's system prompt uses the MCP tools the way Stet's own agent
does: open the document, edit with tracked changes, reply to the comments it addresses, keep citations and numbers
intact, and save a copy.

## 2. Findings (checked 2026-11-27)

- **Server `instructions`:** the low-level `Server` takes `instructions=`; clients receive it at connection
  (`Client.instructions` in tests). OpenAI's MCP documentation (ChatGPT desktop app / Codex hosts): `instructions`
  is used as server-wide guidance, and "keep the first 512 characters self-contained so the most important guidance
  is available when Codex is deciding how to use the server" ([source](https://learn.chatgpt.com/docs/extend/mcp)).
  Clients differ in how they use `instructions`; every client sends tool descriptions and schemas to its model.
- **Stet's system prompt** (`src/agent/prompts.py`) holds the rules: inspect before editing; get `para_id` from
  `find_in_document`; tracked changes by default, author "Stet"; keep existing tracked changes unless asked;
  comment-driven edits set `addresses_thread_id` and get a reply, direct-instruction edits do not; reproduce
  `[CITATION_n]` tokens; keep tabs and line breaks; keep every number and range dash, add no quantitative claims;
  ask before overwriting; summarise at the end. It also explains `__UNICODE_*__` placeholders, which only Stet's
  own loop uses.
- **No placeholder text reaches MCP clients today:** placeholders are applied only inside Stet's model client
  (`AgentLLMClient`); MCP results carry real characters (M1), and no registry description or schema mentions them.
- **Registry descriptions** mostly read well without the prompt (`edit_paragraph`'s schema already explains
  `new_text`, citations and `addresses_thread_id`). Three are misleading for an external model:
  - `read_document` ("Parse a .docx and return a summary") — a model may take it for opening the document;
  - `export_document` ("Serialize the open document to a .docx at a path") — says nothing about copies only;
  - `export_document.overwrite` ("Requires explicit confirmation") — over MCP nobody confirms unless the model asks.

## 3. Scope

### 3.1 `src/mcp_server/guidance.py` (new)

- `INSTRUCTIONS`: the server instructions, condensed from the system prompt. The **first 512 characters** stand
  alone and carry the core rules. Draft:

  > Stet revises existing Word (.docx) manuscripts with real tracked changes. Workflow: open_document, then
  > list_comments / find_in_document / read_paragraph, then edit_paragraph with the full revised paragraph (tracked
  > by default; leave author unset), then export_document to a NEW file name (the original is never overwritten).
  > When an edit answers a reviewer comment, set addresses_thread_id and add a short add_comment_reply. Copy every
  > [CITATION_n] token and every number exactly.

  After the first 512 characters, the remaining prompt rules in short form: never guess a `para_id`; no reply for
  edits on the user's direct instruction; what `[CITATION_n]` stands for and what to do with `degraded_citations`;
  keep years, percentages and range dashes, add no quantitative claims; keep tabs and line breaks; keep existing
  tracked changes, `resolve_tracked_changes` only when the user asks; ask the user before `overwrite=true`; write
  special characters (≥, ±, –) as the characters themselves; reference files are read with `read_file`; finish with
  a short summary naming the saved copy. Total length at most 2,500 characters.
- `DESCRIPTION_OVERRIDES`: MCP-only descriptions for `read_document` (summary without opening; call
  `open_document` to read or edit) and `export_document` (save a copy with tracked changes and comments under a new
  path; the original is never overwritten).
- `FIELD_DESCRIPTION_OVERRIDES`: `export_document.overwrite` → "Replace an existing copy at this path. Ask the user
  before setting this."
- The `open_document` description and schema move here from `server.py` (text unchanged).

### 3.2 `server.py`

- `build_server` passes `INSTRUCTIONS` to the server.
- The tool listing applies the overrides; everything else in the listing comes from the registry as before.

### 3.3 No change to existing code

The registry descriptions and schemas, the system prompt, the agent loop and the app are unchanged: the overrides
apply only to the MCP listing.

### 3.4 Tests (`tests/test_mcp_server.py`)

- The client receives `INSTRUCTIONS` at connection (in-memory and stdio subprocess).
- The first 512 characters contain `open_document`, `edit_paragraph`, `tracked`, `export_document`, "never
  overwritten", `addresses_thread_id`, `add_comment_reply`, `[CITATION_n]`, "number"; total length ≤ 2,500.
- No `__UNICODE_` text in the instructions, any tool description or schema, or the results of an open → read →
  edit → read sequence on `test_data/synthetic/dash_family.docx` (which shows the real en dash).
- The listing uses the overrides for `read_document`, `export_document` and `export_document.overwrite`; all
  other tools and fields equal the registry; the registry's own descriptions are unchanged.

## 4. Out of scope

- Changing Stet's system prompt, registry descriptions or the app's behaviour.
- Removing absolute paths from tool results (M2 report observation).
- MCP prompts or resources; per-client variants of the instructions.
- Measuring how well external models follow the guidance — that is the M5 pilot.

## 5. Acceptance

- New tests pass; full suite green with 0 warnings (baseline 1177 passed, 7 skipped).
- Optional owner check: Claude Desktop (developer setting) shows the Stet server's tools; a first prompt such as
  "Address the comments in Editorial/test.docx" leads the model to call `open_document` first.

## 6. Deliverables

- `src/mcp_server/guidance.py`, `server.py`, tests.
- `docs/specs/stage2_M3_report.md` (with the final instructions text); glossary (`INSTRUCTIONS`,
  `DESCRIPTION_OVERRIDES`, `FIELD_DESCRIPTION_OVERRIDES`); decision log if a choice arises; plan status updated.
