# Hardening H16 Report: Edits next to author-year citations; paragraphs holding a text box

**Spec:** [hardening_H16_spec.md](hardening_H16_spec.md) · **Date:** 2026-12-02 · **Status:** Complete

## 1. Outcome

- **Edits in paragraphs with author-year citations are saved as written.** Before the fix, any edit in a paragraph
  whose citation shows more characters than its placeholder (e.g. "(Author 2019)") left part of the old text behind
  in the saved file. In the owner's main manuscript this was 26 of the 40 body paragraphs ending with a citation.
- **A citation the agent keeps is no longer deleted and re-inserted.** Appending after a final citation is one
  insertion. Editing the word or punctuation joined to a citation ("before.(Author 2019)") changes only that word;
  the citation stays unchanged (owner decision 2).
- **A paragraph holding a text box reads its own text once and can be edited around the box** (owner decision 1).
  The box (both of Word's copies) is kept unchanged at its position, including when all the text around it is
  deleted. Cell paragraphs holding a text box are editable the same way, so the M4 read-only rule now applies only
  to cells recorded as complex in snapshots and checkpoints saved before Stage 3 M4.

## 2. Verified

- **In Word** (AppleScript, read-only, synthetic file): one document with five author-year citation edits (append
  after a final citation, edit the word joined to one, change the punctuation after one, delete one, edit after two)
  and four text-box paragraphs (edit around the box; comment and italics on a word after the box; clear all the text;
  tracked paragraph deletion), edited through Stet's tools with tracked changes. Word opened the file without repair,
  showed 13 revisions, exactly the intended ones (no citation deleted and re-added), and 1 comment on "grading".
  Accept all gave the agent's text, 3 text boxes with their text intact (the cleared paragraph keeps its box; the
  deleted paragraph's box is gone). Reject all gave the original text and 4 boxes.
- **Real manuscripts** (counts only), tracked and untracked:
  - the M4 sets: an append to the 40 body paragraphs ending with a citation and to every non-empty cell paragraph
    (1,552, 494 and 498 in the three manuscripts): stray text 0, re-inserted citations 0, structure problems 0;
  - every paragraph holding a citation (main manuscript: 149 body, 85 cell; the other two: 10 body each): an append,
    and an edit of the word before the first citation: stray text 0, re-inserted citations 0 (the 4 deleted
    citations in one manuscript are the author's own earlier tracked deletions, present in the source), structure
    problems 0.
- The three real manuscripts hold no text box; the text-box fixes are verified on synthetic files and in Word.

## 3. Changes

- **Citations** (`src/document_model/paragraph.py`, `model.py`): `Paragraph._run_offset` maps a position in the
  model's text (with placeholders) to the position in the runs (which hold the citation's displayed text);
  `insert_text` and `delete_text` use it, and text inserted with placeholders is stored as displayed text. A
  replacement in a paragraph with citations goes through `replace_text_keeping_revisions`, as one with revisions did.
- **Diff** (`src/diff_core.py`): words are matched without their trailing spaces (a difference in spaces is a
  separate insertion or deletion), and `_diff_tokens` makes each citation placeholder its own token.
- **Finding a paragraph** (`serializer_common.py`): `find_paragraph` finds a paragraph by id and ends it at its own
  `</w:p>`, counting nested paragraphs (a text box holds its own); `strip_text_boxes` removes text-box content from
  XML. Every place that found a paragraph with a first-`</w:p>` pattern uses `find_paragraph` (`serializer.py`,
  `serializer_revisions.py`, `serializer_comments.py`, `model.py`).
- **Text boxes**:
  - parser: a run's text excludes text-box content (`_texts_outside_text_boxes`); cell paragraphs with a text box
    are parsed like any other; comment and note positions skip text-box content;
  - serializer: a run holding a text box is kept as a zero-width item at its position when a paragraph is rewritten
    (`_scan_paragraph_content`), runs end at their own `</w:r>`, and the run walk used by comment anchors
    (`_analyze_runs`) gives a text-box run no length; original-text and citation reads strip text boxes;
  - structure tools: `_own` keeps text-box content out of run lengths, visible text and the deleted-text conversion;
  - `edit_paragraph` with empty text on a body paragraph holding a text box clears the text and keeps the box (as
    for cells) instead of deleting the paragraph (`_holds_text_box`).
- `src/agent/tools.py`: `_COMPLEX_CELL_MESSAGE` and the `edit_paragraph` docstring no longer mention text boxes.
- Docs: hardening plan (row, status, known gap, backlog), glossary, decision log, test baseline (quality rule,
  Stage 3 plan).
- Builds: `dist/Stet.app`, `dist/stet-mcp` and `dist/stet-2.0.0-darwin-arm64.mcpb` (74.9 MB) rebuilt.

## 4. Tests

`.venv/bin/python -m pytest tests/`: **1466 passed, 7 skipped, 0 warnings** (baseline 1423). The 7 skips are the
expected opt-in live/local tests.

- New `tests/test_h16_fixes.py` (43): nine citation cases (append after a final or joined citation, edit before,
  after, or joined to one, punctuation, delete, two citations, numbered citations) tracked and untracked, saved and
  re-read (tracked accepted first), structure-checked; kept citations not re-inserted; append is one insertion; card
  UI path; cell with a citation (append, clear); `_run_offset`; diff unit tests (append, whitespace-only, joined
  citation, word change, `_diff_tokens`); text-box paragraph (read once, edit around the box tracked and untracked,
  clear all text, comment and `format_text`, `split_paragraph`, `merge_paragraphs`, tracked `delete_paragraph`);
  `find_paragraph` and `strip_text_boxes`.
- Updated expectations:
  - `tests/test_field_safe_editing.py`: one deleted citation instead of two (the kept one is no longer re-inserted);
  - `tests/test_h8_fixes.py`: `test_kept_citation_is_not_reinserted` (was the re-insertion test);
  - `tests/test_h9_fixes.py`, `tests/test_table_cells.py`: text-box cells are editable (no cells recorded as complex;
    edit, format and accept keep both box copies);
  - `tests/test_tabs_breaks.py`: the `_para_xml` helper uses `find_paragraph` (its first-`</w:p>` pattern cut
    paragraphs holding a text box).

## 5. Observations (not changed)

- **Replacing the word just before a text box puts the new word after the box.** The agent's text cannot say where
  the box is, so in "Figure 2 shows [box] the staging" → "Figure 2 illustrates the staging" the deleted "shows" stays
  before the box and "illustrates" lands after it. Bookmarks at a replaced word behave the same way. Text further
  from the box is unaffected.
- **A tracked paragraph deletion leaves the box's own text as `w:t`** inside the deleted run (its paragraphs are not
  themselves deleted). Word opens it without repair and accept/reject remove or keep the box correctly; the test
  structure check (`w:t` inside `w:del`) flags it, so the test checks the file with text boxes stripped.
- The H15 observation on text-box text (one template paragraph in 9 local files) no longer applies: that text is no
  longer part of the paragraph's text.
