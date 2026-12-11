# Hardening H5 Report: Keep existing tracked changes on edit

**Status:** Complete
**Spec:** [hardening_H5_spec.md](hardening_H5_spec.md) (approved 2026-11-19 with all five §7 recommendations)
**Plan:** [Post-Stage-1 hardening plan](../hardening_plan.md)
**Date:** 2026-11-19

---

## 1. What was done

Two commits, as decided in spec §7 Q1: part A (preservation and corruption fixes), then part B (visibility and
accept/reject).

### Part A: edits keep existing tracked changes

1. **One segment-preserving rebuild for tracked and untracked edits.**
   - An edited paragraph is rebuilt from the word-level diff against its source `<w:p>`.
   - Text that survives the edit keeps its run. A run inside someone else's `<w:ins>` keeps that wrapper:
     - the original `w:id` is used on first use;
     - a split insertion gets a fresh id for its second half.
   - Zero-width items are re-emitted at their mapped position:
     - existing deletions and move blocks;
     - bookmarks;
     - textless runs (page breaks, footnote references, drawings);
     - the single comment-range marker of a comment spanning paragraphs.
   - Wrappers are cut at those positions, so nothing lands inside a wrapper.
   - Untracked edits use the same path, with Stet's markup left out. Text deleted by an untracked edit is
     removed; inserted text is plain, with model formatting where the agent changed it.
2. **Deleting inside someone else's insertion.**
   - Tracked: produces Word's nested `ins > del`, so "Alice inserted, Stet deleted" stays visible (§7 Q2).
   - Untracked: shrinks the insertion.
3. **Corruption fixes.**
   - `w:rPrChange` and `w:pPrChange` are read nesting-aware (`element_end` / `first_element`), so an edit no
     longer writes malformed XML.
   - Untracked edits no longer duplicate text.
   - H4's tab normalisation no longer mistakes a paragraph-mark `<w:del/>` for a deletion block.
4. **Model.**
   - Inserted and deleted runs carry `revision_id`, `revision_author` and `revision_date`.
   - `to_dict` / `from_dict` round-trip them.
   - Nested `ins > del` is parsed.
   - An edit to a paragraph with existing revision runs goes through `replace_text_keeping_revisions`
     (word-level). Deleted runs stay put, and surviving inserted text keeps its metadata.
5. **Viewer.**
   - An edited paragraph shows the existing insertions and deletions next to Stet's changes.
   - Existing changes have a `title`, for example "Inserted by Alice".

### Part B: visibility and accept/reject on request

6. **`read_paragraph.tracked_changes`**: `{change_id, kind, author, date, text}` for each existing change
   (insertion, deletion, formatting, paragraph_properties). **`read_document`** adds `tracked_change_count`
   and `tracked_change_authors`.
7. **`resolve_tracked_changes(action, para_ids?, authors?, change_ids?)`**
   - **Mutating tool.** Accept or reject, untracked, following the spec §4.2 table.
   - **Refuses with no filter.** A whole-document call must pass `para_ids=["*"]`.
   - **Skipped changes.** Paragraph-mark revisions are left alone and listed in `skipped`.
   - **Kept markers.** Comment markers, comment-reference runs and bookmarks inside removed content stay in
     place. Comment anchors shift with the text.
   - **Recording.** The model records the resolved change ids per paragraph, persisted in `to_dict`.
   - **On save.** The serializer replays the recorded resolutions on the source paragraph before any Stet diff.
     So resolve-then-edit and edit-then-resolve both save correctly. Resolving alone also rewrites the
     paragraph.
   - **Chat.** The step shows one line, e.g. "accepted 4 tracked changes in 1 paragraph, 1 skipped".
8. **Prompt.** One bullet: existing changes are kept on edit, and are accepted or rejected only when the user
   asks.

## 2. Files touched

| File | Change |
|------|--------|
| `src/document_model/serializer_common.py` | `DEL_BLOCK_RE`, `MOVE_BLOCK_RE`, `element_end`, `first_element` |
| `src/document_model/serializer_formatting.py` | `_scan_paragraph_content` (runs + zero-width items, `ins_open`/`ins_key`) |
| `src/document_model/serializer_revisions.py` | `_EmitContext`; `_emit_original_range`, `_split_by_existing_insertion`, `_plain_insert_runs`, `_map_zero_width_items`; tracked/untracked flag; deleted-paragraph wrap keeps existing deletions |
| `src/document_model/serializer.py` | Plain edits use the shared rebuild; `_apply_resolutions` pre-pass (also in the H3 degrade probe) |
| `src/document_model/serializer_field_codes.py` | Move blocks excluded from visible text; nesting-aware rPr |
| `src/document_model/parser.py` | Revision id/author/date on runs; nested `ins > del` |
| `src/document_model/paragraph.py` | `Run.revision_author` / `revision_date`; `has_revision_runs`, `replace_text_keeping_revisions` |
| `src/document_model/model.py` | REPLACE keeps revision runs; `source_paragraph_xml`, `existing_tracked_changes`, `resolve_tracked_changes`; `_resolved_changes` persisted |
| `src/document_model/tracked_changes.py` (new) | `list_tracked_changes`, `resolve_paragraph_xml`, `change_filter`, `visible_text`, `changes_outside_paragraphs` |
| `src/workspace/render.py` | Merged existing + Stet rendering; author `title` |
| `src/agent/tools.py`, `tool_schemas.py`, `registry.py`, `prompts.py` | Read-tool fields, `resolve_tracked_changes`, prompt bullet |
| `static/js/workspace.js` | One-line resolve note in the step list |
| `tests/test_existing_revisions.py` (new) | 59 tests |
| `tests/test_serializer.py`, `tests/test_agent_tools.py` | Two plain-edit assertions compare visible text; registry set |
| Docs | This report, the spec, plan, glossary, decision log |

## 3. Deviations from spec

- **Unpaired comment markers are preserved.** Not in the spec. The untracked path (now shared) dropped the
  `commentRangeEnd` of a comment that starts in an earlier paragraph. The tracked path already did this before
  H5. Both now keep it. This was needed to avoid a regression on the Methods paragraph of test.docx.
- **Table cells.**
  - The parser stores a cell as one plain run, so the model has no revision runs for it.
  - `existing_tracked_changes` falls back to the source XML when a paragraph has no revision runs and was not
    edited this session.
  - Resolving such a paragraph carries the source's text change into the model text.
- **Whole-document resolve reports what it cannot reach.** Changes in paragraphs Stet does not model (a table
  cell's later paragraphs, text boxes) are listed in `skipped` with a reason, instead of silently remaining.
- **Word-level diff in the model** (`replace_text_keeping_revisions`). The spec did not fix the granularity.
  Word-level matches the serializer, so the screen and the saved file split changes the same way.

## 4. New names added to the glossary

`tracked_changes` module (`list_tracked_changes`, `resolve_paragraph_xml`, `changes_outside_paragraphs`),
`resolve_tracked_changes` tool, `read_paragraph.tracked_changes`, `read_document.tracked_change_count` /
`tracked_change_authors`, `Paragraph.replace_text_keeping_revisions`, `element_end` / `first_element`.

## 5. Decisions made mid-implementation

- **Resolutions are recorded as change ids and replayed on save.** The serializer always diffs against the
  source XML. Resolving that XML first makes the resolved paragraph the edit baseline without a second text
  model. Ids are stable in the source file; filters are applied once, when the tool runs.
- **Stet's baseline records follow a resolution.** In an edited paragraph, the viewer's baseline (the pending
  deletion record) gets the same text change. Otherwise rejected text would show as a Stet deletion.
- **Kept content is rescanned.** After an accepted deletion, a kept comment-reference run can still carry its
  own `rPrChange`; it is resolved too. Found on a local manuscript.

## 6. Test results

- **Full suite:** `.venv/bin/python -m pytest tests/` gives **1028 passed, 3 skipped, 0 warnings** (was 969;
  +59). The skips are the opt-in Ollama and `RUN_EVAL` tests. The `/legacy` card UI tests pass. Part A alone
  was 1001 passed, 3 skipped.
- **Local manuscript check** (18 real files; 2 Word lock files skipped; not committed).
  - **Edit probe.** One word was changed in every paragraph containing " the " (42–212 paragraphs per file),
    comparing new code against the H4 baseline:

    | | Baseline tracked | Baseline untracked | H5 tracked | H5 untracked |
    |---|---|---|---|---|
    | Well-formed saves | 12 / 18 | 8 / 18 | 17 / 18 | 17 / 18 |

    - **Re-parse mismatches:** in H5 these are a subset of the baseline's tracked mismatches in every file.
      Untracked mismatches equal tracked. All trace to the pre-existing issues in §7.
    - **The one remaining malformed file:** a paragraph anchoring a text box. The same paragraph fails on the
      baseline (§7).
    - **Unedited saves:** byte-identical for 16 of 18. The other two are earlier Stet saves, where re-saving
      applies H4's reply-anchor repair; the baseline is the same.
  - **Accept-all and reject-all** on the 16 files with tracked changes (4–810 each):
    - Every save is well-formed.
    - Nothing is left except changes in paragraphs Stet does not model, which are all reported in `skipped`,
      plus one insertion in the text-box paragraph.
  - **Resolve-all, then an edit to every eligible paragraph:** every save is well-formed except the text-box
    file. The remaining mismatches are the pre-existing escaping and citation bugs.

## 7. Related issues found (not fixed — out of scope)

- **Paragraphs anchoring a text box can't be edited safely.** The serializer's paragraph regex stops at the
  first nested `</w:p>` inside `w:txbxContent`, so editing such a paragraph writes malformed XML. This was
  already the case before H5; one local file is affected (a flowchart figure). Changes after the nested
  paragraphs are also not reached by `resolve_tracked_changes`. **Recommended next fix:** small, and it
  produces unopenable files.
- **Table cells are parsed as one run, with the cell's text pieces joined by spaces.** Editing a multi-run
  cell writes the extra spaces into the saved file, as part of Stet's change. This was already the case before
  H5. A cell's second and later paragraphs are not in the model at all.
- **`_plain_edited_para_ids` is not persisted in `DocumentModel.to_dict`.** After a checkpoint restore or a
  workspace session reload, earlier untracked edits are not written on save. Worth confirming and fixing.
- **`&`, `<` and `>` in an edited paragraph cause a spurious change.** Original text is extracted XML-escaped,
  while the model text is unescaped.
- **Citation placeholders can nest** (`[CITATION_[CITATION_3]]`) after an edit of some citation-dense
  paragraphs, and a placeholder can show in the re-parsed text.
- **Comment anchors** are extracted in raw text but mapped through a placeholder-space diff. A comment next to
  a citation can shift.
- **Hyperlink wrappers** (`w:hyperlink`) are lost on edit; the link text is kept.
- **`has_revised_formatting`** (the legacy card's formatting path) does not keep existing insertion wrappers.
  The workspace path does not use it.
- **A placeholder inside someone else's insertion** loses that insertion's attribution on edit (the field is
  restored whole).
- **Move revisions** are preserved but neither listed nor resolved, as the spec says. None occur in the local
  set.

## 8. What to watch next

- The first real run on a heavily tracked manuscript (e.g. a "…_Tracked.docx" returned by reviewers):
  - check that the file opens in Word with every reviewer's changes intact;
  - check that the agent leaves them alone unless asked.
- Whether the agent passes `para_ids=["*"]` only when the user asked for everything.
