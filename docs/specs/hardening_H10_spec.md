# Hardening H10 Spec: Comment locations for the agent

**Status:** Approved 2026-11-23 (Q1 row and header; Q2 context)
**Plan:** [Post-Stage-1 hardening plan](../hardening_plan.md) · **Depends on:** H9
**Origin:** Review of the 2026-11-23 exit re-pilot output
`stage1_M9c/260529_AZ WAKKA UTUC_OA_second draft_reviewer responses.docx`. The document opened cleanly and H9
behaved as intended, but the agent answered two comments by editing the wrong table, because Stet did not tell it
where the comments were.

---

## 1. Goal

1. **The agent knows where each comment is.** `list_comments` returns the paragraph a comment is anchored to, and
   for ranges that span paragraphs or table cells, where the range ends.
2. **Ranges across paragraphs or cells keep their text.** Today their `referenced_text` is empty.
3. **Comments on a single point (no range) come with surrounding text**, so the agent can see what they refer to.

## 2. Findings (verified 2026-11-23)

### 2.1 What happened in the re-pilot

- Komazaki's comments 107 ("N=192, 345, 244?") and 108 ("N=540,739, 506?") are anchored across Table 1's `n` row,
  from the cell "142" to the cell "162" (and "533" to "445").
- `list_comments` returned `referenced_text: ""` for both, and no location.
- The agent guessed and added "n = 192, 345, and 244, respectively" to a row label in a different table (the
  treatment-group table, where those totals don't belong). It then replied "Confirmed … and added those denominators
  to the timing row".
- Table 1's `n` cells are simple cells (H9), so the agent could have corrected them had it known where they were.

### 2.2 Causes

- **`list_comments` has no location field.** It returns `referenced_text` only, computed from the start paragraph.
  The agent finds the paragraph by searching for that text, which fails when the text is empty or repeated.
- **The parser drops the end of a cross-paragraph range.** `_parse_comments` stores `end_offset = start_offset` when
  the range ends in another paragraph (`parser.py`, anchor creation). Everything downstream treats `end_offset` as
  relative to `end_para_id` (`model.py` anchor shifting; `workspace/render.py` highlighting), so:
  - `referenced_text` for a cross-paragraph range is empty or wrong;
  - the viewer highlights the end paragraph only up to the start offset (for 107: nothing in the "162" cell).
- **The saved file is not affected.** Untouched comment markers are written back in place (checked: 107 and 108 end
  after "162" and "445" in both the source and the output).
- **Point comments.** Thread 59 is anchored at a single position in paragraph `5A0D8852`; its `referenced_text` is
  empty by nature.
- In this manuscript: 41 threads; 2 cross-cell ranges (107, 108); 1 point comment (59).

## 3. Scope

### 3.1 Parser keeps the real end offset

- For a range that ends in another paragraph, `CommentAnchor.end_offset` is the offset within `end_para_id` where the
  range ends (the documented meaning). Single-paragraph anchors are unchanged.
- No change to how comment markers are written on save.

### 3.2 `list_comments` returns the location

Each thread gains:

- `para_id`: the paragraph (or table cell) where the root comment's range starts.
- `end_para_id`: only when the range ends in a different paragraph or cell.
- `referenced_text` for a cross-paragraph range: the start paragraph from the start offset, any paragraphs in
  between, and the end paragraph up to the end offset. Cells of the same table row are joined with `" | "`, other
  paragraphs with `"\n"`. Capped at 300 characters with "…".
- For a point comment (no range): `context`, up to 40 characters either side with `▮` at the comment's position.
- When `para_id` is a table cell (§7 Q1):
  - `table_row`: that row's cells joined with `" | "`;
  - `table_header`: the table's first row, joined the same way.
- A thread whose anchor paragraph is no longer in the model (e.g. deleted this session) has no location fields,
  as today.

### 3.3 Tool description

- The `list_comments` description says that `para_id` / `end_para_id` are the ids to pass to `read_paragraph` and
  `edit_paragraph`. No system prompt change.

## 4. Tests (default suite, offline)

- **Parser:** a synthetic table whose comment runs from one cell to another: `end_para_id` is the last cell and
  `end_offset` is the end of its text. A range across two body paragraphs likewise. Single-paragraph anchors are
  unchanged.
- **`list_comments`:**
  - single-paragraph comment: `para_id` set, no `end_para_id`, `referenced_text` as today;
  - cross-cell comment: `para_id`, `end_para_id`, `referenced_text` "142 | 277 | 162", `table_row` and
    `table_header`;
  - cross-paragraph comment in body text: text joined with a newline;
  - point comment: `context` with the `▮` marker;
  - long range: capped with "…".
- **Viewer:** the cross-cell comment's highlight covers the end cell's text (render test on the synthetic fixture).
- **Save:** saving after an unrelated edit leaves the cross-cell comment's markers where they were.
- **Local acceptance (not in the suite):** on the source manuscript, threads 107 and 108 list
  `6C3AB6B6 → 0E36BF51` and `3B9E59D1 → 257B7E11` with text "142 | 277 | 162" and "533 | 707 | 445", and the
  row and header; thread 59 has context.

## 5. Your 2026-11-23 output

H10 does not change files already written. In `…_reviewer responses.docx`:

- reject the two "n = …" row-label edits in the treatment-group table (`4343D37C`, `50D7D25B`);
- change Table 1's `n` row to 192 / 345 / 244 and 540 / 739 / 506;
- the content fixes from the review (Tokumaru's CRediT roles, the Table 1 age row, Miyake/Shiga) are separate from
  this spec.

## 6. Out of scope

- Stopping the agent from editing the EndNote bibliography directly (it appended Shiga and Miyake inside reference
  25, which EndNote's next update will erase). Related to the known gap on adding citations; not chosen for H10.
- Locations for replies' own anchors (replies share the root's anchor in Word).
- Anchors inside text boxes, footnotes or headers beyond what the model already holds.
- Agent accuracy issues from the review (Tokumaru's CRediT roles, Miyake named against an author's wish).
- Complex-cell editing and adding citations (known gaps).

## 7. Decisions for the owner (recommendations)

1. **Table context.** *Recommend:* include `table_row` and `table_header` for comments in tables (§3.2). The row
   alone ("n | 142 | 277 | 162") identifies what is being questioned, and the header gives the columns' meaning.
   *Alternative:* `para_id` only; the agent reads the cells itself.
2. **Point comments.** *Recommend:* `context` with a marker (§3.2). *Alternative:* `para_id` only.
