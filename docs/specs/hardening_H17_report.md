# Hardening H17 Report: Text boxes the agent can see

**Spec:** [hardening_H17_spec.md](hardening_H17_spec.md) · **Date:** 2026-12-03 · **Status:** Complete

## 1. Outcome

- **The agent sees where a text box sits and keeps it there.** A paragraph holding a text box reads as
  "Figure 2 shows [TEXT_BOX_1] the staging." (owner decision 1). Replacing "shows" with "illustrates" now gives
  "Figure 2 illustrates [box] the staging.", as in Word; before, the new word landed after the box. The visible
  text (`display_text`, the workspace view, the card UI) does not show the marker. `read_paragraph` lists each
  box's text under `text_boxes` (read only).
- **Removing the marker deletes the box** (tracked: the box run inside the deletion) and the result reports it in
  `removed_text_boxes`; **moving the marker moves the box** (a deleted box and an inserted one). A marker the
  paragraph does not have, a repeated marker, or a marker in an added paragraph is refused (`invalid_argument`).
- **A deleted box is written as Word writes it** (owner decision 2). The owner's Word save of a tracked deletion of
  a paragraph holding a box shows: the paragraph mark deleted, one `w:del` holding the paragraph's text and the box
  run, and the box's own text left as ordinary `w:t` with no deletion inside the box. That is what Stet writes, so
  only the test structure check changed (§3).
- **Comment positions count in the agent's text** (owner decision 3). `add_comment` takes positions in the text
  the tools return, with `[CITATION_n]` and `[TEXT_BOX_n]`, and converts them to the visible text. A comment placed
  after a numbered citation, an author-year citation or a box now lands on the intended words.

## 2. Verified

- **In Word** (AppleScript, read-only, synthetic file). One document, edited through Stet's tools with tracked
  changes:
  - the word before a box replaced, the word after a box replaced, the first word after a box at the start of a
    paragraph replaced;
  - a box moved to the end of its paragraph, a box removed (marker dropped), a tracked paragraph deletion;
  - a comment on a word after a box and a comment on a word after an author-year citation.

  Word opened the file without repair and showed 10 revisions, exactly the intended ones (the moved box as one
  deleted and one inserted box). Accept all gave the agent's text with 5 boxes, each between the intended words.
  Reject all gave the original text with all 7 boxes and their text. The comment after the box was on "target".
  The comment after the citation was collapsed to a point after "target", but that is a separate, existing bug
  in comment ids (§5, first item), not a position error: its XML wraps exactly "target", and with only its
  `durableId` changed, Word put it on "target".
- **Local files** (counts only; 23 scanned): 10 files hold the template paragraph with a text box (H15 counted 9).
  Each reads with 1 marker. Changing the word before the marker (tracked), saving, re-reading and accepting kept
  the box between the same words in 10 of 10 files, lost no box, and every file parsed. The edits added no
  structure problems: the 2 that the check reports are already in the source files.
- The three real manuscripts used in H16 hold no text box.

## 3. Changes

- **Markers** (`parser.py`, `paragraph.py`, `serializer_common.py`):
  - the parser turns each run holding a text box directly in a paragraph into a `[TEXT_BOX_n]` run and keeps the
    run's XML in `Paragraph.field_codes`, next to the citations' field XML; numbering runs through the document;
  - `TEXT_BOX_MARKER_RE`, `PLACEHOLDER_RE` (citations and boxes), `is_text_box_marker`,
    `top_level_text_box_runs`;
  - `Paragraph.raw_text` and `get_display_text` drop markers. New methods: `text_box_markers`, `is_text_box_run`,
    `to_run_text` (citations as display text, markers kept) and `display_offset` (a position in the agent's text
    to one in the visible text).
- **Saving** (`serializer_revisions.py`, `serializer_field_codes.py`, `serializer_formatting.py`, `diff_core.py`):
  - the marker is its own diff word and is written back through the citation path. A kept marker restores the
    box's run unchanged. A deleted marker writes the box run inside the deletion, unchanged. An inserted marker is
    written inside the insertion;
  - the original side of the diff shows each box as its marker (`_visible_text_with_box_markers`), and box runs
    with markers are not kept as zero-width items. Boxes inside a tracked change or a hyperlink, and snapshots
    without markers, keep the H16 zero-width handling.
- **Existing comments** (`serializer_revisions.py`): anchor positions are converted from the visible text to the
  diff's text before they are mapped through an edit. This fixes an existing bug: a comment after a numbered
  citation lost a character on any edit to its paragraph ("[3]" is shorter than its placeholder). The markers need
  the same conversion.
- **Tools** (`src/agent/tools.py`, `tool_schemas.py`):
  - `edit_paragraph` checks markers (`_check_text_box_markers`) and reports `removed_text_boxes`;
  - `read_paragraph` adds `text_boxes` (`text_box_text`);
  - `insert_paragraph` refuses markers;
  - `add_comment` converts positions with `display_offset`;
  - `format_text` over a box is refused with "overlaps a text box";
  - `_holds_text_box` applies only to boxes without a marker.
- **Behaviour change:** `edit_paragraph` with empty text on a paragraph holding a box now deletes the paragraph
  with its box, like any paragraph. To keep the box, the agent keeps only the marker. Before H17, empty text
  cleared the text and kept the box (H16), and that still applies to work saved before H17.
- **Prompts:** a `[TEXT_BOX_n]` rule in the MCP guidance, the workspace agent prompt and the card-UI prompt (only
  when the paragraph has a marker).
- **Display:** the workspace view and the card UI skip marker runs (`render.py`, `session_adapters.py`,
  `session_utils.py`).
- Docs: hardening plan (row, status, known gap, backlog), glossary, decision log, test baseline (quality rule,
  Stage 3 plan).
- Builds: `dist/Stet.app`, `dist/stet-mcp` and the `.mcpb` rebuilt.

## 4. Tests

`.venv/bin/python -m pytest tests/`: **1528 passed, 7 skipped, 0 warnings** (baseline 1466). The 7 skips are the
expected opt-in live/local tests.

- New `tests/test_h17_fixes.py` (62 tests):
  - marker read in a body and a cell paragraph, `text_boxes`, numbering through the document, display paths;
  - the §2.1 table with the marker plus a box before the first word and after the last (10 cases), tracked and
    untracked, saved, re-read, accepted and rejected; the card UI path;
  - removing and moving the marker, tracked and untracked; unknown, repeated and added-paragraph markers refused;
    `insert_paragraph` with a marker refused;
  - a box and a citation in one paragraph; `format_text` beside the box and over it; `split_paragraph` at and
    after the box;
  - the deleted box as Word writes it;
  - snapshots: round trip with markers, and a snapshot without markers (as saved before H17) editing and clearing
    with the box kept;
  - comments after a numbered citation, an author-year citation and a box (new, and existing ones surviving an
    edit, tracked and untracked); a position inside a marker; a position past the end refused;
  - unit tests for the new helpers.
- Updated expectations (the paragraph's text now carries the marker):
  - `tests/test_table_cells.py`: three text-box cell tests compare `raw_text`; one also checks the marker;
  - `tests/test_h16_fixes.py`: the text-box paragraph tests write the marker in their edits. Clearing the text keeps
    the box by keeping only the marker. The tracked deletion test now uses the full structure check;
  - `tests/test_h9_fixes.py`: two text-box cell tests (read with the marker; the edit keeps the marker);
  - `tests/test_comment_write_delete.py`: `test_field_code_spanning_range` gives positions in the agent's text;
  - `tests/docx_structure.py`: `w:t` inside a deleted text box is allowed (the nearest enclosing deletion,
    insertion or text box decides), as Word writes it.

## 5. Observations (not changed)

- **About half of Stet's new comments are collapsed to a point in Word.** `generate_hex_id` picks a comment's
  `durableId` from the full 32-bit range (`comments.py` says other ids "can use full 0-F range"). Word treats a
  `durableId` of `0x80000000` or more as invalid and drops the comment's range, keeping only a point at its end.
  In the Word check, one of two comments had `8708EA53`. Changing only that value to `0708EA53` put the comment
  back on its words. The comment text is unaffected and the file opens normally. This was not caught before: the
  H16 Word check had one comment, with a lower id. The minor backlog already records the same range for
  `textId` as "not known to cause problems".
- **Positions Stet returns for existing comments** (spec §3.4): `list_comments` and `read_paragraph` return
  quoted text and context, not positions, so nothing needed converting.
- **Splitting just before a marker** keeps the box at the end of the first paragraph (spec §3.2 allows either
  half). In Word, pressing Enter before an inline box moves the box to the new paragraph.
- **Structure tools re-read the document.** After `split_paragraph`, `delete_paragraph` and the like, a box inside
  a pending tracked insertion (for example one just moved) has no marker, and later markers are renumbered. A
  stale marker is refused with a message, so the agent re-reads. The box inside the insertion is kept by the H16
  handling. Citations are renumbered the same way.
- A box run that carries its own tracked change outside the box (not seen in any file) would be reported under
  `degraded_citations` if its restoration failed, like a citation.
