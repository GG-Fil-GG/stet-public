# Hardening H18 Report: Comment and paragraph ids in Word's range

**Spec:** [hardening_H18_spec.md](hardening_H18_spec.md) · **Date:** 2026-12-03 · **Status:** Complete

## 1. Outcome

- **Every comment Stet adds now covers its words in Word.** Before, about half were collapsed to a point at the
  end of their words. The cause was each comment's `durableId`: Microsoft's specification requires it to be below
  `0x7FFFFFFF`, but Stet picked it from the full range.
- **Files Stet saved before H18 are repaired when Stet saves them again** (owner decision 1). Each out-of-range
  `durableId` of a comment by Stet gets a new value in range, which brings those comments back onto their words.
  Comments by anyone else are never changed (owner decision 2, taken after the first implementation). This only works if Word
  has not saved over the file, because Word drops the comment's range when it saves.
- **New paragraph `textId` values are in range too** (below `0x80000000`). That covers comment paragraphs,
  paragraphs created by the structure tools, and paragraphs inserted through the model.

## 2. Verified

- **In Word** (AppleScript, read-only, synthetic files):
  - **as before H18:** 16 Stet comments, their `durableId` values starting with each hex digit 0 to F. The 8
    starting 0–7 covered their words; the 8 starting 8–F were collapsed to a point;
  - **the same file re-saved by Stet:** all 16 covered their words;
  - **new comments saved by Stet:** 16 comments, 4 replies and 1 resolved thread. All 20 covered their words, and
    the replies were in their threads. AppleScript cannot read a comment's resolved state; the file marks the
    thread as resolved as before (H18 does not change that code).
- **Local files** (counts only): each of the 29 files in `test_data/local` opened and saved through Stet into
  `/tmp`. Out-of-range `durableId` values went from 204 (in 11 files) to 0, and no id of a comment by anyone else
  changed. Comment threads (ids, quoted text,
  number of comments) were unchanged in all 29, and so was the order of `commentsIds.xml`.
- The 204 out-of-range values all belonged to comments by Stet (46% of its 443 comments); none of the 2,458
  comments by Word was out of range.

## 3. Changes

- **Generators** (`src/document_model/utils.py`):
  - `generate_durable_id` gives values from `00000001` to `7FFFFFFE`;
  - `generate_text_id` gives values from `00000001` to `7FFFFFFF`;
  - `is_valid_durable_id` checks a value (curly braces allowed).

  Both generators stay unique against existing ids (case-insensitive). `generate_hex_id` is now used only for
  `rsid` values, which have no limit.
- **Used by:** new comments and replies (`comments.py`), structure-tool paragraphs (`structure.py`), and
  model-inserted and model-split paragraphs (`model.py`).
- **Repair on save** (`serializer_comments.py`, `serializer.py`):
  - `_plan_durable_id_repairs` picks a new in-range value for each out-of-range `durableId` of a comment by Stet
    (author "Stet", `STET_AUTHOR`) in the source;
  - `_repair_durable_ids` writes the new values into `commentsIds.xml` and `commentsExtensible.xml`, keeping the
    curly-brace form where used;
  - comments by anyone else and comments being removed are skipped. The number of ids changed is logged.

  Structure tools save through the same path, so their working copy is repaired too.
- **Docstrings:** the ones that said `textId` and `durableId` can use the full range are corrected (`utils.py`,
  `comments.py`, `paragraph.py`, `model.py`).
- Docs: hardening plan (row, status, backlog), glossary, decision log, test baseline (quality rule, Stage 3 plan).
- Builds: `dist/Stet.app`, `dist/stet-mcp` and the `.mcpb` rebuilt.

## 4. Tests

`.venv/bin/python -m pytest tests/`: **1557 passed, 7 skipped, 0 warnings** (baseline 1528). The 7 skips are the
expected opt-in live/local tests.

- New `tests/test_h18_fixes.py` (29 tests):
  - the generators: 3,000 draws each in range, uniqueness in any case, giving up when every draw is taken, and
    `is_valid_durable_id` cases;
  - new comments and replies, structure-tool paragraphs, and model insert and split paragraphs: ids in range in the
    saved file;
  - repair on save:
    - out-of-range values of Stet comments replaced, with and without curly braces;
    - a comment by someone else with an out-of-range value left unchanged, also next to a repaired Stet comment;
    - the two parts agree;
    - dates, threads and comment ranges kept;
    - in-range ids unchanged;
    - repair together with edits and new comments;
    - a removed comment with an out-of-range id;
    - the structure tools' working copy.
- **Every save in the suite is checked:** an autouse fixture in `tests/conftest.py` checks each file a test saves.
  Every new `durableId` and `textId` (including repaired ones) must be in range (`out_of_range_ids` in
  `tests/docx_structure.py`).
- Updated: `tests/test_serializer.py::test_structural_changes_in_serialize_revisions` built its new paragraph with
  the old full-range generator, and the new check caught it. It now uses `generate_text_id`.

## 5. Observations (not changed)

- Out-of-range `textId` values already in files (251 in 11 local files) are left as they are (spec §3.2). No
  effect in Word is known.
- A comment Stet wrote under another author name (the tools and the card-UI export accept one; every path defaults
  to "Stet") is not repaired. None was found in the local files.
- A comment whose range Word already dropped, by saving over a file Stet wrote before H18, cannot be restored.
- `generate_valid_para_id` folds digits 8–F onto 0–7, so `paraId` values starting 0–7 come up twice as often. It
  is in range and unchanged.
