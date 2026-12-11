# Hardening H1 Report: Formatting inheritance for inserted text

**Status:** Complete
**Spec:** [hardening_H1_spec.md](hardening_H1_spec.md) (approved 2026-11-18, recommended boundary rule)
**Plan:** [Post-Stage-1 hardening plan](../hardening_plan.md)
**Date:** 2026-11-18

---

## 1. What was done

Text inserted by a plain-text edit (every agent `edit_paragraph`; the card UI's plain-text accept path) now
inherits run formatting the way typing does in Word, instead of always being plain:

- **Replacement** (insert adjacent to a delete) → formatting of the first replaced character
  (bold `Introduction:` → `Background:` stays bold).
- **Insertion inside a run** → that run's formatting (a word added inside an italic phrase is italic).
- **Insertion at a run boundary** → the preceding run; at the paragraph start, the following run.
- **Never inherited from** a field's display run (citations) or a superscript/subscript run; `w:vertAlign` and
  `w:rPrChange` are stripped from inherited properties. Text typed after a superscript citation stays normal.

The manual TipTap path (which supplies explicit formatting) is unchanged.

## 2. Files touched

| File | Change |
|------|--------|
| `src/document_model/serializer_formatting.py` | `_extract_runs_with_formatting` marks field display runs (`in_field`); new private `_inherited_rpr_for_insert` + `_strip_rpr_for_insert` |
| `src/document_model/serializer_revisions.py` | `_apply_diff_to_paragraph`: plain-text `INSERT` branch emits the inherited `<w:rPr>` (tracks whether the insert is a replacement via the neighbouring `DELETE`) |
| `tests/test_formatting_inheritance.py` | New — 6 end-to-end cases + 4 helper unit tests |
| `.cursor/rules/stage1-scope.mdc` | Active spec may be `docs/specs/hardening_H{N}_spec.md` during this track (plan §5) |
| Docs | Plan + spec status; old "strips unchanged spans" wording corrected in the Stage 1 plan caveats, M9c checklist known limitations, M9c report §5 |

## 3. Deviations from spec

None.

## 4. New names added to the glossary

None — the new helpers are private serializer methods and `in_field` is an internal key of the run dicts.

## 5. Decisions made mid-implementation

None beyond the spec's approved boundary rule.

## 6. Test results

- New tests: the four inheritance cases (bold label rename, italic replacement, insertion inside an italic
  phrase, insertion at paragraph start) **fail on the pre-H1 code and pass now**; the superscript-citation and
  no-leak cases guard against over-inheritance (pass before and after, as intended).
- **Real manuscript smoke** (local, not committed): three agent-style edits on the pilot source export valid
  OOXML with all **57/57** citations live; no inserted run carries `vertAlign`; one insertion now carries its
  neighbours' `w:rFonts` (previously dropped).
- **Full suite:** `.venv/bin/python -m pytest tests/` → **881 passed, 2 skipped, 0 warnings** (skips: the
  opt-in Ollama and `RUN_EVAL` live tests).

## 7. What to watch next

- The boundary rule follows Word: text inserted directly after a bold label (at the end of the bold run)
  comes out bold — predictable, but occasionally not what the model intended. Watch in the next pilot.
- New paragraphs created by a split are still plain (Tier 3 audit item, out of scope).
- Next milestone: **H2** — quick chat/viewer UI fixes (Details checkbox, markdown rendering, live refresh).
