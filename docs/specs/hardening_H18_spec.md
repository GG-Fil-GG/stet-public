# Hardening H18 Spec: Comment and paragraph ids in Word's range

**Status:** Complete 2026-12-03 ([report](hardening_H18_report.md)) · Approved 2026-12-03 (repair on save included, §6)
**Plan:** [Hardening plan](../hardening_plan.md) · **Found:** [H17 report §5](hardening_H17_report.md#5-observations-not-changed)
(Word check); owner request 2026-12-03.

---

## 1. Goal

- Every comment Stet adds covers its words in Word, instead of about half of them being collapsed to a point.
- Every id Stet writes is in the range Microsoft's format specification allows.

## 2. Findings (checked 2026-12-03)

### 2.1 Comments collapsed to a point

- **Effect:** in Word, a comment Stet added is shown as a point at the end of its words instead of covering them.
  The comment text, author and replies are unaffected and the file opens normally.
- **Cause:** each comment has a `durableId` (in `word/commentsIds.xml` and `word/commentsExtensible.xml`). Microsoft's
  specification ([MS-DOCX] §2.6, `CT_CommentId`, in `docs/microsoft_docs/`) says: "Values MUST be greater than 0 and
  less than 0x7FFFFFFF." Stet picks it at random from the full 8-hex-digit range (`generate_hex_id` in
  `src/document_model/utils.py`), so about half of the values are `0x80000000` or more.
- **Evidence:**
  - H17 Word check: of two Stet comments, the one with `8708EA53` was collapsed; changing only that value to
    `0708EA53` put it back on its word.
  - Local files (counts only): 204 of the 443 comments Stet wrote (46%) have an out-of-range `durableId`, across 11
    files. None of the 2,458 comments written by Word is out of range.
- The code says otherwise: `generate_valid_para_id` notes that "other hex IDs (textId, durableId, rsidR) can use
  the full 0-F range", and `comments.py` repeats it. The 2026-02-16 check recorded there tested that Word opens the
  file, not where the comment sits.

### 2.2 Paragraph `textId`

- [MS-DOCX] §2.6.2.4: a `w14:textId` value "MUST be greater than 0 and less than 0x80000000". Stet uses the same
  full-range generator for the `textId` of each comment's paragraph (`comments.py`), of paragraphs the structure
  tools create (`structure.py`), and of paragraphs inserted through the model (`model.py`, two places).
- Local files: 251 out-of-range `textId` values in 11 files. No effect in Word is known (the minor backlog records
  this since H8). It is the same fix.

### 2.3 Files already saved by Stet

- The out-of-range `durableId` values are in the files. Word collapses those comments every time it opens them.
  As long as Word has not saved the file over, the comment's range is still in `document.xml`, so correcting the
  `durableId` restores the comment. Once Word saves the file, the range is gone for good.

## 3. Scope

### 3.1 New ids in range

- One generator for each limit, in `src/document_model/utils.py`:
  - `durableId`: from `00000001` to `7FFFFFFE`;
  - `textId`: from `00000001` to `7FFFFFFF`.

  Both stay unique among the existing ids, as today.
- Every place listed in §2.1 and §2.2 uses them: new comments and replies (`durableId`, `textId`), structure-tool
  paragraphs, and model-inserted paragraphs.
- `rsid` values have no such limit and keep the current generator. `paraId` keeps `generate_valid_para_id`.
- The docstrings and comments that say the full range is allowed are corrected.

### 3.2 Repair on save *(owner decisions 1 and 2)*

- When Stet saves a file, every out-of-range `durableId` of a comment by Stet (author "Stet", the author Stet
  writes by default) gets a new value in range. Comments by anyone else are never changed, even if out of range
  (owner decision 2). The new value is written in
  `commentsIds.xml` and `commentsExtensible.xml`, including the curly-brace form that part may use. Nothing else in
  the file references it.
- The repair also covers comments Stet does not otherwise touch in that save. It is logged with the number of ids
  changed.
- Out-of-range `textId` values in existing paragraphs are left as they are (no known effect; changing them would
  touch paragraphs the edit did not).

### 3.3 Tests

- The generators: values within the limits over many draws, never `00000000`, unique against existing ids.
- A new comment, a reply, and paragraphs created by `split_paragraph`, `insert_paragraph` and the model insert
  path: ids in range in the saved file.
- Repair:
  - a file with an out-of-range `durableId` saves with a value in range;
  - `commentsIds.xml` and `commentsExtensible.xml` agree;
  - the comment keeps its date, author, text, replies and range;
  - re-reading the file gives the same threads;
  - an in-range `durableId` is not changed.
- A check over every saved file in the existing comment tests: all ids in range.
- Full suite green (baseline 1528 passed, 7 skipped, 0 warnings).

### 3.4 Verification

- **Word** (AppleScript, read-only checks, synthetic file): a document with several Stet comments, each forced to
  a different starting hex digit before the fix. Then the same edits saved by the fixed Stet, and a pre-fix file
  repaired by re-saving it in Stet. Every comment covers its words (scope read back), and replies and resolved state
  show correctly.
- **Local files** (counts only): open and save each file in `test_data/local` through Stet into `/tmp`; out-of-range
  `durableId` values after saving: 0; comment threads unchanged.
- **Builds:** desktop app, `stet-mcp` and the `.mcpb` rebuilt.

## 4. Out of scope

- Out-of-range `textId` values already in files (§3.2), and `paraId` (already in range).
- Comments whose range Word already dropped by saving the file over: they cannot be restored.
- Other comment-part differences from Word, and the other minor backlog items.

## 5. Deliverables

- The changes and tests above; report `docs/specs/hardening_H18_report.md`; hardening plan row and backlog (the
  `textId` and `durableId` rows resolved); glossary for new names; decision log entry; builds.

## 6. Decisions (owner)

1. *(Taken 2026-12-03)* Repair existing out-of-range `durableId` values when Stet saves a file (§3.2): **included**.
2. *(Taken 2026-12-03, after implementation)* The repair applies only to comments Stet wrote (author "Stet"); Stet
   never changes a comment it did not write. A Stet comment saved under another author name is not repaired.
