# Stage 3 M4 Report: Tables, complex cells

**Spec:** [stage3_M4_spec.md](stage3_M4_spec.md) · **Date:** 2026-12-02 · **Status:** Complete

## 1. Outcome

- **Every paragraph of a table cell is now in the model**, with its own id, text, formatting, citation placeholders
  and tracked changes. A cell is a `TableCell` holding a list of paragraphs; its `text` joins them with a space, so
  table rows read as before.
- **Cells with several paragraphs or a citation field can be edited**: `edit_paragraph` (including deleting a
  paragraph's text), `format_text`, `add_comment` and `resolve_tracked_changes` work on any cell paragraph, and the
  change is saved in that paragraph only. A blank line in `new_text` is refused in a cell (paragraphs cannot be added
  there); the `edit_paragraph` description says so.
- **The agent sees where a paragraph sits:** `read_paragraph` returns `table_cell {row, column, paragraph,
  paragraphs}` (1-based), `find_in_document` matches each cell paragraph separately, and `list_comments` gives a
  comment in a later cell paragraph its own location with the row and header text.
- **Still read-only:** a cell paragraph holding a text box (owner decision during implementation, §7), and nested
  tables (not modelled; saved unchanged). The paragraph tools (split, merge, insert, delete, move) still refuse cells.
- **Old unsaved work loads:** snapshots and checkpoints saved before M4 keep their one-paragraph cells, and the cells
  they recorded as complex stay read-only.

## 2. Verified in Microsoft Word

A synthetic document (the test fixture below) with five changes made through Stet's tools: an edit in a cell's second
paragraph, an edit next to a citation field in a cell, italic on a header cell, a comment on a cell's third
paragraph, and the deletion of one paragraph's text in a cell that also holds a nested table. Opened in Word
(AppleScript, read-only; the document was closed without saving):

| Check | Result |
|---|---|
| Open | No repair prompt |
| Revision list | 7 revisions in the intended paragraphs: the property change on "Placebo", "2,076)" → "2,100)", "Ref " → "Reference ", the deleted "after", plus the Reviewer's existing insertion |
| Comment | On "mean" in the cell's third paragraph |
| Accept all | No revisions left; the cell reads "Overall / (N = 2,100) / mean (SD)", the citation cell "Reference [3] / Base added", the nested table intact and "after" gone |
| Reject all | Every cell back to the original text, "after" restored after the nested table |

Word for Mac blocks a document opened by AppleScript from `/tmp` (no document appears); opening it with
`open -a "Microsoft Word"` first, then scripting it, works.

## 3. Browser check (synthetic file)

In the Cursor browser against `uvicorn main:app`, with the same synthetic table document in a fresh workspace. The
agent (OpenAI) was asked to change the Placebo sample size from 2,076 to 2,100 and to comment on "mean (SD)". It made
one edit and one comment in 6 tool steps. The preview shows the tracked change in place in the cell's second
paragraph and the commented text shaded in its third (A); the comment card and the agent's reply are in B. After
Save, the file has the change only in the second paragraph and the comment only in the third, with no structural
problems.

![A: preview after the agent run](stage3_M4/A.png)

![B: comment card and agent reply](stage3_M4/B.png)

## 4. Real manuscripts (numbers only)

The three M2 manuscripts, measured with the code before M4 (the last commit) and after. Parse time is the median of 5.

| Manuscript | Tables / cells | Cells with several paragraphs | Cell paragraphs in the model | Read-only cells | Parse time | Tables unchanged after a save with no changes |
|---|---|---|---|---|---|---|
| text | 12 / 1,448 | 122 | 1,448 → 1,654 | 159 → 0 | 0.202 → 0.285 s | Yes |
| revs | 6 / 982 | 6 | 982 → 988 | 6 → 0 | 0.125 → 0.155 s | Yes |
| bytes | 9 / 551 | 2 | 551 → 556 | 2 → 0 | 0.039 → 0.047 s | Yes |

As a smoke test, the second paragraph of every multi-paragraph cell was edited (130 edits, none refused) and the
files saved with 0 structural problems. On re-reading, 33 of the 122 edits in one manuscript did not read back as
written; all are cells ending with a citation, and the cause predates M4 (§8, first point).

## 5. Changes

- `src/document_model/model.py`: `TableCell` (`paragraphs`, `text`, `para_id`, `to_dict`; `from_dict` also accepts
  the old one-paragraph shape). `Table.rows` holds `TableCell`s; `Table.locate(para_id)` gives the 0-based row,
  column and paragraph. `resolve_tracked_changes` puts a text-box cell's own changes in `skipped`.
- `src/document_model/parser.py`: each direct paragraph of a cell goes through `_parse_paragraph` (not added to the
  body; a paragraph without an id gets `NOID{table}R{row}C{col}P{n}`). A paragraph holding a text box keeps one run
  of its text outside the box and is recorded as read-only. `_has_complex_cell_content` removed.
- `src/document_model/structure.py`: `StructureDocument.paragraph(para_id, in_cells=True)` also finds paragraphs
  directly in a body-level table's cells; `format_text_xml` uses it.
- `src/agent/tools.py`: the blank-line refusal in cells; `_structure_paragraph(..., allow_cells=)` (only
  `format_text` allows cells); `read_paragraph.table_cell` (`_table_cell_location`); comment locations and the
  `referenced_text` joint (" | " between cells of one row, a line break within a cell) for every cell paragraph; the
  refusal message now names text boxes.
- `src/agent/registry.py`: one sentence on the blank-line rule in the `edit_paragraph` description.
- `src/workspace/render.py`: the fallback view shows a cell's paragraphs one per line.
- `src/session_utils.py`: `legacy_cell_paragraph(cell)` keeps the card UI's one entry per cell (first paragraph's
  id, the cell's text); every paragraph id of a cell maps to its row for comment threads.

## 6. Tests

`.venv/bin/python -m pytest tests/`: **1423 passed, 7 skipped, 0 warnings** (baseline 1393). The 7 skips are the
expected opt-in live/local tests.

- New `tests/test_table_cells.py` (32 tests): model and saved state (old-shape snapshot and checkpoint, new-shape
  round trip), parser (each cell paragraph, bold, citation placeholder, existing tracked change, nested table and text
  box excluded, distinct `NOID` ids, no-change save), tools (edits in a later paragraph tracked and untracked, next to
  a citation, empty text, blank-line refusal, paragraph tools refused, `format_text`), reads (`table_cell`, find,
  comment locations), resolve, the fallback view, the legacy cache, and `edit_paragraph` / `format_text` over MCP.
- Updated: the H9 complex-cell tests now expect later cell paragraphs to be their own paragraphs, and only the
  text-box cell to be refused. The H9 `format_text` refusal for cells became a test that formats a cell. Fixtures in
  `test_document_model.py`, `test_document_render.py` and `test_existing_revisions.py` use `TableCell`; two fake
  `paragraph()` helpers accept the new keyword.
- The legacy card UI tests (`test_integration.py`, `test_routes.py`, `test_context_utils.py`) pass unchanged.

## 7. Deviations from the spec

- **Text boxes stay read-only** (spec amended, owner decision 2026-12-02). Implementation found that editing a body
  paragraph holding a text box deletes the box and saves broken XML, so cells keep the H9 protection and the body bug
  goes to a separate hardening fix (§8). The spec's §3.2 was amended before coding continued; see the decision log.
- **A checkpoint test was added** next to the snapshot test; checkpoints store the same model dictionary.

## 8. Observations (not changed)

- **Appending text after a paragraph's final citation goes wrong** (before M4 too). Stet deletes the citation field
  and the words before it and inserts them again with the new text, instead of inserting after the field. When Stet
  re-reads that file, the deleted citation's text shows up after the new text. In one real manuscript this happened
  for 26 of 40 body paragraphs ending with a citation (the same 26 with the code before M4) and for 33 of 122 cells.
  Not checked in Word. Related to the backlog item on diff churn around citations (H8), but the re-read is wrong,
  not only noisy.
- **Body paragraphs holding a text box** read the box text twice (e.g. "Stage IIIStage III"), and editing one
  deletes the box and saves broken XML. Owner decision: a separate hardening fix.
- **Card UI:** it still shows a cell as one entry (the whole cell's text) but applies a revision to the paragraph
  with the cell's first id, which now holds only the first paragraph's text. For a cell with several paragraphs, an
  accepted revision of the whole cell's text can therefore repeat the later paragraphs' text in the first. Read from
  the code, not tried in the card UI; the card UI never had the agent's complex-cell refusal.
- **Tabs in a cell are now part of `TableCell.text`** (each paragraph's text is read in full), so table rows in
  `list_comments` and the card UI can contain tab characters where they did not before.
- **Parsing is 25–40% slower** on table-heavy files (largest file 0.20 → 0.29 s).
- **Word paragraph ids must be below `0x80000000`**; test fixtures using ids such as `CC000001` are treated as
  having no Word id, and the paragraph tools refuse them. The new fixtures use `1C…` ids.
- The backlog item "the agent prompt does not mention read-only complex cells" now concerns text-box cells only.
