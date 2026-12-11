# Hardening H9 Spec: No phantom deletions; faithful table cells; PDF form fields

**Status:** Approved 2026-11-22 (Q1 read-only, recorded as a known gap; Q2 clear; Q3 dropped, recorded as a known gap)
**Plan:** [Post-Stage-1 hardening plan](../hardening_plan.md) · **Depends on:** H8
**Origin:** Review of the 2026-11-22 clean re-run output
`stage1_M9c/260529_AZ WAKKA UTUC_OA_second draft_MW revised.docx` (owner request). The file opens cleanly (H8), but
Stet itself introduced deletions nobody asked for, and the agent missed a disclosure it could not read.

---

## 1. Goal

Fix the Stet defects found in that review:

1. **Phantom deletions.** Every save marks paragraphs the model does not represent as Stet deletions: the second
   paragraph of a table cell and the paragraphs inside a drawing's text box. In the re-run, these were the three
   "(N = …)" column headers of Table 1 and the "Stage II / III / IV" labels inside Fig. 3. Accept All would remove them.
2. **Untracked paragraph deletion is lost.** An untracked edit that removes a paragraph reports success, but the saved
   file still contains the paragraph.
3. **Table cell text is not the document's text.** The model joins every text run in a cell with spaces, across all
   of the cell's paragraphs. Editing such a cell rewrites it as one paragraph, adds spaces, and records the whole cell
   as deleted and re-inserted.
4. **Clearing a table cell is reported as "identical".** `edit_paragraph(new_text="")` on a cell changes nothing and
   returns the note "new_text is identical to the current text". The agent tried this 15 times on the "Overall" rows.
5. **PDF form fields are not read.** Komazaki's COI form is filled in as form fields ("Employee of Astrazeneca K.K.").
   `read_file` returns only page text, so the agent saw a blank form and left the disclosure pending.

## 2. Findings (verified 2026-11-22)

### 2.1 Phantom deletions

- `_serialize_revisions` (`serializer_revisions.py`) computes deleted paragraphs as
  `original_para_ids - model_para_ids`: every `w14:paraId` in `document.xml` that the model does not contain.
- The model does not contain:
  - a table cell's second and later paragraphs (`_parse_table` keeps only the first paragraph's id);
  - paragraphs inside text boxes (`w:txbxContent`). Word stores these twice (`mc:Choice` and `mc:Fallback`), and
    `_mark_paragraph_as_deleted` marks the first copy.
- In the re-run output: `66C09509`, `052261E6`, `1312700D` ("(N = 2,076)", "(N = 2,607)", "(N = 1,482)") and the
  `mc:Choice` copies of `12998244`, `467873FA`, `02CF1FAF` ("Stage II", "Stage III", "Stage IV").
- **Present in every output since 2026-11-18** (`old/…_2.docx` onward). It is not caused by H8.

### 2.2 Untracked paragraph deletion

- `_apply_delete_paragraph` records a deletion revision only when the edit is tracked. The untracked save path
  (`_serialize_plain_edits`) rewrites only paragraphs still in the model. So an untracked deletion leaves no trace,
  and the paragraph survives in the saved file unchanged.
- Reproduced on `test_data/synthetic`: `edit_paragraph(p, "", track_changes=False)` gives `edit_count: 1`, and the
  saved file keeps `p` with its full text.

### 2.3 Table cells

- `_parse_table` builds one model paragraph per cell. Its id is the first paragraph's, and its text is
  `' '.join(...)` of every `w:t` in the cell: all paragraphs, nested text boxes included.
- **Example:** `2013` `–` `2017` + `(N` ` ` `=` ` ` `2,076)` becomes `2013 – 2017 (N   =   2,076)`.
- **Effect of editing that cell:**
  - the first paragraph gets the joined text, with the extra spaces;
  - the original `2013–2017` is deleted and the whole text re-inserted;
  - the second paragraph's text is deleted.
- Cells with one run are exact, which is why the agent's cell edits in the re-run came out clean.
- Field codes in cells are not extracted. A citation inside a cell is plain text to the model.

### 2.4 Clearing a cell

- `apply_revision_from_plain_text` turns empty text into `DELETE_PARAGRAPH`. A cell paragraph is not a body element,
  so `remove_element` fails, no edit is applied, and `edit_paragraph` returns `unchanged: true` with the "identical"
  note.

### 2.5 PDF form fields

- `PDFParser._extract_page_content` uses `page.extract_text()` and `extract_tables()` only.
- The Komazaki PDF has an AcroForm. Its fields include `Manuscript Title`, `Print name` = "Hiroshi Komazaki", the
  Employment "Yes" text field = "Employee of Astrazeneca K.K.", and ten checked boxes. None of it appears in the page
  text.

## 3. Scope

### 3.1 Deleted paragraphs come from an explicit record

- `DocumentModel` records paragraphs removed by `DELETE_PARAGRAPH`:
  - `_deleted_para_ids: dict[str, bool]` maps `para_id` to whether the deletion was tracked;
  - set in `_apply_delete_paragraph` for both modes;
  - persisted in `to_dict` / `from_dict` like H7's records (default empty).
- **Tracked:** `_serialize_revisions` marks exactly the recorded tracked ids as deleted (unchanged
  `_mark_paragraph_as_deleted`), never the set difference.
- **Untracked:** the save removes the recorded untracked paragraph from `document.xml`. Comment anchors are migrated
  as they are today.
- An id that is no longer in the source XML is skipped with a warning.
- Paragraphs the model never contained are never touched.

### 3.2 Faithful table cell text, and no edits to complex cells

- `_parse_table`:
  - the cell's text is the first paragraph's own runs joined with no separator, plus any later paragraphs joined
    with a single space (for reading);
  - text inside nested text boxes is excluded.
- A cell is **complex** if it has more than one paragraph, a text box, a field, or a nested table. The parser records
  complex cells in `DocumentModel._complex_cell_para_ids` (persisted). This is a known gap (see the plan's
  [Known gaps](../hardening_plan.md#known-gaps)), to be resolved in Stage 2.
- `edit_paragraph` on a complex cell raises `ToolError("unsupported", …)`. The message says the cell has several
  paragraphs, a text box or a field, Stet can't edit it yet, and the change should be left to the user in Word.
  Reading and finding such a cell are unchanged.
- A simple cell (one paragraph, no text box, no field) edits as today. Because its text is now exact, a small change
  diffs as a small change.

### 3.3 Clearing a simple cell (§7 Q2)

- `edit_paragraph(new_text="")` on a simple cell deletes the cell's text, tracked or untracked per `track_changes`.
  The paragraph and the cell stay.
- On a body paragraph, empty text keeps today's meaning (the paragraph is deleted).
- The "identical" note is returned only when the text really is identical.

### 3.4 PDF form fields

- `PDFParseResult` gains `form_fields: list[tuple[str, str]]`: the filled fields (name and value) read from the
  AcroForm through pdfplumber's pdfminer document. Empty values and unchecked boxes are skipped.
- `to_markdown` appends a `=== Form fields ===` section when there are any.
- A PDF without a form, or a form that can't be read, behaves as today; failures are logged.

## 4. Tests (default suite, offline)

- **Phantom deletions (synthetic fixtures built by transforming an existing synthetic `.docx`):**
  - a table with a two-paragraph cell, and a paragraph holding a text box in `mc:Choice` / `mc:Fallback`;
  - after any tracked edit elsewhere, saving leaves both untouched (no Stet `w:del`, text intact);
  - `structural_problems` stays empty.
- **Explicit deletions:**
  - a tracked paragraph deletion is still a tracked deletion;
  - an untracked one removes the paragraph from the file;
  - both survive a `to_dict` / `from_dict` round trip.
- **Cells:**
  - a multi-run cell's model text equals the document text (no added spaces);
  - editing a simple cell changes only the edited words;
  - editing a two-paragraph cell, or a cell with a text box, raises `unsupported`;
  - clearing a simple cell deletes its text and keeps the cell;
  - clearing a body paragraph still deletes it.
- **PDF:** a synthetic PDF with a filled form field lists it under "Form fields"; a PDF without a form is unchanged.
  If generating a fillable PDF offline isn't possible with installed libraries, test the field-reading function with
  a pdfminer stub and say so in the report.
- **Local acceptance (not in the suite):**
  - re-save the 2026-11-22 run's working model, or replay its edits, on the source manuscript: the seven phantom
    deletions are gone and nothing else changes;
  - `read_file` on the Komazaki PDF shows "Employee of Astrazeneca K.K.".

## 5. Your 2026-11-22 output

H9 does not change files already written. In `…_MW revised.docx`, reject the seven Stet deletions listed in §2.1
before Accept All. The agent-side issues from the review (Table 1 n row, Supplementary Table 1 medians, two CRediT
roles, Miyake/Shiga citations) are content fixes for the manuscript, not Stet defects.

## 6. Out of scope

- A full multi-paragraph table cell model (cells holding several paragraphs, each editable). That is a larger change
  to the table model, renderer and tools; complex cells are read-only until then.
- Deleting table rows or cells, or whole tables.
- Inserting new EndNote citations, including prompt guidance for temporary citations (§7 Q3: dropped; a known gap).
- Agent accuracy issues from the review: the Table 1 n row, Supplementary Table 1 medians, CRediT roles read from the
  workbook, and naming Miyake et al. against an author's comment. These are model behaviour, not Stet defects.
- Comment `textId` range; duplicate `w14:paraId` in the source (both from the H8 report).

## 7. Decisions (owner, 2026-11-22)

1. **Complex table cells: read-only** with a clear `unsupported` error (§3.2). The owner asked that the gap be made
   clear in the record, because it must be resolved eventually. It is listed under the plan's
   [Known gaps](../hardening_plan.md#known-gaps) and in the decision log, and the error message names it.
2. **Clearing a cell: delete the cell's text**, tracked, keeping the cell (§3.3).
3. **Citations the agent wants to add: dropped from H9.** The owner's experience is that adding EndNote citations
   fails often when Claude does it in its own UI, and getting it right here would need trial and error. Recorded as
   a known gap; the plain-text mentions remain and the user inserts citations by hand.
