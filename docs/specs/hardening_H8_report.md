# Hardening H8 Report: Deleted citations as tracked field deletions; per-edit revision dates; visible snapshot restore

**Status:** Complete
**Spec:** [hardening_H8_spec.md](hardening_H8_spec.md) (approved 2026-11-22 with all three §7 recommendations; amended
the same day with §3.4)
**Plan:** [Post-Stage-1 hardening plan](../hardening_plan.md)
**Date:** 2026-11-22

---

## 1. What was done

1. **A deleted citation is a tracked deleted field.**
   - In a tracked edit, the `DELETE` branch of `_apply_diff_to_paragraph` now writes the **whole** placeholder
     inside Stet's `<w:del>`, not its first few characters. Output offsets then match the diff side, so existing
     deletions, bookmarks and comment markers later in the paragraph land in the right place. This removes the
     nested `w:del` that made Word repair the file.
   - `_restore_field_codes` finds a placeholder in deleted text and replaces its run with the field in deleted
     form (`_deleted_field_xml`: `w:t` → `w:delText`, `w:instrText` → `w:delInstrText`), inside the same
     `<w:del>`. Rejecting the change in Word restores the live EndNote citation; accepting removes it.
   - If the field carries its own revision marks (it can't nest inside a `w:del`), the deleted display text is
     written instead, with a warning and a `degraded_fields` entry that includes the `para_id`.
   - Untracked edits are unchanged: a deleted citation is removed.
2. **Re-inserted citations stay tracked (amendment §3.4).** When the diff deletes and re-inserts a citation
   (because the text next to it changed), the re-inserted field now stays inside its `<w:ins>`. Before, the
   wrapper was dropped, so the field was live and untracked. With item 1 in place, rejecting the change would
   have left the citation twice. A field with its own revision marks keeps the old behaviour.
3. **Per-edit dates.** `_latest_revision_timestamps` maps each paragraph to its latest pending revision. Rebuilt,
   inserted and deleted paragraphs are each dated by their own edits, not by the session's first revision.
4. **Visible snapshot restore.**
   - `WorkspaceSession.open_document` records `restored_snapshot_saved_at` when it restores a working snapshot.
     Switching, closing or reverting the document clears it.
   - The document summary (`/document/open`, and the auto-reopen on workspace open) includes
     `restored_from_snapshot: {saved_at}` or `null`.
   - The workspace shows a notice bar (for example "Unsaved edits from 19 Nov, 11:27 were restored.") with **Discard them**
     (the existing Revert) and a dismiss button. Saving also hides it.
   - When and how snapshots are written, kept and restored is unchanged.

## 2. Files touched

| File | Change |
|---|---|
| `src/document_model/serializer_revisions.py` | Whole placeholder in tracked `DELETE`; `_latest_revision_timestamps`; per-paragraph timestamps |
| `src/document_model/serializer_field_codes.py` | `_deleted_field_xml`; deleted-field restore and its degrade path; inserted fields stay inside `<w:ins>`; `para_id` passed for degrade records |
| `src/workspace/state.py` | `restored_snapshot_saved_at`; `_load_working_model` returns the snapshot date |
| `src/routes/workspace.py` | `restored_from_snapshot` in the document summary |
| `templates/workspace.html`, `static/js/workspace.js` | Restore notice with Discard / dismiss |
| `tests/docx_structure.py` (new) | `structural_problems` helper |
| `tests/test_h8_fixes.py` (new) | 14 tests: deleted field, sibling placement, accept/reject, untracked, re-inserted citation, `_deleted_field_xml`, degrade path, dates, snapshot notice |
| `tests/test_existing_revisions.py` | Every H5 save case also asserts `structural_problems == []` |
| `tests/test_field_safe_editing.py` | Dropped-citation test updated to the new tracked shape (2 deleted fields, 3 live) |
| Docs | This report, spec status and amendment, glossary, decision log, plan |

## 3. Deviations from spec

- **§3.2 paragraph insert and delete.** The draft said these paths already used their own revision's timestamp.
  They did not (they also got the session's first timestamp). They now use their own paragraph's latest
  timestamp, like rebuilt paragraphs.
- **§3.4 added mid-implementation** with your approval (see §5).
- **`test_field_safe_editing.py::test_dropping_a_citation_is_allowed_and_valid`** asserted that a tracked removal
  makes the citation vanish (9 field characters). That is the behaviour §7 Q1 replaced, so the assertion now
  checks the deleted-field shape and the structural helper.

## 4. New names added to the glossary

- `_deleted_field_xml`, `_latest_revision_timestamps`, `structural_problems` (new rows).
- `WorkspaceSession` row: `restored_snapshot_saved_at` / `restored_from_snapshot`.

## 5. Decisions made mid-implementation

- **Re-inserted citations (§3.4, owner-approved 2026-11-22).** Found while updating the dropped-citation test: a
  citation the diff deletes and re-inserts came out live and untracked, so after H8 rejecting the change would
  duplicate it. Fixed by replacing only the field's run and leaving the `<w:ins>` wrapper in place.
- **Fixture shape.** The old code nests a misplaced existing deletion only when the shifted offset falls between
  two runs of the same Stet deletion (in the re-pilot: " " and "option"). The citation fixture therefore splits
  "meta-analyses " into two runs. With that, 12 of the 14 H8 tests fail on the pre-H8 source. The other 2
  (the untracked deletion and the accept-only check) are meant to pass on both.

## 6. Test results

- **Full suite:** `.venv/bin/python -m pytest tests/` gives **1086 passed, 7 skipped, 0 warnings** (H7 baseline:
  1072 passed, 7 skipped).
- **Skips (all opt-in, unchanged):** 1 Ollama, 2 guidance eval, 4 live OpenAI smoke tests.
- **Re-pilot regression (local, not in the suite).** All 23 `edit_paragraph` calls from the 2026-11-22 run
  transcript were replayed on a fresh parse of `260529_AZ WAKKA UTUC_OA_second draft.docx` and saved:
  - `structural_problems` reports nothing; no placeholder fragments anywhere;
  - `5A0D8852`: Authors' deletion "an AT" is a sibling of Stet's deletions; 4 field begins, as in the source;
  - `266758C7`: the churned `[CITATION_32]` is one tracked deleted field plus one tracked inserted field.
- **Not yet confirmed in Word itself.** Word's repair prompt couldn't be observed from here (Computer Use lacked
  Accessibility / Screen Recording permission). The clean re-run (§7 Q3) is the end-to-end check.

## 7. Related issues found (not fixed — out of scope)

- **Diff churn around citations.** When punctuation or a word next to an unchanged citation changes, the diff
  deletes and re-inserts the citation. That is valid now, but it adds a deleted and an inserted citation to
  Word's change list where a reader expects none.
- **Comment `textId` ≥ `0x80000000`.** Not a cause of the repair (earlier outputs opened), but outside the range
  Word itself writes.
- **Duplicate `w14:paraId` in the source manuscript.** Pre-existing in the author's file; Stet keeps them.
- **Checkpoint labels** truncate to look identical (from the H7 report; still open).
- **The 2026-11-22 output** still has the problems described in the spec. It is superseded by the clean re-run.

## 8. What to watch next

- The clean re-run of the 2026-11-22 task (§7 Q3): open the document, discard the restored edits, run the same
  instruction, save, open in Word.
