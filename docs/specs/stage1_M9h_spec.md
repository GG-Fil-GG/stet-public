# Stage 1 — M9h Spec: Re-pilot fixes (formatted-citation degrade + chat line breaks)

**Status:** Implemented 2026-11-18 — see [report](stage1_M9h_report.md). Approved 2026-11-18 (owner: "consider the pilot as passed, but please fix the line breaks and the citation bug")
**Plan reference:** follow-up to [M9c — Pilot + closeout](stage1_M9c_pilot_checklist.md); lands before the default-route flip
**Depends on:** M1–M9g

---

## 1. Goal

Fix the two defects the owner's M9c re-pilot (2026-11-18, run `20261118-114016`) surfaced, so the route flip
happens on a clean baseline:

1. **A live EndNote citation was silently turned into static text** although the agent kept its placeholder.
2. **Chat messages lose their line breaks** — a multi-paragraph agent reply renders as one paragraph.

## 2. Findings (root cause)

### 2.1 Citation degrade — deterministic, not model behaviour

In the pilot manuscript, paragraph `4E3B7B9D` lost the live field for `[1,4]` (`[CITATION_4]`) on **any**
edit — even one far from the citation (`"To improve survival"` → `"To improve overall survival"`). The edit
result reported no `removed_citations` because the agent did keep the placeholder; the serializer's M9e
safety net then degraded the field to static `[1,4]` (file still valid, live field lost).

Cause: the parser's `_extract_field_codes` (`src/document_model/parser.py`) locates the run that holds a
field's `begin` marker with `para_xml.rfind('<w:r', …)`. That prefix also matches **`<w:rPr>`** (and
`<w:rFonts>`, `<w:rStyle>`, …). When the begin run carries run properties — here
`<w:rPr><w:lang w:eastAsia="ja-JP"/></w:rPr>` — the captured field XML starts at `<w:rPr>` with its opening
`<w:r …>` cut off. The stored fragment is unbalanced from parse time, so the safety net (correctly) refuses
to restore it. Unformatted fields (the other four in that paragraph) are unaffected, which is why it looked
like an intermittent "model wrote the literal number" mistake (logged as G5 against the same paragraph).

The same pattern exists on the **restore** side: `_restore_field_codes_unsafe`
(`src/document_model/serializer_field_codes.py`) finds the placeholder's run with
`result.rfind('<w:r', 0, placeholder_pos)`. If the placeholder sits in a formatted run
(`<w:r><w:rPr><w:i/></w:rPr><w:t>see [CITATION_1] here</w:t></w:r>`), it matches `<w:rPr>`, leaves an
orphan `<w:r>`, and the safety net degrades the citation. (Reproduced in isolation.) The split also drops
the run's formatting from the text before/after the placeholder.

(The serializer's own `_extract_field_codes` already guards this correctly by requiring `<w:r` to be followed
by a space or `>`.)

### 2.2 Chat line breaks

`appendAgentTurn` / `renderResult` (`static/js/workspace.js`) put the escaped reply into a plain `<div>`;
HTML collapses `\n`, so paragraphs and bullet lines run together. User messages have the same issue.

## 3. Scope

1. **Parser fix:** locate the begin-marker run by matching a real `<w:r` start tag (`<w:r>` or `<w:r ` —
   not `<w:rPr>`/`<w:rFonts>`/…). A formatted field is captured whole and stays live through edits.
2. **Serializer restore fix:** same exact-tag match in `_restore_field_codes_unsafe`; when the placeholder's
   run carries `<w:rPr>`, apply that `<w:rPr>` to the split-off before/after text runs so surrounding
   formatting is preserved.
3. **Chat line breaks:** chat message text (agent replies and user messages) preserves newlines
   (`white-space: pre-wrap` on the message text). Plain text only.
4. **Docs:** M9c checklist records the re-pilot outcome (passed, owner 2026-11-18) and points here; G5 in the
   guidance log gets a note that its example was this deterministic bug.

## 4. Tests

| Area | Test |
|------|------|
| Parser | A field whose begin run has `<w:rPr>` parses to a **balanced** fragment starting with the `<w:r` tag |
| End-to-end | Editing a paragraph with a formatted field (away from the citation) exports with all fields live (fldChar count unchanged) and no safety-net degrade |
| Restore | `_restore_field_codes_unsafe` on a formatted placeholder run yields a balanced fragment; before/after runs keep the `<w:rPr>` |
| UI | Workspace CSS/JS gives chat message text `white-space: pre-wrap` |

Full suite green, 0 warnings.

## 5. Out of scope

- **Markdown rendering** of agent replies (bold, bullet lists) — line breaks only.
- **Surfacing safety-net degrades** to the user (e.g. a "citation kept as static text" flag in the edit result
  or UI). The fix removes this cause; a visibility layer for any remaining degrades is a possible follow-up.
- **`altered_numbers` false positive** on a removed placeholder's own number (`[CITATION_24]` → flags `24`).
- **Re-linking already-degraded citations** in documents saved before this fix (e.g. the pilot's `_2`
  output); those stay static text. Existing `.stet/working` snapshots carry the old field XML until the
  document is re-parsed (Discard unsaved, or edit the file on disk).
- **Details checkbox** (owner note): code wiring looks correct; needs a repro on a tool-calling run first.
- **Live document refresh during a run** — already in the backlog.
- **G6 scope creep** — logged; waits for the next guidance campaign.
- The route flip and Stage 1 closeout (next steps after this milestone).
