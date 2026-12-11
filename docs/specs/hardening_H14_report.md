# Hardening H14 Report: Paragraph changes the way Word records them

**Spec:** [hardening_H14_spec.md](hardening_H14_spec.md) · **Date:** 2026-11-28 · **Status:** Complete

## 1. Outcome

- A tracked `move_paragraph` of a paragraph that already has tracked changes is no longer refused. As in Word, a
  paragraph without deletions is recorded as a move (its existing insertions stay inside the moved-from text, and the
  moved-to copy is its current text). A paragraph containing a deletion is recorded as deleted at the source and
  inserted at the destination. The result's `recorded_as` says which.
- Move range ends are now written after the paragraph, where Word writes them.
- Paragraphs that `edit_paragraph` adds (text with a blank line) or removes (empty text) now have a tracked paragraph
  mark. Accepting or rejecting in Word leaves no empty paragraph. New paragraphs take the properties (style, indent)
  of the paragraph they came from.
- **Data-loss fix:** an untracked `edit_paragraph` with a blank line used to save without the new paragraph, so its
  text was lost. It is now written.
- **Order fix (found while testing):** a tracked edit turning one paragraph into three wrote them in reverse order;
  they now keep their order.

## 2. Verified in Microsoft Word

Each case was saved by Stet, opened in Word, then run through "accept all" and "reject all" (AppleScript):

| Case | Accept all | Reject all |
|---|---|---|
| Move of a paragraph with a co-author's insertion | Paragraph at the new place | Paragraph at the old place* |
| Move after a Stet edit (insertion + deletion) | Edited paragraph at the new place | Original paragraph at the old place |
| Heading edited into three paragraphs | Three paragraphs, all Heading 1, in order | Original |
| Body paragraph split with a blank line | Two paragraphs | Original |
| Body paragraph emptied | Paragraph gone | Original |
| Untracked split with a blank line | Two paragraphs (no revisions) | Same |

\* Word keeps the co-author's insertion text after "reject all" here. The file Word itself saved for the same cut and
paste behaves identically (same revision count, same result), so this is how Word treats an insertion inside a move.

## 3. Changes

- `src/document_model/structure.py`: `move_paragraph_xml` returns `(destination id, recorded_as)`; new
  `_current_copy`, `_has_deletion`, `_track_delete` (shared with `delete_paragraph_xml`); `_wrap_runs` takes
  `groupable` so `moveFrom` wraps existing insertions; `_wrap_move` puts the range end after the paragraph.
- `src/agent/tools.py`, `src/agent/registry.py`: `move_paragraph` returns `recorded_as`; the description now
  explains Word's rule (it no longer says "move paragraphs before editing their text").
- `src/document_model/model.py`: `_inserted_para_ids` (para id → tracked?, paragraph it was added next to), saved
  in `to_dict` / `from_dict`.
- `src/document_model/serializer_revisions.py`: deleted paragraphs get a deleted mark; new paragraphs get an inserted
  mark (tracked) and the cleaned properties of their source paragraph (`_with_mark`, `_clean_ppr`,
  `_neighbour_ppr`); untracked generation (`tracked=False`); new paragraphs are positioned after those already
  written.
- `src/document_model/serializer.py`: `_insert_plain_paragraphs` writes paragraphs added without track changes.
- Tests: `tests/test_paragraph_structure_tools.py` (+16: move with insertion, move with deletion, comments, range
  ends, untracked move; `edit_paragraph` blank line / three parts / empty text, tracked and untracked, body and
  heading; `to_dict` round trip). The M5 refusal test was replaced.
- Docs: decision log ("Stet mimics Word's behaviour"; "How a paragraph with tracked changes is moved"), glossary
  (`recorded_as`), hardening plan row, test baseline (quality rule, Stage 2 plan §6).
- Builds: `dist/stet-mcp` and `dist/stet-2.0.0-darwin-arm64.mcpb` (74.9 MB) rebuilt; the packaged binary lists 19
  tools with the new `move_paragraph` description.

## 4. Tests

`.venv/bin/python -m pytest tests/`: **1284 passed, 7 skipped, 0 warnings** (baseline 1268). The 7 skips are the
expected opt-in live/local tests.

## 5. Observations (not changed)

- Splitting with `edit_paragraph` at the very end of a heading ("Methods\n\nWe enrolled…") gives the new paragraph
  the heading's style, as Word does when Enter splits a paragraph mid-text. When you press Enter at the end of a
  heading, Word instead uses the heading's "next" style (body text). `insert_paragraph` already follows that rule
  and is what the guidance recommends.
- When `edit_paragraph` replaces all of a paragraph's text and adds paragraphs, the whole original is recorded as
  deleted and the new paragraphs as inserted, not as a split. This is correct in Word but noisier than
  `split_paragraph`.
- A citation inside a new paragraph written by `edit_paragraph` is restored as the original field and is not marked
  inserted (unchanged since before H14).
- `compute_structural_edits` still prints `[STRUCTURAL] …` lines with `print` (pre-existing).
