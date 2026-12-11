# Hardening H4 Report: Exit re-pilot fixes

**Status:** Complete
**Spec:** [hardening_H4_spec.md](hardening_H4_spec.md) (approved 2026-11-19 with all three §6 recommendations)
**Plan:** [Post-Stage-1 hardening plan](../hardening_plan.md)
**Date:** 2026-11-19

---

## 1. What was done

1. **Tabs and soft line breaks round-trip.**
   - Inside the parser and serializer, a run-level `<w:tab/>` is now the character `\t` and a text-wrapping
     `<w:br/>` is `\n`.
   - `normalize_run_breaks` converts them when `document.xml` is read: in the parser, the serializer's
     source cache and the save path. `denormalize_run_breaks` writes them back as elements on save.
   - Because the conversion happens at the boundary, all ~15 existing offset routines (comment anchors,
     revision diff, field restore, formatting inheritance) count tabs as text without being changed.
   - The agent sees "Methods\tThis…". Removing a tab is a normal tracked deletion.
   - The viewer shows a tab as a gap; it already rendered `\n` as a line break.
   - One prompt sentence: keep tabs and line breaks unless the edit is about them.
2. **Replies are always anchored (visible in Word).**
   - `_anchor_exists` now matches only comment markers. Revision and bookmark ids no longer count.
   - New replies are placed after the last *fully* anchored reply, or after the root's markers. This stops
     the second-reply cascade.
   - If the root has no markers, a warning is logged.
3. **Reply honesty and no-op edits (visibility, not blocking).**
   - `edit_paragraph` adds `unchanged: true` plus a `note` when nothing changed.
   - `add_comment_reply` returns `thread_edited`, plus a `note` when it is false. It is true when either:
     - an applied edit named the thread in `addresses_thread_id` this session; or
     - the reply's author has a pending tracked change in the thread's anchor paragraph.
   - The chat step list shows "no change" and "reply only, no edit". The summary line counts "N replies
     without an edit" and "(N without change)".
4. **Comment bubbles no longer quote the referenced text.** Click-to-anchor is unchanged, and the model still
   receives `referenced_text`.
5. **Docs.** The three future UI items are recorded in `_legacy/future_improvements.md`: comments collapsed or
   expanded by default, a "hide comments" toggle, and the Details checkbox versus click-to-expand.

## 2. Files touched

| File | Change |
|------|--------|
| `src/document_model/serializer_common.py` | `normalize_run_breaks`, `denormalize_run_breaks` |
| `src/document_model/parser.py` | `_read_document_xml` (normalized) used by body and anchor parsing |
| `src/document_model/serializer.py` | Normalize the source XML (cache + save); denormalize the saved `document.xml` |
| `src/document_model/serializer_comments.py` | `_anchor_exists` limited to comment markers; `_has_full_anchor`; root-markers guard |
| `src/agent/tools.py` | `unchanged`/`note` on `edit_paragraph`; `thread_edited`/`note` on `add_comment_reply`; `thread_has_edit`; in-memory edit linkage |
| `src/agent/prompts.py` | One sentence on tabs and line breaks |
| `src/workspace/render.py` | Tab → `<span class="ws-tab">` in the viewer |
| `static/js/workspace.js`, `static/css/workspace.css` | Bubble quote removed; "no change" / "reply only, no edit" notes and summary counts; `.ws-tab` |
| `tests/test_tabs_breaks.py` (new) | 13 tests |
| `tests/test_serializer.py`, `tests/test_agent_tools.py`, `tests/test_workspace_page.py` | Reply-anchor (4), linkage/no-op (6), UI asset (2) tests |
| Docs | This report, the spec, plan, glossary, decision log, future improvements |

## 3. Deviations from spec

- **"Edited" counts only the reply author's tracked changes.** Spec §3.3 said "a pending tracked change" in
  the anchor paragraph. Manuscripts contain human tracked changes, which would mark those threads as
  edited when they are not. So only revisions by the replying author (normally "Stet") count. A test covers
  it.
- **Existing files are repaired on re-save.** Spec §3.2/§5 said existing files would not be repaired. In fact,
  re-saving draft_3 with H4 gives all four hidden replies their anchors, because the serializer now
  recognises them as unanchored. No extra code was needed.
- **`xml:space="preserve"`** is written on a split text piece only when it has edge whitespace (Word's
  convention). A redundant original attribute on a tab-adjacent run is dropped; this makes no difference to
  Word.

## 4. New names added to the glossary

`normalize_run_breaks` / `denormalize_run_breaks`, `thread_has_edit`, `add_comment_reply.thread_edited`,
`edit_paragraph.unchanged`.

## 5. Decisions made mid-implementation

- **Boundary conversion instead of a "break-aware" offset model.** Converting at read/write time keeps every
  existing offset routine correct unchanged, and is the smallest diff. Each break is folded into the
  neighbouring text of its run ("Methods\tThis" in one `<w:t>`), because `_split_run_and_insert` reads a
  run's first `<w:t>` only.
- **Soft break = `\n`.** Multi-paragraph edits split on `\n\n`, so two *consecutive* soft breaks in one
  paragraph would read as a paragraph split if that paragraph is edited. Real documents have 0–4 soft breaks
  per file and none were consecutive in the local set. Recorded as a limitation (§7).
- **Edit linkage lives on the in-memory model** (`model._stet_edited_threads`). It is not saved, so after a
  checkpoint restore only the tracked-change rule applies, as the spec says.

## 6. Test results

- **Full suite:** `.venv/bin/python -m pytest tests/` → **969 passed, 3 skipped, 0 warnings** (was 944; +25).
  The skips are the opt-in Ollama and `RUN_EVAL` tests. The `/legacy` card UI tests pass.
- **Byte-identical unedited saves:** all 14 local manuscripts (including the pilot) produce a `document.xml`
  identical to the source. Tab-bearing paragraphs per file: 0–120.
- **Pilot check (local, not committed):**
  - Edits to 4 paragraphs, including the Abstract Methods paragraph, then 2 replies on each of the 41
    threads.
  - Result: 153 comments, all with range start, end and reference. The Methods tab is kept. LibreOffice
    opens the file (read-only QA).
  - Re-saving draft_3 restores the four hidden replies on threads 94 and 96.
  - `thread_edited` was true for 7 of 41 threads, matching the 4 edited paragraphs and their anchors.

## 7. Related issues found (not fixed — out of scope)

- **Editing a paragraph silently accepts other authors' tracked changes.** If a paragraph already has
  tracked insertions or deletions by someone else, an agent edit rebuilds it from the current text, and
  their markup disappears; only Stet's changes remain. This predates H4: draft_3 lost an "Authors" deletion
  (" cohort") in the Abstract this way. In the pilot, 6 of 835 paragraphs have such changes. Manuscripts
  returned with heavy tracking (e.g. "…_Tracked.docx") would hit it often. **Recommended as the next fix.**
- **Consecutive soft line breaks** in an edited paragraph would be read as a paragraph split (§5). Rare.
- **Duplicate replies** (the agent replying twice to one thread) are still possible; cosmetic.
- **Dash garbling in reply text.** A re-pilot reply contained "stage II 1IV" (from "II‒IV" in the comment).
  The reply text the model writes may not get the same dash protection as edits. Not investigated further.
- **Carried over:**
  - Save during an agent run is not locked.
  - Split-created paragraphs bypass the safety net.
  - Restore cost on citation-heavy paragraphs.

## 8. What to watch next

- Whether the agent reacts to the `thread_edited: false` note by making the edit or rewording the reply.
  The gpt-5.5 comparison run predates H4.
- The "replies without an edit" count in the chat summary is the quick check after a long run.
