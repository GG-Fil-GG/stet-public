# Hardening H8 Spec: Deleted citations as tracked field deletions; per-edit revision dates; visible snapshot restore

**Status:** Approved 2026-11-22 (all three §7 recommendations); amended 2026-11-22 with §3.4 (owner-approved)
**Plan:** [Post-Stage-1 hardening plan](../hardening_plan.md) · **Depends on:** H7
**Origin:** Exit re-pilot run 2026-11-22 (owner). Output
`stage1_M9c/260529_AZ WAKKA UTUC_OA_second draft_reviewed.docx` needed repair in Word. Diagnosis below.

---

## 1. Goal

Fix the three problems found in the 2026-11-22 re-pilot output:

1. **Corruption.** A tracked edit that deletes a citation drops the EndNote field, writes a fragment of the
   internal placeholder (`[CI`) as deleted text, and misplaces every existing tracked change later in that
   paragraph. In the re-pilot, this nested a co-author's `<w:del>` inside Stet's `<w:del>`, and Word asked to
   repair the file.
2. **Wrong dates.** Every Stet tracked change in a save gets the timestamp of the session's first pending
   revision.
3. **Invisible resume.** Opening a document silently restored three-day-old unsaved edits (M9d working
   snapshot). The agent then worked on top of them, and 30 threads ended up with two Stet replies.

## 2. Findings (verified 2026-11-22)

### 2.1 Deleting a citation in a tracked edit

- `_apply_diff_to_paragraph` (`serializer_revisions.py`), `DELETE` branch with `[CITATION_n]` in the text:
  `text_for_runs = seg_text[:orig_advance]`. `orig_advance` is the citation's *display* length (3 for `[1]`),
  so the deleted run's text is the first 3 characters of the placeholder (`[CI`). `_restore_field_codes` never
  sees a whole placeholder, so the field XML is dropped.
- Zero-width items (existing deletions, bookmarks, textless runs) are placed at output offsets counted on the
  diff's original side, where the placeholder is full length (`[CITATION_10]` = 13). The emitted content has 3
  characters there. Every zero-width item after the deleted citation lands 10 characters late. In `5A0D8852`
  this put Authors' `<w:del w:id="63">` ("an AT") inside Stet's `<w:del w:id="171">`.
- **Reproduced** on a fresh parse of the source with the agent's exact `edit_paragraph` call (from the run
  transcript): nested `w:del`, `[CI` fragment, and field begins in the paragraph 4 → 2.
- **Re-pilot impact:**
  - one citation (Coleman [1]) removed with no trace: rejecting the deletion in Word gives `[CI`, not the
    citation;
  - placeholder fragments in deleted text in two more paragraphs (`2C255250`: `[CITATI` ×2; `266758C7`:
    `[CIT`), whose fields survive;
  - total field begins in the document 58 → 56;
  - the edit result reported no `degraded_citations`.
- The **untracked** path is unaffected: it emits nothing for deleted text, and the field is removed, as
  intended.
- **Ruled out as the repair cause:**
  - XML well-formedness (all parts parse);
  - comment `textId` ≥ `0x80000000` (earlier outputs had the same and opened cleanly);
  - duplicate `w14:paraId` (already in the source);
  - bookmarks, field balance, drawing ids, relationships (all consistent).

### 2.2 One timestamp for all of Stet's changes in a save

- `serializer.py:211` (`timestamp = pending[0].timestamp`) and `serializer_revisions.py:74` (`first_revision`)
  apply one timestamp to every rebuilt paragraph.
- In the re-pilot, all 328 Stet insertions and deletions are dated 2026-11-19, including the 2026-11-22 edits.
  Word shows the wrong date in the change list and the balloons.

### 2.3 Silent working-snapshot restore

- `WorkspaceSession.open_document` restores `.stet/working/<hash>.json` when the source file is unchanged
  (M9d). A "Save a copy" leaves the original's snapshot in place (by design).
- On 2026-11-22, opening `…second draft.docx` restored the 2026-11-19 snapshot: 48 Stet replies plus tracked
  edits. Only the generic "unsaved changes" marker showed this. The agent addressed the open comments again, so 30
  threads have replies from both sessions.

## 3. Scope

### 3.1 Tracked deletion of a citation

- In the `DELETE` branch, a placeholder segment is emitted (tracked) as a deleted run whose text is the **whole
  placeholder**, inside Stet's `<w:del>`. Output offsets then agree with the diff side, so zero-width items land
  where they belong.
- `_restore_field_codes` recognises a placeholder inside deleted text and substitutes the field XML in
  **deleted form**:
  - each `<w:t>` → `<w:delText>`;
  - each `<w:instrText>` → `<w:delInstrText>`;
  - the runs stay inside the surrounding `<w:del>` (no nested `w:del`).
  This is how Word writes a deleted field. Rejecting the deletion restores the live citation.
- The M9e balance check still applies. If the deleted-form field would unbalance the fragment, it degrades to
  deleted display text (`[1]` as `w:delText`), recorded in `degraded_fields` as today.
- Placeholder segments in `EQUAL` and `INSERT` are unchanged.

### 3.2 Per-edit revision dates

- Each rebuilt paragraph uses the timestamp of **its own** pending revision (the latest one for that paragraph),
  not the session's first.
- Paragraph insert/delete paths also take their own paragraph's latest timestamp. (The draft said they already did;
  they did not. See the report, §3.)

### 3.4 Re-inserted citations stay tracked (amendment)

- When the diff deletes and re-inserts a citation (the text next to it changed), the re-inserted field now stays
  inside its `<w:ins>`. Before, the wrapper was dropped and the field was live and untracked. With §3.1 in place,
  rejecting the change would then leave the citation twice.
- A field that carries its own revision marks keeps the old behaviour (replaces the wrapper, untracked), because a
  `w:ins` cannot nest inside a `w:ins`.

### 3.3 Visible snapshot restore

- `open_document` records whether it restored a snapshot, and the snapshot's date.
- The document summary returned by `/document/open` (and the auto-reopen on workspace open) gains
  `restored_from_snapshot: {saved_at}` or `null`.
- The workspace UI shows a one-line notice when it is set, with the existing Revert action:
  "Unsaved edits from 19 Nov restored. [Discard them]".
- No change to when snapshots are written, kept or restored (§7 Q2).

## 4. Tests (default suite, offline)

- **Citation deletion (synthetic fixture: a paragraph with two citation fields and an existing deletion after
  them):**
  - a tracked edit deleting the first citation produces a deleted field (`w:delInstrText`, `w:delText`, the field
    chars inside the same `w:del`), the field begin count is unchanged, and no `[CITATION`/`[CI` text remains;
  - the existing deletion after it stays a sibling of Stet's deletions (no `w:del` with a `w:del` ancestor) and
    stays at the right text offset;
  - accepting all changes (H5 `resolve_tracked_changes`) removes the citation; rejecting all restores the
    original field XML;
  - an untracked deletion of a citation still removes it (unchanged);
  - the deleted-form degrade path: a forced unbalance yields deleted display text and a `degraded_fields` entry.
- **Re-inserted citation (§3.4):** the live copy sits inside a `w:ins`; rejecting all gives each citation once;
  accepting all keeps the two remaining citations.
- **Re-pilot regression (local, not in the suite):** replaying the transcript's edit on `5A0D8852` produces no
  nested `w:del`, no placeholder fragments, and keeps 4 field begins.
- **Dates:** two edits with different timestamps in one save produce two different `w:date` values.
- **Snapshot notice:** opening a document with a snapshot returns `restored_from_snapshot.saved_at`; opening
  without one returns `null`; Revert clears it. The UI test checks the notice markup is rendered.
- **Structural check helper** (`tests/docx_structure.py`): no `w:del` inside `w:del`, no `w:t` directly under
  `w:del`, no `w:instrText` under `w:del`, balanced fields. Used by the new tests and the existing H5 revision
  tests' save cases.

## 5. Re-saving the re-pilot output

After H8, the 2026-11-22 session can be re-exported from its model (working snapshot / last checkpoint) without
re-running the agent. That keeps **both** sessions' work, including the 30 double-replied threads. See §7 Q3.

## 6. Out of scope

- Any change to the agent's choices (which comments to address, reply wording).
- Removing or merging duplicate replies automatically.
- Changing M9d snapshot policy (expiry, discarding on "Save a copy").
- Comment `textId` range (not a cause; noted for a later check).
- Other pre-existing items from the H5–H7 reports (table cells, text boxes, hyperlinks, escaping, moves).

## 7. Decisions for the owner (recommendations)

1. **Deleted citations.** *Recommend:* tracked deleted field (§3.1), so reject restores the citation.
   *Alternative:* keep a deleted citation as static deleted text `[1]` (simpler, but rejecting gives plain text,
   not a live EndNote citation).
2. **Snapshot restore.** *Recommend:* make it visible with a notice and a discard action (§3.3), and keep the
   behaviour. *Alternative:* also stop restoring snapshots older than N days, or discard the original's snapshot
   after "Save a copy". Both change M9d and could lose work someone meant to keep.
3. **Your 2026-11-22 output.** *Recommend:* after H8, re-run the task on a clean start (discard the restored
   edits first). The output then has one reply per thread and correct dates. One Sol run costs a few dollars.
   *Alternative:* re-export the current session (no LLM cost; keeps both sessions' replies), or re-export and
   remove the 2026-11-19 replies by hand in Word.
