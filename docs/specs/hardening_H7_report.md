# Hardening H7 Report: Confirm keeps the run's model; untracked edits survive restore and reload

**Status:** Complete
**Spec:** [hardening_H7_spec.md](hardening_H7_spec.md) (approved 2026-11-19 with all three §7 recommendations)
**Plan:** [Post-Stage-1 hardening plan](../hardening_plan.md)
**Date:** 2026-11-19

---

## 1. What was done

1. **Confirm keeps the run's model.**
   - `/agent/run` stores its `provider`, `model`, `api_key` and `ollama_url` in a new in-memory
     `WorkspaceSession.run_llm_settings`, and builds its loop from it.
   - `/agent/confirm` builds its loop from the same settings, falling back to the defaults if there are none.
   - The confirm transcript's `run_start` now records `provider` and `model` (never the key).
   - `run_llm_settings` is not in `to_state_dict`, so the key is never written to `.stet/`.
   - No frontend change.
2. **Untracked edits survive the dict round trip.**
   - `DocumentModel.to_dict` writes `plain_edited_para_ids` and `stet_edited_threads` as sorted lists.
   - `from_dict` reads them, defaulting to empty, so checkpoints and snapshots written before H7 still load.
   - Checkpoint restore, the M9d working snapshot (session reload or app restart) and undoing a turn by restoring
     its checkpoint now all keep untracked edits in the saved file. They also keep H4's record of which threads Stet
     edited, which `add_comment_reply.thread_edited` relies on.

## 2. Files touched

| File | Change |
|---|---|
| `src/workspace/state.py` | `run_llm_settings` field (in memory, `repr=False`) |
| `src/routes/workspace.py` | `/agent/run` stores the settings; `/agent/confirm` reuses them and records provider/model in its transcript |
| `src/document_model/model.py` | `to_dict` / `from_dict` carry `plain_edited_para_ids` and `stet_edited_threads` |
| `src/agent/tools.py` | `_edited_threads` docstring updated (the record is no longer session-only) |
| `tests/test_h7_persistence.py` (new) | Model, checkpoint and working-snapshot round trips; thread record; pre-H7 dict |
| `tests/test_workspace_api.py` | Confirm resumes with the run's provider, model and key; key not on disk |
| Docs | This report, glossary, decision log, plan status, spec status |

## 3. Deviations from spec

None.

## 4. New names added to the glossary

- `DocumentModel._plain_edited_para_ids` (new row: now persisted).
- `WorkspaceSession` row: `run_llm_settings`.
- `thread_has_edit` row: the thread record is persisted as `stet_edited_threads`.

## 5. Decisions made mid-implementation

None beyond the approved spec.

## 6. Test results

- **Full suite:** `.venv/bin/python -m pytest tests/` gives **1072 passed, 7 skipped, 0 warnings** (H6 baseline:
  1066 passed, 7 skipped).
- **Skips (all opt-in, unchanged from H6):** 1 Ollama, 2 guidance eval, 4 live OpenAI smoke tests.
- **The new tests catch the bugs:** all six fail on the pre-H7 source and pass with the fix.

**Local acceptance (not in the suite).** Run on a copy of `251219_NIV CUP PMS paper_2nd draft v2_ONO_Tracked.docx`,
on Sol, through the API:

- **Restore keeps an untracked edit.**
  - Turn 1 made an untracked edit to the Abstract background (`1C61ABA9`).
  - Turn 2 made an untracked edit to the Discussion opening (`1E7AB3B7`).
  - Restoring the checkpoint taken before turn 2, then saving: the Abstract paragraph matches turn 1's text exactly,
    and the Discussion paragraph matches the original. Before H7, the Abstract edit would have been missing from the
    file.
- **Confirm keeps the model.**
  - A run on `gpt-6.1-terra` paused on an `export_document` overwrite confirmation. After confirming, the confirm
    transcript records `openai` / `gpt-6.1-terra` (before H7 it would have continued on Sol).
  - The API key does not appear anywhere under `.stet/`.
- **Note on the confirm check.** Getting the confirmation to fire took explicit wording. Asked to "overwrite it",
  Terra passed `overwrite: true` itself. Asked to save over an existing file, it asked in chat first. Both are
  reasonable behaviours, and the confirmation step remains the safety net.

## 7. Related issues found (not fixed — out of scope)

- **Checkpoints and snapshots written before H7** still lack the untracked-edit record. Restoring one of them
  drops its untracked edits from the save, as before. This affects only sessions from before this commit.
- **Checkpoint labels are truncated** user messages. Two turns that start with the same words get labels that
  look the same in the checkpoint list (seen in acceptance: "before: Without tracked changes (track_c…").
  Cosmetic.

## 8. What to watch next

- The exit mini re-pilot is the last item on the hardening plan.
