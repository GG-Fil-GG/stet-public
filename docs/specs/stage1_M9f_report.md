# Stage 1 — M9f Report: Robust dash/control-char handling + guidance log

**Status:** Complete (Track A shipped; Track B mechanism stood up — live confirmation pending, see §6)
**Spec:** [stage1_M9f_spec.md](stage1_M9f_spec.md) (approved 2026-11-17)
**Origin:** M9e manual-QA (2026-11-17) — see [M9e report §6a](stage1_M9e_report.md)
**Date:** 2026-11-17

---

## 1. What was built

Two decoupled tracks, exactly as approved: a deterministic safety floor (built now) and the mechanism +
cadence for batched guidance work (set up now, executed later).

### 1.1 Track A — deterministic dash/control-char floor

**A1. Protection map extended** (`src/agent/unicode_protection.py`). The agent map now protects the rest of
the dash family on top of the M9d set: **figure dash U+2012**, hyphen U+2010, horizontal bar U+2015, minus
sign U+2212 (tokens `__UNICODE_FIGDASH__` / `HYPHEN` / `HBAR` / `MINUS`). This closes the exact M9e gap: the
manuscript's figure dash was unprotected, so the model corrupted it. `M9F_AGENT_ADDITIONS` + the union
`AGENT_ONLY_ADDITIONS` are exported; the parity test asserts the agent map is the card-UI map plus exactly
those agent-only additions. Card-UI map (`src/llm_transport.py`) untouched.

**A2/A3. One shared control-char handler, applied at both boundaries**
(`src/document_model/serializer_common.py`):
- `CONTROL_TO_DASH` maps a C0 control char whose value equals a dash's low byte back to that dash
  (`0x10→U+2010 … 0x15→U+2015`; `0x12` resolves to figure dash — it collides with minus U+2212, dash wins).
- `scrub_control_chars(text)` keeps tab/newline/CR, maps dash-low-byte controls back, and replaces every
  other control char or lone surrogate with a **space — never an empty string**, so stripping a stray
  control char can no longer fuse neighbouring words or digits.
- **A3 (boundary guard):** `unicode_protection.restore()` now runs `scrub_control_chars` after token
  restoration, so a control char the model emits is recovered/spaced before it ever reaches the DOM.
- **A2 (serialize):** `_sanitize_for_xml` delegates to `scrub_control_chars` (was: silently drop control
  chars). Last-line defence for any control char that bypasses the boundary (e.g. non-agent paths).

**A4.** The M9e generalized numeric-range repair is retained as the backstop for whitespace/hyphen/fused
separators in en-dash ranges.

**Net:** a dash corrupted to a control char is recovered to a dash at the boundary (preserving the original
family where the low byte is unambiguous); anything else illegal becomes a space; the document is always
valid and digits/words never fuse.

### 1.2 Track B — guidance issues log + campaign cadence (mechanism only)

`docs/guidance_issues_log.md` was created and **seeded with the five M9e-QA findings** (G1 dropped en dash,
G2 control-char dash, G3 garbled digit, G4 unsupported claim, G5 citation-number-instead-of-placeholder).
It documents the **intake rule** (deterministic bug = fix now; probabilistic = log; safety-adjacent = log +
pull into a guard) and the **campaign cadence** (earlier of before-each-pilot or ~8 open entries). G2 is
already **resolved** by the Track A guard; the rest are `open` for the first campaign.

**No `AGENT_SYSTEM_PROMPT` change and no eval harness shipped in M9f** — those are the first campaign's job,
so feature milestones are never taxed by an eval cycle (owner decision 2026-11-17).

## 2. Files

**Modified**
- `src/agent/unicode_protection.py` — dash-family additions; `M9F_AGENT_ADDITIONS`/`AGENT_ONLY_ADDITIONS`;
  `restore()` runs the boundary control-char guard.
- `src/document_model/serializer_common.py` — `CONTROL_TO_DASH`, `scrub_control_chars`; `_sanitize_for_xml`
  substitutes (space / dash remap) instead of dropping.
- `tests/test_agent_unicode.py` — parity test uses `AGENT_ONLY_ADDITIONS`.
- `tests/test_support.py` — `DASH_FAMILY_DOCX`.
- `docs/` — spec status, decision log, glossary, implementation plan.

**Added**
- `test_data/synthetic/dash_family.docx` — U+2012 range + citation; U+2013 range.
- `tests/test_dash_control_robustness.py` — 27 Track A tests.
- `docs/guidance_issues_log.md` — the Track B log + cadence.
- `docs/specs/stage1_M9f_report.md` (this file).

## 3. Tests

Full suite: **844 passed, 1 skipped, 0 warnings** (27 new in `test_dash_control_robustness.py`). The skip is
the opt-in live-Ollama test. The 4 live-OpenAI tests pass (fresh key).

| Group | Asserts |
|-------|---------|
| `TestScrubControlChars` | Dash low-byte → dash; other control → space (never empty); keeps tab/nl/cr; surrogate → space; normal Unicode intact |
| `TestSanitizeForXml` | Figure dash recovered from U+0012; illegal control spaced not dropped; valid text unchanged |
| `TestProtectionMap` | Each M9f dash round-trips protect/restore; U+2010/2012/2015/2212 present; `AGENT_ONLY_ADDITIONS` = M9d ∪ M9f |
| `TestBoundaryGuard` | `restore()` maps a control char to its dash / spaces others / still restores tokens; `restore_arguments` scrubs nested string values |
| `TestFixtureRoundTrip` | Native U+2012/U+2013 survive plain round-trip; a prose control char serializes to a space (no fuse, none in file); a figure-dash range dropped as U+0012 is recovered to U+2012 on export, digits not fused |

Card UI at `/` and its tests untouched.

## 4. Deviations from spec / notes

- **One shared helper** (`scrub_control_chars`) serves both A2 and A3, so the boundary guard and the
  serializer sanitizer can never diverge. `unicode_protection` imports it from `document_model.serializer_common`
  (agent → document_model is an existing, allowed direction; the reverse is not introduced).
- **`0x12` collision** (figure dash U+2012 vs minus U+2212): the dash wins, since corrupted ranges are the
  common case. Recorded in code + the decision log.
- **Numeric-range repair not extended to U+2012.** Figure-dash recovery is handled by the boundary guard /
  sanitizer remap (which preserves the *original* dash family), rather than normalizing to an en dash.

## 5. Decisions logged

See `docs/stage1_decision_log.md` (2026-11-17): dash family protected (U+2010/2012/2015/2212); sanitizer
substitutes space + remaps dash low-bytes (0x12→figure dash); boundary guard in `restore()`; guidance work
moved to a logged, batched-campaign track with the before-pilot/~8-entries cadence.

## 6. Manual QA / live confirmation (optional, before the M9c pilot)

The deterministic tests prove the mechanism; a single live run on the real manuscript would confirm the
boundary guard fires end-to-end (model emits a control-char dash → recovered before the DOM). This can be
folded into the **first guidance campaign** (which precedes the M9c pilot) rather than spent as a separate
run now.

## 7. Next

**First guidance campaign** (precedes the M9c pilot): build the opt-in eval harness, baseline G1/G3/G4/G5,
apply batched prompt guidance, re-measure. Then resume **M9c — Pilot + closeout**.
