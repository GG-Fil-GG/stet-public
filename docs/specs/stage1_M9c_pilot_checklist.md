# Stage 1 — M9c Pilot Checklist

**Purpose:** End-to-end manual test of all Stage 1 functionality on a real manuscript, ahead of the M9c closeout (default-route flip, audit update, mark Stage 1 complete).
**Related:** [M9 spec §6](stage1_M9_spec.md) (pilot flow outline) · consolidates the manual-QA sections of M5–M9b.
**How to run:** Launch the desktop app (`python desktop_app.py`) and open `/workspace`, or open `http://127.0.0.1:8000/workspace` in a browser (path text-input fallback for "Open folder"). Use a real docx from `test_data/local/` (and the synthetic `test_data/synthetic/test.docx`).

---

## A. Workspace & files (M5)

- [x] Open a folder — native dialog in the desktop app; path text-input fallback in a plain browser
- [x] File tree renders; nested folders expand/collapse
- [x] Click a `.docx` → opens in the viewer (formatted, read-only)
- [ ] Settings → pick provider/model (+ OpenAI key or Ollama URL/model) → Save

## B. Viewer — read fidelity (M6a)

- [x] Paragraphs are separated (no run-on lines); tables show as distinct rows
- [x] Existing tracked changes show: insertions green, deletions red strike-through
- [x] Anchored comments highlighted in text + listed in the right rail; resolved threads look muted
- [x] Click a comment card → scrolls/flashes its anchor; click a highlighted span → flashes its card

## C. Viewer — manual edit (M6b)

- [ ] Hover a paragraph → **Edit** appears (no Edit on table rows)
- [ ] Edit + Save → block updates, **● unsaved** appears; change shows as word-level tracked change
- [ ] Cancel an edit → block unchanged, no unsaved bump
- [ ] Header **Save** persists to disk → re-open the file confirms it stuck
- [ ] Checkpoint restore undoes a manual edit

## D. Agent chat (M7)

- [ ] Multi-turn: second message sees context from the first
- [ ] Reload history: refresh / re-open the folder → chat bubbles return
- [ ] Chat persists across open/close/switch of documents
- [ ] Details toggle → step trace for current and reloaded turns
- [ ] **Stop** a multi-step run → "Run cancelled" banner; only pre-cancel edits applied
- [ ] **Clear chat** → panel clears and the next turn starts fresh context
- [ ] Step links: `edit_paragraph` step → scrolls/flashes the paragraph; comment tools → thread
- [ ] Status banners seen as appropriate: completed / stopped / max steps / cancelled / awaiting confirmation

## E. Agent tools / reference reading (M3, M8)

- [x] `list_workspace_files`, `read_document`, `read_paragraph`, `find_in_document`, `list_comments`
- [ ] `read_file` across every format: **pdf, xlsx, xls, csv, docx, rtf, pptx, txt, md**
- [ ] Unsupported type (e.g. `.jpeg`) → clear "unsupported file type" error, not a crash
- [ ] `add_comment_reply` adds a reply to a thread
- [ ] Overwrite confirmation: export onto an existing file → **awaiting confirmation** banner → confirm writes / decline doesn't

## F. Unicode protection (M9a)

- [ ] Ask the agent to lightly edit a paragraph containing `≥`/`≤`/`±`/`°` → the symbol survives in the tracked change (not garbled, not a `__UNICODE_*_`_ placeholder)

## G. Config UI (M9b)

- [ ] No folder open → workspace controls greyed with the note; folder open → they populate and are editable
- [ ] Set `tool_error_policy` → **Stop and ask**, trigger a tool error → **stopped** banner
- [ ] Change `checkpoint_policy` / `max_agent_steps` / `max_checkpoints` → respected next run; persists in `.stet/config.json`

## H. Export & Word round-trip (the real payoff)

- [ ] Export the edited document → open in **Word** → agent/manual edits appear as **real Word tracked changes** (Accept/Reject works)
- [ ] Comments survive; special symbols (`≥` etc.) intact
- [ ] `create_document` produces a valid blank docx at a path

---

## Known limitations — do NOT re-report these as bugs

- **Agent edits strip run formatting** (e.g. bold "Methods:") — *resolved by [hardening H1](hardening_H1_report.md): inserted text now inherits formatting; unchanged spans already kept theirs*
- **Images** (`.jpeg`/`.png`) unsupported — Stage 2 backlog
- **Non-docx files** have no in-viewer preview (sidebar only; the agent reads them via tools)
- **Soft line breaks** (`<w:br/>`) aren't preserved by the parser
- **Token retention** during heavy paraphrasing is a strong nudge backed by deterministic guards
  (M9f control-char/dash floor) and measured guidance (M9g), not a hard guarantee for every character
- **Dashes/numbers in rewrites:** the agent may still occasionally drop a dash or alter a number on an
  adversarial paragraph; the deterministic floor keeps the file valid and the `altered_numbers` flag
  surfaces number changes for review (M9f/M9g). Judging whether a number change was warranted is a
  human/pilot call, not a defect

---

## Pilot outcome

- **Date / tester:** 2026-06-10 / project owner (first real-manuscript attempt)
- **Document(s) used:** `test_data/local/stage1_M9c/` — real UTUC manuscript (653 paragraphs, 41 open comment threads) + ~12 reference files (2 papers, 7 RTF data sheets, COI forms). Task: address all comments using the reference materials.
- **Result:** **blocked** — the run made real edits (5 `edit_paragraph`, 3 `add_comment`, 2 `add_comment_reply`, all reported applied), but **none survived to the saved file** (data loss). Slowness during the run had already been triaged into M9c-prep, which was implemented and confirmed working (progress visible, stop responsive, budget UI) — points 1–3 of the M9c-prep manual QA passed.
- **New findings (not in known-limitations) — all diagnosed 2026-06-22:**
  1. **Edit-durability defect (critical / data loss).** Agent (and manual) edits live only in the in-memory `DocumentModel`; `workspace.json` persists the conversation, chat log, and open-document pointer but **not the working model**. Any re-open of the document (file-tree click, folder re-open, browser reload) re-parses the pristine file and silently discards unsaved edits — so "Save" then writes an edit-free document. Confirmed: the saved copy's `word/document.xml` was byte-identical to the pristine original, and the serializer round-trips byte-identical only for an unedited model. Edits were recoverable from the session log but that is not a workflow. → **M9d**.
  2. **Sidebar filename truncation.** Long filenames are clipped by the file-panel edge with no tooltip and no way to widen the panel, so the tester could not tell which document was open (the agent had the *first draft* open while the task named the identical *second draft*). This confusion plausibly triggered the re-open behind finding #1. → **M9d**.
  3. **En/em-dash corruption.** During heavy paraphrasing the model returned control characters where dashes belonged (`2013–2017` stored as `2013␓2017`, i.e. U+2013 → U+0013; another as U+001A). En-dash and em-dash are **not** in the M9a Unicode-protection map, so they travel unprotected. → **M9d**.
- **Deferred (already logged as backlog — not re-reported):** agent edits strip run formatting (Stage 2); deeper agent-run performance beyond M9c-prep (streaming / prompt caching / focused context / parallel tool calls — see M9d §"Out of scope").
- **Decision on default-route flip (`/` → `/workspace`, card UI → `/legacy`):** **HOLD.** Closeout is blocked until the M9d fixes land and a clean re-pilot passes. Flipping the default to a UI that silently loses edits would be a regression.

See [stage1_M9d_spec.md](stage1_M9d_spec.md) for the fixes.

---

## Re-pilot — pre-flight (2026-11-17, headless)

After M9d (durability + tooltips + dash protection), M9e (field-safe serialization + comment-reply linkage
+ numeric-range repair), M9f (dash/control-char floor), and M9g (measured guidance + `altered_numbers`
flag), a **faithful headless re-pilot** was run through the real app routes (open folder → open doc →
`agent/run` → **reopen folder in a fresh session** → save), on a temp copy of the real manuscript
(`260529_AZ WAKKA UTUC_OA_second draft.docx`, 827 paras / 71 comments). Validated with LibreOffice.

| Check | Result |
|-------|--------|
| **Edit durability** (the 2026-06-10 blocker, finding #1) | **PASS** — fresh folder-reopen restored the working snapshot (`Restored unsaved edits … from working snapshot`); all 6 revisions + 3 replies survived the reopen |
| **Opens in Word** (findings via M9e/M9f) | **PASS** — valid OOXML for every part; 9 `w:ins` tracked-change runs in the saved file; LibreOffice converts it rc=0 |
| **Comment replies** (M9e) | **PASS** — 3 "Stet" replies threaded on the addressed threads (4/5/6) |
| **Dashes / numbers** (finding #3; M9f/M9g) | **PASS** — the paragraph that fused ranges in the M9e pre-flight now keeps all 3 ranges, **zero control chars, no fusion**; `altered_numbers` correctly flagged a deliberate `1.0→1.1%` comment-driven correction |
| **Transcript** (M9e/M9g) | **PASS** — `addresses_thread_id` recorded per comment-driven edit; `altered_numbers` surfaced |

**Note for the manual pass:** the reparsed saved model reports `revision_count = 0` because that is an
in-session counter — the tracked changes themselves are present in the file (`w:ins` runs) and render in
LibreOffice; the definitive Accept/Reject check is the Word step below (§H).

**Still the owner's to confirm (what a headless run can't):** opening in **Microsoft Word** (§H), and the
**quality/sensibility** of the edits (e.g. was the `1.0→1.1%` change warranted?). The pre-flight proves the
mechanics; the manual re-pilot below judges the result.

### Re-pilot UI fixes (2026-11-18)

Two usability issues surfaced when the owner started the manual re-pilot; both fixed (frontend only, no
backend change; verified live in-browser):
- **Disabled chat box was not self-explanatory.** The "Ask Stet…" box is disabled until a document is open
  (the agent operates on a document). It now reads **"Open a document to chat with Stet…"** when disabled and
  **"Stet is working…"** during a run, so the gating is obvious. (Root cause of the "can't type" report — no
  document was open.)
- **File tree didn't reflect external disk changes.** There is no filesystem watcher. Added a **↻ Refresh**
  control to the Files panel and a **refresh-on-window-focus**, so files deleted/added on disk show up
  (active-document highlight preserved across refresh).

The deeper preference — not *requiring* an open document, a Cursor/Claude-style `@`-mention file picker — is
logged as a Stage 2 UI objective in `docs/_legacy/future_improvements.md` ("Flexible document selection").

### Re-pilot outcome

- **Date / tester:** 2026-11-18 — project owner (manual UI run `20261118-114016`, gpt-5-mini; task "address
  the comments on the Abstract")
- **Result:** **PASSED** (owner: "a pretty good outcome" vs the previous loop-and-weird-edits run). Saved
  output `260529_AZ WAKKA UTUC_OA_second draft_2.docx` validated: valid OOXML, opens (LibreOffice rc=0);
  47 Stet insertions / 77 deletions; 12 threaded Stet replies; zero control characters; numeric ranges in the
  historically failing paragraph `0921BFF8` intact (no fused digits). Citations 57 → 54 live fields: two
  deliberate, reported removals (`[CITATION_21]`, `[CITATION_24]`) and one live field silently degraded to
  static text — a deterministic parser bug, fixed in [M9h](stage1_M9h_spec.md).
- **Other findings:** chat replies lost line breaks (fixed in M9h); the agent edited outside the requested
  scope (logged as G6 in the [guidance issues log](../guidance_issues_log.md)); "Details" checkbox reported
  inert (needs a repro); edits appear only at run end (existing backlog item "Live Viewer Refresh").
- **Default-route flip decision:** GO, after M9h lands. *Done 2026-11-18 ([M9c spec](stage1_M9c_spec.md));
  owner confirmed switching between the workspace and the card UI works.*

### Closeout coverage (2026-11-18)

The re-pilot exercised the agent-editing path end to end. The checklist sections it did not re-run were
already verified in their own milestone's owner QA; boxes above are left as originally ticked rather than
back-filled. Evidence per section:

| Section | Evidence |
|---------|----------|
| A. Workspace & files | Re-pilot (desktop app, native folder picker, file tree, open docx); settings used to set provider/model and `max_agent_steps` |
| B. Viewer — read fidelity | Re-pilot + [M6a](stage1_M6a_report.md) owner QA |
| C. Viewer — manual edit / checkpoint restore | [M6b](stage1_M6b_report.md) owner QA; automated route tests (PATCH paragraph, checkpoint restore) |
| D. Agent chat | Re-pilot (multi-turn "why" follow-up used context from the first turn) + [M7](stage1_M7_report.md) owner QA (items 1–7). Details toggle: owner reports it inert — open, needs a repro |
| E. Agent tools / reference reading | Re-pilot (reads, `find_in_document`, `add_comment_reply` ×12) + [M8](stage1_M8_report.md) owner QA (RTF/PPTX readers on real files) + per-format reader tests |
| F. Unicode protection | [M9a](stage1_M9a_report.md) owner QA (§7); re-pilot output keeps all `≥` and leaks no `__UNICODE_*__` token |
| G. Config UI | [M9b](stage1_M9b_report.md) browser-verified + automated; re-pilot ran with `max_agent_steps=100` set via the UI (persisted + respected). The "Stop and ask → stopped banner" path was not exercised by hand (automated only) |
| H. Export & Word | Re-pilot output opens (valid OOXML, LibreOffice rc=0); owner opened re-pilot outputs in Word during the session |

**Verdict:** Stage 1 acceptance met; residual items carried forward in the [M9c report §5](stage1_M9c_report.md).

