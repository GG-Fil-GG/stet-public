# Hardening H9 Report: No phantom deletions; faithful table cells; PDF form fields

**Status:** Complete
**Spec:** [hardening_H9_spec.md](hardening_H9_spec.md) (approved 2026-11-22: Q1 complex cells read-only, recorded as
a known gap; Q2 clear a simple cell; Q3 dropped, recorded as a known gap)
**Plan:** [Post-Stage-1 hardening plan](../hardening_plan.md) · [Known gaps](../hardening_plan.md#known-gaps)
**Date:** 2026-11-22

---

## 1. What was done

- **Explicit deleted-paragraph record (§3.1).**
  - `DocumentModel._deleted_para_ids` maps each paragraph removed by `DELETE_PARAGRAPH` to whether the deletion
    was tracked. It is persisted in `to_dict` / `from_dict`.
  - `_serialize_revisions` marks only those tracked deletions, no longer every source paragraph the model lacks.
    Table-cell continuation paragraphs and text-box paragraphs are never touched.
  - Untracked deletions are removed from `document.xml` on save (`_remove_plain_deleted_paragraphs`), with or
    without pending revisions.
  - Models saved before H9 have no record. For them, a pending deletion revision whose paragraph is no longer
    in the model still counts as a tracked deletion, so restored sessions keep their deletions.
- **Table cell text (§3.2).**
  - A cell's text is now its first paragraph's runs joined with nothing (as Word shows them), plus any later
    paragraphs after a single space. Text-box content is excluded.
  - Cells with several paragraphs, a text box, a field or a nested table are recorded in
    `DocumentModel._complex_cell_para_ids` (persisted).
  - `edit_paragraph` refuses them with `ToolError("unsupported", …)`. The message names the gap and tells the
    agent to leave the change to the user in Word.
- **Clearing a simple cell (§3.3).** `edit_paragraph(new_text="")` on a simple cell deletes all its text, tracked
  or untracked, and keeps the cell. On a body paragraph, empty text still deletes the paragraph. An already-empty
  cell still returns `unchanged`.
- **PDF form fields (§3.4).**
  - New `extract_form_fields(pdf)` reads the AcroForm through pdfplumber's pdfminer document, recursing into
    `Kids` and using dotted field names.
  - It skips empty values, unticked boxes (`Off`) and non-text values such as signature dictionaries, and it
    decodes UTF-16 strings and names.
  - `PDFParseResult.form_fields` is filled by `parse` and `parse_selected_pages`; `to_markdown` appends
    `=== Form fields ===`.

## 2. Files touched

- `src/document_model/model.py`: `_deleted_para_ids` and `_complex_cell_para_ids` fields; recorded in
  `_apply_delete_paragraph`; `to_dict` / `from_dict`.
- `src/document_model/serializer_revisions.py`: `_tracked_deleted_para_ids` replaces the set difference.
- `src/document_model/serializer.py`: `_remove_plain_deleted_paragraphs` after the plain-edit pass.
- `src/document_model/parser.py`: `_paragraph_text_outside_text_boxes`, `_has_complex_cell_content`; `_parse_table`
  uses them.
- `src/agent/tools.py`: complex-cell refusal, simple-cell clearing, `_is_table_cell`, `_COMPLEX_CELL_MESSAGE`.
- `src/file_parsers/pdf_parser.py`: `extract_form_fields`, `_form_value_text`, `PDFParseResult.form_fields`.
- `tests/test_h9_fixes.py` (new, 22 tests).
- Docs: this report, the spec (approved, §7 decisions), the plan (status, **Known gaps** section), glossary,
  decision log.

## 3. Deviations from spec

- **Nested tables count as complex** (§3.2 listed paragraphs, text boxes and fields). A cell holding a table would
  otherwise be rewritten as one paragraph, like a multi-paragraph cell.
- **Pre-H9 fallback for tracked deletions** (not in §3.1). Without it, a checkpoint or working snapshot written
  before H9 would lose its tracked paragraph deletions on save.
- **PDF test** uses a hand-built minimal PDF with an AcroForm (no PDF-writing library is installed), not a stub.

## 4. New names added to the glossary

- `DocumentModel._deleted_para_ids`, `DocumentModel._complex_cell_para_ids`, `extract_form_fields`,
  `PDFParseResult.form_fields`.

## 5. Decisions made mid-implementation

- **Real COI forms shaped the PDF value handling.** The signed forms carry a signature field whose value is a
  dictionary (it printed the certificate bytes), and Komazaki's check boxes use the UTF-16 name 「はい」 ("yes").
  Non-text values are now skipped and names are decoded like strings.
- **Values are read only from named fields.** A radio group's value sits on the parent; its widget kids have no
  name. This avoids listing the same value twice.

## 6. Test results

- **Full suite:** `.venv/bin/python -m pytest tests/` gives **1108 passed, 7 skipped, 0 warnings** (H8 baseline:
  1086 passed, 7 skipped).
- **Skips (all opt-in, unchanged):** 1 Ollama, 2 guidance eval, 4 live OpenAI smoke tests.
- **Against the pre-H9 source,** 16 of the 22 new tests fail. That includes the phantom-deletion test, which uses
  no new names. The 6 that pass on both are baseline checks: simple-cell edits, the body-paragraph delete, the
  already-empty cell, and the PDF without fields.
- **Local acceptance (not in the suite).**
  - **Replay.** On a copy of `260529_AZ WAKKA UTUC_OA_second draft.docx`, every paragraph whose text differs in
    `…_MW revised.docx` was re-edited, tracked.
    - 30 edits applied.
    - 3 refused as complex cells: the Table 1 column headers `5A37D1AB`, `49ECE2DD`, `4B628B17`. These were the
      edits that produced the "(N = …)" phantom deletions.
    - `structural_problems` is empty.
    - None of `66C09509`, `052261E6`, `1312700D`, `12998244`, `467873FA`, `02CF1FAF` carries deletion markup
      (text-box copies checked in both `mc:Choice` and `mc:Fallback`).
    - No fully deleted Stet paragraphs remain (`…_MW revised.docx` has five).
  - **`read_file` on Komazaki's COI form** lists `Yes Give names of authors and entities1 Employment… : Employee of
    Astrazeneca K.K.`, the title, the printed name and ten ticked boxes. The three signed forms have flattened
    fields (their text is already in the page text) and show no form section.

## 7. Related issues found (not fixed — out of scope)

- **`remove_element`'s docstring** says it removes the whole table for a cell; the code returns `None` and removes
  nothing.
- **`apply_revision_from_plain_text` still uses `print`** for "Failed to apply edit" (pre-existing).
- **The agent prompt doesn't mention complex cells.** The agent learns about them only from the error. If it
  retries, a short prompt note could help; watch the next run.
- **Untracked deletion of a paragraph holding one end of a cross-paragraph comment** removes that end's marker
  with the paragraph. Not tested; untracked deletions are rare (the UI tracks by default).
- **Agent content errors from the review** (Table 1 n row, Supplementary Table 1 medians, CRediT roles, Miyake
  named against a comment) remain model behaviour, as the spec says.

## 8. What to watch next

- **Next real run:** what the agent says when it hits a complex cell, and whether the saved document has only the
  deletions it asked for.
- **Known gaps** (complex cells; adding citations) go into Stage 2 planning.
