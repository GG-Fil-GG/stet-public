# Hardening H3 Report: Safety-net visibility & tool-call robustness

**Status:** Complete
**Spec:** [hardening_H3_spec.md](hardening_H3_spec.md) (approved 2026-11-18 with all three §6 recommendations)
**Plan:** [Post-Stage-1 hardening plan](../hardening_plan.md)
**Date:** 2026-11-18

---

## 1. What was done

- **Degraded citations are visible.**
  - The M9e safety net now records each citation it keeps as static text (paragraph, placeholder,
    display text) on the serializer, in addition to the log warning.
  - `edit_paragraph` runs a per-paragraph **probe** right after applying the edit. When saving would degrade
    a citation, the result carries `degraded_citations`, and the agent's per-step log line shows it.
  - `export_document` (and so **Save** / **Save a copy**) returns what actually degraded, with `para_id`.
  - Chat: an amber "⚠ citation [4,7] will be saved as plain text" note sits under the step, and the
    always-visible summary line adds "⚠ N citation warnings".
  - Save: the success toast becomes an amber warning naming the paragraph(s), shown for 9 s.
- **Removed citations are visible** (decision 2). Under the step: "citation [4,7] removed", using the citation's
  visible text. The summary line adds "N citations removed".
- **Agent guidance** (decision 3): one sentence in the `edit_paragraph` tool description. It tells the model
  to re-issue the edit, keeping each placeholder in its original word context, when `degraded_citations`
  appears.
- **`altered_numbers`** ignores `[CITATION_n]` placeholders on both sides, so removing `[CITATION_24]` no
  longer flags `24`.
- **Bad tool arguments.** Before calling a handler, the loop checks the call's arguments against the handler's
  signature. A missing or unknown argument becomes `invalid_arguments`, which the model sees and can correct,
  and which follows the error policy (`stop_and_ask` stops). A `TypeError` raised *inside* a handler still
  propagates.

## 2. Files touched

| File | Change |
|------|--------|
| `src/document_model/serializer_field_codes.py` | `_restore_field_codes(..., para_id=None)` appends each degrade to `degraded_fields` |
| `src/document_model/serializer_revisions.py` | Loop body for one modified paragraph extracted into `_revise_modified_paragraph` (no logic change); passes `para_id` to the restore |
| `src/document_model/serializer.py` | `degraded_fields` (reset per serialize); `probe_field_degrades`; cached source `document.xml` reader; plain-edit restore passes `para_id` |
| `src/agent/tools.py` | `edit_paragraph`: probe → `degraded_citations`; `removed_citation_texts`. `_altered_numbers` strips placeholders. `export_document` returns `degraded_citations` |
| `src/agent/loop.py` | `_check_arguments` → `invalid_arguments`; `[degraded citations: …]` in the step log |
| `src/agent/registry.py` | `edit_paragraph` description sentence |
| `src/routes/workspace.py` | Save response passes `degraded_citations` through |
| `static/js/workspace.js` | `stepCitationNotes`; summary counts; `saveToast`; `warning` toast kind |
| `static/css/workspace.css` | `.ws-step-note` / `.ws-step-warn` |
| Tests | `tests/test_degraded_citations.py` (new, 18); `test_citation_warnings_in_chat_and_save` in `test_workspace_page.py` |
| Docs | Spec status, plan, glossary |

## 3. Deviations from spec

- **Refactor in the serializer.** To probe "one paragraph through the existing path", the per-paragraph body of
  `_serialize_revisions` moved into `_revise_modified_paragraph`, which both the save and the probe call. The
  code was moved verbatim. A pilot save with 14 edits is still valid OOXML with **58/58** citations live.
- **No source-file cache keyed per model.** The spec said "cached per model/source path". The cache is a single
  module-level entry keyed by path, modification time and size. It has the same effect for the one open
  document and needs no change to the model.
- **`removed_citation_texts`.** This is a new key in the edit result. `removed_citations` holds only placeholder
  names (`[CITATION_3]`), which mean nothing to a user. The chat note needs the visible text.
- **Summary also counts removed citations.** Decision 2 asked for a softer note under the step. Adding it to the
  summary line too means it shows with Details off, like the degrade warnings.

## 4. New names added to the glossary

`DocumentSerializer.probe_field_degrades` / `degraded_fields`; the `degraded_citations` and
`removed_citation_texts` result keys; the `invalid_arguments` error code.

## 5. Decisions made mid-implementation

- **Per-paragraph probe, not a full in-memory re-serialization.** The first attempt reused the whole
  `document.xml` serialization. On the pilot manuscript it cost **0.24 s for the first edit and 2.7 s by the
  14th**, because each probe re-serialized every edit made so far. It also held the document lock that the H2
  live refresh waits on. The per-paragraph probe costs **5 ms for most paragraphs** and up to **1.6 s for a
  paragraph with 7 EndNote fields**. That cost is the existing restore step itself, which a save already pays
  once per edited paragraph.

## 6. Test results

- **Full suite:** `.venv/bin/python -m pytest tests/` → **926 passed, 2 skipped, 0 warnings** (was 907; +19).
  The skips are the opt-in Ollama and `RUN_EVAL` live tests, unchanged. The `/legacy` card UI tests pass.
- **Degrade path:** forced by corrupting one citation's stored field XML in the synthetic citation fixture (no
  real repro exists). The edit result, export result and save route each report it, and the saved file is
  still valid OOXML.
- **Pilot manuscript (local, not committed):** 14 citation-paragraph edits produced no false
  `degraded_citations`. The save is valid, with 58/58 fields live.
- **Not manually exercised in the UI:** the chat badges and save warning need a real degrade to appear. The
  owner will test this later; the rendering hooks are covered by asset tests.

## 7. Related issues found (not fixed — out of scope)

- **Split-created paragraphs bypass the safety net.** Paragraphs created by a split go through
  `_generate_runs_with_field_codes`, which restores fields without the M9e balance check. A degrade can't
  happen there, so none is reported, but a mis-nest there would not be caught either. This predates H3.
- **Save during an agent run is not locked.** H2 locks document *reads* (`GET …/document`) against tool calls.
  `POST …/save` still serializes without `document_lock`, and the Save button stays enabled during a run.
- **Restore cost on citation-heavy paragraphs.** Up to 1.6 s for 7 EndNote fields: `_restore_field_codes`
  re-checks the whole fragment once per field. This is the save-time cost too; optimizing it is a possible
  follow-up.

## 8. What to watch next

- Whether the model actually re-issues edits when it sees `degraded_citations` (the guidance sentence).
  Worth one scenario in guidance campaign 2.
- Next milestone: **guidance campaign 2** (G4 unsupported claims, G6 ignores user scope).
