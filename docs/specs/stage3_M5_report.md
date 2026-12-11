# Stage 3 M5a Report: Tables — the table grid (view, cell text and rows)

**Spec:** [stage3_M5_spec.md](stage3_M5_spec.md) · **Date:** 2026-12-03 · **Status:** M5a complete; M5b (columns,
merges, splits) needs its own spec

## 1. Outcome

- **The agent works on a table as a table.** `list_tables` lists every table with its size, first row and the
  heading or caption above it. `read_table` shows a table (or a 50-row slice) as the grid of spec §3, with a version
  and each cell's paragraph ids. `edit_table` takes the edited grid back and turns it into tracked changes.
  `delete_table` deletes a whole table. All four tools are in the app's agent and over MCP (24 tools).
- **Through the grid the agent can** edit cell text (each changed cell paragraph goes through the `edit_paragraph`
  diff, so only changed words are tracked), delete a row (leave its line out) and insert a row (a `new` line). It
  can also ask for a dry run. Every check runs before anything is applied, and a refusal names the row and column.
- **Rows are tracked as Word tracks them:** a deleted row has the row's deletion mark, its text deleted and its
  paragraph marks deleted. An inserted row has the row's insertion mark and inserted text and paragraph marks, and
  copies the formatting of the row next to it.
- **Rows through vertical merges follow the owner's decisions** (spec §7):
  - With tracking on, deleting a row that holds part of a vertically merged cell is refused (code `unsupported`),
    because Word cannot track it.
  - With `track_changes=False`, the row is removed and the merge adjusted. A merged cell's text moves to the part
    that remains, and the result reports it in `kept_merged_text`.
  - A new row inserted inside a merge must have `^` in that column and joins the merge.
- **`resolve_tracked_changes` now resolves rows:** accepting a deleted row removes it, and rejecting it removes the
  mark and restores the text. Accepting an inserted row keeps it, and rejecting it removes the row. This also fixes
  rows Word marked in existing files: before, accepting left an empty row still marked deleted. When accepting
  removes the last row of a table, the table is removed, as in Word.
- **Table hints:**
  - `find_in_document` matches in cells carry `table_cell {table, row, column}` and a note to use `read_table`;
  - `read_paragraph`'s `table_cell` gains `table`, `row_id` and `grid_column`;
  - comment locations gain `table`.

## 2. Verified in Microsoft Word

The synthetic Word-step file (spec §5), changed through Stet's tools on a copy:
- a cell edit and a tracked row deletion in one table;
- a tracked row insertion in another;
- a tracked `delete_table`;
- a tracked insertion inside a vertical merge;
- an untracked deletion of the first row of a merge, whose text was kept.

Opened in Word through AppleScript (each copy closed without saving):

| Check | Result |
|---|---|
| Open | No repair prompt |
| Revision list | 6 revisions, all in the intended rows and table |
| Accept all | The expected tables (10 tables; the deleted table gone, the deleted row gone, the new rows kept, the merges intact) |
| Reject all | Every table as in the source |

## 3. Browser check (synthetic file)

In the Cursor browser against `uvicorn main:app`, with the Word-step file in a fresh workspace. The agent (OpenAI)
was asked to delete the row "Delete this row" in the first table and add a row "New row / 15 / n" below "Insert
below" in the second. It made both changes, tracked, in 5 tool steps.

The preview shows the deleted row's text struck through and the new row's text in insertion colour (A). The agent's
reply is in B. After Save, the file had no structural problems: the grid showed `r3 (deleted)` in the first table and
`r3 (inserted)` in the second. Accepting through Stet left 3 and 4 rows.

![A: preview after the agent run](stage3_M5/A.png)

![B: the agent's reply](stage3_M5/B.png)

## 4. Local files (counts only)

23 files and 163 tables, on copies:

| Check | Result |
|---|---|
| `read_table` then `edit_table` with the same grid gives no changes | 163 of 163 |
| Tables given a tracked row deletion and insertion | 163 |
| Tables where a deletion was first refused because of a vertical merge (another row was then used) | 16 |
| Files that parse after the edit | 23 of 23 |
| Files with structure problems after the edit | 2 (both already in the source files, §8) |
| Files with structure problems after accepting all | 0 |
| Pending row changes after accepting all | 0 |
| Tables with the expected rows after accepting all | 162 of 162, plus one one-row table removed as intended |

The probe first reported 11 tables with unexpected rows after accepting. Three were a mistake in the probe itself: it
deleted the row it then inserted after. The other eight were tables shifted by one after a file's one-row table. That
table showed a real bug: accepting the deletion of its only row left an empty table, which is invalid in Word. Stet
now removes the table, as Word does (§1), and a test covers it.

## 5. Changes

- `src/document_model/table_layout.py` (new): grid layout of a row's cells (`gridBefore`, `gridSpan`, `vMerge`),
  rows kept in the model, a row's tracked change, header rows, grid widths.
- `src/document_model/model.py`: `TableCell` gains `grid_col`, `span` and `v_merge`. `Table` gains `row_changes`,
  `header_rows`, `grid_width` and `cell_at`. Work saved before M5 loads with no merges and no row changes.
- `src/document_model/parser.py`: tables are read through `row_layout` and record row changes and header rows.
- `src/document_model/table_grid.py` (new): rendering and parsing the grid (escapes, `<br>`, markers), the version,
  row ranges, and `plan_table_edit`, which compares an edited grid with the table by ids and raises `GridError` for
  every refusal in spec §4.3.
- `src/document_model/table_structure.py` (new): the XML changes (tracked row deletion, row removal with merge
  adjustment, building a new row, deleting a table, resolving a row), built on the paragraph tools' rebase.
- `src/agent/table_tools.py` (new): `list_tables`, `read_table`, `edit_table`, `delete_table`.
- `src/agent/tools.py`: row resolution in `resolve_tracked_changes` (now given the state folder; the result counts
  `row_deletion` and `row_insertion` and lists `rows`); the table hints.
- `src/agent/tool_schemas.py`, `src/agent/registry.py`, `src/mcp_server/server.py`,
  `packaging/mcpb/manifest.json`: the four tools; `resolve_tracked_changes` mentions rows.
- `src/mcp_server/guidance.py`, `src/agent/prompts.py`: one tables line each (MCP instructions now 2,462 of 2,500
  characters).

## 6. Tests

`.venv/bin/python -m pytest tests/`: **1626 passed, 7 skipped, 0 warnings** (baseline 1557). The 7 skips are the
expected opt-in live/local tests.

- New `tests/test_table_grid.py` (69 tests):
  - grid text (escapes, `<br>`, markers, row ranges);
  - the model and old snapshots;
  - `read_table` on simple, merged, uneven, header and tracked-row tables;
  - the table hints;
  - cell edits (tracked, untracked, formatting and comments kept);
  - rows: first, middle and last, tracked and untracked, slices, inside merges, kept merged text, dry run, saved and
    structure-checked, accepted and rejected;
  - every refusal;
  - `delete_table`;
  - resolving Word-marked and Stet-marked rows, including removing an emptied table;
  - the registry and MCP wiring.
- Updated: the pinned tool lists (`test_agent_tools.py`, `test_mcp_server.py`, `test_text_formatting.py`) and the
  `read_paragraph` `table_cell` test (new fields).
- The legacy card UI tests (`test_integration.py`, `test_routes.py`) pass unchanged.
- Builds: desktop app, `stet-mcp` (2.0.0; `tools/list` returns 24 tools including the four table tools) and
  `stet-2.0.0-darwin-arm64.mcpb` rebuilt.

## 7. Deviations from the spec

- **Accepting the deletion of a table's last row removes the table** (found by the local check; Word does the
  same). The spec did not mention it.
- **Deleting every row untracked through `edit_table` is refused**, with a pointer to `delete_table`. Tracked, it is
  allowed and is the same as a tracked `delete_table`.
- **`·` is refused in a new row.** A new row gets no `gridBefore`/`gridAfter`, so it lists real cells in every
  column.
- **"Accept/reject in the workspace"** (spec §4.6): the workspace has no accept/reject control for existing changes.
  Rows are resolved through `resolve_tracked_changes`, which the app's agent and MCP use.

## 8. Observations (not changed)

- **Two local files already contain a deletion nested inside a deletion** (`w:del` in `w:del`). Stet's edits leave
  it as it was. Not checked in Word.
- **A pending deleted row shows empty cells in the grid,** because cells show their current text (spec §3.1). The
  agent sees that a row is deleted but not what it said, unless it reads a paragraph.
- **Nested tables and `w:hMerge`** (an old form of horizontal merge) are not modelled. The local files have neither.
- **The pending-row refusal asks the agent to resolve the row first.** In the app that means
  `resolve_tracked_changes`, which also accepts or rejects that row's text changes.
