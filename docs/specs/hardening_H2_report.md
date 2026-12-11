# Hardening H2 Report: Chat & viewer UI fixes

**Status:** Complete
**Spec:** [hardening_H2_spec.md](hardening_H2_spec.md) (approved 2026-11-18 with all three §6 recommendations)
**Plan:** [Post-Stage-1 hardening plan](../hardening_plan.md)
**Date:** 2026-11-18

---

## 1. What was done

- **Details / step summary.** Every agent reply that ran tools now shows an always-visible line under the
  text — e.g. **"▸ 91 tool steps (14 edits, 12 replies, 1 failed)"** (edits = successful `edit_paragraph`,
  replies = `add_comment_reply`, comments = `add_comment`, failed = steps with an error; zero counts omitted).
  Clicking it expands/collapses that turn's step list; the **Details** checkbox still expands/collapses all
  turns and updates every summary's arrow.
- **Markdown in agent replies.** New `static/js/chat_markdown.js` (`renderChatMarkdown`) renders the spec's
  escape-first subset; applied to live results and history replay. User messages stay plain `pre-wrap` text.
- **Live document refresh.** `GET …/agent/progress` now returns `doc_revision` (successful mutating steps so
  far). While polling, the client re-fetches and re-renders the document when it grows — silently, keeping
  the viewer's scroll position, and skipped while a manual paragraph editor is open. Reads are made safe by
  `WorkspaceSession.document_lock`, which the agent loop holds around each tool handler (including the
  confirmed-overwrite path in `resume`) and `GET …/document` holds while rendering (now off the event loop).

## 2. Files touched

| File | Change |
|------|--------|
| `src/workspace/state.py` | `WorkspaceSession.document_lock` |
| `src/agent/loop.py` | `AgentLoop(tool_lock=…)` (default `nullcontext()`); held around `spec.handler` in `_execute_tool_call` and `resume` |
| `src/routes/workspace.py` | `_build_loop` passes the session lock; `get_document` → `_document_snapshot` under the lock via `asyncio.to_thread`; progress adds `doc_revision` (`_is_mutating`) |
| `static/js/chat_markdown.js` | New renderer |
| `static/js/workspace.js` | `stepsSummaryText` / `setStepsOpen` / summary button in `renderSteps`; `toggleChatDetails` drives summaries; `agentTextHtml`; `refreshDocument({ silent })`; `startProgressPolling` live refresh |
| `static/css/workspace.css` | Markdown block styles inside `.ws-msg-text` (replaces `pre-wrap` there); `.ws-steps-summary` |
| `templates/workspace.html` | Loads `chat_markdown.js` before `workspace.js` |
| Tests | `tests/test_chat_markdown.py` (new, 17); `TestToolLock` (3) in `test_agent_loop.py`; `doc_revision` + `TestDocumentLock` (3) in `test_workspace_chat.py`; page tests (3 new, 1 updated) in `test_workspace_page.py` |
| Docs | Spec status, plan, glossary (`chat_markdown.js`, `tool_lock`, `document_lock`, `doc_revision`, `workspace.js` row) |

## 3. Deviations from spec

- **Test location:** the progress tests live in `tests/test_workspace_chat.py` (where the existing
  `agent/progress` tests are), not `tests/test_workspace_api.py` as the spec's table said.
- **Summary counts:** besides edits and replies, the line also shows new comments and failed steps (same
  rule: omitted when zero). Small, and it surfaces failures that were previously only visible with Details on.
- **Live refresh is skipped while a manual paragraph editor is open** (re-rendering would discard the user's
  in-progress edit). Not in the spec; the final post-run refresh behaves as before.

## 4. New names added to the glossary

`static/js/chat_markdown.js` (`renderChatMarkdown`), `AgentLoop(tool_lock=…)`, `WorkspaceSession.document_lock`,
`doc_revision` in the progress response.

## 5. Decisions made mid-implementation

None beyond §3.

## 6. Test results

- **Full suite:** `.venv/bin/python -m pytest tests/` → **907 passed, 2 skipped, 0 warnings** (was 881; +26).
  Skips: the opt-in Ollama and `RUN_EVAL` live tests (unchanged). The Node-backed markdown tests ran (Node
  v22.5.1 installed).
- **Manual, browser (local server):**
  - Pilot folder: turn 1 shows "▸ 91 tool steps (14 edits, 12 replies, 1 failed)"; clicking expands/collapses
    it; Details toggles all. The persisted replies render as markdown (nested bullets, bold, paragraphs).
  - Throwaway copy of the synthetic fixture, real OpenAI run (3 edits + 3 replies, 16 steps): tracked
    insertions appeared in the viewer at **52 s and 69 s while the run was still in progress**; the final reply
    rendered with a bold heading and bullet lists. The pilot folder's chat log was not touched.

## 7. Related issues found (not fixed — out of scope)

- **Tool calls with missing/unknown arguments crash the run.** `_execute_tool_call` only catches `ToolError`;
  a model call like `read_document()` without `path` raises `TypeError` from the handler and the whole run
  ends with a server error instead of feeding the error back to the model. Found while writing `TestToolLock`.
  Candidate for H3 or a small follow-up.
- **Cramped chat panel** (~270 px tall in the pilot window) — from the spec's out-of-scope list; still a
  usability limit, especially with Details on.

## 8. What to watch next

- Live refresh re-renders the whole document per new edit; fine at pilot size (336 blocks). Watch for jank on
  much larger manuscripts.
- Next milestone: **H3** — safety-net visibility + `altered_numbers` false positive.
