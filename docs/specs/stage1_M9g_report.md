# Stage 1 — M9g Report: Guidance eval harness + Campaign 1

**Status:** Complete
**Spec:** [stage1_M9g_spec.md](stage1_M9g_spec.md) (approved 2026-11-17)
**Origin:** first guidance campaign per the [M9f](stage1_M9f_spec.md) methodology
**Date:** 2026-11-17

---

## 1. What was built

The reusable, opt-in eval harness and the first measured guidance campaign, plus the deterministic
numeric-fidelity flag — exactly the approved scope.

### 1.1 Eval harness (`tests/eval/`, opt-in)

- **Rewrite-style** (like the M9e dash A/B): each case sends a paragraph + a "make it concise" instruction
  through the real OpenAI chat API, applying the same `protect`/`restore` boundary the agent edit path uses,
  and scores the returned text. This isolates the guidance's effect on rewrite behaviour cheaply and with
  low variance (the G1/G3/G5 mistakes are rewrite-level).
- `tests/eval/metrics.py` — pure predicates: `ranges_preserved` (dash-family range kept with a dash, not
  fused/spaced/hyphenated), `numbers_preserved` (reuses `tools._altered_numbers`), `citations_preserved`.
  Unit-tested offline with canned outputs.
- `tests/eval/cases.py` — four synthetic, committable adversarial cases (ranges / numbers / citations /
  mixed).
- `tests/eval/runner.py` — `run_eval(prompt, model, n, cases)`; hits the network, **opt-in only**
  (`RUN_EVAL=1` for the smoke test; the campaign runs it from a script). Not in the default suite.

### 1.2 Deterministic numeric-fidelity flag (G3)

`edit_paragraph` now surfaces `altered_numbers` (`src/agent/tools.py` `_altered_numbers`): numeric tokens
present in the original but changed, dropped, or fused in the revision — computed **after** the dash repair
so a repaired range isn't flagged, and bounded by digit/decimal lookarounds so a grammatical trailing comma
or a reworded `%` is not a false positive. Visibility only (no block, per owner steer); also appended to the
`loop.py` per-step log like `removed_citations`.

### 1.3 Campaign 1 — guidance change (measured, adopted)

One consolidated bullet added to `AGENT_SYSTEM_PROMPT`: reproduce every number/year/percentage **exactly**
(never change/round/drop/fuse/invent a digit), keep the dash in a numeric range, and do not add a
quantitative claim the source doesn't state. (Citations were already covered by the existing bullet.)

## 2. Results (gpt-5-mini, N = 10 per case)

Preservation rate — fraction of rewrites that kept the invariant. Higher is better.

| case | metric | baseline | candidate |
|------|--------|----------|-----------|
| ranges | dash | 70% | 70% |
| numbers | numeric | 50% | **80%** |
| citations | numeric / citation | 30% / 30% | **60% / 60%** |
| mixed | dash / numeric / citation | 80% / 80% / 80% | **100% / 100% / 100%** |
| **overall** | **dash** | **88%** | **92%** |
| **overall** | **numeric fidelity** | **57%** | **78%** |
| **overall** | **citation preservation** | **78%** | **90%** |

**Every metric improved, none regressed** → the guidance change meets the acceptance bar and was adopted.
The biggest gains are numeric fidelity (+21) and citation preservation (+12) — the two highest-severity
classes (G3, G5). Dash preservation rose modestly (+4); the dedicated `ranges` case was flat at 70%, so dash
robustness still leans on the deterministic M9e/M9f floor (repair + boundary guard), which is the intended
division of labour.

**Caveats (honest reading):** N = 10/case is indicative, not precise — treat these as directional. The
metrics are mechanical; G4 ("unsupported quantitative claim") is addressed by the same bullet but is **not**
in the metric suite (not reliably auto-measurable) and remains human/pilot-verified. The committed prompt
uses a colon where the measured candidate used an em dash (the no-leak rule forbids a literal protected char
in the prompt); the instructions are otherwise identical.

## 3. Files

**Added:** `tests/eval/{__init__,metrics,cases,runner}.py`; `tests/test_guidance_eval.py`;
`docs/specs/stage1_M9g_report.md`.
**Modified:** `src/agent/tools.py` (`_altered_numbers` + `altered_numbers` result field); `src/agent/loop.py`
(log); `src/agent/prompts.py` (guidance bullet); `docs/guidance_issues_log.md`, decision log, glossary, plan,
spec status.

## 4. Tests

Full suite: **860 passed, 2 skipped, 0 warnings.** The 2 skips are opt-in live tests (Ollama; the `RUN_EVAL`
harness smoke). New: `tests/test_guidance_eval.py` — `altered_numbers` flag (changed/dropped/fused flagged;
faithful rephrase, trailing comma, reworded `%` not flagged; `edit_paragraph` integration) and the offline
metric functions; plus the opt-in harness smoke. Card UI untouched.

## 5. Guidance log updates

`docs/guidance_issues_log.md`: G1/G3/G5 recorded as **campaign-1** with the before/after rates; G3 also has a
shipped deterministic guard (`altered_numbers`). G4 stays **open** (guidance applied; verify in the pilot).

## 6. Next

Resume **M9c — Pilot + closeout**: re-run the pilot on the real manuscript (now with the dash/control-char
floor, the field-safe safety net, comment-reply linkage, and the adopted guidance), confirm it opens and
reads well, then the default-route flip, docs audit, and Stage 1 closeout. Future guidance campaigns reuse
this harness and run on the same cadence (before each pilot / ~8 open log entries).
