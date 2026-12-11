# Stage 2 M5 Spec: Paragraph structure tools

**Status:** Approved 2026-11-27 (as written)
**Plan:** [Stage 2 implementation plan](../stage2_implementation_plan.md) · **Depends on:** M4 · inserted before the
pilot at the owner's request (2026-11-27); the pilot becomes M6

---

## 1. Goal

Stet can change a manuscript's paragraph structure the way an editor does in Word with Track Changes on: split a
paragraph, join two paragraphs, insert a new paragraph, delete one, move one, and change a paragraph's style (for
example make it a heading). Each change appears in Word as Word's own revision (inserted or deleted paragraph mark,
moved text, formatting change), so accepting or rejecting it in Word gives the expected result. The tools work in
Stet's app and over MCP.

## 2. Findings (checked 2026-11-27)

- **No tool exists.** The Claude Desktop half of the pilot needed a split in the Discussion; with no tool the model
  inserted a soft line break (paragraph count stayed 29).
- **How saving works.** The serializer copies the original .docx and patches `document.xml` paragraph by paragraph,
  keyed by `w14:paraId`. Paragraph order comes from the original file; new paragraphs are spliced next to their
  neighbours; there is no reorder path.
- **What exists today is not Word-faithful.**
  - `edit_paragraph` with `\n\n` in the new text adds the second part as a new inserted paragraph without the
    original's paragraph properties or run formatting; with empty text it deletes the paragraph's text as a tracked
    deletion. In neither case is the paragraph mark marked, so rejecting the insertion (or accepting the deletion) in
    Word leaves an empty paragraph behind.
  - `DocumentModel.split_paragraph` / `merge_paragraphs` exist but no tool calls them; they flatten the paragraph to
    plain text (losing formatting, citation fields and existing tracked changes) and are never saved in any test.
  - Stet never writes a paragraph-mark revision, `moveFrom`/`moveTo`, or `pPrChange`. `resolve_tracked_changes`
    already skips paragraph-mark revisions ("would merge paragraphs") and does not handle moves.
- **Reading.** The parser never fills `Paragraph.style_id` (read tools always show `style: null`) and ignores the
  contents of `moveFrom`/`moveTo` blocks, so moved text written by Word is invisible to Stet today.
- **State Stet keeps only in memory** (lost if the model were simply re-read from a file): the set of comment threads
  Stet edited this session (`_stet_edited_threads`). Everything else (tracked changes, comments, replies) is written
  by the serializer.

## 3. Design

### 3.1 How a structure change is applied: rebase

Each structure tool:

1. writes the current work (all edits so far, with their tracked changes and comments) to a **base copy** with the
   existing serializer;
2. changes that copy's `document.xml` directly with a small XML transform, producing exactly the markup Word writes;
3. re-reads the base copy into the open document in place (the same `DocumentModel` object, so the session, agent
   loop and MCP server keep their references), keeping `_stet_edited_threads` and marking the document unsaved.

Saving afterwards works as now: the serializer patches the base copy instead of the original file. The original
document is never written. Paragraph ids, comment thread ids and existing tracked changes survive the rebase.

Base copies live in the session's state folder: `.stet/base/` for the app and `.stet/mcp/base/` for MCP. They are
named by content hash and are kept while a checkpoint or unsaved-work snapshot refers to them, so undo and
restore-after-restart keep working. Base copies no longer referenced are deleted when a document is opened.

Why rebase, not another serializer pass: each transform then works on a complete, valid document and composes with
every edit made before or after it, without teaching the paragraph-by-paragraph patcher about splits, moves and merges.

**Consequences (accepted by this design):**

- After a structure change, Stet's earlier edits from the session are in the base copy as ordinary tracked changes.
  They still save, render and resolve correctly, but `resolve_tracked_changes` can now accept or reject them (its
  description says it does not cover this session's edits), and the viewer shows them as existing changes.
- Exporting with `include_track_changes: false` after a structure change still carries the earlier edits as tracked
  changes. This export option is rarely used; it is listed as a limitation in the report.

### 3.2 The six tools

All six are added to the agent registry (so Stet's app agent and MCP both get them), are `mutating` (checkpoint
before each call), take `track_changes` (default `true`) and `author` like `edit_paragraph`, and return the ids the
model needs next. They refuse paragraphs in tables, paragraphs without a `w14:paraId`, and paragraphs holding a
section break. The result reports whether the change is tracked.

| Tool | Arguments | Tracked (Word's markup) | Untracked |
|---|---|---|---|
| `split_paragraph` | `para_id`, `before_text` (the text the new paragraph starts with; must occur once in the paragraph) | The paragraph is cut at that point into two `<w:p>`. The first part ends in a new paragraph mark marked inserted (`<w:ins/>` in its `pPr/rPr`); the second keeps the original mark and a new paraId. Both keep the paragraph properties; runs, run formatting, citation fields, comment markers and existing tracked changes stay on their side of the cut. | Same cut without the inserted mark |
| `merge_paragraphs` | `para_id` (merged with the next paragraph), `separator` (default one space, added unless the first paragraph already ends in whitespace) | The first paragraph's mark is marked deleted (`<w:del/>`); the separator is a tracked insertion. Word shows the paragraphs joined; accepting completes the join. | The second paragraph's content moves into the first (first paragraph's id and properties kept); the second is removed |
| `insert_paragraph` | `text`, exactly one of `after_para_id` / `before_para_id`, optional `style` | New `<w:p>` with a new paraId: text in `<w:ins>`, mark marked inserted. Paragraph properties copied from the neighbour (so it matches surrounding text), without revision records or section break; `style` overrides. | Same paragraph without revision markup |
| `delete_paragraph` | `para_id` | All text wrapped in `<w:del>` and the mark marked deleted, so accepting in Word removes the paragraph completely. Comment markers stay inside. | The paragraph is removed; comment markers inside move to the start of the next paragraph (or end of the previous) so threads survive |
| `move_paragraph` | `para_id`, exactly one of `after_para_id` / `before_para_id` | Word's move: the original stays in place inside `moveFrom` (with `moveFromRangeStart/End` and a moved-from mark); a copy with a new paraId is placed at the destination inside `moveTo` (with matching `moveToRangeStart/End` and a moved-to mark). Comment markers go with the text to the destination. | The `<w:p>` is moved; id kept |
| `set_paragraph_style` | `para_id`, `style` (style name as shown in Word, e.g. "Heading 1", or its style id) | `pStyle` set; the previous paragraph properties recorded in `<w:pPrChange>`. Word shows "Formatted: Heading 1". | `pStyle` set |

Further rules:

- `split_paragraph` refuses a cut inside a citation or other field, or at the very start or end of the paragraph.
  Text is matched on the visible text the read tools show; the cut is placed before the first character of
  `before_text`.
- `merge_paragraphs` refuses when the next body element is a table or the last paragraph is given.
- `delete_paragraph` refuses the document's only paragraph.
- `set_paragraph_style` accepts paragraph styles defined in the document's `styles.xml`, matched by name
  (case-insensitive) or id. Unknown styles are refused with the list of the document's paragraph style names.
- Paragraphs with a pending structure change are refused by the other structure tools (for example merging a
  paragraph already marked for deletion), with a message saying it must be resolved in Word first.

### 3.3 Reading

- The parser fills `Paragraph.style_id` from `pStyle`, and the read tools (`read_paragraph`, `find_in_document`,
  `read_document` paragraph listings where style is shown) report the style **name** (from `styles.xml`).
- The parser records a pending paragraph-mark revision on `Paragraph` (`mark_revision`: `inserted`, `deleted`,
  `moved_from`, `moved_to`, or none); `read_paragraph` shows it so a model knows a split, merge, deletion or move is
  waiting for review. It is saved with the model (checkpoints, snapshots).
- The parser reads `moveTo` text as visible text (like an insertion) and `moveFrom` text as deleted text (like a
  deletion). This also makes moves made in Word visible to Stet.
- `edit_paragraph` refuses a paragraph containing moved text (`moveFrom`/`moveTo`), with a message to resolve the move
  in Word first. Reason: the patcher treats moved text as invisible, so editing such a paragraph could duplicate it.

### 3.4 Guidance and descriptions

- Registry descriptions say when to use each tool; `edit_paragraph`'s description adds: "To split, join, insert,
  delete or move paragraphs, use the paragraph tools; never use a line break to imitate a new paragraph."
- MCP: the six tools are added to `MCP_TOOL_NAMES` and the `.mcpb` manifest's tool list; `INSTRUCTIONS` gains one
  short sentence pointing to the paragraph tools (after the first 512 characters; total stays ≤ 2,500).
- Stet's app system prompt gains the same sentence. No other prompt change.

### 3.5 Tests

New `tests/test_paragraph_structure_tools.py`, on synthetic documents in `test_data/synthetic/` (a new
`structure.docx` with headings, multi-run formatting, a citation field, a comment spanning two paragraphs and an
existing tracked change, committed like the other synthetic fixtures; no real manuscript text):

- Each tool, tracked and untracked: the saved `document.xml` has exactly the expected markup (paragraph-mark
  `ins`/`del`, `moveFrom`/`moveTo` with matching range names, `pPrChange`), unique paraIds and revision ids, and is
  well-formed; the saved file re-opens in Stet with the expected paragraph texts and order.
- Accept/reject equivalence: applying Word's accept-all and reject-all rules to the saved XML (a small test helper)
  yields the intended structure and the original structure respectively.
- Preservation: run formatting, citation fields, existing tracked changes and comment threads survive a split, merge
  and move; a comment spanning the split point still opens on both parts.
- Composition: edit → split → edit both parts → merge → save; checkpoint restore after a structure change; unsaved-work
  snapshot restore after a simulated restart; the original file is unchanged.
- Refusals listed in §3.2; `edit_paragraph` on moved text.
- Reading: style names and `mark_revision` in `read_paragraph`; a Word-made move on a synthetic file reads correctly.
- MCP: the six tools are listed and work through the in-memory client; manifest test updated.
- Owner check (manual): open the saved synthetic file in Word, see the revisions, accept all and reject all.

## 4. Out of scope

- Fixing `edit_paragraph`'s existing `\n\n` and empty-text paths so their paragraph marks are tracked (see §6).
- Resolving paragraph-mark revisions or moves with `resolve_tracked_changes` (they are resolved in Word).
- Structure changes inside tables (rows, cells, cell paragraphs), text boxes, headers and footers.
- Changing run formatting (bold, italics), list numbering, or creating new styles.
- Showing pending paragraph-mark revisions specially in Stet's viewer (it shows the paragraphs as they are).
- The ChatGPT half of the pilot (now M6).
- Removing the unused `DocumentModel.split_paragraph` / `merge_paragraphs`.

## 5. Acceptance

- New tests pass; full suite green with 0 warnings (baseline 1206 passed, 7 skipped).
- `dist/stet-mcp` and the `.mcpb` rebuilt; the owner's manual Word check on the synthetic file passes.

## 6. Observations (for the owner to decide; not part of this milestone)

- `edit_paragraph` with `\n\n` or empty text produces paragraph insertions and deletions whose marks are untracked
  (§2). Once the new tools exist, these paths could be routed through them.
- Folder choice for Claude Desktop (owner decision 2026-11-27, no code change): choose a parent folder such as
  `Writing projects` and name documents by path in prompts. `list_workspace_files` then lists the whole parent
  folder, and MCP state is kept in the parent's `.stet/mcp/`.

## 7. Deliverables

- New module `src/document_model/structure.py` (rebase and the six XML transforms), tool functions and schemas,
  registry entries, parser changes, MCP listing, manifest, guidance, prompt sentence, synthetic fixture, tests.
- `docs/specs/stage2_M5_report.md`; glossary (the six tools, base copy, rebase, `mark_revision`); decision log
  (rebase design; merge keeps the first paragraph's properties; comments move with a moved paragraph); Stage 2 plan
  (M5 inserted, pilot renumbered M6, §5 note that this milestone adds a capability at the owner's request); user guide
  note on choosing a parent folder.
