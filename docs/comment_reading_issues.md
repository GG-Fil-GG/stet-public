# Comment reading issues

**Date:** 17 November 2026
**Status:** all three reader issues fixed 17 November 2026 (`src/document_model/parser.py`); the export-only behavior stays in the website tool. Tests: `tests/test_comment_reader_edge_cases.py` + fixture `test_data/synthetic/comment_edge_cases.docx`.
**Code:** `src/document_model/parser.py` (`_parse_comments`, `_parse_comments_extended`, `_parse_comments_ids`, `_parse_comments_extensible`, `_parse_comment_anchors`, `_anchor_note_comments`)

These came up while checking Stet's comment reader against the browser review export on stetlabs.ai. That export is a separate parser. It used Stet's comment model as a reference and did not change this repository.

One issue is worth fixing in Stet. Two others are real, but they do not affect comment addressing today. The export-only behavior at the end should stay in the website tool.

`docs/document_model_design.md` already lists the paraId layout of a multi-paragraph comment as an open question. The first issue below is that question, with the failure it causes.

## 1. A multi-paragraph comment is identified by its last paragraph only

Worth fixing.

`_parse_comments` walks every paragraph inside a `w:comment` and keeps only the last `w14:paraId`. That single id is what `para_id_to_comment` stores. Threading, resolved status, and the durable id are all looked up through that map:

- `commentsExtended.xml` matches `w15:paraId` and `w15:paraIdParent`
- `commentsIds.xml` matches `w16cid:paraId`

Word does not promise that those files point at the last paragraph. A comment body can have several paragraphs, and the extended or ids entry often points at an earlier one. The lookup then misses.

When `commentsExtended.xml` misses, `_parse_comments_extended` assigns the entry by position in the file. A reply or a resolved flag can land on a different comment. Leaving the comment unmatched is safer than that guess.

The review export keeps every paragraph paraId for the comment and joins on any of them. It does not fall back to file order. Stet can keep storing one `Comment.para_id` for comments it writes. The read-side map is the part that needs every paragraph.

Compare paraIds case-insensitively. Word writes the same hex value in either case.

**Fixed.** `_parse_comments` now indexes *every* comment-paragraph paraId into `para_id_to_comment` (lower-cased), not just the last. `_parse_comments_extended` matches on that map case-insensitively and the file-order positional fallback is removed — an entry whose paraId cannot be resolved is skipped rather than guessed. `Comment.para_id` still stores the last paraId (unchanged for what Stet writes).

## 2. UTC timestamps are read with the wrong key

Real, and low impact unless something starts using `Comment.date_utc`.

`_parse_comments_extensible` looks up `w15:paraId` and `w16:dateUtc` on each `commentExtensible` element. The file is not keyed that way. `_build_comment_extensible_element` writes `w16cex:durableId` and `w16cex:dateUtc`. The reader never fills `date_utc` on comments that were already in the document.

Stet already shows `w:date` from `comments.xml`, which is the timestamp Word shows. On save, existing `commentsExtensible.xml` entries are left in place. New entries fall back to `comment.date` when `date_utc` is empty. So addressing and saving still work.

Do not stop reading or writing this file. If `date_utc` needs to be populated, join `w16cex:durableId` to the durable id from `commentsIds.xml`.

**Fixed.** `_parse_comments_extensible` now reads `w16cex:durableId` + `w16cex:dateUtc` and joins the durable id (resolved from `commentsIds.xml`) back to the comment. Note the old code was worse than "wrong key": it referenced an **undefined** `NS_W16`, so it raised a `NameError` that the broad `except` swallowed — `date_utc` was never populated for any document. It is now filled on existing documents (verified on `dummy.docx`).

## 3. Comment ranges in footnotes and endnotes are ignored

Real, and only matters for a comment whose highlight is in a note.

`_parse_comment_anchors` reads `word/document.xml` only. A range in `word/footnotes.xml` or `word/endnotes.xml` never becomes an anchor, so the comment has no target paragraph. The review export reads both note parts and places the comment at the footnote or endnote reference in the body.

**Fixed.** While walking the body, `_parse_comment_anchors` now records each `w:footnoteReference`/`w:endnoteReference` position. The new `_anchor_note_comments` then reads `word/footnotes.xml`/`word/endnotes.xml`, and for a comment range found inside a note, anchors the comment at that note's reference mark in the body (matching the export's placement). Body-anchored comments are untouched; separator/continuation notes (never referenced) are skipped.

## Leave these in the review export

The website tool hides two kinds of row until the reader asks for them: comments whose highlight is only deleted text, and tracked changes with no text. That follows Word's review pane. It is a display choice, not a reader bug. Stet should still load those comments.

The export also labels a deleted highlight as `[deleted] …`, and it treats a custom style as a heading when the style is based on a heading or carries an outline level. Stet does not build that table. The agent already receives the paragraph's `style_id`. Those rules matter only if Stet later grows an outline of its own.
