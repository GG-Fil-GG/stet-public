# Stage 3 M5 Spec: Tables — the table grid (M5a: view, cell text and rows)

**Status:** Approved 2026-12-03 (decisions in §7); Word step done (§5); M5a complete 2026-12-03
([report](stage3_M5_report.md)); M5b needs its own spec
**Plan:** [Stage 3 plan](../stage3_implementation_plan.md) M5 · **Roadmap:**
[Tables](../agentic_stet_roadmap.md#tables) · **Known gap:** [hardening plan](../hardening_plan.md#known-gaps)
("Table structure cannot be changed", exit re-pilot 2026-11-23)

---

## 1. Goal

The agent works on a table as a table. It reads a whole table (or a slice of a long one) as a text grid, edits that
grid, and Stet turns the edited grid into tracked changes written the way Word writes them. M5 is split in two:

- **M5a (this spec):** the grid, reading tables, table hints in the existing tools, editing cell text and adding and
  deleting rows through the grid, deleting a whole table, and accepting and rejecting row changes.
- **M5b (own spec, after the Word step in §5):** columns, merging and splitting cells, through the same grid. §6
  records what is already settled for it.

The grid is designed so M5b adds operations without changing what the agent reads or how it writes.

## 2. Starting point

- **What the agent sees of a table:** one cell paragraph at a time. `find_in_document` matches cell paragraphs
  without saying they are in a table; `read_paragraph` gives the row and the cell's position in its row
  (`table_cell`); `list_comments` gives a comment's row and header row. No tool shows a whole table, and only
  `edit_paragraph`, `format_text` and `add_comment` work in cells. Agents in the re-pilot edited cells without
  realising they were in a table.
- **Table model** (`Table.rows`, rows × `TableCell`, M4): it records neither merged cells (`w:gridSpan`
  horizontally, `w:vMerge` vertically) nor row-level tracked changes (`w:trPr/w:ins`, `w:trPr/w:del`). The "column"
  in `read_paragraph` is the cell's position in its row, which differs from the grid column when a row merges cells.
- **Tracked rows already in files are not handled.** In a row Word marked as deleted:
  - accepting through Stet leaves an empty row, still marked deleted;
  - rejecting restores the text but keeps the row's deletion mark, so Word still shows the row as deleted.
- **Local files** (counts only; 23 files, 163 tables, 2,874 rows):
  - 61 tables merge cells across columns and 58 merge cells down rows; 4 have rows of uneven length; none has a
    nested table;
  - 49 rows carry a tracked deletion by Word and 1 a tracked insertion; no file has a tracked column or cell change
    (`w:cellIns`, `w:cellDel`, `w:cellMerge`).
- **How Word writes a tracked row deletion**, the same in all 49: a `w:del` in the row's properties (`w:trPr`),
  every cell's text in `w:del`/`w:delText`, and every paragraph mark in the row marked as deleted.
- **Built on:** the paragraph tools' rebase (`apply_structure_change`: an XML change on a base copy, then re-read),
  as `split_paragraph` and `format_text` are, and the `edit_paragraph` word-level diff for cell text.

## 3. The table grid

The grid is the one text form of a table the agent reads and writes. Example:

```
Table t2 · 4 columns · rows r1–r4 of 4 · version 7f3a
| id | c1             | c2        | c3       | c4                |
|----|----------------|-----------|----------|-------------------|
| r1 | Characteristic | Treatment | <        | p value           |
| r2 | ^              | Arm A     | Arm B    | ^                 |
| r3 | Age, years     | 52 (8)    | 49 (9)   | 0.03 [CITATION_4] |
| r4 | Female, n (%)  | 610 (58)  | 590 (57) | 0.41              |
```

### 3.1 Rules

- **Ids.**
  - Tables are `t1`, `t2`, … in document order.
  - Rows are `r1`, `r2`, … in table order, counting rows with a pending tracked change.
  - Grid columns are `c1`, `c2`, …, from the table's grid (`w:tblGrid`).

  Ids are positions, so the `version` (§3.2) guards against using them after the table changed.
- **Every row lists every grid column.** Every row has the same number of cells, whatever the merges.
- **Merges:** `<` means "merged with the cell to the left" (part of a `w:gridSpan`); `^` means "merged with the cell
  above" (a `w:vMerge` continuation). A merged cell's text is in its first (top-left) position.
- **Rows of uneven length** (a row with fewer grid columns than the table, `w:gridBefore`/`w:gridAfter` or missing
  cells): the positions with no cell show `·` and cannot be edited.
- **Cell text** is the text the tools already give for the cell's paragraphs, with `[CITATION_n]` and
  `[TEXT_BOX_n]`. Paragraphs in one cell are separated by `<br>`. An empty cell is blank.
- **Escaping:** a `|` in text is shown as `\|` and a `\` as `\\`. A cell whose whole text is `<`, `^` or `·` is
  shown as `\<`, `\^` or `\·`. Literal `<br>` in text is shown as `\<br>`.
- **Pending row changes** are labelled in the id column: `r5 (deleted)`, `r6 (inserted)`. Tracked text changes
  inside cells show the cell's current text, as `read_paragraph` does.
- **Header rows** (`w:tblHeader`) are labelled `r1 (header)`.

### 3.2 Version

- Each grid carries a `version`: a short hash of the table's rows, cells, merges, row changes and text.
- `edit_table` (§4.3) must be given the version it read. If the table changed since, the edit is refused with
  "table t2 changed since you read it; read it again". This keeps positional ids safe without storing ids in the
  file.

## 4. Scope (M5a)

### 4.1 Table model and parser

- `TableCell` records its grid column, grid span and vertical merge (none, "restart" or "continue").
- `Table` records each row's pending tracked change (kind, author, date, revision id), header rows, and the
  positions with no cell (§3.1).
- Snapshots and checkpoints saved before M5 load with no merges and no row changes, as today.

### 4.2 Reading: `read_table`

- `read_table(table, start_row=1, max_rows=50)`: `table` is a table id (`t2`) or any paragraph id in the table.
- Returns:
  - the grid (§3) for the requested rows, with the version;
  - the row count and whether more rows follow;
  - for each cell, its paragraph ids (a separate list keyed by row and column, outside the grid), so the agent can
    still use `format_text`, `add_comment` and `edit_paragraph` on one cell.
- `list_tables()`: each table's id, size (rows × columns), first row text (shortened) and the nearest heading or
  caption paragraph above it. Lets the agent find a table by its title.

### 4.3 Writing: `edit_table`

- `edit_table(table, version, grid, rows=None, track_changes=True)`:
  - `grid` is the edited grid in §3's form. The header line (`| id | c1 | …`) is required; the separator line is
    optional.
  - `rows` (for example `"r10-r59"`) is the slice the grid covers, as returned by `read_table`. When omitted, the
    grid covers the whole table. Rows outside the slice are untouched.
- **What the agent can change in M5a:**
  - **Cell text:** edit a cell's text. Each changed cell paragraph goes through the `edit_paragraph` diff, so only
    the changed words become tracked changes, and formatting, citations, text boxes and comments on unchanged words
    are kept. The rules are `edit_paragraph`'s: markers kept exactly, the number of paragraphs in a cell unchanged
    (adding or removing `<br>` is refused, §8).
  - **Delete a row:** leave its line out.
  - **Insert a row:** add a line with the id `new` where the row belongs. It lists every grid column. `<` may be
    used in a new row to span columns; `^` only, and always, where the row is inserted inside a vertical merge (see
    below).
    Markers in new rows are refused, as for `insert_paragraph`.
- **Checked before anything is applied.** The whole edit is refused, with a message naming the row and column, if:
  - the version does not match (§3.2);
  - a row has the wrong number of cells, an id is unknown, repeated or out of order (moving rows is out of scope);
  - a merge marker in an existing row changed, was added or was removed (M5b), or a `·` position changed;
  - a row with a pending change was changed or left out (resolve it first);
  - a cell edit breaks an `edit_paragraph` rule (markers, paragraph count).

  Nothing is partly applied.
- **Rows through vertical merges** *(owner decision 1; Word's behaviour from §5)*:
  - **Deleting** a row that holds part of a vertically merged cell (spanning more than that row): Word cannot track
    this and deletes the row outright. With tracking on, Stet refuses it, saying Word cannot track it and that it
    can be made with `track_changes=False` or left to the user. With `track_changes=False`, the row is removed and the
    merge ends one row earlier or starts one row later, as Word does.
  - **Deleting the first row of a merged cell** (untracked): Word loses the merged cell's text. Stet keeps it: the
    text moves into the part of the merged cell that remains, and the result says so *(owner decision 4)*.
  - **Inserting** a row between rows of a merged cell is tracked, and the new row's cell joins the merge, as Word
    does. In the grid the new row must have `^` in that column; anything else there is refused.
- **How it is applied:** Stet compares the edited grid with the table by ids, never by position or content, and
  builds a list of changes (rows deleted, rows inserted, cells changed). Row changes are one XML change through
  `apply_structure_change`; cell text goes through the paragraph path. The result is one undoable step.
- **Tracked forms** (confirmed in the Word step, §5):
  - deleted row: as Word writes it (§2): the row's deletion mark, every cell's text deleted, every paragraph mark
    deleted. Existing tracked text in the row is handled as `delete_paragraph` handles it;
  - inserted row: the row's insertion mark (`w:trPr/w:ins`), the text inserted, the paragraph marks inserted. As
    Word does, the new row copies the cell and paragraph formatting of the row above it (or below it, for a new
    first row).
  - Untracked: rows are removed or added directly.
- **Result:** the list of changes ("deleted r4; inserted 1 row after r7; changed r3 c2, r3 c4"), the new version,
  and the warnings the paragraph tools already give per cell (numbers changed, citations dropped).
- **Dry run** *(owner decision 2)*: `dry_run=True` returns the list of changes and warnings without applying them.

### 4.4 `delete_table(table, version, track_changes=True)`

- Tracked: every row deleted as in §4.3, which is how Word records deleting a table with tracking on (confirmed in
  §5). Untracked: the table is removed.
- The paragraphs around the table stay as they are.

### 4.5 Table hints in the existing tools

- `find_in_document` matches in table cells say where they are: `table_cell: {table: "t2", row: "r3", column:
  "c2"}`, and the result notes to use `read_table` to see the whole table.
- `read_paragraph`'s `table_cell` gains `table`, `row_id` and `grid_column`. Its existing fields are unchanged.
- `list_comments` gives the table id alongside `table_row` and `table_header`.

### 4.6 Accepting and rejecting row changes

- `resolve_tracked_changes` (and accept/reject in the workspace) handles row changes in the given paragraphs' rows:
  - accepting a deleted row removes it, and rejecting it removes the deletion mark and restores the text;
  - accepting an inserted row removes the insertion mark, and rejecting it removes the row.
- This also fixes rows Word marked in existing files (§2).

### 4.7 Comments in removed rows

- A tracked deletion keeps every comment, as Word does.
- An untracked deletion of a row or table holding the start or end of a comment is refused, saying to delete it
  tracked or remove the comment first. Word deletes such comments silently.

### 4.8 Agent guidance and surfaces

- `list_tables`, `read_table`, `edit_table` and `delete_table` are in the app's agent, over MCP (registry, schemas)
  and in the guidance. Guidance:
  - when a match is in a table, read the table before changing it;
  - the grid rules (§3.1), with a short example of deleting a row, inserting a row and editing a cell;
  - delete or insert rows instead of emptying cells; use `edit_paragraph` for a one-cell text fix in a long table;
  - merges, splits and columns are made by the user in Word for now (until M5b).
- The workspace view shows a pending row change through its cells' tracked text, as today. The preview
  (docx-preview) shows what the file holds. The legacy card UI is unchanged.

### 4.9 Tests

- **Grid:** rendering of simple, merged (both directions), uneven, header and tracked-row tables, escaping, `<br>`,
  markers; parsing back, including every refusal in §4.3.
- **Unchanged round trip:** for every synthetic table, `read_table` then `edit_table` with the same grid gives no
  changes and a saved file identical to the input.
- **`edit_table`:** cell edits (word-level tracked changes, formatting and comments kept), row deletion and
  insertion at the first, middle and last row, tracked and untracked, slices, version mismatch, dry run; each saved,
  re-read, structure-checked, accepted and rejected.
- **`delete_table`,** `list_tables`, table hints in `find_in_document`, `read_paragraph` and `list_comments`.
- **Accept and reject** of Word-marked rows (§2 shape) and of rows Stet marked.
- Comments in deleted rows; snapshots from before M5; unit tests for the new model fields and helpers.
- Full suite green (baseline 1557 passed, 7 skipped, 0 warnings).

### 4.10 Verification

- **Word** (AppleScript, read-only checks, synthetic file): a document with a cell edit, a deleted row, an inserted
  row and a deleted table, tracked. It opens without repair, the revision list shows the intended changes, and
  accept all and reject all give the expected tables.
- **Local files** (counts only), on copies:
  - unchanged round trip for all 163 tables: the number that give no changes (target: all);
  - a tracked row deletion and insertion in every table: files that parse, structure problems, refusals for
    merges, rows after accepting.
- **Browser:** the workspace and preview after a row change, on a synthetic file.
- **Builds:** desktop app, `stet-mcp` and the `.mcpb` rebuilt.

## 5. Word step (before implementation)

One owner session in Word with tracking on, made from a synthetic file I prepare, saved into
`test_data/local/eval/m5/` as in H17. It covers M5a and M5b together, so it is done once:

- M5a: delete a row, insert a row, delete a table (confirms §4.3 and §4.4); in a table with cells merged down
  the rows, delete the row that starts a merge, delete a row in the middle of one, and insert a row inside one, each
  saved once tracked and then accepted (how Word adjusts the merge, §4.3);
- M5b: delete a column, insert a column, merge two cells across, merge two cells down, split a merged cell.

I read the saves and report how Word writes each change: tracked (and in what markup) or applied without tracking.

**Results (2026-12-03,** saves `m5_tracked.docx` and `m5_accepted.docx`**):**

- **Tracked:** deleting a row (as in §2), inserting a row (`w:trPr/w:ins`, paragraph marks inserted, typed text
  inserted), deleting a table (every row deleted; accepting removes the table), and inserting a row inside a vertical
  merge (tracked as an inserted row; its cell in that column continues the merge).
- **Not tracked** (Word warns and applies the change directly): deleting a row that starts or continues a vertical
  merge (deleting the first row lost the merged cell's text), deleting a column, merging cells across or down (the
  texts become separate paragraphs of the merged cell), splitting a merged cell (text stays in the first cell, the
  new cell is empty, the width is halved).
- **Inserting a column:** the column is added untracked with its neighbour's width; only text typed into it is
  tracked.
- No save uses `w:cellIns`, `w:cellDel`, `w:cellMerge`, `w:tcPrChange` or `w:tblGridChange`.

## 6. M5b (outline; own spec after §5)

- Same grid and `edit_table`. Changing `<`/`^` in existing rows merges or splits cells; a column id left out of the
  header deletes the column; a header entry `new` inserts one.
- Splitting a merged cell keeps its text in the first position; the new cells are empty unless the grid gives text.
- §5 shows Word tracks none of these (only text typed into a new column). The owner chooses in the M5b spec
  between allowing them only with `track_changes=False`, the result saying they are not tracked, and leaving them
  out.
- The Stage 3 pilot (M6) follows M5b.

## 7. Decisions (owner)

1. **Rows through vertical merges:** adjust the merge as Word does (§4.3, §5). Since Word cannot track deleting
   such a row, Stet refuses it with tracking on and makes it with `track_changes=False`. *Decided 2026-12-03, revised
   after the Word step.*
2. **Dry run:** `edit_table` takes `dry_run`. *Decided 2026-12-03.*
3. **Untracked changes:** `edit_table` and `delete_table` take `track_changes` (default true), as the existing tools
   do. *Decided 2026-12-03.*
4. **Text of a merged cell whose first row is deleted:** kept, moved into the remaining part of the merged cell
   (Word loses it). *Decided 2026-12-03.*

## 8. Out of scope (M5a)

- Columns, merging and splitting cells (M5b, §6).
- Adding or removing paragraphs inside an existing cell (the paragraph count in a cell stays as it is); moving or
  sorting rows; formatting through the grid (`format_text` stays the way to format cell text).
- Creating tables; column widths, alignment, borders, shading and table style (roadmap optional items).
- Nested tables (none in the local files; a nested table shows as its cell's text, as today) and tables inside text
  boxes.
- Changing the legacy card UI's table path; the H17 observations and the minor backlog.

## 9. Deliverables

- The changes and tests above; the Word step in §5; report `docs/specs/stage3_M5_report.md`.
- Stage 3 plan: M5 row becomes M5a (grid, cell text, rows) and M5b (columns, merges, splits) is added before M6.
- Hardening plan known gap narrowed; glossary (table grid, grid version, `list_tables`, `read_table`, `edit_table`,
  `delete_table`); decision log entry; builds.
