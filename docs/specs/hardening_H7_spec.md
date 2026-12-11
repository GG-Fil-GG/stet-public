# Hardening H7 Spec: Confirm keeps the run's model; untracked edits survive restore and reload

**Status:** Approved 2026-11-19 (all three §7 recommendations)
**Plan:** [Post-Stage-1 hardening plan](../hardening_plan.md) · **Depends on:** H6
**Origin:** H6 report §7 (confirm path uses the default model) and H5 report §7 (`_plain_edited_para_ids` not
persisted). Owner chose a small H7 for these two before the exit re-pilot (2026-11-19).

---

## 1. Goal

Fix two bugs that a real pilot session is likely to hit:

1. After the user confirms a pending action, the rest of the run switches to the default model and the `.env`
   key instead of the provider, model and key the run started with.
2. An untracked edit made before a checkpoint restore or a session reload shows on screen but is **silently
   missing from the saved file**.

Nothing else changes: no UI redesign, no transport change, no new tools.

## 2. Findings (verified 2026-11-19)

### 2.1 Confirm uses the default model

- `POST /agent/run` builds its loop with the request's `provider`, `model`, `api_key` and `ollama_url`
  (`src/routes/workspace.py`, `_build_loop` call in `agent_run`).
- `POST /agent/confirm` calls `_build_loop(session, transcript=transcript)`. `ConfirmRequest` has only
  `confirmed`, and the frontend sends only that (`workspace.js`, confirm handler).
- **Effect:** a run started on Terra or Luna, or with a key from settings rather than `.env`, continues on Sol
  (the H6 default) with the `.env` key after any confirmation. With Ollama selected, it continues on OpenAI. The
  confirm transcript's `meta` does not record a provider or model, so this is invisible afterwards.
- `pending_confirmation` is in memory only (not written to `workspace.json`), so a confirmation never outlives the
  server process that started the run.

### 2.2 Untracked edits are lost by `to_dict` / `from_dict`

- `DocumentModel._plain_edited_para_ids` records which paragraphs were edited untracked. The serializer only
  rewrites those paragraphs from the model (`serializer.py`, `_serialize_plain_edits`). Tracked edits don't need it:
  they are written from the model's revision runs.
- `DocumentModel.to_dict` does not include it, and `from_dict` starts with an empty set. Every path that
  round-trips the model through a dict loses it:
  - checkpoint restore (`CheckpointStore.save` / `restore`, the checkpoint list in the workspace UI), including
    undoing an agent turn by restoring the checkpoint taken before it;
  - the M9d working snapshot (`persist_working_model`, used when a session reloads or the app restarts).
- **Reproduced:** parse `test_data/synthetic/test.docx`, make an untracked edit, round-trip through
  `to_dict` / `from_dict`, export. The restored model's text has the edit; the saved `document.xml` does not.
- **Same pattern, smaller effect:** H4's `_stet_edited_threads` (an attribute set on the model by `edit_paragraph` when it names
  `addresses_thread_id`) is also not persisted. After a restore or reload, a reply to a thread Stet already edited
  can be reported with `thread_edited: false` when the edit was untracked (the tracked case is still detected from
  the pending revision).

## 3. Scope

### 3.1 Confirm keeps the run's model

- `WorkspaceSession` gets an in-memory `run_llm_settings` (provider, model, api_key, ollama_url), set by
  `/agent/run` from its request. It is **never written to disk** (`to_state_dict` unchanged), so the API key stays
  out of `.stet/`.
- `/agent/confirm` builds its loop from `run_llm_settings`.
- If `run_llm_settings` is missing (it can't be in practice, because a pending confirmation dies with the process),
  the defaults are used, as today.
- The confirm transcript's `meta` records `provider` and `model` (not the key), matching the run transcript.
- No frontend change, and `ConfirmRequest` is unchanged (§7 Q1).

### 3.2 Untracked edits survive the round trip

- `DocumentModel.to_dict` writes `plain_edited_para_ids` (a sorted list) and `stet_edited_threads` (sorted list of
  thread ids). `from_dict` reads both, defaulting to empty, so older checkpoints and snapshots still load.
- No change to the serializer, checkpoint store or working-snapshot code: they already persist whatever `to_dict`
  returns.
- **Older checkpoints and snapshots** written before H7 stay affected: their untracked edits are not recoverable
  from them. This is stated in the report; no migration (§7 Q2).

## 4. Tests (default suite, offline)

- **Confirm:**
  - a run with `provider`/`model`/`api_key` that pauses for confirmation, then `/agent/confirm`: the resumed
    loop's client has the same provider, model and key (the client constructor is captured with a fake; no
    network);
  - the confirm transcript `meta` has `provider` and `model` and no `api_key`;
  - `workspace.json` after the run contains no API key.
- **Model round trip:**
  - an untracked edit survives `to_dict` / `from_dict` *and* is in the exported `document.xml`;
  - the same through `CheckpointStore.save` / `restore`;
  - the same through the working snapshot (persist, reload the session, save);
  - `stet_edited_threads` round-trips, and `add_comment_reply` reports `thread_edited: true` for an untracked
    edit made before a restore;
  - a dict without the new keys (pre-H7 checkpoint) loads with empty sets.
- `/legacy` card UI tests unchanged and passing.

**Local acceptance (not in the suite):** one workspace session on a copy of a pilot manuscript. Make an untracked
agent edit, make a second edit, restore the checkpoint between the two, save, and check the edit is in the file. Then start a run on Terra that needs a
confirmation, confirm, and check the transcript shows Terra throughout.

## 5. Out of scope

- Any other pre-existing issue from the H5/H6 reports (table-cell spacing, text-box paragraphs, hyperlinks,
  escaping, moves). They stay in the backlog.
- Recovering untracked edits from checkpoints or snapshots written before H7.
- Letting the user change model mid-run, or a model picker on the confirmation card.
- Persisting pending confirmations across server restarts.
- Any change to how tracked edits, resolutions or comments are persisted (already in `to_dict`).

## 6. Risks

- **Snapshot size.** Two small id lists per model; negligible.
- **Key in memory.** The API key already sits in memory for the duration of a run (in the client). Keeping it on
  the session until the next run or close extends that slightly; it is still never written to disk.

## 7. Decisions for the owner (recommendations)

1. **Where confirm gets the model from.** *Recommend:* the server remembers the run's settings in memory (§3.1).
   No frontend change, and it works for any client of the API. *Alternative:* the frontend resends its current
   settings with confirm. Simpler server, but if the user changes the dropdown while the confirmation card is open,
   the run switches model halfway.
2. **Pre-H7 checkpoints and snapshots.** *Recommend:* no migration; note it in the report. The lost information
   isn't in the old files, so there is nothing reliable to migrate from. *Alternative:* on load, mark every
   paragraph whose text differs from the source file as untracked-edited. This guesses, and would also catch
   paragraphs with pending tracked edits.
3. **Include `_stet_edited_threads`.** *Recommend:* yes, it is the same one-line fix in the same two methods and
   keeps reply honesty (H4) correct after a restore. *Alternative:* untracked edits only.
