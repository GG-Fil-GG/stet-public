# Hardening H15 Report: Characters next to a citation escaped twice

**Spec:** [hardening_H15_spec.md](hardening_H15_spec.md) · **Date:** 2026-12-02 · **Status:** Complete

## 1. Outcome

- `<`, `>` and `&` that the agent writes next to a citation are saved as written. In the owner's Claude run they
  appeared in Word as `p&lt;0.001`.
- `split_paragraph` and `format_text` check that Stet's working copy of the paragraph matches the text the agent
  was shown, up to the furthest position the change uses. If not, they refuse with `text_mismatch` and change
  nothing. Before the fix this is exactly what would have happened to the run's first split (refused instead of
  cutting "occurred" in half).

## 2. Verified

- **In Word** (AppleScript): `test.docx` with a tracked edit of the Discussion paragraph ("Doses <10 mg & >5 mg …
  [1] (p<0.001; A&B >2), …") and then a split. Word shows the text as written, the split before "with no
  unexpected", and the citation still a field after accept-all.
- **Tests fail without the fix:** with the fix reverted, 7 of the 10 new tests fail (the 3 guard tests do not depend
  on it).
- **Guard false-refusal check** (spec §3.2), every body paragraph of the 37 synthetic and local test files (7,866
  paragraphs): all synthetic paragraphs match. 15 local paragraphs differ in their full text, for two pre-existing
  reasons (§5). Comparing the whole paragraph would have refused any change in them, so the guard was narrowed, as
  the spec allows, to the text up to the furthest position the change uses: it refuses only where the change would
  otherwise land in the wrong place.

## 3. Changes

- `src/document_model/serializer_field_codes.py`: `_restore_field_codes_unsafe` writes the text before and after a
  restored citation without escaping it again (it is already escaped XML).
- `src/document_model/structure.py`: `_check_text_matches(p, model_para, end)`, called by `split_paragraph_xml` and
  `format_text_xml`; logs the first differing position and lengths (no text).
- Tests: new `tests/test_citation_escaping.py` (10: characters around the citation, tracked and untracked, field kept,
  reparse; field data unchanged; edit then split and edit then format, tracked and untracked; guard refuses both tools
  on a forced mismatch before the position and leaves the model unchanged; a difference after the position is
  allowed).
- Docs: glossary (`text_mismatch`), hardening plan row and status, test baseline (quality rule, Stage 3 plan §4).
- Builds: `dist/stet-mcp` and `dist/stet-2.0.0-darwin-arm64.mcpb` (74.9 MB) rebuilt.

## 4. Tests

`.venv/bin/python -m pytest tests/`: **1355 passed, 7 skipped, 0 warnings** (baseline 1345). The 7 skips are the
expected opt-in live/local tests.

## 5. Observations (not changed)

- **Nested citation placeholders** (one local manuscript, 6 paragraphs): the model's text holds placeholders like
  `[CITATION_[CITATION_1]]`, which do not map back to the citation's displayed numbers, so positions after the first
  such citation are off. The guard now refuses splits and formatting there instead of acting at the wrong place;
  edits are unaffected.
- **Text-box text** (one template paragraph, present in 9 local files): the model counts a text box's text as part of
  the paragraph that anchors it; the paragraph's own runs do not hold it. Positions inside that text are refused by
  the guard.
- **Splitting inside new text holding a citation is refused:** when an edit re-inserts a citation, the citation and
  the new text after it are one tracked insertion, and `split_paragraph` will not cut inside an insertion that
  contains a field ("falls inside a citation"). Splitting first and editing afterwards (as Claude did in the re-run)
  avoids it. Unchanged since M5.
- **Citation display text read from XML** (spec §4): the functions that read a citation's visible text do not unescape
  it; only citations whose visible text contains `&`, `<` or `>` (author–year styles) are affected.
