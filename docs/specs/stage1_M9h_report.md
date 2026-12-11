# Stage 1 — M9h Report: Re-pilot fixes (formatted-citation degrade + chat line breaks)

**Status:** Complete
**Spec:** [stage1_M9h_spec.md](stage1_M9h_spec.md) (approved 2026-11-18)
**Origin:** owner's M9c manual re-pilot, 2026-11-18 (passed; see [checklist](stage1_M9c_pilot_checklist.md))
**Date:** 2026-11-18

---

## 1. What changed

| File | Change |
|------|--------|
| `src/document_model/utils.py` | New `find_run_start(xml, before)`: last real `<w:r>` / `<w:r …>` start tag before an index (skips `<w:rPr>`, `<w:rFonts>`, `<w:rStyle>`, …) |
| `src/document_model/parser.py` | `_extract_field_codes` uses `find_run_start` for each field's begin run — formatted fields are captured whole (balanced) |
| `src/document_model/serializer_field_codes.py` | `_restore_field_codes_unsafe` uses `find_run_start` for the placeholder's run; the run's `<w:rPr>` is applied to the split-off before/after text runs |
| `static/js/workspace.js`, `static/css/workspace.css` | Agent reply text sits in `.ws-msg-text` (`white-space: pre-wrap`); user messages get the same; line breaks now render |

## 2. Verification

- **Real manuscript repro** (local, not committed): editing paragraph `4E3B7B9D` of the pilot source
  (`"To improve survival"` → `"To improve overall survival"`) previously exported 55 `ADDIN EN.CITE` instr
  strings (one field degraded, safety-net warning logged); now exports **57/57**, no warning.
- **New tests** (all fail on the pre-fix code, pass now):
  - `tests/test_field_safe_editing.py::TestFormattedFieldRuns` — `find_run_start` unit test; a field whose
    begin run carries `<w:rPr>` parses to a balanced fragment; an edit to that paragraph exports with all
    fields live and no safety-net degrade; restore into a formatted placeholder run is balanced and keeps the
    run's formatting on the surrounding text. (Fixture built in-test from `citation_field.docx` by adding
    `<w:rPr><w:lang w:eastAsia="ja-JP"/></w:rPr>` to the field's begin run — the exact pilot pattern.)
  - `tests/test_workspace_page.py::test_chat_messages_preserve_line_breaks`.
- **Full suite:** `.venv/bin/python -m pytest tests/` → **868 passed, 2 skipped, 0 warnings.** The 2 skips are
  the pre-existing opt-in live tests (Ollama, `RUN_EVAL`), unchanged from M9g.

## 3. Docs updated

- M9c checklist: re-pilot outcome recorded (**passed**, owner, 2026-11-18) with the output validation.
- Guidance issues log: G6 (ignores user-specified scope) added; G5 annotated — its example was this bug.
- Decision log, implementation plan status.

## 4. Notes for the owner (not fixed — out of scope)

- **Already-degraded citations stay static.** The pilot's saved `_2` output keeps `[1,4]` in `4E3B7B9D` as
  plain text; re-run from the source (or relink in EndNote) to get it back. A `.stet/working` snapshot made
  before this fix still holds the old field XML — use **Discard unsaved** (re-parses) if one exists.
- **Safety-net degrades are still silent** to the user (only a server log warning). This fix removes the known
  cause; surfacing any remaining degrade in the edit result / UI is a possible follow-up.
- **`altered_numbers` false positive:** removing `[CITATION_24]` flags `24` as an altered number (the
  placeholder's own digits). Cosmetic noise in the run log.
- **Details checkbox:** wiring looks correct; the owner's last message was a no-tool-call run, where there is
  nothing to toggle. Needs a repro on an editing run before treating it as a bug.
- **Agent replies use markdown** (`**bold**`, `- ` bullets) which now render as literal characters on separate
  lines; markdown rendering is a possible UI follow-up.
