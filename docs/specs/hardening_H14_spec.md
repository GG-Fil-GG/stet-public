# Hardening H14 Spec: Paragraph changes the way Word records them

**Status:** Approved 2026-11-28 · complete ([report](hardening_H14_report.md))
**Plan:** [Hardening plan](../hardening_plan.md) · **Found:** owner review of the [Stage 2 M5 report](stage2_M5_report.md)
(2026-11-28) · **Rule (owner, 2026-11-28):** Stet mimics Word's behaviour.

---

## 1. Goal

Two gaps against Word left by M5 are closed: a tracked move of a paragraph that has tracked changes is recorded the
way Word records it (instead of refused), and paragraphs added or removed through `edit_paragraph` have their
paragraph break tracked, so accepting or rejecting in Word leaves no empty paragraph. A data-loss bug found while
checking the second gap is fixed.

## 2. Findings (checked 2026-11-28, in Microsoft Word)

**What Word does when a paragraph with tracked changes is moved** (Track Changes on, paragraph cut and pasted
elsewhere, saved, XML inspected):

- **Only insertions in it** (here a co-author's): Word records a move. The source paragraph is wrapped in `moveFrom`
  with the co-author's `<w:ins>` kept inside it; the destination holds the paragraph's current text as plain
  `moveTo` text (the insertion is not marked there). Both paragraph marks are moved-from / moved-to. The move range
  ends (`moveFromRangeEnd` / `moveToRangeEnd`) sit right after the paragraph, at body level.
- **A deletion in it** (here Stet's edit, an insertion plus a deletion): Word records no move. The whole source
  paragraph becomes a tracked deletion (existing insertions get a deletion inside them; existing deletions stay), its
  mark deleted; the destination is a new inserted paragraph holding the current text, its mark inserted.
- Stet today refuses a tracked `move_paragraph` when the paragraph has any tracked change.

**`edit_paragraph` paths that add or remove paragraphs** (synthetic `structure.docx`):

| Call | Saved result today |
|---|---|
| Tracked, new text with a blank line ("A\n\nB") | Second paragraph added with its text marked inserted, but its paragraph mark is not marked, and it has no paragraph properties (style lost). Rejecting in Word leaves an empty paragraph. |
| Tracked, empty text | Text marked deleted, paragraph mark not. Accepting in Word leaves an empty paragraph. |
| **Untracked**, new text with a blank line | **The second paragraph is not saved at all: its text is lost.** (The untracked insertion never reaches the serializer's insert step.) |
| Untracked, empty text | Paragraph removed (correct). |

## 3. Scope

### 3.1 `move_paragraph` with tracked changes (`src/document_model/structure.py`)

Tracked moves follow Word's rule:

- **No tracked changes, or only insertions:** move markup. Source: runs wrapped in `moveFrom`, existing `<w:ins>`
  kept inside. Destination: the paragraph's current visible text, with its run formatting, in `moveTo` (insertion
  wrappers removed, nothing deleted carried over). Comment markers go with the text, as now.
- **Any deletion:** tracked deletion of the source paragraph (as `delete_paragraph` does) plus a new inserted
  paragraph at the destination with the current visible text, run formatting and the source's paragraph properties.
  The result reports `"recorded_as": "deletion_and_insertion"` (otherwise `"move"`), and the tool description says so.
- Move range ends are written after the paragraph at body level, as Word writes them (today they are inside it).
- Paragraphs with moved text or a pending paragraph-mark revision are still refused (resolve in Word first).

### 3.2 `edit_paragraph` paragraph breaks (`src/document_model/serializer_revisions.py`, `serializer.py`)

- Tracked insertion of a new paragraph: its paragraph mark is marked inserted, and it gets the paragraph properties
  of the paragraph it was split from (without revision records or a section break).
- Tracked deletion of a paragraph: its paragraph mark is marked deleted.
- Untracked insertion of a new paragraph is written (no revision markup), with the same paragraph properties.
- No change to how the text inside is diffed; `split_paragraph` remains the tool the guidance recommends for splits.

### 3.3 Tests

- `tests/test_paragraph_structure_tools.py`: tracked move of the paragraph with a co-author's insertion (move markup,
  `ins` inside `moveFrom`, plain `moveTo`); tracked move after a Stet edit (deletion and insertion); range ends at
  body level; accept-all / reject-all give the intended and original structure in each case.
- `edit_paragraph` tracked and untracked, with a blank line and with empty text: accept-all / reject-all on the saved
  file give the intended and original paragraphs, with no empty paragraph; the untracked split keeps both texts; the
  new paragraph keeps the original's style.
- Existing tests keep passing (baseline 1268 passed, 7 skipped, 0 warnings).
- Manual check in Word (via AppleScript, as for M5): open, accept all, reject all.

## 4. Out of scope

- Resolving moves or paragraph-mark revisions inside Stet (still done in Word).
- Structure changes in tables, text boxes, headers and footers.
- Changing how `edit_paragraph` diffs text, or the M5 limitations not named here (rebase consequences, styles not yet
  in `styles.xml`).

## 5. Deliverables

- Code and tests as above; `docs/specs/hardening_H14_report.md`; hardening plan row; decision log (the "mimic Word"
  rule; Word's move rule); glossary if a name is added; `dist/stet-mcp` and `.mcpb` rebuilt.
