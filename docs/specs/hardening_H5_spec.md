# Hardening H5 Spec: Keep existing tracked changes intact on edit; accept/reject on request

**Status:** Approved 2026-11-19 (all five §7 recommendations)
**Plan:** [Post-Stage-1 hardening plan](../hardening_plan.md) · **Depends on:** H4
**Origin:** H4 report §7 ("Editing a paragraph silently accepts other authors' tracked changes"); owner request
2026-11-19: "Stet should be able to make tracked OR untracked changes while keeping existing changes intact OR
accepting them if the user asks."

---

## 1. Goal

When Stet edits a paragraph, only the text that the edit changes may change. Everything else in that paragraph
must survive with its position and attribution intact:

- other authors' tracked insertions and deletions;
- tracked formatting changes and tracked paragraph-property changes;
- Stet's own tracked changes from an earlier session.

This must hold for both tracked and untracked edits.

Separately, the agent can **accept or reject** existing tracked changes, but only when the user asks.

While investigating, three **file-corruption bugs** turned up on the same code paths (§2.2–2.4). They are the
most urgent part of this milestone.

## 2. Findings (2026-11-19)

All findings were reproduced with synthetic fixtures, test.docx plus injected markup. §2.2 was also reproduced on
copies of two local manuscripts.

### 2.1 Tracked edits silently accept existing insertions and deletions

`_apply_diff_to_paragraph` (`serializer_revisions.py`) rebuilds the whole edited paragraph from a diff of
*visible* text: the old visible text against the new.

- `_extract_runs_with_formatting` first deletes every `<w:del>` block. An existing deletion therefore never
  reaches the output, which means it has been **accepted**.
- Runs inside `<w:ins>` are read as ordinary runs and re-emitted without their wrapper. An existing insertion
  becomes plain text, which also means it has been **accepted**.
- Probe: Alice inserted " NEWWORD" and deleted " OLDWORD" in test.docx's Methods paragraph. Stet then made a
  tracked edit elsewhere in that paragraph. Result: the saved paragraph contains no Alice markup; " NEWWORD" is
  plain text and " OLDWORD" is gone.
- Real data:
  - In the pilot, draft_3 lost reviewer "Authors"' deletion of " cohort" (63C730B0).
  - 6 of the pilot's 835 paragraphs carry existing changes.
  - Other local manuscripts carry hundreds, for example 123 insertions and 114 deletions in one file.

### 2.2 Tracked edits corrupt paragraphs that contain tracked formatting changes (`w:rPrChange`)

Run properties are matched with the lazy pattern `<w:rPr>.*?</w:rPr>`. A tracked formatting change nests the old
properties inside the current ones:

```xml
<w:rPr>…<w:rPrChange …><w:rPr>…</w:rPr></w:rPrChange></w:rPr>
```

The lazy match therefore stops at the *inner* `</w:rPr>`, and the rebuilt run contains an unclosed
`<w:rPrChange>`.

**The saved `document.xml` is not well-formed XML, so Word refuses to open the file** (or offers to "recover"
it).

- Probe on copies of two local manuscripts: a tracked one-word edit to each paragraph that had any existing
  revision (17 and 16 paragraphs). **Both saved files were malformed.**
- 8 of the 14 distinct local manuscripts contain `w:rPrChange`, between 1 and 157 per file.
- The pilot manuscript has none, which is why the pilots never hit this.

### 2.3 Any edit corrupts paragraphs that contain tracked paragraph-property changes (`w:pPrChange`)

The same lazy-match problem affects paragraph properties: `<w:pPr[^>]*>.*?</w:pPr>` stops at the `</w:pPr>`
nested inside `<w:pPrChange>`.

- This happens in both the tracked path and the untracked path.
- The result is malformed XML.
- 6 of the 14 local manuscripts contain `w:pPrChange`, between 1 and 12 per file.

### 2.4 Untracked edits duplicate the paragraph's text

`_extract_comment_anchor_elements` (`serializer.py`) is meant to keep the comment markers of an
untracked-edited paragraph. Its comment-reference pattern, `<w:r\b[^>]*>\s*<w:rPr>.*?</w:rPr>\s*<w:commentReference`, uses DOTALL `.*?`, so the match can start at the paragraph's **first formatted run** and run on until the comment reference. All original runs in between are captured as if they were "anchors".

The rebuilt paragraph is then the old runs followed by the new runs, so **the text appears twice**.

- This is reproduced on the clean test.docx Methods paragraph: one untracked edit makes "This was a" appear twice.
- The bug is reachable only when the user asks the agent for untracked edits. The manual-edit box always tracks,
  which explains why the pilots never showed it.

### 2.5 The in-memory model and the viewer lose existing changes after an edit

- **Model:** after `edit_paragraph`, an existing deleted run is moved to the start of `paragraph.runs`, and an
  existing inserted run is merged into plain text.
- **Viewer:** an edited paragraph is rendered by `_render_pending_revision_diff`, which diffs Stet's baseline
  against the new text. Other authors' insertions show as plain text and their deletions disappear, so the
  screen shows the same silent acceptance as the file.

### 2.6 The agent cannot see existing changes

- Parsed `w:ins` / `w:del` runs are stored only as `Run.revision_type`. They carry no id, author or date, and
  they are not in `model.revisions`, which holds only Stet's in-session changes.
- `read_paragraph` returns `plain_text`, where existing insertions look like ordinary text and existing deletions
  are absent.
- Its `has_revisions` flag reflects Stet's own changes only.
- No tool can accept or reject anything.

## 3. Scope, part A: preservation and corruption fixes

### 3.1 Nesting-aware property handling

Wherever the edit and save paths extract or copy `w:rPr` / `w:pPr`, use element-aware extraction (lxml, or a
depth-counting scanner) instead of lazy regexes. Tracked formatting and paragraph-property changes are then copied
verbatim with their run or paragraph. The affected paths are:

- the tracked diff path;
- the untracked rebuild;
- `_generate_paragraph_xml`, wherever it copies properties.

Acceptance:

- A paragraph containing `w:rPrChange` or `w:pPrChange` saves as well-formed XML after a tracked or an untracked
  edit.
- Both change elements are still present in the saved file.

### 3.2 One segment-preserving rebuild for tracked and untracked edits

Replace the two rebuilds with one function used by both modes:

- the tracked rebuild, "paragraph from visible-text diff" (`_apply_diff_to_paragraph`);
- the untracked rebuild, "paragraph from model runs" (`_serialize_plain_edits` / `_build_runs_xml_from_model`).

The function works in four steps:

1. **Read the source `<w:p>` as an ordered list of items.**
   - `pPr`, copied verbatim.
   - Visible runs. Each records its rPr, copied verbatim, and its wrapper: none, or the existing `<w:ins …>` with
     its original attributes.
   - Zero-width items, each with its offset in visible text:
     - existing `<w:del>` blocks;
     - comment markers and reference runs;
     - bookmarks;
     - anything else not visible.
2. **Diff** the old visible text against the new, as today, including the H4 tab/break normalization and the
   citation placeholders.
3. **Emit** the new paragraph, slice by slice:

   | Diff slice | Tracked edit | Untracked edit |
   |---|---|---|
   | EQUAL | Original run and rPr, re-wrapped in its original `<w:ins>` if it had one | Same |
   | DELETE of plain text | `<w:del>` by Stet (as today) | Dropped |
   | DELETE of text inside an existing insertion | Stet `<w:del>` **nested inside** the original `<w:ins>` (Word's own form for "B deleted A's insertion"; §7 Q2) | Dropped; the insertion shrinks, and its wrapper disappears if empty |
   | INSERT | `<w:ins>` by Stet, with H1 formatting inheritance (as today) | Plain run, with H1 formatting inheritance; it is not attributed to the existing insertion's author |

   When a slice cuts an existing insertion in two, the halves keep the author and date. The second half gets a
   fresh, unique `w:id`.
4. **Re-emit every zero-width item at its mapped offset**, in original order.
   - Existing deletions are re-emitted exactly as in the source.
   - The mapping is the same one used for comment anchors today.

Things that must keep working unchanged:

- citation field restoration and the H3 degrade probe (`probe_field_degrades` calls both modes);
- comment anchor placement and comment-reference runs;
- tabs and soft breaks (H4);
- the H1 formatting inheritance.

"Existing" means anything present in the source file, whatever its author, including Stet's own changes from an
earlier session (§7 Q3).

### 3.3 In-memory model keeps existing runs in place

- **Parser:** inserted and deleted runs record their revision `id`, `author` and `date`. These are new optional
  fields on `Run`, serialized in `to_dict` / `from_dict`.
- **Edits:** after `edit_paragraph`, in either mode, existing deleted runs stay at their original position.
  Existing inserted runs keep their type and metadata for the text that survives the edit.
- `plain_text` is unchanged: it holds visible text, so existing insertions are included and existing deletions
  are excluded.

### 3.4 Viewer shows existing and new changes together

An edited paragraph that also has existing changes renders all of them:

- existing insertions and deletions, as today for unedited paragraphs;
- Stet's in-session changes, as today.

One way to do this is to render from the same segment list as §3.2, so the screen matches the saved file.

Existing changes get a `title` showing their author, for example `Inserted by Alice`. There is no other UI
change.

## 4. Scope, part B: visibility and accept/reject on request

### 4.1 The agent sees existing changes

- **`read_paragraph`** gains `tracked_changes`, a list of existing changes in that paragraph:

  ```
  {change_id, kind: "insertion"|"deletion"|"formatting"|"paragraph_properties", author, date, text}
  ```

  `text` is empty for formatting and paragraph-property changes. Stet's in-session changes are not listed;
  `has_revisions` keeps its meaning.
- **`read_document`** gains:
  - `tracked_change_count`, counting existing changes;
  - `tracked_change_authors`, a list of author names.

### 4.2 New tool: `resolve_tracked_changes`

```
resolve_tracked_changes(action: "accept"|"reject", para_ids: list[str] | None = None,
                        authors: list[str] | None = None, change_ids: list[str] | None = None)
```

**Arguments.**

- `para_ids = None` means the whole document.
- Each filter that is given narrows the set.
- The call refuses to run with all three filters empty unless `para_ids` is explicitly `["*"]`. A whole-document
  accept must be a deliberate argument, not an accident.

**What accept and reject do.**

| Kind of change | Accept | Reject |
|---|---|---|
| Insertion | Unwrap: the text stays as plain text | Remove the text |
| Deletion | Remove the text | Unwrap: the text comes back as plain text |
| Formatting (`rPrChange`) | Drop the change record | Restore the previous properties from inside the record |
| Paragraph properties (`pPrChange`) | Drop the change record | Restore the previous properties from inside the record |

**Rules.**

- The resolution itself is **not tracked**, as in Word.
- Comment anchors in the paragraph shift accordingly.
- In the saved file, resolution is applied to the source paragraph *before* any Stet edit to it is diffed. A
  paragraph can therefore be resolved and edited in the same session.
- It works without a later edit: resolving alone marks the paragraph for rewrite on save.

**Not covered.**

- **Paragraph-mark revisions** (`<w:pPr><w:rPr><w:ins/>|<w:del/>`, meaning inserted or deleted paragraph breaks)
  are left alone and reported in the result as `skipped`. Accepting or rejecting them merges paragraphs.
- **Stet's in-session changes** are not covered (§7 Q5). Undoing those uses checkpoints.

**Result.**

```
{accepted|rejected: n, by_kind: {...}, skipped: [{change_id, reason}], para_ids: [...]}
```

The chat step shows a one-line summary.

### 4.3 Prompt

One bullet in the system prompt:

> "Existing tracked changes (other authors', or Stet's from an earlier session) are kept when you edit. Accept or reject them only when the user asks, with resolve_tracked_changes."

## 5. Tests (default suite, offline)

New file `tests/test_existing_revisions.py`, with synthetic fixtures built by injecting markup into test.docx
(the H4 pattern).

**Part A.**

- A tracked edit elsewhere in the paragraph keeps the existing `w:ins` and `w:del` byte-identical in the saved
  file, at the right position.
- An untracked edit does the same.
- Deleting part of an existing insertion:
  - tracked: produces a nested `ins > del` with the original author on `ins`;
  - untracked: shrinks the insertion.
- Inserting inside an existing insertion splits it. Both halves keep the author, and every `w:id` in the file is
  unique.
- Editing next to an existing deletion keeps it in place.
- Saving after a tracked or untracked edit, in a paragraph with `w:rPrChange`, then in one with `w:pPrChange`
  (4 cases): the file is well-formed and keeps the change element.
- An untracked edit on the clean Methods paragraph does not duplicate text. This is the regression test for §2.4.
- Citations, comment anchors and tabs in a paragraph that also has existing changes all survive a tracked edit.
- Model: existing runs keep their position and metadata after an edit, and `to_dict` / `from_dict` round-trips
  them.
- Viewer: an edited paragraph shows the existing insertion and deletion as well as Stet's change.
- An unedited save stays byte-identical, as in H4.

**Part B.**

- `read_paragraph.tracked_changes` lists kinds and authors correctly.
- `read_document` reports the counts.
- Accepting and rejecting each kind produces the expected saved XML and the expected re-parsed text.
- The filters (authors, `change_ids`, `para_ids`) work.
- The tool refuses when called with no filters.
- A paragraph-mark revision ends up in `skipped`.
- Resolve, then edit, the same paragraph: the result is correct.
- The tool's schema and registry entry are present, and the prompt bullet is present.

**Local check** (not in the suite; private files):

- Re-run the §2.2 probe on all local manuscripts. Every saved file must be well-formed, and no existing change
  may be lost outside the edited text.
- Unedited saves must stay byte-identical.

## 6. Out of scope

- Accept/reject **buttons** in the workspace UI. This is still Stage 3; the plan's §4 is unchanged. H5 adds the
  agent tool only.
- Paragraph-mark revisions (accept or reject) and move revisions (`w:moveFrom` / `w:moveTo`). There are none in
  the local manuscripts; both are preserved if present but never resolved.
- Changes inside tables' structural revisions (`w:trPr` / `w:tcPr` changes): preserved, not resolved.
- Rejecting Stet's own in-session edits through the tool. Use checkpoints.
- Showing author colours per reviewer in the viewer (only a `title` tooltip).
- The OpenAI model update (separate milestone; see the plan).

## 7. Decisions for the owner (recommendations)

1. **One milestone or two?** *Recommend:* one spec, implemented as two commits: part A (preservation and
   corruption fixes) first, then part B (visibility and accept/reject), with one report. Part A is urgent, since
   any tracked edit in a manuscript with formatting changes currently produces an unopenable file. If you'd
   rather have the fix sooner, part A can ship and report on its own as H5, with part B becoming H6.
2. **Tracked deletion of text inside someone else's insertion.** *Recommend:* nested `ins > del`. This is what
   Word itself writes, and it keeps "Alice inserted, Stet deleted" visible, so rejecting Stet's deletion restores
   Alice's insertion. The alternative, a plain Stet deletion, loses Alice's attribution.
3. **Stet's own tracked changes from an earlier session.** *Recommend:* treat them as existing, the same as any
   author's: preserved on edit, and resolvable with the tool.
4. **Scope of accept/reject.** *Recommend:* both accept and reject, for insertions, deletions, formatting changes
   and paragraph-property changes. Paragraph-mark revisions are skipped and reported. Reject costs little extra
   and mirrors Word.
5. **Stet's in-session edits and the tool.** *Recommend:* exclude them. "Undo what Stet did this session" is a
   different feature, already covered by checkpoints. Including it would blur what the tool resolves.
