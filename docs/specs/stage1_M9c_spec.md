# Stage 1 — M9c Spec: Default-route flip

**Status:** Implemented 2026-11-18 — see [report](stage1_M9c_report.md) (approved 2026-11-18: all four §6 recommendations)
**Plan reference:** [M9c — Pilot + closeout](../stage1_implementation_plan.md#status); [Resolved decisions §5 — Default route after Stage 1](../stage1_implementation_plan.md#5-default-route-after-stage-1); [M9 umbrella spec, decision Q2](stage1_M9_spec.md)
**Depends on:** M1–M9h; the M9c re-pilot **passed** 2026-11-18 ([checklist](stage1_M9c_pilot_checklist.md)) — this is the "explicit go-ahead after pilot sign-off" the flip was gated on.

---

## 1. Goal

Make the agentic workspace the app's default experience. Today `/` serves the legacy card UI and the
workspace lives at `/workspace`. After this milestone:

- `/` **redirects** to `/workspace`;
- the card UI is served at **`/legacy`**, kept as a fallback until a later cleanup removes it.

The Stage 1 closeout (audit/status update, dependency-pinning note, marking Stage 1 complete) follows as a
separate docs-only step once this lands.

## 2. Current state (verified 2026-11-18)

| Item | Today |
|------|-------|
| `GET /` (`main.py` `index`) | Renders `index.html` (card UI upload page) |
| `GET /workspace` (`main.py` `workspace_page`) | Renders `workspace.html` |
| Card UI API routes (`/upload`, `/thread/…`, `/accept/…`, `/export/…`, `/sessions/…`, …) | Root-level, independent of the page path — **unaffected** by the flip |
| Card UI "go home" navigation | Three hard-coded `window.location.href = '/'` (close document ×2 in `templates/partials/thread_list.html`; delete-all-sessions in `templates/base.html`). After the flip these would bounce the user into the workspace |
| Desktop app (`desktop_app.py`) | Already loads `/workspace` directly (M9c pre-flight change); comment says the card UI "stays at `/` until the M9c default-route flip" |
| Tests on `/` | Only `tests/test_workspace_page.py::test_card_ui_still_default_at_root`. **`test_routes.py` / `test_integration.py` never request `/`** (they hit the API routes), so — contrary to the M9 spec's expectation — they need no repointing |
| Docs pointing at `/` | `README.md` ("open http://localhost:8000"); `.cursor/rules/stage1-quality.mdc` ("legacy card UI at `/`") |
| Cross-links between the two UIs | None. In the desktop app (no URL bar) the card UI would be **unreachable** after the flip without a link |

## 3. Scope

1. **Routes (`main.py`):**
   - `GET /` → `RedirectResponse("/workspace", status_code=307)`.
   - New `GET /legacy` → renders `index.html` exactly as `/` does today (same handler body).
2. **Card UI navigation:** the three `window.location.href = '/'` become `'/legacy'`, so closing a document or
   clearing sessions in the card UI stays in the card UI.
3. **Cross-links (so the fallback is reachable in the desktop app):**
   - Workspace header: a small, low-emphasis "Legacy UI" link to `/legacy`.
   - Card UI header (`base.html`): a small "Workspace" link to `/workspace`.
4. **Desktop app:** keep loading `/workspace` directly (no redirect hop); update the stale comment.
5. **Docs:** `README.md` (default URL opens the workspace; card UI at `/legacy`); `.cursor/rules/stage1-quality.mdc`
   (legacy card UI baseline now at `/legacy`); implementation plan status; decision log entry; M9c report.

## 4. Tests

| Area | Test |
|------|------|
| Redirect | `GET /` (no follow) → **307**, `Location: /workspace`; following it serves the workspace page |
| Legacy page | `GET /legacy` → 200, card UI upload page (e.g. the `hx-post="/upload"` form) |
| Card UI navigation | Rendered card-UI templates contain no `location.href = '/'`; they target `/legacy` |
| Cross-links | Workspace page links to `/legacy`; card UI page links to `/workspace` |
| Regression | `test_card_ui_still_default_at_root` replaced by the above; `test_routes.py` / `test_integration.py` pass unchanged |

Full suite green, 0 warnings. Manual: launch the desktop app → workspace opens; "Legacy UI" → card UI works
(upload, generate, close returns to `/legacy`); "Workspace" link returns.

## 5. Out of scope

- **Removing the card UI** or its upload/`sessions` machinery — later cleanup (plan: "Remove upload flow and
  `sessions` dict once `/legacy` is removed").
- **Moving card UI API routes** under a `/legacy/…` prefix — they stay at the root; only the page moves.
- **Serving the workspace directly at `/`** (instead of redirecting) — the redirect keeps one canonical
  workspace URL; can revisit when `/legacy` is removed.
- **Stage 1 closeout** (audit/status update, dependency-pinning note, mark Stage 1 complete) — next step.
- `PILOT_TESTING_GUIDE.md` rewrite (it documents the card UI workflow) — part of a later docs refresh.
- Backlog items from the re-pilot (Details checkbox repro, live viewer refresh, markdown rendering, G6).

## 6. Decisions for the owner (recommendations)

1. **Redirect status — 307 (temporary).** Not cached permanently by browsers, so `/` can later serve the
   workspace directly (or change again) without stale redirects. *Alternative:* 308/301 permanent.
2. **Cross-links — yes, both directions, low-emphasis.** Without them the fallback is unreachable in the
   desktop app. *Alternative:* no links (fallback only via typed URL in a browser).
3. **Desktop app target — keep `/workspace`.** Avoids a redirect hop at launch; same result. *Alternative:*
   load `/` and rely on the redirect.
4. **Update the always-applied Stage 1 rule** (`stage1-quality.mdc`) to say the card UI baseline lives at
   `/legacy`, so future sessions aren't misled.
