# Stage 3 M4 Spec: Tables — complex cells

**Status:** Approved 2026-12-02
**Plan:** [Stage 3 plan](../stage3_implementation_plan.md) M4 · **Roadmap:**
[Table revision](../agentic_stet_roadmap.md#stage-3-preview-and-revision-completeness) · **Known gap:**
[hardening plan](../hardening_plan.md#known-gaps) (H9, owner decision 2026-11-22)

---

## 1. Goal

Every paragraph in a table cell is in the model and can be read, edited, formatted and commented on as a tracked
change, as body paragraphs are. That includes cells with several paragraphs, citation fields or text boxes. The agent
no longer has to leave these cells to the user in Word.

## 2. Starting point

- **Parser** (`_parse_table`): one model paragraph per cell. It takes the id of the cell's first paragraph and one
  plain run holding the text of all the cell's paragraphs joined with a space. Formatting, citation fields and
  existing tracked changes in cells are not modelled.
- **Complex cells** (several paragraphs, a text box, a field or a nested table) are recorded in
  `DocumentModel._complex_cell_para_ids`. `edit_paragraph` refuses them with `unsupported` (`_COMPLEX_CELL_MESSAGE`).
- **Simple cells** can be edited with `edit_paragraph`. The serializer writes the change into that paragraph's XML
  by its id, as for body paragraphs. An empty `new_text` deletes the cell's text (H9).
- **`format_text` and the paragraph tools** refuse table cells (`_structure_paragraph`; the base copy's `paragraph()`
  finds body-level `<w:p>` only).
- **Readers of the table shape** (`Table.rows` is rows × cells, one `Paragraph` per cell):
  - `list_comments` gives `table_row` and `table_header` (`_ParagraphLayout`, `_row_text`).
  - `render.py` makes one `table_row` block per row (now only the fallback view).
  - The legacy card UI's paragraph cache (`session_utils.build_paragraph_cache_from_model`,
    `build_thread_target_indices_from_model`) makes one entry per row with one cell entry per cell.
  - `DocumentBody` lookups use `iter_paragraphs`, so they already work for any number of paragraphs.
- **Saved state:** `Table.to_dict` is stored in working snapshots (`.stet/working/`) and checkpoints.
- **`edit_paragraph`** treats a blank line (`\n\n`) in `new_text` as a paragraph split. A new paragraph after a cell
  paragraph is placed after the whole table (`_insert_new_paragraph`).

## 3. Scope

### 3.1 Table model

- A new `TableCell` holds the cell's paragraphs in order: `paragraphs: List[Paragraph]`. `Table.rows` becomes rows ×
  `TableCell`.
- `Table.iter_paragraphs` yields every paragraph of every cell in document order, so lookups by paragraph id, the
  flat paragraph order and `paragraph_count` include them.
- `TableCell.text` is the cell's paragraphs' text joined with a space: the cell text used today.
- **Saved state:** `Table.to_dict` writes the new shape. `from_dict` also reads the old shape (one paragraph per
  cell) as cells of one paragraph, so snapshots and checkpoints from before M4 still load. Their complex cells stay
  in `_complex_cell_para_ids` and stay read-only until the document is opened fresh.

### 3.2 Parser

- Each paragraph directly in a cell (`w:tc/w:p`) is parsed by the same code as body paragraphs:
  - runs and formatting;
  - citation fields as `[CITATION_n]` placeholders;
  - existing tracked changes;
  - comment ranges;
  - text-wrapping breaks and tabs;
  - its own `w14:paraId` (a generated id when it has none, as for body paragraphs).
- **Text boxes:** a cell paragraph holding a text box stays read-only (the H9 refusal), with its text read without
  the text-box content, as today. (Owner decision 2026-12-02, during implementation: editing a body paragraph that
  holds a text box deletes the box and saves broken XML; that bug is reported for a separate hardening fix, and
  cells keep the H9 protection.)
- **A nested table in a cell is not modelled** (out of scope). The outer cell's own paragraphs are modelled and
  editable; the nested table's text is not in the model. Saving leaves the nested table unchanged.
- `_complex_cell_para_ids` is filled by the parser only for cell paragraphs holding a text box. It also keeps old
  snapshots' complex cells (§3.1).
- **A document opened and saved with no changes is unchanged** in its tables (same as today for the rest of the
  document).

### 3.3 Tools

- **`edit_paragraph`** works on any cell paragraph, with the same diff, citation and number protections as body
  paragraphs.
  - An empty `new_text` deletes that paragraph's text and leaves the paragraph mark, as today for simple cells.
  - A blank line (`\n\n`) in `new_text` for a cell paragraph is refused (`invalid_argument`, "Paragraph breaks
    cannot be added inside a table cell; edit each paragraph separately"). Nothing is changed.
  - `_COMPLEX_CELL_MESSAGE` remains only for old-snapshot complex cells.
- **`format_text`** works on cell paragraphs: the base copy's paragraph lookup also finds paragraphs directly in a
  cell, for `format_text` only.
- **The paragraph tools** (split, merge, insert, delete, move, set style) still refuse table cells, with the same
  message.
- **`add_comment`** works on any cell paragraph. Comment replies are unchanged.
- **`read_paragraph`** adds `table_cell: {row, column, paragraph, paragraphs}` for cell paragraphs (1-based row and
  column; the paragraph's position in the cell and the cell's paragraph count).
- **`find_in_document`** matches cell paragraphs one by one, each with its own `para_id`.
- **`list_comments`**:
  - `table_row` and `table_header` use `TableCell.text`, so the output for today's simple cells is unchanged.
  - A comment anchored in a cell's later paragraph now gets its location and `referenced_text` like any other.
- **`resolve_tracked_changes`** works on existing changes in cell paragraphs. Changes in nested tables and text boxes
  stay in `skipped` with the existing reason.
- **Guidance:** nothing to remove. The app prompt and MCP instructions do not mention complex cells. The tool
  description of `edit_paragraph` gains one sentence on the blank-line rule in cells.

### 3.4 Display

- **Preview:** no change expected. The preview copy already marks every paragraph, including those in cells. The
  browser check confirms that edits in multi-paragraph cells show in place.
- **Fallback view** (`render.py`): a cell's paragraphs are shown one per line inside the cell.
- **Legacy card UI:** unchanged behaviour. Its cache keeps one entry per cell, built from the cell's first paragraph
  id and `TableCell.text` exactly as today, through a small helper. No card UI files change other than the caller
  lines.

### 3.5 Verified in Word

On a synthetic document, the agent's tools make:
- an edit in the second paragraph of a cell;
- an edit next to a citation field in a cell;
- a formatting change in a header cell;
- a comment on a cell's third paragraph;
- a deletion of one paragraph's text in a cell.

Open the saved copy in Word (AppleScript, read-only checks as in M1: revision list, accept all, reject all). Check
that it opens without repair and that the changes and comment sit in the right paragraphs.

### 3.6 Tests

- **Parser:**
  - A synthetic document with cells holding several paragraphs, a citation field, a text box, a nested table, bold
    text and an existing tracked change.
  - Each cell paragraph is in the model with its own id, text, formatting and placeholders.
  - The nested table's text is not in the model.
  - Open and save with no changes leaves `document.xml` unchanged.
- **Tools:**
  - `edit_paragraph` on a cell's later paragraph and next to a cell citation saves the expected `w:ins`/`w:del` in
    that paragraph only.
  - An empty `new_text` in a cell paragraph deletes its text.
  - A blank line in a cell paragraph is refused and changes nothing.
  - `format_text` in a cell saves a `w:rPrChange`.
  - `add_comment` on a later cell paragraph.
  - `read_paragraph.table_cell`.
  - `find_in_document` per paragraph.
  - `list_comments` row and header text unchanged for simple cells; location for a comment in a later paragraph.
  - The paragraph tools still refuse cells.
  - The same over MCP for `edit_paragraph` and `format_text`.
- **Saved state:** an old-shape snapshot and checkpoint still load; their complex cells are still refused. The new
  shape round-trips through `to_dict`/`from_dict`.
- **Existing tests:**
  - H9 tests that expect a complex cell to be refused are changed to expect the edit to work; old-snapshot refusal
    is kept as one test.
  - The legacy card UI tests (`tests/test_integration.py`, `tests/test_routes.py`, `tests/test_context_utils.py`)
    pass unchanged.
- **Real manuscripts** (numbers only): on the three M2 manuscripts, the number of cell paragraphs now in the model,
  open-and-save with no changes leaving tables unchanged, and parse time before and after.
- **Browser check** (synthetic file, screenshots in `docs/specs/stage3_M4/`): an agent run that edits and comments
  in multi-paragraph cells, shown in the preview.

## 4. Out of scope

- **Paragraph tools inside table cells:** adding, deleting, splitting, merging or moving paragraphs in a cell, and
  setting a cell paragraph's style.
- **Nested tables** (their content stays out of the model and unchanged) and editing text inside text boxes.
- **Table structure** (rows, columns, whole tables: M5), cell properties, merged-cell editing, table creation and
  layout.
- **Comments** that start in one cell and end in another: anchors keep working as today. New comments are anchored
  within one paragraph.
- Changes to the preview, the page view or the legacy card UI's behaviour.

## 5. Deliverables

- The model, parser, tool and display changes above, with tests. Full suite passing with 0 warnings (baseline 1393
  passed, 7 skipped; the count goes up).
- The known gap in the [hardening plan](../hardening_plan.md#known-gaps) marked resolved by M4, except nested tables
  and text boxes. A decision log entry only if implementation forces a choice this spec does not settle.
- `docs/specs/stage3_M4_report.md` with the Word check, the browser check, screenshots and the real-manuscript
  numbers. Glossary (`TableCell`, `read_paragraph.table_cell`, the blank-line rule). Stage 3 plan status.
- `dist/stet-mcp`, the `.mcpb` and the desktop app rebuilt (the parser and tools change for all three).
