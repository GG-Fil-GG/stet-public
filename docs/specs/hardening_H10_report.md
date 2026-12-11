# Hardening H10 Report: Comment locations for the agent

**Status:** Complete
**Spec:** [hardening_H10_spec.md](hardening_H10_spec.md) (approved 2026-11-23: Q1 row and header; Q2 context)
**Plan:** [Post-Stage-1 hardening plan](../hardening_plan.md)
**Date:** 2026-11-23

---

## 1. What was done

- **Parser keeps the real end of cross-paragraph ranges (§3.1).** For a comment that ends in another paragraph or
  table cell, `CommentAnchor.end_offset` is now the offset within `end_para_id`, as documented. Before, it was set to
  the start offset. Single-paragraph anchors and the saved file are unchanged.
- **`list_comments` returns the location (§3.2).** Every thread with an anchor in the model gains:
  - `para_id`, and `end_para_id` for ranges across paragraphs or cells;
  - `referenced_text` for those ranges, with cells of one row joined by `" | "` and other paragraphs by a
    newline, capped at 300 characters;
  - `context` for point comments: up to 40 characters either side, with `▮` at the position;
  - `table_row` and `table_header` for comments in a table.
- **Tool description (§3.3)** tells the agent to pass `para_id` / `end_para_id` to `read_paragraph` and
  `edit_paragraph`. No system prompt change.

## 2. Files touched

- `src/document_model/parser.py`: the `end_offset` of cross-paragraph anchors.
- `src/agent/tools.py`: `list_comments` location fields; `_ParagraphLayout`, `_anchor_location`, `_row_text`.
- `src/agent/registry.py`: `list_comments` description.
- `src/document_model/plain_text.py`: a cross-paragraph comment range now ends in its end paragraph (see §3).
- `tests/test_h10_comment_locations.py` (new, 11 tests); `tests/test_guidance_eval.py` (see §3).
- Docs: this report, the spec (approved), the plan, glossary (`list_comments` row), decision log.

## 3. Deviations from spec

- **Legacy plain-text view.** `PlainTextViewBuilder` added `end_offset` to the start paragraph's position. With the
  parser fix, that would have given part of the start paragraph. A cross-paragraph range now runs to its offset in
  the end paragraph. The legacy view's suite passes unchanged.
- **Guidance-eval fixture guard.** `test_agent_cases_match_fixture` checked that in-scope threads are highlighted
  only in in-scope paragraphs. In `test.docx`, comment 0 really runs from the Introduction to the end of the Methods
  paragraph; before H10 the viewer showed only the Introduction part. The guard now compares each thread's start
  paragraph, which is what the cases mean ("comments on the Introduction"). The eval cases themselves are unchanged.

## 4. New names added to the glossary

- `list_comments` row updated with the H10 fields. The helpers are private.

## 5. Decisions made mid-implementation

- **Paragraph order** for joining a range comes from the document's top-level elements with table cells in row
  order, the same order `render_document` uses.
- **An end paragraph the model doesn't hold** (e.g. a cell's second paragraph) gives `referenced_text` from the
  start offset to the end of the start paragraph and no `end_para_id`, rather than guessing.

## 6. Test results

- **Full suite:** `.venv/bin/python -m pytest tests/` gives **1119 passed, 7 skipped, 0 warnings** (H9 baseline:
  1108 passed, 7 skipped).
- **Skips (all opt-in, unchanged):** 1 Ollama, 2 guidance eval, 4 live OpenAI smoke tests.
- **Against the pre-H10 source,** 9 of the 11 new tests fail. The two that pass on both are baseline checks
  (single-paragraph anchors, and markers kept on save).
- **Local acceptance (not in the suite).** On `260529_AZ WAKKA UTUC_OA_second draft.docx`:
  - thread 107: `6C3AB6B6 → 0E36BF51`, "142 | 277 | 162", row "n | 142 | 277 | 162", header
    "Characteristic | 2013–2017 (N = 2,076) | …";
  - thread 108: `3B9E59D1 → 257B7E11`, "533 | 707 | 445", same header;
  - thread 59 (point comment): context "…outcomes of UTUC [16]. ▮This study represents the largest descri…";
  - all 41 threads have a `para_id`.

## 7. Related issues found (not fixed — out of scope)

- **The workspace comment panel** (`routes/workspace.py`) computes its own quoted text from the start paragraph
  only, so cross-cell comments still show an empty quote there. It could reuse `_anchor_location`.
- **The agent edits the EndNote bibliography directly** (it appended Shiga and Miyake inside reference 25 on
  2026-11-23; the next EndNote update erases them). Listed as out of scope in the spec.
- **Agent content errors in the 2026-11-23 output** (Tokumaru's CRediT roles, the Table 1 age row, Miyake named
  against an author's wish) are model behaviour.

## 8. What to watch next

- On the next run with table comments: that the agent edits the cells `list_comments` names, and that replies
  describe the right table.
