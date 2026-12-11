# Stage 2 Implementation Plan — MCP server

**Status:** Approved 2026-11-27 (§4: copies only; separate state) · M1 complete ([report](specs/stage2_M1_report.md)) · M2 complete ([report](specs/stage2_M2_report.md); `create_document` not exposed) · M3 complete ([report](specs/stage2_M3_report.md)) · M4 complete ([report](specs/stage2_M4_report.md); separate `stet-mcp` executable instead of an app mode; [user guide](connect_claude_chatgpt.md)) · M5 complete ([report](specs/stage2_M5_report.md); paragraph tools, added at the owner's request) · M6 complete for Claude Desktop ([report](specs/stage2_M6_report.md)), ChatGPT half postponed (owner, 2026-12-01: setup blocked at copying `stet-mcp` to `~/Applications`)
**Roadmap:** [Stage 2 — MCP Server Architecture](agentic_stet_roadmap.md#stage-2-mcp-server-architecture) ·
design decisions 2026-11-27 ([decision log](stage1_decision_log.md))
**Process:** as Stage 1 and hardening: one spec per milestone (`docs/specs/stage2_M{N}_spec.md`) → owner approval →
implement → full suite (0 warnings) → report, glossary, decision log, this plan → commit and push.

---

## 1. Goal

Claude Desktop and the ChatGPT desktop app can use Stet's existing tools to revise a Word manuscript on the user's
machine, with the same tracked-change fidelity as Stet's own app. Stet's app keeps working as today, with local and
cloud models.

**Done when:** the owner revises the synthetic test document (`Stet test/Editorial/test.docx`) from Claude Desktop
and from the ChatGPT desktop app, and the saved copy opens in Word with every change tracked and replies in place.

## 2. Design (decided 2026-11-27)

- **Transport:** local stdio only. The server is a process the client starts; no network port.
- **One engine, two front doors:** a new package `src/mcp_server/` exposes the tools in `src/agent/registry.py`
  over MCP. Stet's app, its agent loop and its routes are unchanged and do not go through MCP.
- **Explicit document sessions:** the client opens a document, edits it in memory, and saves with the existing
  `export_document`. One document open at a time, as in the workspace.
- **One folder:** the server is started with a workspace folder; every path is resolved inside it (existing
  `resolve_in_workspace` containment).
- **Guidance:** Stet's rules travel in tool descriptions and the MCP `instructions` field, not a system prompt.

## 3. Milestones

| # | Milestone | Scope (one line) | Est. |
|---|-----------|------------------|------|
| **M1** | Server skeleton and read-only tools | Approve and add the official MCP Python SDK; `python -m src.mcp_server --root <folder>` starts a stdio server; tools generated from the registry; the folder-level read tools work (`list_workspace_files`, `read_file`, `read_document`); tests with the SDK's in-memory client | 2–3 days |
| **M2** | Document sessions and editing tools | New `open_document` tool; all document tools (`list_comments`, `find_in_document`, `read_paragraph`, `edit_paragraph`, `add_comment_reply`, `add_comment`, `remove_comment`, `resolve_tracked_changes`) and `export_document`/`create_document` act on the open document; checkpoint before each mutating tool; unsaved work snapshotted after each mutating tool; inbound text cleaned (H11 escape decoding, control-character scrub) | 3–4 days |
| **M3** | Guidance for external models | Server `instructions` (most important rules in the first 512 characters, which the ChatGPT app reads first) and a review of tool descriptions for models that never see Stet's system prompt; no `__UNICODE_*__` placeholder text reaches external clients | 1–2 days |
| **M4** | Packaging and client setup | The packaged Stet app starts in MCP mode (`--mcp --root <folder>`), so users need no Python; a Claude Desktop extension (`.mcpb`) and a ChatGPT desktop config snippet; a short user guide for connecting both; macOS build verified, Windows steps documented | 2–3 days |
| **M5** | Paragraph structure tools | Added 2026-11-27 at the owner's request after the Claude Desktop pilot run ([spec](specs/stage2_M5_spec.md)): tracked split, merge, insert, delete, move and style change, written as Word's own revisions, in the app and over MCP | 3–4 days |
| **M6** | Stage 2 pilot | Owner runs the synthetic test document from Claude Desktop and from the ChatGPT desktop app; review of the saved copies against the known answers and the Stet-app runs; any fixes follow the spec cycle | owner run + review |

Total: about 2 weeks of implementation before the pilot.

### Milestone details

**M1 — Server skeleton and read-only tools**
- New dependency (needs approval in the M1 spec): `mcp` (official MCP Python SDK, MIT licence).
- Tool list and input schemas come from the registry (`ToolSpec.input_schema`), so names stay the glossary names and
  Stage 1 tool code is not touched.
- The server never writes `.stet/workspace.json` (the app's chat state).
- Tests: tool listing matches the registry; read tools return the same results as through the agent loop; paths
  outside the folder are refused.

**M2 — Document sessions and editing tools**
- `open_document(path)` parses the document and makes it the open document; returns the same summary as
  `read_document` plus whether unsaved work was restored (H8 behaviour). Opening another document with unsaved changes
  is refused unless the client passes `discard_unsaved: true`.
- Document tools called with no open document return a clear error naming `open_document`.
- Saving uses `export_document`, including its existing guards; the MCP front door additionally refuses the open
  document's original path (§4.1). Checkpoints and snapshots live under `.stet/mcp/` (§4.2).
- The agent loop's inbound handling (H11 decoding, control-character scrub) applies to MCP arguments too, via the
  existing `unicode_protection` functions; placeholder swapping does not apply (external models get real characters).
- Tests: open → edit → save round trip produces tracked changes and replies identical to the agent-loop path on
  `test.docx`; checkpoints written; unsaved-work snapshot restored after a simulated restart.

**M3 — Guidance for external models**
- Source: the current agent system prompt (`src/agent/prompts.py`), condensed. The prompt itself is unchanged for the
  app.
- Tests: instructions present at initialisation; first 512 characters contain the core rules (track changes by
  default, reply to each addressed comment, never retype citations, save a copy); no placeholder text.

**M4 — Packaging and client setup**
- The PyInstaller build (`Stet.spec`) gains an MCP entry mode; the desktop window does not open in that mode.
- Claude Desktop: `.mcpb` bundle pointing at the packaged binary, with the folder as a user setting.
- ChatGPT desktop app: `~/.codex/config.toml` entry (command, args), added via Settings → MCP servers.
- User guide: `docs/connect_claude_chatgpt.md` (install, choose folder, first prompt, where saved copies go).

**M5 — Paragraph structure tools** — see the [spec](specs/stage2_M5_spec.md).

**M6 — Stage 2 pilot** (Claude Desktop half run 2026-11-27 before M5; ChatGPT half postponed 2026-12-01 by the
owner: copying `stet-mcp` to `~/Applications` did not work. To revisit with the deferred distribution work, see the
decision log, 2026-11-28, "Official Claude / ChatGPT plugin listing deferred")
- Same prompt in both clients; the expected answers are those recorded for the 2026-11-27 local pilot
  ([H11 report](specs/hardening_H11_report.md)).

## 4. Decisions (owner, 2026-11-27)

1. **External clients save copies only.** Overwriting the document's original file through the MCP server is refused,
   whatever arguments the client passes. (The app's own Save is unchanged.)
2. **Separate state.** The MCP server keeps its checkpoints and unsaved-work snapshots under `.stet/mcp/`, so the app
   and an external client working in the same folder at the same time cannot interfere. The app does not show or
   restore MCP sessions.

## 5. Out of scope for Stage 2

- New document capabilities (tables, preview, anything in Stage 3); tools behave exactly as in Stage 1/hardening.
  Exception (owner, 2026-11-27): the M5 paragraph structure tools.
- A local HTTP address, chatgpt.com in the browser (remote server or OpenAI tunnel), live viewing of external edits in
  Stet's viewer, Stet's UI as an MCP client — all recorded as later options.
- Listing in the Claude or OpenAI plugin directories.
- Changing Stet's own agent loop, system prompt or routes; the legacy card UI.
- MCP resources and prompts (only tools and `instructions`).

## 6. Quality gates

Unchanged ([quality rule](../.cursor/rules/stage1-quality.mdc)): full suite before every commit, 0 warnings (baseline
1284 passed, 7 skipped, after H14); every new public function tested; the legacy card UI and `/workspace` tests keep passing.
New names go in the glossary.

## 7. Risks

- **External models ignore guidance** (e.g. untracked edits, no replies). Mitigated by tool defaults (tracked by
  default already) and M3; the pilot checks it.
- **Long documents in one tool result** may exceed what a client accepts. `list_comments` on the 22 Nov manuscript is
  ~16k characters; watched in M5.
- **Client behaviour changes quickly** (both vendors change MCP setup every few weeks). M4 documents the setup as
  checked on its date.
