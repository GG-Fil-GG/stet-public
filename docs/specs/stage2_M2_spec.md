# Stage 2 M2 Spec: Document sessions and editing tools

**Status:** Approved 2026-11-27 (`create_document` not exposed)
**Plan:** [Stage 2 implementation plan](../stage2_implementation_plan.md) · **Depends on:** M1, H12

---

## 1. Goal

An MCP client can open one Word document in the server's folder, read and revise it with Stet's document tools
(tracked edits, replies, comments), and save the result as a copy, with the same output as Stet's agent loop.
Unsaved work survives a server restart; the original file is never overwritten.

## 2. Findings (checked 2026-11-27)

- **Document tools** in the registry take an injected `model` (`requires_model`): `list_comments`,
  `find_in_document`, `read_paragraph`, `edit_paragraph`, `add_comment_reply`, `add_comment`, `remove_comment`,
  `resolve_tracked_changes` (the last five are `mutating`), and `export_document` (a file writer, not `mutating`).
  The loop checkpoints before each mutating tool under the `per_mutating_tool` policy.
- **Saving in the app** (`/save` route and the loop's `_finalize`): after `export_document` the document is marked
  clean and the open document **switches to the saved copy** (Save As). A same-path save clears the working snapshot.
- **`export_document` guards:** the target must be inside the folder; an existing file is refused with
  `overwrite_requires_confirmation` unless `overwrite=true`. In the app the user confirms; over MCP the client's model
  can pass `overwrite=true` itself (clients such as Claude Desktop ask the user to approve tool calls).
- **Working snapshots** (`WorkspaceSession`, M9d/H8): `open_document`, `persist_working_model`,
  `_load_working_model` (restore only if the source file's modification time is unchanged), `clear_working_model`.
  All paths derive from the `stet_dir` property; `persist()` writes `.stet/workspace.json`.
- **Inbound text:** `unicode_protection.restore_arguments` decodes `\uXXXX` escapes (H11), turns any placeholder back
  into its character, and scrubs control characters (M9f).
- **Config:** `load_config` writes `.stet/config.json` when missing.

## 3. Scope

### 3.1 Document session (`src/mcp_server/session.py`)

- `McpDocumentSession`: a subclass of `WorkspaceSession` that
  - overrides `stet_dir` to `<folder>/.stet/mcp`, so working snapshots go to `.stet/mcp/working/`;
  - overrides `persist()` to do nothing, so `.stet/workspace.json` (the app's chat state) is never written;
  - uses a `CheckpointStore` at `.stet/mcp/checkpoints/` with the default `max_checkpoints`; the app's
    `.stet/config.json` is not read or created.
  This reuses the app's open/restore/snapshot code without changing `src/workspace/state.py`.
- One session per server process, created by `build_server`. Nothing is written until the first `open_document`.

### 3.2 New MCP tool `open_document`

MCP-only (not added to the registry, so Stet's own agent is unchanged).

- Arguments: `path` (required, inside the folder, `.docx`), `discard_unsaved` (optional, default false).
- Opens the document via the session (unsaved work restored from `.stet/mcp/working/` when valid) and returns:
  `path`, `paragraph_count`, `comment_count`, `thread_count`, `revision_count`, `title`, `author` (from the open
  document), `tracked_change_count`, `tracked_change_authors` (from the file, as `read_document`), and
  `restored_unsaved_work` (true/false) with `restored_saved_at` when true.
- Another document open with unsaved changes → error `unsaved_changes` (message names `export_document` and
  `discard_unsaved`), unless `discard_unsaved: true`, which deletes that document's snapshot and opens the new one.
- The same document again → returns its summary without re-reading the file; with `discard_unsaved: true` it is
  re-read from disk and its snapshot deleted.
- Missing file → `not_found`; outside the folder → `outside_workspace`; parse failure → `parse_failed`.

### 3.3 Document tools and saving

- Exposed in this order: the three M1 tools, `open_document`, `list_comments`, `find_in_document`,
  `read_paragraph`, `edit_paragraph`, `add_comment_reply`, `add_comment`, `remove_comment`,
  `resolve_tracked_changes`, `export_document`. Names, descriptions and schemas from the registry, unchanged.
- The open document is injected as `model`. With no document open, these tools return error `no_document_open`
  naming `open_document`.
- Before each mutating tool: a checkpoint (label `before <tool>`). After it succeeds: the snapshot is updated
  (`sync_working_model`).
- `export_document`:
  - a target that resolves to the open document's own file → error `original_protected` ("save a copy under a new
    name"), whatever `overwrite` says;
  - otherwise the existing guards apply unchanged, including `overwrite=true` for an existing copy;
  - after a successful save: the document is marked clean and its snapshot deleted (the work is in the copy); the
    open document **stays the original** (unlike the app's Save As), so later saves can update the same copy with
    `overwrite=true`.
- All arguments of all tools pass through `unicode_protection.restore_arguments` before the call. Placeholder
  protection is not applied to results (external models get real characters, as in M1).

### 3.4 No change to existing code

The registry, tool functions, agent loop, `WorkspaceSession`, routes, app and legacy card UI are not modified.

### 3.5 Tests (`tests/test_mcp_server.py`, in-memory client, temporary copies of synthetic fixtures)

- Tool list: the 13 tools in order; registry tools keep the registry's schemas.
- `open_document` summary; `no_document_open` for each document tool before opening; `not_found` /
  `outside_workspace`.
- Round trip on `test_data/synthetic/test.docx`: open → `edit_paragraph` → `add_comment_reply` → `export_document`
  to a new name. The same calls made the way the agent loop makes them produce the same document when both outputs
  are parsed (paragraph text, tracked insertions/deletions, comment threads; timestamps aside).
- Checkpoints: one file per mutating call under `.stet/mcp/checkpoints/`; none for reads.
- Restart: after an edit, a new server on the same folder → `open_document` reports `restored_unsaved_work: true`
  and the edit is present. After a save, a new server opens the pristine original.
- `unsaved_changes` refusal and `discard_unsaved: true`; same-document reopen.
- `original_protected` for the original path (relative, `./` and absolute forms, with and without `overwrite`);
  `overwrite_requires_confirmation` for an existing copy, then success with `overwrite=true`.
- Inbound text: an `edit_paragraph` whose `new_text` contains `\u2265` stores `≥`.
- `.stet/workspace.json` and `.stet/config.json` are never created; the original file is byte-identical after the
  session.

## 4. Out of scope

- `create_document` — creates a blank document (authoring), outside Stet's scope since the 2026-11-26 direction;
  not exposed (owner, 2026-11-27; the plan's M2 row had listed it).
- A `close_document` tool, several open documents, undo/restore of checkpoints over MCP.
- Server `instructions`, description changes for external models (M3); packaging and client setup (M4).
- Showing MCP sessions in the app, or live viewing of external edits.
- Changing the app's Save As behaviour.

## 5. Acceptance

- New tests pass; full suite green with 0 warnings (baseline 1146 passed, 7 skipped).
- Optional owner check: from Claude Desktop (developer setting) open `Editorial/test.docx` in the `Stet test` folder,
  make one edit and save a copy that opens in Word with the change tracked.

## 6. Deliverables

- `src/mcp_server/session.py`, `server.py` (and `__init__.py` exports), tests.
- `docs/specs/stage2_M2_report.md`; glossary (`McpDocumentSession`, `open_document` MCP tool, `no_document_open`,
  `unsaved_changes`, `original_protected`, `.stet/mcp/`); decision log (open document stays the original after a
  save; `create_document` not exposed); plan status updated.
