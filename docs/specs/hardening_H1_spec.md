# Hardening H1 Spec: Formatting inheritance for inserted text

**Status:** Implemented 2026-11-18 — see [report](hardening_H1_report.md) (approved 2026-11-18 with the recommended boundary rule: "it is how Word works, so it is predictable behaviour for the user")
**Plan:** [Post-Stage-1 hardening plan](../hardening_plan.md) · **Depends on:** Stage 1 complete

---

## 1. Goal

Text inserted by a plain-text edit (every agent `edit_paragraph`; the card UI's plain-text accept path)
takes on the run formatting of the text it replaces or the place it is typed — instead of always being
plain.

## 2. Diagnosis (2026-11-18 — corrects the earlier description)

The Stage 1 docs (plan "Known caveats", [M9a report §7.2](stage1_M9a_report.md)) say plain-text edits
strip formatting "even on unchanged spans". Re-tested on `citation_field.docx` paragraph `61E53057`
(bold `Introduction:` label + plain body): **that is no longer true** — the word-level diff keeps every
unchanged span in its original run, so the bold label survives even a heavy rewrite of the sentence after it.

The real gap is narrower. In `_apply_diff_to_paragraph` (`src/document_model/serializer_revisions.py`),
when no revised-HTML formatting is supplied (the agent path never supplies it), an `INSERT` op is written
as a bare `<w:r><w:t>…</w:t></w:r>` with **no `<w:rPr>`**. So:

| Edit | Result today |
|------|--------------|
| `Introduction:` → `Background:` (bold label renamed) | `Introduction:` deleted (bold) → `Background:` inserted **plain** |
| Italic species name / gene symbol reworded | replacement inserted **plain** |
| Word added inside a bold or italic phrase | inserted word **plain**, splitting the phrase |
| Rewrite of plain body text | correct (plain → plain) |

The manual TipTap path is unaffected (it passes revised-HTML formatting segments).

## 3. Scope

In the plain-text `INSERT` branch of `_apply_diff_to_paragraph`, give the inserted run an `<w:rPr>`
derived from the original runs (`original_runs` from `_extract_runs_with_formatting`, already computed):

1. **Replacement** (the insert directly follows or precedes a `DELETE` in the diff): inherit the `rPr` of the
   run at the **first deleted character**.
2. **Pure insertion inside a run** (both neighbouring original characters are in the same run): inherit
   that run's `rPr`.
3. **Pure insertion at a run boundary**: inherit from the **preceding** run (Word's typing behaviour); at the
   paragraph start, from the following run.
4. **Never inherit** from a citation/field placeholder or a superscript/subscript run (citation markers,
   footnote references): skip it and fall back to the next candidate on the other side, else plain. This
   prevents text typed next to a superscript citation from becoming superscript.
5. Inherited `rPr` is copied as-is from the original run, **minus** `<w:rPrChange>` and `<w:vertAlign>`;
   no new `rPrChange` is emitted (inserted text is already tracked as an insertion).

One small private helper (e.g. `_inherited_rpr_for_insert(...)` in `serializer_formatting.py`) keeps the
diff loop readable.

## 4. Tests (`tests/test_formatting_inheritance.py`, synthetic fixtures)

| Case | Expectation |
|------|-------------|
| Rename bold label (`Introduction:` → `Background:`) | inserted `Background:` run has `<w:b/>`; deleted run keeps `<w:b/>` |
| Replace a word inside an italic run | inserted run italic |
| Insert a word inside a bold phrase | inserted run bold |
| Rewrite plain body text | inserted runs carry no `<w:b/>`/`<w:i/>` (no formatting leakage) |
| Insert right after a superscript citation | inserted run is **not** superscript; field stays live |
| Insert at paragraph start before a bold label | inherits from the following run (bold) |
| Export validity | every case exports valid OOXML; fldChar count unchanged |
| Regression | existing field-safe, revision, and card-UI integration tests pass unchanged |

Full suite green, 0 warnings.

## 5. Out of scope

- **New paragraphs** created by a split (`\n\n` in `new_text`) — still plain (Tier 3 audit item
  "`split_paragraph` collapses formatting").
- Letting the agent **change** formatting deliberately (e.g. "make this bold") — no markup channel in
  `new_text`; would be a new tool capability.
- Paragraph-level properties (`pPr`), styles, or the manual TipTap path.
- Docs-only corrections of the old "strips unchanged spans" wording (plan caveats, M9c checklist known
  limitations, "Stage 2 backlog" labels) — updated in the H1 report, not by code.

## 6. Open question (recommendation)

**Boundary rule (§3.3): inherit from the preceding run?** Recommended — it matches what happens when a person
types at that spot in Word. *Alternative:* inherit only when both neighbours share the same formatting,
otherwise plain (more conservative: never extends a bold label into the following word, but a word added
at the end of a bold phrase would come out plain).
