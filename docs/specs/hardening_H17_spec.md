# Hardening H17 Spec: Text boxes the agent can see

**Status:** Complete 2026-12-03 ([report](hardening_H17_report.md)) · Approved 2026-12-03 (`add_comment` position fix included, §6)
**Plan:** [Hardening plan](../hardening_plan.md) · **Found:** owner review of the
[H16 report §5](hardening_H16_report.md#5-observations-not-changed); owner choices 2026-12-03 (box marker; match
Word for a deleted box).

---

## 1. Goal

- The agent sees where a text box sits in a paragraph and keeps it there: editing the word next to a box changes
  that word and leaves the box where it was, as in Word.
- A tracked deletion of a paragraph holding a text box is saved the way Word saves it.

## 2. Findings (checked 2026-12-03)

### 2.1 The box moves when the word before it is edited

- **Effect:** for "Figure 2 shows [box] the staging.", the agent is given `Figure 2 shows  the staging.` (only a
  double space where the box sits). Stet places the box by guessing from positions, and the guess goes wrong
  whenever the word right before the box changes:

  | Agent writes | Saved |
  |---|---|
  | Figure 2 illustrates  the staging. | Figure 2 [box]illustrates  the staging. |
  | Figure 2 illustrates the staging. | Figure 2 [box]illustrates the staging. |
  | Figure 2 shows the staging. | Figure 2 shows [box]the staging. |
  | Figure 2 shows  our staging. | Figure 2 shows [box] our staging. (correct) |

  In Word, selecting "shows" and typing "illustrates" gives "Figure 2 illustrates [box] the staging."
- **Cause:** since H16 the box is kept as a zero-width item at its position in the old text. The diff deletes
  "shows " and the space after the box as one change and puts the new word after the box. When the agent changes
  the spacing, Stet has no way to know which side of the box a word belongs to.
- Bookmarks are kept the same way and can move the same way; they are invisible in Word, so it matters less.

### 2.2 Text inside a deleted text box

- **Effect:** a tracked `delete_paragraph` of a paragraph holding a box marks the paragraph's text and the box run
  as deleted, but the box's own text ("Stage III") stays ordinary text (`w:t`) inside the deletion. Word opens the
  file without repair, shows one deletion, and accept/reject remove or keep the box correctly (H16 Word check). It is
  not known whether Word itself also marks the box's text as deleted, so the box's text may look different while the
  deletion is pending.
- Word could not be made to save its own version for comparison: macOS blocks reading files Word saves in its own
  folder, and saving elsewhere by script opens a permission dialog.

### 2.3 Comment positions after a marker (included, §6)

- `add_comment` takes positions "into the paragraph text", but checks and applies them in the visible text, while
  the agent is given the text with markers. A comment placed after a citation lands off target ("(Author 2019)": one
  character late, " targe" instead of "target") or is refused as out of range (`[3]`: the marker is 9 characters
  longer than the citation). `format_text` and `split_paragraph` already convert positions through markers. A box
  marker would add 14 characters that are not visible, so in a paragraph with a box every comment after the box
  would be off.

## 3. Scope

### 3.1 A marker for each text box
- The parser gives each text box in a body or cell paragraph a marker `[TEXT_BOX_n]` (numbered through the document,
  as citations are) at the box's position in the paragraph's text. `read_paragraph`, `read_document` and the other
  tools that return paragraph text return it with the marker; the visible text (`display_text`) has nothing there.
- `read_paragraph` also lists each box's text, read only: `text_boxes: [{"marker": "[TEXT_BOX_1]", "text": "Stage
  III"}]`.
- The agent prompt, the MCP guidance and the `edit_paragraph` description say: keep each `[TEXT_BOX_n]` marker
  where the box should be; remove it only to delete the box; do not invent markers.

### 3.2 Editing with markers
- `edit_paragraph` (and the card UI path) treat a box marker like a citation: its own diff word, kept unchanged
  when the text around it changes. Editing the word next to it changes only that word.
- **Removing the marker deletes the box** (tracked: the box run inside `w:del`, as Word records deleting a box;
  untracked: removed). The result reports it (`removed_text_boxes`), as removed citations are reported.
- **Moving the marker** within the paragraph moves the box: deleted at the old position and inserted at the new one
  (tracked as a deletion and an insertion).
- A marker that does not belong to the paragraph, or appears twice, is refused (`invalid_argument`) and nothing is
  changed. New paragraphs (`insert_paragraph`, extra paragraphs from `edit_paragraph`) cannot carry markers, as they
  cannot carry citations.
- Positions given to `format_text` and `split_paragraph` keep working through the marker (it has no visible text);
  `split_paragraph` at a box keeps the box in one of the two halves.
- The workspace and card UI display drop the marker (the preview shows the box from the file, as today).

### 3.3 Deleted box text: match Word
- **Step 1, owner (5 minutes):** I put a synthetic file in `test_data/local/eval/h17/` (gitignored). You open it in
  Word, turn on Track Changes, select the paragraph "Delete paragraph … whole." including its paragraph mark, press
  Delete, save (⌘S) and close. I then read what Word wrote.
- **Step 2:** if Word marks the box's text as deleted (`w:delText` and its own deletion inside the box), the
  structure tools and the serializer write the same; if Word leaves it as ordinary text, Stet's output already
  matches and only the test changes (the internal structure check learns that text inside a deleted box is allowed).
  Either way the test checks the file the way Word writes it.

### 3.4 Comment positions *(owner decision 3)*
- `add_comment` positions count in the text the agent is given (with citation and box markers), as `format_text`
  and `split_paragraph` do; they are converted to the visible text before checking and saving. A position inside a
  marker moves to the marker's nearer edge. The parameter descriptions say so. The positions Stet returns for
  existing comments (`list_comments`, `read_paragraph`) are given the same way.
- Tests: a comment after a numbered citation, after an author-year citation and after a box lands on the intended
  words, saved and re-read.

### 3.5 Tests
- Marker: a body and a cell paragraph with a box read with the marker at the right place; `display_text` without
  it; `text_boxes` lists the box text.
- The table in §2.1 again, plus the marker before the first word and after the last: the box stays between the same
  words in every case, tracked and untracked, saved, re-read, and accepted.
- Removing the marker (tracked, untracked), moving it, an invented or duplicated marker refused, a new paragraph
  with a marker refused; a paragraph with a box and a citation; `format_text` and `split_paragraph` around the box.
- Deleted box: as Word writes it (§3.3).
- Snapshots and checkpoints saved before H17 still load and save with the box kept.
- Existing tests whose expected text changes (text-box paragraphs now carry the marker) are updated and listed in
  the report. Full suite stays green (baseline 1466 passed, 7 skipped, 0 warnings).

### 3.6 Verification
- **Word** (AppleScript, read-only checks as in H16): a synthetic document with the §2.1 edits, a moved box, a
  deleted box (marker removed) and a tracked paragraph deletion: opens without repair, the revisions are the
  intended ones, accept all and reject all give the expected text and boxes.
- **Local files** (counts only): the template paragraph holding a text box in 9 local files (H15 report §5): read
  with one marker, an edit next to it keeps the box in place, the file parses.
- **Builds:** desktop app, `stet-mcp` and the `.mcpb` rebuilt.

## 4. Out of scope

- Editing the text inside a text box; text boxes the agent adds; floating-box position or size.
- Bookmarks (§2.1), and other objects in a paragraph (pictures, charts, equations): kept as today.
- Nested tables in cells; the other backlog items.

## 5. Deliverables

- The changes and tests above; the owner step in §3.3; report `docs/specs/hardening_H17_report.md`; hardening plan
  row; glossary for new names; decision log entry; builds.

## 6. Decisions (owner)

1. *(Taken 2026-12-03)* Box position: a marker the agent keeps, as citations work (not a diff heuristic).
2. *(Taken 2026-12-03)* Deleted box text: check what Word writes and match it.
3. *(Taken 2026-12-03)* The `add_comment` position bug (§2.3): **included** (§3.4).
