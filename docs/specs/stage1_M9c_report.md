# Stage 1 — M9c Report: Default-route flip + Stage 1 closeout

**Status:** Complete — route flip (§1–4) and Stage 1 closeout (§5). **Stage 1 is complete (2026-11-18).**
**Spec:** [stage1_M9c_spec.md](stage1_M9c_spec.md) (approved 2026-11-18 — all four §6 recommendations)
**Pilot:** re-pilot passed 2026-11-18 ([checklist](stage1_M9c_pilot_checklist.md)); fixes in [M9h](stage1_M9h_report.md)
**Date:** 2026-11-18

---

## 1. What changed

| File | Change |
|------|--------|
| `main.py` | `GET /` → `RedirectResponse("/workspace", 307)`; new `GET /legacy` renders the card UI (`index.html`, unchanged body) |
| `templates/base.html`, `templates/partials/thread_list.html` | The three card-UI `window.location.href = '/'` (close document ×2, delete all sessions) → `'/legacy'`; card UI header gains a small "Workspace" link |
| `templates/workspace.html` | Header gains a low-emphasis "Legacy UI" link to `/legacy` (reachable in the desktop app, which has no URL bar) |
| `desktop_app.py` | Still loads `/workspace` directly (no redirect hop); stale comment updated |
| `README.md` | Default URL opens the workspace; card UI at `/legacy` |
| `.cursor/rules/stage1-quality.mdc`, `.cursor/rules/stage1-architecture.mdc` | Card-UI regression baseline now described at `/legacy` (the architecture rule had the same stale `/` reference as the quality rule, so both were updated) |

Card UI API routes (`/upload`, `/thread/…`, `/export/…`, `/sessions/…`, …) are unchanged at the root.

## 2. Tests

`tests/test_workspace_page.py`: `test_card_ui_still_default_at_root` replaced by
- `test_root_redirects_to_workspace` — `/` → 307 `Location: /workspace`; following it serves the workspace;
- `test_card_ui_served_at_legacy` — `/legacy` → 200 with the `hx-post="/upload"` form;
- `test_ui_cross_links` — workspace links to `/legacy`, card UI links to `/workspace`;
- `test_card_ui_navigation_stays_in_legacy` — no card-UI template navigates to `/`.

`test_routes.py` / `test_integration.py` pass unchanged (they never requested `/`).

**Full suite:** `.venv/bin/python -m pytest tests/` → **871 passed, 2 skipped, 0 warnings.** The 2 skips are
the pre-existing opt-in live tests (Ollama, `RUN_EVAL`).

**Live smoke (restarted local server):** `/` → 307 → `/workspace`; `/legacy` → 200; workspace page carries
the "Legacy UI" link.

## 3. Still for the owner (manual)

Launch the desktop app → workspace opens; click "Legacy UI" → card UI (upload, generate, close returns to
`/legacy`); "Workspace" link returns.

## 4. Noted, not fixed (out of scope)

- `README.md` linked to `LAUNCH_GUIDE.md`, which does not exist — *resolved 2026-11-18 (owner request): README
  Quick Start now documents desktop / browser / packaged launch directly.*
- `docs/PILOT_TESTING_GUIDE.md` documents the card-UI workflow — *resolved 2026-11-18 (owner): it was written for
  an external demo of the card UI; renamed to `docs/CARD_UI_EXTERNAL_DEMO_GUIDE.md`, content unchanged.*

## 5. Stage 1 closeout (2026-11-18)

Docs-only; no code change. Owner confirmed the route flip in the desktop app (workspace ↔ card UI both work).

| Closeout item ([M9 spec §6](stage1_M9_spec.md), plan M9 tasks) | Done |
|---|---|
| Pilot coverage recorded | [Checklist — Closeout coverage](stage1_M9c_pilot_checklist.md): evidence per section A–H (re-pilot + per-milestone owner QA + automated tests); boxes not back-filled |
| Audit doc | [`pre_transition_audit.md`](../pre_transition_audit.md): all four Tier 2 items marked addressed with pointers; Tier 3 "Dependencies not pinned" carries the Stage 1 note-only decision |
| Dependency pinning note | Note-only (decision Q4): pin / lockfile when CI or distribution is set up, and before handing anyone a new packaged build |
| Glossary | Added `GET /`, `GET /legacy`, `POST …/document/revert`, and `find_run_start` (M9h) |
| Status | Stage 1 marked complete in the [implementation plan](../stage1_implementation_plan.md), [roadmap](../agentic_stet_roadmap.md), and [M9 spec §10](stage1_M9_spec.md); decision log entry |

**Final suite:** 871 passed, 2 skipped (opt-in live tests: Ollama, `RUN_EVAL`), 0 warnings.

### Carried forward (not Stage 1 blockers)

Open items surfaced during M9c–M9h, for the owner to triage into Stage 2 / follow-up specs:

- **UI:** "Details" checkbox reported inert (needs a repro on a tool-calling run); edits appear only at run end
  ([backlog: Live Viewer Refresh](../_legacy/future_improvements.md)); agent replies show raw markdown
  (`**bold**`, `- ` bullets) — no markdown rendering; flexible document selection / `@`-mentions (backlog).
- **Guidance track:** G4 (unsupported claims — guidance applied, keep watching) and G6 (ignores user-specified
  scope) open in the [guidance issues log](../guidance_issues_log.md); next campaign at the earlier of the next
  pilot or ~8 open entries.
- **Safety-net visibility:** citation fields degraded to static text are only logged server-side, not surfaced in
  the edit result / UI. `altered_numbers` false positive on a removed placeholder's digits (`[CITATION_24]` → `24`).
- **Deferred by decision:** desktop "save anywhere" dialog (M9 Q3); dependency pinning (Q4); removing the card
  UI + upload/`sessions` machinery once `/legacy` is retired; packaged build refresh (`dist/` is from Feb 2026).
- **Manual path not exercised by hand:** `tool_error_policy = stop_and_ask` → stopped banner (covered by
  automated tests).
- **Known limitations** (see [checklist](stage1_M9c_pilot_checklist.md)): images unsupported; soft line breaks
  not preserved. (Agent edits stripping run formatting — resolved by [hardening H1](hardening_H1_report.md).)
