# Hardening H15 Spec: Characters next to a citation escaped twice

**Status:** Approved 2026-12-02 · complete ([report](hardening_H15_report.md))
**Plan:** [Hardening plan](../hardening_plan.md) · **Found:** owner's Claude Desktop run of 2026-12-02
(`Editorial/test_MW_rev3.docx`), before Stage 3 M2.

---

## 1. Goal

Text the agent writes next to a citation is saved exactly as written: `p<0.001` no longer appears in Word as
`p&lt;0.001`. The paragraph tools that work at a text position (`split_paragraph`, `format_text`) refuse rather than
act at the wrong place if Stet's saved copy of the paragraph ever differs from the text the agent was shown.

## 2. Findings (checked 2026-12-02)

- **Saved file:** the second Discussion paragraph of `test_MW_rev3.docx` reads "…−5.5; p&lt;0.001), compared…" in
  Word. The session's checkpoints all hold the correct `p<0.001`: the text is damaged when the file is written.
- **Cause:** `_restore_field_codes_unsafe` (`src/document_model/serializer_field_codes.py`) puts a citation field
  back in place of its `[CITATION_n]` placeholder. When the placeholder shares a run with other text, it takes the
  text before and after the placeholder from the run's XML, which is already escaped, and escapes it again
  (`html.escape(before_text)`, `html.escape(after_text)`). Any `<`, `>` or `&` in that run is saved as visible
  `&lt;`, `&gt;` or `&amp;`. The code dates from before Stage 1's serializer split; earlier pilots had no such
  character next to a citation.
- **Reproduced** on the committed `test_data/synthetic/test.docx` (the pilot document is the same file): editing
  the Discussion paragraph to add "(p<0.001)" after `[CITATION_1]` saves `p&amp;lt;0.001` in `document.xml`.
- **Second effect, the broken split:** a paragraph tool first saves the current work to a base copy, then applies its
  change to that copy at a position computed from the model's text. After the bug, the copy's text has `&lt;`
  (4 characters) where the model has `<` (1), so the position is 3 characters off. In the run, Claude's first three
  `split_paragraph` calls were refused ("inside a citation") and the fourth cut "occurred" in half. Reproduced: edit
  then split on `test.docx` is refused the same way.

## 3. Scope

### 3.1 Fix
- `_restore_field_codes_unsafe` writes the text before and after the placeholder as it is in the run's XML (already
  escaped), without escaping it again.

### 3.2 Guard
- Before `split_paragraph_xml` and `format_text_xml` apply a change at a text position, they compare the
  paragraph's visible text in the base copy with the model's display text for that paragraph. If they differ, the
  change is refused with a new error code `text_mismatch` ("Stet's working copy of this paragraph does not match the
  text you were shown, so the change was not made. Please report this.") and the document is left unchanged. The
  mismatch is logged (lengths and the first differing position, not the text).
- Checked before coding for false refusals: every body paragraph of every `test_data/synthetic/` file and of the
  local manuscripts in `test_data/local/` must match (counts in the report). If any legitimate difference shows up
  (e.g. a special character the two sides count differently), the guard is narrowed to ignore it and the case is
  listed in the report.

### 3.3 Tests
- On `test.docx`: an edit with `<`, `>` and `&` before and after `[CITATION_1]` saves those characters correctly
  (tracked and untracked), and the field is still a field; reparsing gives the edited text.
- Edit then `split_paragraph` (the run's first attempt) splits at the intended place; edit then `format_text` on
  text after the citation formats the right characters.
- Guard: a forced mismatch (base copy altered in the test) gives `text_mismatch` and leaves the model unchanged, for
  both tools.
- Full suite stays green (baseline 1345 passed, 7 skipped, 0 warnings).

### 3.4 Builds
- `dist/stet-mcp` and the `.mcpb` rebuilt.

## 4. Out of scope

- **Citation display text taken from XML** (found while checking): the functions that read a citation's visible text
  (`_extract_field_display_text` in the parser, `Paragraph` and the serializer) take it from the XML without
  unescaping. This only matters for a citation whose visible text contains `&`, `<` or `>` (e.g. an author-year
  "(Smith & Jones, 2020)"); numbered citations like `[1]` are unaffected. Reported as an observation for a possible
  follow-up, not changed here.
- The guard for the other paragraph tools (merge, insert, delete, move, style), which do not act at a text position.
- Any change to how citations are restored otherwise, or to the M9e safety net.
