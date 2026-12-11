# Hardening H16 Spec: Edits next to author-year citations; paragraphs holding a text box

**Status:** Approved 2026-12-02 (text boxes editable; joined-citation fix included, §6) · Complete 2026-12-02 ([report](hardening_H16_report.md))
**Plan:** [Hardening plan](../hardening_plan.md) · **Found:** Stage 3 M4 verification
([report §8](stage3_M4_report.md#8-observations-not-changed)).

---

## 1. Goal

- Editing a paragraph that holds a citation saves exactly the text the agent wrote, whatever the citation's visible
  text (numbered `[3]` or author-year `(Smith et al., 2019)`).
- Text added after a citation is inserted after it; the citation is not deleted and re-inserted.
- A body paragraph holding a text box reads its own text once, and editing it keeps the text box and saves a valid
  file.

## 2. Findings (checked 2026-12-02)

### 2.1 Stray text after edits in paragraphs with author-year citations (serious)

- **Effect:** in a paragraph holding a citation whose visible text is longer than its placeholder, every
  `edit_paragraph` leaves the last characters of the old paragraph after the new text, in the model and in the saved
  file. Reproduced on synthetic paragraphs with one "(Author 2019)" citation:
  - append " added" at the end: saved "…(Author 2019) added)";
  - change "end." to "finish." after the citation: "…and the finish.." ;
  - change a word before the citation: "…(Author 2019) end..";
  - delete the citation: "Shown end..";
  - two citations ("(Author 2019)", "(Other et al. 2020)"): "…c finish.) c end." (8 stray characters).
- **Cause:** `edit_paragraph` (and the card UI) replace the whole paragraph with one edit from 0 to the length of
  its text with placeholders. `Paragraph.delete_text` / `insert_text` apply those offsets to the runs, which hold the
  citation's visible text. A placeholder is 12–14 characters (`[CITATION_1]` to `[CITATION_100]`); when the visible
  text is longer, the deletion stops short and the rest of the old text stays. Numbered citations (`[3]`) are shorter
  than their placeholder, so nothing is left over; the synthetic test files only have numbered citations, which is
  why the tests never caught it. Paragraphs that already hold tracked changes take another path
  (`replace_text_keeping_revisions`, H5), which works in visible text and is not affected.
- **Real manuscripts:** one of the three M2 manuscripts uses author-year citations. Appending " x" to its 40 body
  paragraphs ending with a citation gave stray text in 26, the same with the code before Stage 3 M4; in its cells, 33
  of 122. Files Stet saved earlier from such paragraphs may hold stray text; Stet cannot tell which.

### 2.2 The citation is deleted and re-inserted when text is added after it

- **Effect:** appending text to a paragraph that ends with a citation saves the citation as deleted and inserted
  again (and the word before it, when they are joined like "word.(Author 2019)"), instead of inserting the new text
  after it. Word shows the citation struck through and re-added. Seen with numbered citations too; no text is lost.
- **Cause:** the word diff (`compute_diff`, `src/diff_core.py`) keeps each word's trailing spaces in the word, so
  the paragraph's last word "[CITATION_1]" does not match "[CITATION_1] " once text follows. The same happens to an
  ordinary last word ("end." becomes deleted "end." and inserted "end. more").
- Related backlog item (H8): changing a word or punctuation joined to a citation ("word.[CITATION_1]",
  "[CITATION_1].") also deletes and re-inserts the citation, because the word and the citation are one diff word.

### 2.3 Body paragraphs holding a text box

- **Effect:** the paragraph's text in the model holds the text box's text twice ("Figure 2 shows Stage IIIStage III
  the staging."): Word stores each text box twice (a modern copy and a fallback copy) and the body parser reads both.
  Editing the paragraph saves a `document.xml` that does not parse (Word cannot open it).
- **Cause:** the serializer finds a paragraph's end by the first `</w:p>` after its start
  (`_apply_diff_to_paragraph`, and the same pattern in about eight other places). In a paragraph holding a text box,
  that is the end of the paragraph inside the text box, so the rewritten paragraph is cut in the middle of the box.
- `add_comment` and `format_text` on such a paragraph already save a valid file with the box kept (they work on the
  XML tree).
- Not present in the three real manuscripts (0 text boxes); seen in synthetic files only. Since Stage 3 M4, cell
  paragraphs holding a text box are read without the box text and are read-only for this reason.

## 3. Scope

### 3.1 Edits in paragraphs with citations
- `DocumentModel.apply_edit` applies a replacement in a paragraph that holds citations the way it already does for
  paragraphs with tracked changes: a word-level replacement in the runs' visible text (`replace_text_keeping_revisions`),
  with placeholders turned into their visible text first. Only the words that change are touched, and surrounding
  formatting is kept as today.
- Insertions and deletions at a position (`insert_text`, `delete_text`, used for example when a cell is cleared)
  convert positions in the placeholder text to positions in the runs. A position inside a placeholder is moved to the
  placeholder's nearer edge.
- No change for paragraphs without citations.

### 3.2 Word diff
- `compute_diff` matches words without their trailing spaces. When a matched word's spaces differ, only the spaces
  are shown as inserted or deleted. Appending after a paragraph's last word, or after a citation, inserts after it.
- A citation placeholder is always its own diff word, also when joined to a word or punctuation
  ("word.[CITATION_1]", "[CITATION_1]."), so changing the joined word or punctuation leaves the citation unchanged.
  This resolves the H8 backlog item for citations. *(Owner choice, §6: include or leave out.)*

### 3.3 Paragraphs holding a text box *(owner choice, §6: editable, recommended; or read-only)*
- **Parser:** a body paragraph holding a text box is read like a cell paragraph since M4: its text is the text
  outside the text box, once. The text box (its run, including both copies) is kept unchanged at its position.
- **Saving:** every place that finds a paragraph by its id finds its end by counting nested paragraphs, through one
  shared helper. When a paragraph is rewritten from a diff, the run holding the text box is put back unchanged at
  its position, as bookmarks are today. If the agent deletes all the text around it, the box stays (as in Word when
  only the text is selected and deleted).
- **Cells:** cell paragraphs holding a text box become editable the same way. `_complex_cell_para_ids` is then
  filled only from snapshots and checkpoints saved before Stage 3 M4.
- The text inside a text box is still not in the model and cannot be edited (out of scope).
- *Read-only alternative:* the parser change only, and body paragraphs holding a text box refused by
  `edit_paragraph` and the paragraph tools (`unsupported`, the agent leaves the change to the user in Word), as cells
  are today.

### 3.4 Tests
- **Citations:** synthetic paragraphs with author-year citations (one, two, joined to the word before, at the end,
  in a cell): append, edit before, edit after, delete the citation, change punctuation joined to it; tracked and
  untracked. The saved text equals the agent's text, the citation is still a field, and no stray text. The same on a
  paragraph with numbered citations (unchanged behaviour). The card UI path (`apply_revision_from_plain_text`) gives
  the same text.
- **Diff:** appending after a last word or citation gives one insertion; a whitespace-only change gives a
  whitespace-only insertion or deletion; a citation joined to a changed word stays unchanged (if §3.2's second point
  is included).
- **Text boxes:** a body paragraph with a text box reads its text once; editing text before and after the box saves
  a parseable file with both copies of the box unchanged; deleting all its text keeps the box; comments and
  `format_text` still work; the paragraph tools on it keep the box. The H9 / M4 tests for text-box cells change to
  expect editing (or stay as they are, with the read-only choice).
- Existing tests whose expected diff changes (finer whitespace changes) are updated and listed in the report.
- Full suite stays green (baseline 1423 passed, 7 skipped, 0 warnings).

### 3.5 Verification
- **Word** (AppleScript, read-only checks as in M4): a synthetic document with author-year citations and a text-box
  paragraph, edited through Stet's tools; opens without repair, revision list as intended (no deleted-and-re-added
  citations for appends), accept all and reject all give the expected text, the text box intact.
- **Real manuscripts** (numbers only): the M4 smoke tests again (appends to the 40 body paragraphs ending with a
  citation and the 122 cell paragraphs; an edit to a word before a citation in each of those paragraphs): stray text
  and re-inserted citations both 0.

### 3.6 Builds
- `dist/stet-mcp`, the `.mcpb` and the desktop app rebuilt.

## 4. Out of scope

- Editing the text inside a text box, and nested tables in cells.
- Citation visible text containing `&`, `<` or `>` (the H15 observation).
- Finding or repairing stray text in files saved before this fix.
- Other diff changes (e.g. character-level diffs inside words), and the other backlog items.
- Adding new citations (known gap).

## 5. Deliverables

- The fixes and tests above; report `docs/specs/hardening_H16_report.md`; hardening plan row and backlog (H8 item
  resolved if §3.2's second point is included; the known gap's text-box part resolved if §3.3 is editable); glossary
  for new names; builds.

## 6. Decisions (owner, 2026-12-02)

1. **Text boxes: editable** around the box (§3.3 main text, not the read-only alternative). Cell paragraphs with a
   text box become editable too.
2. **Citations joined to a word: included** (§3.2 second point). Editing "word" in "word.(Author 2019)" changes only
   "word"; "(Author 2019)" stays unchanged.
