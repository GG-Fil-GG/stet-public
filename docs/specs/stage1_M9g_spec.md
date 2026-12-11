# Stage 1 — M9g Spec: Guidance eval harness + Campaign 1

**Status:** Implemented 2026-11-17 — see [report](stage1_M9g_report.md) (approved 2026-11-17: gpt-5-mini N=10, `tests/eval/`, build the flag now flag-only, synthetic-only committed set, one consolidated guidance edit)
**Plan reference:** the first guidance campaign; runs before [M9c — Pilot + closeout](../stage1_implementation_plan.md#status)
**Depends on:** M1–M9f
**Origin:** the guidance-campaign methodology established in [M9f](stage1_M9f_spec.md); issues seeded in [`docs/guidance_issues_log.md`](../guidance_issues_log.md)

---

## 1. Goal

Build the **reusable, opt-in eval harness** the campaign methodology needs, and run **Campaign 1** against
the guidance issues seeded from the M9e QA. This is where prompt guidance is finally *tuned with
measurement* — the piece M9f deliberately deferred so feature milestones weren't taxed.

Two deliverables:
- **A harness** (built once, reused by every future campaign): given a prompt version + model + N, it runs a
  set of adversarial rewrite cases and reports mechanical metrics.
- **Campaign 1**: baseline the current prompt, apply batched guidance changes targeting the open log
  entries, re-measure, keep only what improves without regressing, and record the numbers.

**Guiding principle (unchanged):** guards guarantee; guidance reduces frequency. Guidance changes here sit
on top of the M9e/M9f deterministic floor, never replacing it.

## 2. Targets (from the guidance issues log)

| id | mistake class | measurable mechanically? | Campaign-1 approach |
|----|---------------|--------------------------|---------------------|
| G1 | drops en dash in a numeric range | **yes** (dash-preservation %) | guidance + already-shipped backstop |
| G3 | garbles a digit in a number | **yes** (numeric-fidelity %) | guidance **+ a deterministic numeric-fidelity flag** (safety-adjacent) |
| G5 | writes a citation's number instead of the `[CITATION_n]` placeholder | **yes** (citation-preservation %) | guidance + already-shipped safety net |
| G4 | adds an unsupported quantitative claim | **no** (not reliably auto-measurable) | guidance only; verified by human spot-check / the pilot, not a metric |

G2 (control-char dash) is already resolved by the M9f guard — not a Campaign-1 target.

## 3. Scope

### 3.1 The eval harness (`tests/eval/`, opt-in)

- **Style: paragraph-rewrite, not full agent loop.** Like the M9e dash A/B, each case sends a paragraph +
  a rewrite instruction through the real LLM client (`AgentLLMClient`, with the protect/restore boundary) and
  measures the returned text. This isolates the *guidance's effect on rewrite behaviour* cheaply and with
  far less variance than a full tool-orchestration run (the G1/G3/G5 mistakes are rewrite-level).
- **Env-gated** (e.g. `RUN_EVAL=1`, like the live-OpenAI/Ollama tests) so default CI cost is unchanged. It
  hits the real API; it is not part of the default suite.
- **Inputs:** prompt text/version, model, N (runs per case), the case set.
- **Each case:** source paragraph text (with ranges / numbers / citations) + instruction + the invariants to
  check (expected ranges, numeric tokens, `[CITATION_n]` placeholders).
- **Metrics** (per case, aggregated over N): `dash_preservation`, `numeric_fidelity` (no source numeric token
  changed or dropped), `citation_preservation` (all placeholders present). Reports a dict + a short table;
  records prompt version, model, N, date.

### 3.2 The adversarial case set

- **Synthetic, committable** cases covering G1 (year/number ranges with en + figure dash), G3 (sentences
  dense with numbers/percentages), G5 (multi-citation sentences). Built so the invariants are unambiguous.
- Optionally a few **local-only real paragraphs** (gitignored under `test_data/local/`), used only when
  present — never committed (privacy).

### 3.3 Campaign 1 execution

1. **Baseline** the current `AGENT_SYSTEM_PROMPT` on the case set (N runs) → record metrics.
2. **Guidance changes** (batched, curated — not endless appends): a short, explicit instruction to
   reproduce every number/year **exactly** (never alter a digit), keep en dashes in ranges, and keep
   `[CITATION_n]` placeholders verbatim. One consolidated edit, not one bullet per issue.
3. **Re-measure** the full metric suite (catch cross-regression).
4. **Keep** only if the targeted metrics improve without regressing the others; else revert and log why.
5. **Record** before/after in this report + a decision-log entry; update the log entries' status.

### 3.4 Deterministic numeric-fidelity flag (G3, safety-adjacent)

Add a deterministic visibility flag to `edit_paragraph` (mirroring `removed_citations`): if the revision
**changed or dropped a numeric token** present in the original (bounded, like the dash repair, to avoid
false positives on legitimate rephrases), surface it as `altered_numbers` in the result/transcript. **Flag
only — no block** (owner steer). This gives G3 a guard regardless of how well guidance does.

## 4. Files (anticipated)

| File | Change |
|------|--------|
| `tests/eval/` | New opt-in harness (runner + metrics + case set); `RUN_EVAL` gate |
| `test_data/synthetic/` | Adversarial rewrite cases (ranges / numbers / citations) |
| `src/agent/prompts.py` | Campaign-1 guidance change (measured) |
| `src/agent/tools.py` | `edit_paragraph` `altered_numbers` flag (§3.4) + unit test |
| `src/agent/loop.py` | Surface `altered_numbers` in the per-step log (like `removed_citations`) |
| `tests/` | Numeric-fidelity flag unit tests; a harness smoke test (opt-in) |
| `docs/guidance_issues_log.md` | Update G1/G3/G5 status + record Campaign 1 |
| `docs/specs/stage1_M9g_report.md` | Campaign-1 results |

Card UI untouched.

## 5. Out of scope

- An LLM-judge quality grader (G4 stays human/pilot-verified).
- Full agent-loop evaluation (rewrite-style harness is enough for G1/G3/G5).
- The M9c pilot itself and the route flip — they follow Campaign 1.
- Blocking on numeric changes — the flag is visibility only.

## 6. Tests

| Test | Asserts |
|------|---------|
| `altered_numbers` flag | Changing/dropping a source numeric token is reported; a faithful edit reports nothing; a legitimate rephrase that keeps the numbers is not flagged |
| Harness metrics (offline) | Given canned model outputs, the metric functions compute the expected dash/numeric/citation scores (no API) |
| Harness smoke (opt-in) | Under `RUN_EVAL=1`, the harness runs 1 case × small N and emits the metric dict |

Default suite stays green, 0 warnings; the live harness is opt-in. Card UI and its tests untouched.

## 7. Decisions & open questions (for approval)

1. **Harness model + N.** Recommend `gpt-5-mini`, **N = 10** per case for routine (cheap, matches the dash
   A/B's signal), larger only when a result is close.
2. **Harness location.** Recommend `tests/eval/` (gated), to sit with the other opt-in live tests.
3. **Numeric-fidelity flag (§3.4).** Build it this campaign as a **flag only** (recommended), or defer?
4. **Case set.** Synthetic-only for the committed set (recommended), with optional local real paragraphs
   when present?
5. **Guidance edit size.** One consolidated numbers/dashes/citations instruction (recommended) vs separate
   bullets per issue.

## 8. Acceptance

- The harness runs reproducibly (opt-in) and reports the three metrics for ≥2 prompt versions on the case set.
- Campaign 1's guidance change shows a **measured improvement** on at least one target metric (G1/G3/G5)
  with **no regression** on the others, recorded with prompt version + model + N; or, if no change helps, that
  negative result is recorded and the deterministic flag (G3) still ships.
- `altered_numbers` flag works deterministically with tests.
- Full suite green, 0 warnings; the log is updated.
