# Hardening H2 Spec: Chat & viewer UI fixes

**Status:** Approved 2026-11-18 (all three §6 recommendations) · implemented — [report](hardening_H2_report.md)
**Plan:** [Post-Stage-1 hardening plan](../hardening_plan.md) · **Depends on:** H1

---

## 1. Goal

Fix the three chat/viewer usability issues from the M9c re-pilot: the "Details" checkbox appears to do
nothing, agent replies show raw markdown, and edits only appear in the document when the run finishes.

## 2. Findings (2026-11-18)

### 2.1 "Details" checkbox — works, but its effect is off-screen

Reproduced in the browser on the pilot folder's persisted chat (turn 1: 91 tool steps; turn 2: the "why"
follow-up, 0 steps). Ticking Details **does** un-hide turn 1's step list — but that list sits ~4,800 px above
the visible part of the chat panel (panel viewport ~270 px tall, kept scrolled to the latest turn), and the
latest turn has no steps. So nothing visible changes. The wiring (`toggleChatDetails`) is correct; the
problem is discoverability: hidden steps leave no trace under a reply.

### 2.2 Agent replies show raw markdown

The model replies in markdown (`**bold**`, `- ` bullets, numbered lists). Since M9h the text keeps its line
breaks (`white-space: pre-wrap`), but markup shows literally (`**Abstract**`).

### 2.3 Edits appear only at the end of a run

`refreshDocument()` runs only after the run request returns. The 2 s progress poll already exists
(`GET …/agent/progress`, M9c-prep) but carries only `{tool, ok}` per step, and nothing re-renders the
document mid-run. A naive mid-run `GET /document` would also read the `DocumentModel` while the agent's
worker thread may be mutating it (no lock today).

## 3. Scope

### 3.1 Details: per-turn step summary

- Every agent reply that ran tools shows a compact, always-visible summary line under the text, e.g.
  **"▸ 91 tool steps (14 edits, 12 replies)"** (counts of `edit_paragraph` and `add_comment`/`add_comment_reply`;
  omitted when zero). Clicking it expands/collapses **that turn's** step list.
- The global **Details** checkbox keeps its meaning — expand/collapse **all** turns (persisted in
  `localStorage` as today) — and the summary arrow reflects each turn's state.
- Turns with no tool steps show no summary line.

### 3.2 Markdown rendering of agent replies

- New `static/js/chat_markdown.js` exposing `renderChatMarkdown(text) -> html`, loaded before `workspace.js`.
- **Escape first, then format** — no raw HTML, links, or images are ever produced from model text.
- Supported subset: paragraphs (blank line), single line breaks, `- ` / `* ` bullet lists (one nesting level
  by indentation), `1. ` numbered lists, `**bold**`, `*italic*` / `_italic_`, `` `inline code` ``, and `#`–`###`
  headings rendered as bold lines. Anything else stays literal text.
- Applied to agent `final_text` only (live result + history replay). User messages stay plain text
  (`pre-wrap`).

### 3.3 Live document refresh during a run

- **Server:** `GET …/agent/progress` adds `doc_revision` — the number of successful **mutating** tool steps so
  far this turn (`ToolSpec.mutating`, the flag the checkpoint policy already uses).
- **Thread safety:** `WorkspaceSession` gains a `document_lock` (`threading.Lock`). The agent loop holds it
  while executing each tool call (never during LLM calls — those are the slow part); `GET …/document` holds it
  while building the summary/blocks/comments (run off the event loop). Reads therefore always see a
  between-tool-calls state.
- **Client:** while polling, when `doc_revision` increases, re-fetch and re-render the document — at most once
  per poll tick, **silently** (no error toasts mid-run), **preserving the viewer's scroll position**. The final
  refresh after the run stays as today.

## 4. Tests

| Area | Test |
|------|------|
| Progress | `doc_revision` counts only successful mutating steps (read-only and failed steps excluded) — `tests/test_workspace_api.py` |
| Lock | Agent loop executes tools inside the provided lock (fake lock records enter/exit around the handler, not around the LLM call); `GET /document` acquires `document_lock` |
| Markdown | `renderChatMarkdown` cases run under Node via a pytest wrapper (`tests/test_chat_markdown.py`): bold/italic/code, bullet + numbered lists, headings, paragraphs/line breaks, and **HTML injection stays escaped** (`<script>`, `<img onerror>`, `[x](javascript:…)`) |
| Page | Workspace page loads `chat_markdown.js` before `workspace.js`; JS contains the per-turn summary hook |

Full suite green, 0 warnings. Manual: re-open the pilot folder → summary line under turn 1, click expands it,
Details expands all; a short agent run shows edits appearing in the viewer while it is still working.

## 5. Out of scope

- Streaming the model's reply text token by token; streaming partial tool output.
- Disabling manual paragraph editing during a run (not reported; current behaviour unchanged).
- Making the chat panel taller/resizable (the cramped ~270 px viewport contributed to 2.1; logged as a
  follow-up idea, not fixed here).
- Rendering markdown in user messages, comment cards, or the legacy card UI.
- H3 items (safety-net visibility, `altered_numbers` false positive).

## 6. Decisions for the owner (recommendations)

1. **Lock vs. snapshot for live refresh — lock.** A small per-session lock around tool execution is the least
   new machinery and makes every document read consistent. *Alternative:* the agent thread renders a document
   snapshot after each mutating step and `GET /document` serves it during runs (no lock, but a full render per
   edit and a second code path).
2. **Markdown: hand-rolled ~60-line renderer — yes.** No new dependency or CDN script; the escape-first subset
   is small enough to test exhaustively. *Alternative:* vendor a library (e.g. marked + DOMPurify) — richer,
   but two third-party scripts to keep safe and updated.
3. **Markdown tests under Node.** Node is installed here; the wrapper test **skips with an explicit reason** if
   `node` is missing (same pattern as the opt-in live tests), rather than adding a JS test framework.
   *Alternative:* no automated test for the renderer (manual only).
