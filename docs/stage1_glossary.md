# Stage 1 Glossary

**Single source of truth for canonical names introduced during Stage 1 implementation.**

Before introducing a new module, tool, route, config key, type, or JSON field, check this document. If a name already exists, reuse it. If you introduce a new name, add it here as part of the milestone report.

This file grows as each milestone completes. Empty sections are placeholders for future content.

---

## How to use this document

- **For me (the AI assistant):** Check this file before adding any new identifier in `src/` or `tests/`. After each milestone, append new names introduced by that milestone in the appropriate section, citing the spec.
- **For the project owner:** This is the place to spot naming inconsistencies before they propagate. If you see `read_paragraph` here but `get_paragraph` in code, that's a deviation worth flagging.

Naming conventions for new identifiers:

- **Modules:** snake_case, descriptive, scoped to package (`src/agent/tools.py`, not `src/tools.py`).
- **Tools (agent-callable):** snake_case verbs (`read_paragraph`, `edit_paragraph`, `export_document`).
- **Routes:** `/api/workspace/{resource}/{action}` for JSON; `/{page}` for HTML pages.
- **Config keys:** snake_case, namespaced by feature (`max_checkpoints`, `max_agent_steps`, `checkpoint_policy`).
- **Pydantic models / TypedDicts:** PascalCase (`ToolSchema`, `WorkspaceState`, `CheckpointMetadata`).

---

## Modules and packages

New Python modules created during Stage 1.

| Path | Purpose | Introduced in |
|------|---------|---------------|
| `src/agent/` | Agent tool layer package. | M1 |
| `src/agent/tools.py` | Tool handler implementations (wrap existing document/file code). | M1 |
| `src/agent/tool_schemas.py` | Canonical provider-neutral Pydantic input schemas (one per tool). | M1 |
| `src/agent/registry.py` | `name → ToolSpec` registry with `get_tool` / `list_tools`. | M1 |
| `src/agent/errors.py` | `ToolError` exception type. | M1 |
| `src/checkpoints.py` | `CheckpointStore` + `CheckpointMetadata`: snapshot save/restore/list/prune over `DocumentModel.to_dict()/from_dict()`. Standalone module (shared by M3 loop and M4 workspace). | M2 |
| `src/agent/messages.py` | Loop conversation types: `Message` (system/user/assistant/tool) + `ToolCall`. Distinct from the UI `ChatMessage`. | M3 |
| `src/agent/prompts.py` | `AGENT_SYSTEM_PROMPT` / `get_agent_system_prompt()` — task-oriented loop prompt (distinct from the card-UI suggestion prompt in `src/llm_prompts.py`). | M3 |
| `src/agent/llm_tools.py` | `AgentLLMClient` + `LLMToolResponse`: provider-neutral tool-calling client (OpenAI + Ollama). Does not touch `LLMHandler`/`llm_transport.py`. Applies special-Unicode protect/restore at the provider boundary (M9a). M9c-prep adds `trim_conversation` (oldest tool results stubbed past `context_token_budget`; provider copy only) and bounded OpenAI calls (120 s timeout); retries raised 0 → 3 after the M9d pilot (transient-drop resilience). H6: the OpenAI path uses the Responses API (`responses.create`, `store: false`); the card UI stays on Chat Completions. | M3 (M9d retries, H6 Responses API) |
| `src/agent/run_transcript.py` | `RunTranscript` + `new_transcript_path`: per-run JSONL trace under `.stet/runs/`, flushed per event, written even on crash. Diagnostic tooling added mid-M9d pilot. | M9d pilot |
| `src/agent/unicode_protection.py` | Special-Unicode protect/restore for the agent transport seam: `UNICODE_PROTECTION_MAP` (superset of the `llm_transport` card-UI map — adds `M9D_AGENT_ADDITIONS`: en/em-dash, ellipsis, non-breaking hyphen), `protect`/`restore`/`protect_arguments`/`restore_arguments`. Prevents the model corrupting `≥`/`±`/en-dash/… when re-typing paragraphs. | M9a (M9d dashes) |
| `src/agent/loop.py` | `AgentLoop` + policies/result types: drives the call→tool→result cycle. M9c-prep adds per-step INFO logging, intra-step cancel (with stub tool results for skipped calls), and a `live_steps` sink for mid-run progress. M9d-pilot adds a `transcript` sink + enriched per-tool logs. H2 adds an optional `tool_lock` held around each tool handler (never the LLM call). | M3 |
| `src/logging_config.py` | `configure_logging()` (called from `main.py`): enables INFO for `src.*` so the agent per-step trace emits, and filters the `/agent/progress` poll out of the uvicorn access log. | M9d pilot |
| `src/document_model/utils.py` (`find_run_start`) | Existing module; M9h adds `find_run_start(xml, before)` — last real `<w:r>`/`<w:r …>` start tag before an index (not `<w:rPr>`/`<w:rFonts>`/…). Used by field-code extract (parser) and restore (serializer). | M9h |
| `src/workspace/` | Workspace backend package. | M4 |
| `src/workspace/config.py` | `WorkspaceConfig` + `load_config`/`save_config`/`coerce_config`; code-default constants for `.stet/config.json`. | M4 |
| `src/workspace/folder.py` | `ensure_stet_dir`, `list_files`, `resolve_path` (contained path resolution). | M4 |
| `src/workspace/state.py` | `WorkspaceSession` + in-memory registry (`open_workspace`/`get_workspace`/…); `.stet/workspace.json` persistence; working-model snapshots in `.stet/working/` (`persist_working_model`/`sync_working_model`/`clear_working_model`, restore-if-unchanged in `open_document`, M9d). | M4 (M9d durability) |
| `src/workspace/chat_log.py` | `ChatTurn` dataclass + serialize/deserialize for UI turn log (`chat_turns` in `workspace.json`). | M7 |
| `src/workspace/render.py` | Pure document renderer: `render_document(model) -> list[Block]` (block-level paragraphs/table rows, inline track changes, comment boundary segmentation, RevisionStore diff overlay for in-session edits). No I/O/session. | M6a (M6b overlay) |
| `src/routes/workspace.py` | JSON API router (`/api/workspace/...`). | M4 |
| `src/workspace/preview.py` | The preview copy: `build_preview(model) -> (bytes, changes)` (serialize as Save would, then `rewrite_for_preview`: moves → `w:del`/`w:ins`, paragraph/comment/change markers), `serialize_to_bytes`, `change_authors`. A failed rewrite returns the unmarked copy (logged). | Stage 3 M3 |
| `src/workspace/page_view.py` | The page view: `find_soffice` / `soffice_path` (cached per app start), `make_pdf(docx_bytes)` (one at a time, 120 s timeout, Stet's own LibreOffice profile, newest 5 PDFs kept in the temp folder), `open_in_default_viewer`, `PageViewError(status, message)`. | Stage 3 M3 |

Frontend assets (not Python):

| Path | Purpose | Introduced in |
|------|---------|---------------|
| `templates/workspace.html` | Standalone three-panel workspace page (sidebar / document / chat); not a `base.html` extension. | M5 |
| `static/js/chat_markdown.js` | `renderChatMarkdown(text)`: escape-first safe markdown subset (paragraphs, line breaks, bullet/numbered lists, bold, italic, inline code, headings as bold lines) for agent chat replies. Loaded before `workspace.js`; also `require`-able from Node for tests. | H2 |
| `static/js/doc_editor.js` | Standalone TipTap paragraph editor for `/workspace`: `createParagraphEditor(elementId, initialHtml, { onSave, onCancel })`. Decoupled from the card UI. **Removed in Stage 3 M3** (last version at tag `editable-viewer-final`). | M6b (removed Stage 3 M3) |
| `static/js/preview.js` | `window.StetPreview`: renders the preview copy with docx-preview (`render`, `clear`, `active`), colours changes by author from the change markers, shades comments (`shadeComments`, CSS Custom Highlight API), `revealComment`, `revealParagraph`, `threadAt(event)`; fits the page to the pane width. | Stage 3 M3 |
| `static/vendor/docx-preview/` | Vendored docx-preview 0.4.1 and JSZip 3.10.2 with their licence files (no CDN). | Stage 3 M3 |
| `static/js/workspace.js` | Workspace client: open folder, file tree, open doc, agent chat run/confirm/cancel/clear, save / save-a-copy, settings, unsaved guard. M6a adds block/comments rendering + anchor↔comment click-linking. M6b adds per-paragraph edit/save via PATCH. M7 adds persisted turn log reload, details toggle, stop/clear, step links. M9b adds workspace-config load/save in the settings modal. M9c-prep adds live run progress (2 s polling of `agent/progress` while a run is in flight) and the context-token-budget field. H2 adds the per-turn step summary line (click to expand; Details expands all), markdown-rendered agent replies, and a silent mid-run document refresh when `doc_revision` grows. | M5 (M6a viewer, M6b edit, M7 chat, M9b config UI) |
| `static/css/workspace.css` | Workspace layout + document/tree/chat styling. M6a adds track-change, comment-highlight, comments-rail, and table-row styles. M6b adds paragraph edit affordance + editor toolbar styles. M7 adds chat toolbar, status banners, step links. | M5 (M6a viewer, M6b edit, M7 chat) |

---

## Agent tools

Tools callable by the agent loop. Document-bound tools receive a resolved `DocumentModel` (`requires_model`); filesystem-bound tools receive a `workspace_root` (`requires_workspace_root`). The LLM supplies only the JSON params in each tool's schema. Tools that change the in-memory model are flagged `mutating` (M3): `edit_paragraph`, `add_comment_reply`, `add_comment`, `remove_comment`, `resolve_tracked_changes` (H5) — these drive the `per_mutating_tool` checkpoint policy. The guarded file writers (`create_document`, `export_document`) are *not* `mutating` (they write files, not the model).

| Tool | LLM-facing params | Returns | Introduced in |
|------|-------------------|---------|---------------|
| `list_workspace_files` | _(none; workspace_root injected)_ | `{files:[{name,path,type,size_bytes}],count}` | M1 |
| `read_document` | `path` | `{path,paragraph_count,comment_count,thread_count,revision_count,title,author,tracked_change_count,tracked_change_authors}` (last two: tracked changes the file already carries — H5) | M1 (H5: tracked-change counts) |
| `read_file` | `path` | `{path,file_type,content,meta}` (pdf/xlsx/xls/csv/docx/rtf/pptx/txt/md) | M1 (M8: rtf/pptx/txt/md) |
| `create_document` | `path,overwrite` | `{path,created}` (guarded: `workspace_root` injected, containment + overwrite) | M1 (M2 guarded) |
| `list_comments` | `comment_filter` | `{threads:[{thread_id,root_comment_id,status,author,referenced_text,para_id,end_para_id?,context?,table_row?,table_header?,comment_count,comments}],count}`. H10: `para_id` / `end_para_id` locate the comment (end only for ranges across paragraphs or cells); cross-paragraph `referenced_text` joins cells of a row with ` \| ` and paragraphs with a newline (capped at 300 chars); `context` for point comments (`▮` marks the position); `table_row` / `table_header` for comments in a table. | M1 (H10: location) |
| `find_in_document` | `query,max_results` | `{query,matches:[{para_id,text,style}],count,truncated}` (case-insensitive, whitespace-tolerant substring search — the `para_id` discovery tool) | M5 (follow-up) |
| `read_paragraph` | `para_id` | `{para_id,text,display_text,style,formatting_summary,comment_ids,has_revisions,tracked_changes}`. `tracked_changes`: `[{change_id,kind,author,date,text}]` for changes the paragraph brought from the file (kind `insertion`/`deletion`/`formatting`/`paragraph_properties`); `has_revisions` covers Stet's in-session changes (H5). In a table cell, `table_cell: {row,column,paragraph,paragraphs}` (1-based; `paragraphs` is the cell's paragraph count) (Stage 3 M4) | M1 (H5: `tracked_changes`; Stage 3 M4: `table_cell`) |
| `edit_paragraph` | `para_id,new_text,track_changes,author,addresses_thread_id?` | `{para_id,applied,edit_count,track_changes,author}` + optional `removed_citations` (dropped `[CITATION_n]` placeholders), `restored_ranges` (numeric en-dash repairs), `altered_numbers` (numeric tokens changed/dropped — visibility, M9g), `addresses_thread_id` (comment-driven linkage), `removed_citation_texts` (visible text of each removed citation, same order — H3), `degraded_citations` (`[{placeholder, display_text}]` that saving would keep as static text, from `probe_field_degrades` — H3), `unchanged: true` + `note` when `new_text` equals the current text (H4). `altered_numbers` ignores `[CITATION_n]` digits (H3). | M1 (M9e: `addresses_thread_id`, `removed_citations`, `restored_ranges`; M9g: `altered_numbers`; H3: `degraded_citations`, `removed_citation_texts`) |
| `add_comment_reply` | `thread_id,text,author` | `{comment_id,thread_id,author,thread_edited}` + `note` when `thread_edited` is false (H4: whether the thread has an actual edit, via `thread_has_edit`; visibility only, the reply is always posted) | M1 (H4: `thread_edited`) |
| `add_comment` | `para_id,start,end,text,author` | `{comment_id,thread_id,para_id,start,end}` (new anchored root comment) | M2 |
| `remove_comment` | `comment_id` | `{removed,comment_id}` (root removes whole thread; reply removes itself) | M2 |
| `resolve_tracked_changes` | `action,para_ids?,authors?,change_ids?` | `{accepted\|rejected,by_kind,skipped:[{change_id,reason,para_id}],para_ids}`. Accept/reject existing tracked changes, untracked; refuses with no filter (whole document = `para_ids=["*"]`); paragraph-mark revisions and changes in paragraphs Stet does not model go to `skipped`; not for Stet's in-session edits. `mutating`. | H5 |
| `export_document` | `path,include_track_changes,overwrite` | `{path,include_track_changes}` + optional `degraded_citations` (`[{para_id, placeholder, display_text}]` kept as static text by the M9e safety net — H3; also returned by `POST …/save`) (guarded: `workspace_root` injected, containment + overwrite) | M1 (M2 guarded) |

---

## HTTP routes

JSON API endpoints and HTML page routes added during Stage 1.

| Method | Path | Purpose | Request shape | Response shape | Introduced in |
|--------|------|---------|---------------|----------------|---------------|
| `POST` | `/api/workspace/open` | Open/re-open a workspace folder | `{path}` | `{workspace_id, root, config, open_document, files}` | M4 |
| `POST` | `/api/workspace/{id}/close` | Close a workspace (warns on unsaved) | `{force}` | `{closed}` (409 `unsaved_changes` unless `force`) | M4 |
| `GET` | `/api/workspace/{id}/files` | Recursive user file tree | — | `{files, count}` | M4 |
| `GET` / `PUT` | `/api/workspace/{id}/config` | Read / update workspace config | `PUT`: partial config | `{config}` | M4 |
| `POST` | `/api/workspace/{id}/document/open` | Open a docx into the session | `{path, force}` (M5 follow-up adds `force`) | `{document}` (409 `unsaved_changes` if the current doc is dirty and `force` is false) | M4 (M5 `force`) |
| `POST` | `/api/workspace/{id}/document/close` | Clear the active document (workspace stays open) | `{force}` | `{closed}` (409 `unsaved_changes` if dirty and `force` is false; no-op if none open) | M5 (follow-up) |
| `GET` | `/api/workspace/{id}/document` | Active document summary + render blocks + comment threads | — | `{document, blocks, comments}` (M6a: `blocks` replaces the M5 `paragraphs` array; `comments` is the document-ordered thread list) | M4 (M5 `html`, M6a `blocks`+`comments`) |
| `PATCH` | `/api/workspace/{id}/document/paragraph/{para_id}` | Manual paragraph edit (pre-edit checkpoint + `edit_paragraph`). **Removed in Stage 3 M3.** | `{new_text, track_changes?, author?}` | `{document, block, unsaved_changes}` | M6b (removed Stage 3 M3) |
| `GET` | `/api/workspace/{id}/document/preview` | The preview copy of the open document | — | `.docx` bytes; header `X-Stet-Change-Authors` (JSON list of authors, indexed by the change markers); `Cache-Control: no-store` (400 without a document) | Stage 3 M3 |
| `GET` | `/api/workspace/page-view/available` | Whether LibreOffice was found | — | `{available}` | Stage 3 M3 |
| `POST` | `/api/workspace/{id}/document/page-view` | Make the page view PDF with LibreOffice | — | `{path, url}` (404 not installed, 409 one already running, 504 timeout, 500 no output, 400 without a document) | Stage 3 M3 |
| `GET` | `/api/workspace/page-view/{name}` | Serve a page view PDF from Stet's temp folder (name `page-view-<12 hex>.pdf` only) | — | PDF | Stage 3 M3 |
| `POST` | `/api/workspace/{id}/document/create` | Create a blank docx | `{path, overwrite}` | `{path, created}` | M4 |
| `POST` | `/api/workspace/{id}/save` | Save / save-as-copy (switches active doc) | `{path?, include_track_changes, overwrite}` | `{path, document, unsaved_changes}` | M4 |
| `POST` | `/api/workspace/{id}/agent/run` | Run the agent loop on a message | `{message, provider?, model?, api_key?, ollama_url?}` (M5 adds creds) | `{status, final_text, steps, pending_confirmation?, unsaved_changes, document}` | M4 (M5 creds) |
| `POST` | `/api/workspace/{id}/agent/confirm` | Resume after an overwrite pause | `{confirmed}` | same as `agent/run` | M4 |
| `GET` | `/api/workspace/{id}/agent/progress` | Live snapshot of the in-flight run (polled ~2 s by the UI) | — | `{running, step_count, doc_revision, steps: [{tool, ok}]}` (`doc_revision` = successful mutating steps this turn, H2) | M9c-prep |
| `GET` | `/api/workspace/{id}/checkpoints` | List checkpoints | — | `{checkpoints}` | M4 |
| `POST` | `/api/workspace/{id}/checkpoint/restore` | Roll back to a checkpoint | `{checkpoint_id}` | `{restored, document}` | M4 |
| `POST` | `/api/workspace/{id}/document/revert` | Discard unsaved changes: clear the working snapshot and re-parse the file from disk | — | `{document, blocks, comments}` | M9c (re-pilot UI fix) |
| `GET` | `/workspace` | Three-panel workspace UI shell (HTML page) | — | `templates/workspace.html` | M5 |
| `GET` | `/` | Default entry: 307 redirect to `/workspace` | — | redirect | M9c (route flip) |
| `GET` | `/legacy` | Legacy card UI upload page (fallback until removed) | — | `templates/index.html` | M9c (route flip; was `/`) |

---

## Config keys

Keys in `.stet/config.json` (workspace-level configuration; per-workspace only in Stage 1).

| Key | Type | Default | Allowed values / notes | Introduced in |
|-----|------|---------|------------------------|---------------|
| `config_version` | int | `1` | Schema version for forward-compatible migrations. | M0 |
| `max_checkpoints` | int | `30` | ≥ 1. FIFO prune when checkpoint count exceeds this. | M0 |
| `max_agent_steps` | int | `20` | ≥ 1. Hard cap on tool-call iterations per user message. | M0 |
| `checkpoint_policy` | str | `"per_agent_turn"` | `"per_agent_turn"` or `"per_mutating_tool"`. | M0 |
| `tool_error_policy` | str | `"report_and_skip"` | `"report_and_skip"` or `"stop_and_ask"`. Loop behavior on a non-confirmation tool error. | M4 |

**Resilience (M4):** missing file → defaults (written); missing key → code default; **invalid value → per-key default** (logged); unknown key → ignored.

---

## Types and protocols

Pydantic models, TypedDicts, dataclasses, and protocol classes shared across Stage 1 modules.

| Type | Defined in | Purpose | Introduced in |
|------|------------|---------|---------------|
| `ToolError` | `src/agent/errors.py` | Structured, recoverable tool failure (`code`, `message`, `to_dict()`). H3: the loop raises `invalid_arguments` when a call's arguments don't fit the handler signature. | M1 |
| `DocumentSerializer.probe_field_degrades` / `degraded_fields` | `src/document_model/serializer.py` | `probe_field_degrades(model, para_ids)`: per-paragraph dry run of the save's restore paths; returns the M9e safety-net degrades for those paragraphs (no file written). `degraded_fields`: degrades recorded during the last serialize/probe. | H3 |
| `ToolSpec` | `src/agent/registry.py` | Registered tool: `name`, `handler`, `input_schema`, `description`, `requires_model`, `requires_workspace_root`, `mutating`, `path_args`. | M1 (M3 adds `mutating`; M4 adds `path_args`) |
| `*Input` schema models | `src/agent/tool_schemas.py` | One Pydantic model per tool's LLM-facing params (e.g. `EditParagraphInput`, `AddCommentInput`, `RemoveCommentInput`, `FindInDocumentInput`). | M1 (M2 adds `AddCommentInput`/`RemoveCommentInput`; M5 follow-up adds `FindInDocumentInput`) |
| `CheckpointStore` | `src/checkpoints.py` | Save/restore/list/prune document snapshots in a directory (FIFO at `max_checkpoints`). | M2 |
| `CheckpointMetadata` | `src/checkpoints.py` | Snapshot descriptor: `checkpoint_id`, `created_at`, `label`, `sequence`. | M2 |
| `Message` / `ToolCall` | `src/agent/messages.py` | Loop conversation turn / a model-requested tool invocation (id, name, parsed arguments). | M3 |
| `LLMToolResponse` | `src/agent/llm_tools.py` | Normalized provider reply: assistant `text` + parsed `tool_calls`. | M3 |
| `AgentLLMClient` | `src/agent/llm_tools.py` | Provider-neutral tool-calling chat client (`provider`, `model`, `complete(messages, tools)`). H6: OpenAI calls go through `_openai_input` (system → `instructions`; tool calls/results → `function_call` / `function_call_output` items) and carry encrypted reasoning items between calls of one run, in memory only (`_reasoning_by_call`). | M3 (H6) |
| `llm_config.supports_temperature` / `llm_config.resolve_model` | `src/llm_config.py` | `supports_temperature(provider, model)`: the model's `supports_temperature` flag in `config/llm_providers.yaml`; unlisted OpenAI ids containing `gpt-5`/`gpt-6` → false; Ollama → true. Gates `temperature` on every OpenAI path. `resolve_model(provider, model)`: maps an id in the provider's `retired_models` to its replacement (INFO-logged once), passes other ids through; used by `AgentLLMClient` and `LLMHandler`. | H6 |
| `protect` / `restore` / `protect_arguments` / `restore_arguments` | `src/agent/unicode_protection.py` | Swap special Unicode ↔ `__UNICODE_*__` placeholders at the provider boundary; argument variants recurse over dict values + lists. Map is a superset of the card-UI map (`AGENT_ONLY_ADDITIONS` = `M9D_AGENT_ADDITIONS` dashes/ellipsis/nb-hyphen ∪ `M9F_AGENT_ADDITIONS` figure dash/hyphen/hbar/minus). `restore` also runs the M9f control-char boundary guard. | M9a (M9d, M9f dashes) |
| `build_server` / `call_registry_tool` / `MCP_TOOL_NAMES` | `src/mcp_server/server.py` | `build_server(workspace_root)`: low-level MCP server named `stet` whose tools are generated from the registry (name, description, `json_schema()`), limited to `MCP_TOOL_NAMES` (M1: `list_workspace_files`, `read_file`, `read_document`). `call_registry_tool`: dispatch with the loop's rules (inject `workspace_root`, resolve `path_args` in the folder, bind to the handler signature); result as JSON text with real characters; `ToolError` → MCP tool error with the loop's error JSON. | Stage 2 M1 |
| `python -m src.mcp_server --root <folder>` | `src/mcp_server/__main__.py` | Starts the MCP server over stdio for one workspace folder; stdout carries MCP messages only (logs on stderr); missing folder → exit code 2. | Stage 2 M1 |
| `MCP_TOOL_NAMES` (M2) / `call_registry_tool(name, arguments, session)` | `src/mcp_server/server.py` | M2: 13 tools — the three folder reads, `open_document`, the eight document tools and `export_document` (`create_document` not exposed). `call_registry_tool` now takes the server's `McpDocumentSession`: arguments pass through `unicode_protection.restore_arguments`; document tools get the open document as `model`; checkpoint before each mutating tool, `sync_working_model` after it; `export_document` checks `check_save_target` first and calls `mark_saved` after. | Stage 2 M2 |
| `open_document` (MCP tool) | `src/mcp_server/server.py` → `McpDocumentSession.open` | MCP-only (not in the registry). Args `path` (`.docx` in the folder), `discard_unsaved` (default false). Returns the `read_document` summary with counts from the open document, plus `restored_unsaved_work` (and `restored_saved_at`). | Stage 2 M2 |
| `McpDocumentSession` | `src/mcp_server/session.py` | Subclass of `WorkspaceSession` for the MCP server: state under `.stet/mcp/` (`working/` snapshots, `checkpoints/`), `persist()` a no-op (never writes `workspace.json`), default config (never reads/creates `config.json`). `for_folder`, `open`, `summary`, `require_document`, `checkpoint` (store created lazily), `check_save_target`, `mark_saved`. After a save the open document stays the original. | Stage 2 M2 |
| `INSTRUCTIONS` / `DESCRIPTION_OVERRIDES` / `FIELD_DESCRIPTION_OVERRIDES` | `src/mcp_server/guidance.py` | MCP server guidance for external models: `INSTRUCTIONS` (sent at connection; core rules within the first 512 characters, `INSTRUCTIONS_CORE_LIMIT`; total ≤ `INSTRUCTIONS_MAX_LENGTH` 2,500); MCP-only descriptions for `read_document`, `export_document` and `export_document.overwrite`. The registry and Stet's system prompt are unchanged. Also holds `open_document`'s description and schema. | Stage 2 M3 |
| `stet-mcp` | `stet_mcp.py`, `StetMCP.spec` → `dist/stet-mcp/` | Stet's MCP server as a stand-alone console program (PyInstaller one-folder build): `stet-mcp --root <folder>`, `stet-mcp --version`. Same server as `python -m src.mcp_server`; no window, web server or expiry date. | Stage 2 M4 |
| `stet_version` | `src/mcp_server/version.py` | `[project].version` from `pyproject.toml` (bundled copy in the packaged build); reported by `--version` and to MCP clients at connection. | Stage 2 M4 |
| `.mcpb` / `build_mcpb` | `packaging/mcpb/manifest.json`, `scripts/build_mcpb.py` | Claude Desktop extension: a ZIP of `manifest.json` (manifest 0.4, `binary` server, `--root` from the required `folder` setting) and `server/stet-mcp/`. `build_mcpb(binary_dir, out_path, version, platform)`; `python scripts/build_mcpb.py` → `dist/stet-<version>-<platform>.mcpb`. | Stage 2 M4 |
| Paragraph tools: `split_paragraph`, `merge_paragraphs`, `insert_paragraph`, `delete_paragraph`, `move_paragraph`, `set_paragraph_style` | `src/agent/tools.py`, `src/document_model/structure.py` | Tracked (by default) paragraph-structure changes written as Word's own revisions: inserted / deleted paragraph mark (split, insert, merge, delete), `moveFrom`/`moveTo` with named ranges (move), `pPrChange` (style). In the app's agent and over MCP. | Stage 2 M5 |
| `recorded_as` | `move_paragraph` result | How a tracked move was written: `"move"` (Word's move markup) or `"deletion_and_insertion"` (the paragraph held a tracked deletion, so, as in Word, it is deleted at the source and inserted at the destination). | Hardening H14 |
| `format_text` / `format_text_xml` | `src/agent/tools.py`, `src/document_model/structure.py` | Set (`true`) or remove (`false`) bold, italic, underline, superscript, subscript or highlight (a Word colour name or `"none"`) on exact text in a paragraph; `all_occurrences` for every occurrence. Tracked as Word does: runs split at the text's ends and `w:rPrChange` holding the previous run properties (removed again when the properties return to them). Built on the rebase; refused in citations/fields and tables. | Stage 3 M1 |
| table grid | `src/document_model/table_grid.py` | The one text form of a table the agent reads and writes: a title line, a header line `\| id \| c1 \| … \|`, then one line per row listing every grid column. Ids are positions: tables `t1…` in document order, rows `r1…` (pending rows included), columns `c1…` from `w:tblGrid`. `<` merged with the cell to the left, `^` merged with the cell above, `·` no cell; `<br>` between a cell's paragraphs; row labels `(header)`, `(deleted)`, `(inserted)`. | Stage 3 M5a |
| grid version | `table_version` in `table_grid.py` | First 8 hex characters of a sha1 over a table's rows, cells, merges, row changes and text, returned by `read_table`. `edit_table` and `delete_table` refuse a version that no longer matches, which keeps the positional ids safe. | Stage 3 M5a |
| `list_tables` | `src/agent/table_tools.py` | Every table's id, rows × columns, shortened first row, and the heading or caption above it. | Stage 3 M5a |
| `read_table` | `src/agent/table_tools.py` | A table (by id or any paragraph id in it) as the table grid, `max_rows` (default 50) rows from `start_row`, with the version, row count, `more_rows` and each cell's paragraph ids. | Stage 3 M5a |
| `edit_table` / `plan_table_edit` | `src/agent/table_tools.py`, `src/document_model/table_grid.py` | Compares an edited grid (whole table or the `rows` slice) with the table by ids. Cell text goes through the `edit_paragraph` diff; a left-out row is deleted, a `new` line inserts a row. Everything is checked first (`GridError`) and nothing is partly applied. Rows are tracked as Word writes them (`w:trPr/w:del` or `w:ins`, text and paragraph marks); a tracked deletion through a vertical merge is refused (`unsupported`), an untracked one adjusts the merge and keeps its text (`kept_merged_text`). `dry_run` and `track_changes` options. | Stage 3 M5a |
| `delete_table` | `src/agent/table_tools.py`, `src/document_model/table_structure.py` | Tracked: every row deleted, as Word records deleting a table. Untracked: the table removed. Refused while a row has a pending change, and untracked when the table holds a comment's start or end. | Stage 3 M5a |
| comment markup / `parse_comment_markup` | `src/document_model/comments.py` | `**bold**`, `*italic*`, `==highlight==` (yellow), nestable, in `add_comment` / `add_comment_reply` text; only paired markers count, `\*` / `\=` are literal. Returns the plain text and the formatted segments. | Stage 3 M1 |
| `Comment.text_segments` | `src/document_model/comments.py` | The formatted pieces of a new comment (`text`, `bold`, `italic`, `highlight`), written as one run each in `comments.xml`; `None` = one plain run. `Comment.text` holds the plain text. | Stage 3 M1 |
| preview copy | `src/workspace/preview.py` | A display-only `.docx` built from the open model as Save would write it, in a temp file, then rewritten for docx-preview: moves as deletion plus insertion, and zero-length bookmark markers `_stet_p_{paraId}` (paragraph), `_stet_c_{threadId}_s/_e` (comment), `_stet_r_{index}_{i\|d\|f}_{authorIdx}_s/_e` (change: inserted, deleted, formatted). Never written to the workspace folder; never changes the model. | Stage 3 M3 |
| page view | `src/workspace/page_view.py` | An exact-pages PDF of the open document from LibreOffice (`soffice --headless`, tracked changes and comments in the margin), made on demand when LibreOffice is installed (not bundled). Opened in the system PDF viewer by the desktop app (`Api.open_page_view`), in a new tab in a browser. | Stage 3 M3 |
| `Comment.display_segments` | `src/document_model/comments.py`, parser `_comment_display_segments` | Bold, italic and highlight of each run of a comment read from a file (adjacent runs with the same formatting merged; `None` when nothing is formatted). Display only: the serializer never uses it. `GET …/document` returns `segments` per comment from `text_segments`, else `display_segments`, only when their text equals the comment's text. | Stage 3 M3 |
| `text_mismatch` | `ToolError` code (`split_paragraph`, `format_text`) | The base copy's paragraph text, up to the position the change uses, differs from the text the agent was shown; the change is refused and nothing is modified (`_check_text_matches` in `structure.py`; logs positions and lengths, not text). | Hardening H15 |
| rebase / base copy | `apply_structure_change`, `{state_dir}/base/<hash>.docx` | How a paragraph tool works: the current work is saved to a base copy, its `document.xml` is changed by an XML transform, and the copy is parsed back into the same `DocumentModel` (`source_path` → the base copy). Later edits and saves patch the base copy; the original is never written. Base copies nothing refers to are removed on document open (`prune_base_copies`). | Stage 2 M5 |
| `state_dir` / `requires_state_dir` | `ToolSpec`, `AgentLoop`, MCP `_prepare_arguments` | The session's state folder injected into the paragraph tools: `.stet/` in the app, `.stet/mcp/` over MCP. | Stage 2 M5 |
| `mark_revision` / `has_moved_text` | `Paragraph` | A pending revision on the paragraph mark (`inserted`, `deleted`, `moved_from`, `moved_to`), shown by `read_paragraph`; whether the paragraph holds moved text (then `edit_paragraph` refuses it). | Stage 2 M5 |
| `build_info.json` / `STET_EXPIRES` | `src/build_info.py`, `Stet.spec`, `desktop_app.py` | Build-time settings bundled into the packaged desktop app. `STET_EXPIRES=YYYY-MM-DD` when running `pyinstaller Stet.spec` sets the last day a tester build opens; unset = never expires. `write_build_info`, `read_expiry`, `is_expired`. | H13 |
| `.stet/mcp/` | workspace folder | The MCP server's own state (checkpoints and unsaved-work snapshots), separate from the app's `.stet/` files (Stage 2 decision §4.2). Created on the first checkpoint or snapshot. | Stage 2 M2 |
| `no_document_open` / `unsaved_changes` / `original_protected` | `ToolError` codes (`src/mcp_server/session.py`) | MCP errors: a document tool called before `open_document`; `open_document` on another file while the open one has unsaved changes (without `discard_unsaved`); `export_document` to the open document's own file (copies only, Stage 2 decision §4.1). | Stage 2 M2 |
| `decode_unicode_escapes` | `src/agent/unicode_protection.py` | Replace literal `\uXXXX` escapes a model wrote as text with their characters (U+00A0 and up; surrogate pairs decode to one character; ASCII/control and lone-surrogate escapes left as written). Called first in `restore`. | H11 |
| `scrub_control_chars` / `CONTROL_TO_DASH` | `src/document_model/serializer_common.py` | Make text XML-safe without fusing: map a C0 control char equal to a dash's low byte back to that dash, else substitute a space (never drop). Used by `_sanitize_for_xml` (serialize) and `unicode_protection.restore` (boundary guard). | M9f |
| `normalize_run_breaks` / `denormalize_run_breaks` | `src/document_model/serializer_common.py` | Run-level `<w:tab/>` and text-wrapping `<w:br/>` are the characters `\t` / `\n` inside parser and serializer: normalized when `document.xml` is read (parser, serializer source cache, save), written back as elements on save. Every offset routine therefore counts them as text. Tab stops and page breaks untouched. | H4 |
| `thread_has_edit` | `src/agent/tools.py` | True when an applied edit named the thread in `addresses_thread_id` (record on the model, persisted in `to_dict` as `stet_edited_threads` since H7), or the reply's author has a pending tracked change in the thread's anchor paragraph. Feeds `add_comment_reply.thread_edited`. | H4 |
| `list_tracked_changes` / `resolve_paragraph_xml` / `changes_outside_paragraphs` | `src/document_model/tracked_changes.py` | Existing tracked changes in a `<w:p>`'s source XML: list them (`{change_id,kind,author,date,text}`), accept/reject a filtered subset (Word semantics, comment markers kept), and find changes in paragraphs the model does not contain. | H5 |
| `element_end` / `first_element` | `src/document_model/serializer_common.py` | Depth-counting end of an element (self-closing aware) / the first whole element of a tag. Used wherever `rPr`/`pPr` may contain a nested `rPrChange`/`pPrChange`. | H5 |
| `Paragraph.replace_text_keeping_revisions` | `src/document_model/paragraph.py` | Word-level replace that leaves existing deleted runs in place and keeps surviving inserted text's revision metadata; `DocumentModel.apply_edit` uses it for paragraphs with revision runs. | H5 |
| `DocumentModel._resolved_changes` | `src/document_model/model.py` | `para_id -> [(action, change ids)]` resolved this session; persisted in `to_dict`, replayed by the serializer on the source paragraph before any Stet diff. | H5 |
| `DocumentModel._plain_edited_para_ids` | `src/document_model/model.py` | Paragraphs edited untracked; the serializer rewrites only these from the model. Persisted in `to_dict` as `plain_edited_para_ids` (H7), so checkpoint restore and the working snapshot keep untracked edits in the saved file. | Stage 1 (H7: persisted) |
| `_deleted_field_xml` | `src/document_model/serializer_field_codes.py` | A field's XML in deleted form (`w:t` → `w:delText`, `w:instrText` → `w:delInstrText`) for use inside Stet's `<w:del>`; `None` if the field has its own revision marks, in which case `_restore_field_codes` deletes the display text instead and records a `degraded_fields` entry. A placeholder in deleted text is restored this way; one in inserted text stays inside its `<w:ins>`. | H8 |
| `_latest_revision_timestamps` | `src/document_model/serializer_revisions.py` | `para_id -> latest pending revision timestamp`; each rebuilt, inserted or deleted paragraph is dated by its own edits instead of the session's first revision. | H8 |
| `structural_problems` | `tests/docx_structure.py` | Test helper: lists OOXML problems Word repairs (`w:del` inside `w:del`, `w:t` or `w:instrText` under `w:del`, unbalanced fields). Used by the H8 tests and every H5 revision save test. | H8 |
| `DocumentModel._deleted_para_ids` | `src/document_model/model.py` | `para_id -> tracked?` for paragraphs removed by `DELETE_PARAGRAPH`; persisted in `to_dict`. The serializer marks exactly the tracked ones as deleted and removes the untracked ones; paragraphs the model never held (cell continuation paragraphs, text-box content) are untouched. | H9 |
| `DocumentModel._complex_cell_para_ids` | `src/document_model/model.py` | Read-only table cell paragraphs, persisted: since H16 only the complex cells recorded in snapshots and checkpoints saved before Stage 3 M4 (the parser no longer records any). `edit_paragraph`, `format_text` and `resolve_tracked_changes` refuse or skip them (H9: every cell with several paragraphs, a text box, a field or a nested table; Stage 3 M4: text-box cells only). | H9 (Stage 3 M4, H16) |
| `find_paragraph` / `ParagraphMatch` | `src/document_model/serializer_common.py` | Finds a `<w:p>` by `w14:paraId` and ends it at its own `</w:p>` (counting nested paragraphs, e.g. a text box's); returns a match with `start()`, `end()`, `group(0)` (whole paragraph), `group(1)` / `content` (inner XML) and `content_start`. Used everywhere a paragraph is located by id. | Hardening H16 |
| `strip_text_boxes` | `src/document_model/serializer_common.py` | Removes each `<w:txbxContent>` element from XML, for reads of a paragraph's own text, citations and comment references. | Hardening H16 |
| `_texts_outside_text_boxes` | `src/document_model/parser.py` | A run's `w:t` / `w:delText` elements that are not inside a text box; the paragraph's text excludes text-box content (read once, not as the box's two copies). | Hardening H16 |
| `_own` | `src/document_model/structure.py` | A run's elements of a tag outside any text box; the structure tools' run lengths, visible text and deleted-text conversion use it. | Hardening H16 |
| `Paragraph._run_offset` | `src/document_model/paragraph.py` | Maps a position in the model's text (with `[CITATION_n]` placeholders) to the position in the runs (which hold the citation's displayed text); a position inside a placeholder snaps to its nearer edge. Used by `insert_text` / `delete_text`. | Hardening H16 |
| `_diff_tokens` | `src/diff_core.py` | Word tokens for `compute_diff`, with each citation placeholder its own token; words are matched without trailing spaces, so a spacing difference is a separate insertion or deletion and a kept citation stays equal. | Hardening H16 |
| `_holds_text_box` | `src/agent/tools.py` | Whether a paragraph's source XML holds a text box without a `[TEXT_BOX_n]` marker (work saved before H17); `edit_paragraph` with empty text then clears the paragraph's text and keeps the box instead of deleting the paragraph. | Hardening H16 (H17) |
| `[TEXT_BOX_n]` marker | `src/document_model/parser.py` | Stands for a text box directly in a paragraph, in the text the agent is given (`plain_text`). The box's run XML is kept in `Paragraph.field_codes` with the citations; the visible text drops the marker. Removing it deletes the box, moving it moves the box. Boxes inside a tracked change or hyperlink have no marker. | Hardening H17 |
| `TEXT_BOX_MARKER_RE` / `PLACEHOLDER_RE` / `is_text_box_marker` | `src/document_model/serializer_common.py` | Patterns for a text-box marker, and for any citation placeholder or text-box marker; whether a placeholder is a text-box marker. | Hardening H17 |
| `top_level_text_box_runs` | `src/document_model/serializer_common.py` | `(start, end)` of each run holding a text box that is a direct child of a paragraph (not inside a tracked change or hyperlink); the boxes that get markers. | Hardening H17 |
| `Paragraph.text_box_markers` / `is_text_box_run` / `to_run_text` | `src/document_model/paragraph.py` | The paragraph's markers; whether a run is a marker run; text with citations as their display text and markers kept (the runs' text). | Hardening H17 |
| `Paragraph.display_offset` | `src/document_model/paragraph.py` | Maps a position in the agent's text (with placeholders and markers) to one in the visible text; a position inside one snaps to its nearer edge. `add_comment` uses it. | Hardening H17 |
| `_visible_text_with_box_markers` | `src/document_model/serializer_field_codes.py` | A paragraph's original visible text with each marked text box as its marker, the original side of the diff when a paragraph is rewritten. | Hardening H17 |
| `text_box_text` | `src/agent/tools.py` | A text box's text (first copy, one line per paragraph, deletions removed), listed by `read_paragraph` under `text_boxes`. | Hardening H17 |
| `_check_text_box_markers` / `removed_text_boxes` | `src/agent/tools.py` | `edit_paragraph` refuses unknown or repeated markers and markers in an added paragraph; `removed_text_boxes` lists the markers the edit dropped (boxes deleted). | Hardening H17 |
| `generate_durable_id` / `generate_text_id` / `is_valid_durable_id` | `src/document_model/utils.py` | New comment `durableId` (from `00000001` to `7FFFFFFE`) and paragraph `textId` (from `00000001` to `7FFFFFFF`) values, unique against existing ids; whether a `durableId` is in Word's range. Word collapses a comment with an out-of-range `durableId` to a point. `generate_hex_id` is for `rsid` values only. | Hardening H18 |
| `_plan_durable_id_repairs` / `_repair_durable_ids` | `src/document_model/serializer_comments.py` | On save, a new in-range value for each out-of-range `durableId` of a comment by Stet (author `STET_AUTHOR`, "Stet") in the source file, written into `commentsIds.xml` and `commentsExtensible.xml`; comments by anyone else are never changed. | Hardening H18 |
| `out_of_range_ids` / `saved_ids_in_word_range` | `tests/docx_structure.py`, `tests/conftest.py` | Test check, run on every file a test saves: every new comment `durableId` (including repaired ones) and `textId` is in Word's range. | Hardening H18 |
| `TableCell` | `src/document_model/model.py` | A table cell: `paragraphs` (every direct paragraph of the `w:tc`, each a full `Paragraph`); `text` joins their raw text with a space; `para_id` is the first paragraph's. `Table.rows` holds `TableCell`s, `Table.locate(para_id)` gives the 0-based `(row, column, paragraph)`. `from_dict` also reads the pre-M4 one-paragraph shape. Nested tables in a cell are not modelled. | Stage 3 M4 |
| `legacy_cell_paragraph` | `src/session_utils.py` | The card UI's view of a cell: one plain paragraph with the first paragraph's id and the cell's `text`, so the legacy cache keeps one entry per cell. | Stage 3 M4 |
| Blank-line rule in cells | `src/agent/tools.py` | `edit_paragraph` on a table cell paragraph refuses `new_text` that a blank line (`\n\n`) would split into several paragraphs (`invalid_argument`); paragraphs cannot be added inside a cell. An empty `new_text` deletes the paragraph's text. | Stage 3 M4 |
| `extract_form_fields` / `PDFParseResult.form_fields` | `src/file_parsers/pdf_parser.py` | Filled AcroForm fields of a PDF as `(dotted name, value)`, skipping empty, `Off` and non-text values; `to_markdown` lists them under `=== Form fields ===`. | H9 |
| `tests/eval/` (`metrics`, `cases`, `runner`) | `tests/eval/` | Opt-in guidance eval harness: mechanical preservation metrics (dash/numeric/citation), synthetic adversarial cases, and `run_eval(prompt, model, n, cases)` (hits the API; `RUN_EVAL`-gated). Not in the default suite. Campaign 2 additions: per-case `instruction`; G4 trap cases with the `no_new_quant_claims` metric (`new_quant_claims`); agent-run mode (`agent_cases.AgentCase`, `agent_runner.run_agent_eval`, `metrics.score_agent_run`: `scope_adherence`, `task_done`); `campaign2` CLI. | M9g (Campaign 2: hardening) |
| `AgentLoop` | `src/agent/loop.py` | Orchestrates a turn: `run(user_message, history)` / `resume(pending, confirmed, history)`. | M3 |
| `AgentResult` / `AgentStep` | `src/agent/loop.py` | Turn outcome (`messages`, `final_text`, `steps`, `status`, `pending_confirmation`) / one executed tool call. | M3 |
| `PendingConfirmation` | `src/agent/loop.py` | A paused guarded write awaiting overwrite confirmation (`tool_name`, `arguments`, `message`). | M3 |
| `CheckpointPolicy` / `ToolErrorPolicy` | `src/agent/loop.py` | Enums: `per_agent_turn`/`per_mutating_tool`; `report_and_skip`/`stop_and_ask`. | M3 |
| `WorkspaceConfig` | `src/workspace/config.py` | Per-workspace config dataclass (`config_version`, `max_checkpoints`, `max_agent_steps`, `checkpoint_policy`, `tool_error_policy`, `context_token_budget`). | M4 (M9c-prep budget) |
| `WorkspaceSession` | `src/workspace/state.py` | In-memory workspace state: root, config, checkpoint store, active document + path, conversation, chat turn log, pending confirmation, agent run/cancel flags, `run_live_steps` (mid-run progress, M9c-prep), `document_lock` (held by the agent per tool call and by `GET …/document`, H2), `run_llm_settings` (provider/model/api_key/ollama_url of the last `/agent/run`, reused by `/agent/confirm`; in memory only, never in `workspace.json`, H7), `restored_snapshot_saved_at` (set when `open_document` restored a working snapshot; returned as `restored_from_snapshot: {saved_at}` in the document summary and shown as a notice with "Discard them", H8). | M4 (M7 chat, H7, H8) |
| `ChatTurn` | `src/workspace/chat_log.py` | One UI chat cycle: user message, final text, status, step trace, optional pending confirmation, timestamp. Persisted in `workspace.json` `chat_turns`. | M7 |
| `Block` | `src/workspace/render.py` | One rendered document unit: `kind` (`"paragraph"`/`"table_row"`), `para_id`, `html`, `text`, `style`, `comment_ids`, `cells?`. Serialized into `GET /document`'s `blocks`. | M6a |

---

## Workspace layout

Files and directories inside a workspace folder. `.stet/` is the namespace Stet owns.

| Path | Purpose | Introduced in |
|------|---------|---------------|
| `.stet/` | Reserved namespace Stet owns; excluded from file scans. Safe to delete (loses session state + undo only) and to gitignore. | M0 |
| `.stet/workspace.json` | Session state: `{schema_version, open_document (workspace-relative or null), conversation (M3 messages, no system), chat_turns (M7 UI log, optional), updated_at}`. The in-memory model is not persisted here — unsaved edits live in `.stet/working/` (M9d). | M0 (location), M4 (schema), M7 (`chat_turns`) |
| `.stet/config.json` | Workspace configuration (see Config keys above). | M0 |
| `.stet/checkpoints/` | Agent `DocumentModel` snapshots; FIFO pruned at `max_checkpoints`. | M0 (layout), M2 (mechanism) |
| `.stet/working/` | Working-model snapshots of unsaved in-RAM edits, one JSON per open document (`<doc-hash>.json`, header carries `source_mtime`). Restored on re-open only if the source file is unchanged; cleared on same-path Save. Safe to delete (falls back to pristine parse). | M9d |
| `.stet/runs/` | Per-run agent transcripts (one JSONL per run, `run_start`/`assistant`/`tool_result`/`run_end`), flushed per event so a stopped/crashed run is still reviewable. Diagnostic only; safe to delete. | M9d pilot |

---

## Renames and aliases

If we ever rename something, record the old → new mapping here so older code, comments, or session transcripts remain interpretable.

| Old name | New name | Reason | Date |
|----------|----------|--------|------|
| _(empty)_ | | | |
