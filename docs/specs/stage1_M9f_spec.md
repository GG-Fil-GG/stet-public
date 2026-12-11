# Stage 1 — M9f Spec: Robust dash/control-char handling + eval-driven guidance

**Status:** Implemented 2026-11-17 — see [report](stage1_M9f_report.md) (approved 2026-11-17: sanitizer space+remap, cadence = before-each-pilot or ~8 open entries, dash family U+2010/2012/2015/2212)
**Plan reference:** inserted before [M9c — Pilot + closeout](../stage1_implementation_plan.md#status); M9c closeout resumes after M9f
**Depends on:** M1–M9e
**Origin:** M9e manual-QA (2026-11-17) — see [M9e report §6a](stage1_M9e_report.md)

---

## 1. Goal

M9e's manual QA (two live passes on the real UTUC manuscript, validated with LibreOffice) passed #1 (opens),
#3 (replies) and #4 (transcript), and generalized the numeric-range dash repair. But it exposed a **deeper
dash/control-character problem** that the repair alone cannot own, plus an **edit-quality** risk (the model
garbled a year and, in one run, added an unsupported claim).

M9f makes dash/number handling *robust on adversarial real manuscripts* **now**, and sets up a **low-overhead
way to accumulate guidance-addressable issues** so they get fixed deliberately — in **batched campaigns** —
without taxing every milestone. Two tracks, deliberately decoupled:

- **Track A — deterministic safety floor (implement now).** Protection map, sanitizer, boundary guard.
  Guarantees: a dash can never silently fuse text; a corrupt high char can never reach the document as a
  stray control char.
- **Track B — guidance issues log + campaign cadence (set up now, execute later).** Instead of evaluating a
  prompt change inline on every milestone (which would bog down progress — owner decision 2026-11-17), we
  **record** probabilistic model mistakes into a central log as we find them, and **circle back in batched
  "guidance campaigns"** on a fixed cadence. The eval harness and the actual prompt tuning live in the
  campaign, not here.

**Guiding principle (from the M9e QA discussion):** *guards guarantee; guidance reduces frequency.* Never
let a prompt change replace a deterministic backstop for a correctness invariant — and conversely, a
**safety-adjacent** model mistake may be pulled forward into a Track-A-style guard rather than waiting for a
campaign.

## 2. Findings being addressed (from M9e QA, recorded)

Diagnosed from two live runs (`.stet/runs/*.jsonl`) + LibreOffice validation on `second draft.docx`.

| # | Finding | Root cause (confirmed) | Track |
|---|---------|------------------------|-------|
| 1 | Year ranges fused (`2022–2024` → `20222024`) in the *accepted* text | Model emitted the dash as a **control char U+0012**; `_sanitize_for_xml` strips it with **no replacement**, fusing the digits. The numeric-range repair now catches control-char separators for single edits but not when a prior edit already corrupted the paragraph | A |
| 2 | **Figure dash U+2012 unprotected** | The Unicode protection map (`src/agent/unicode_protection.py`) covers U+2011/2013/2014/2026 but **not U+2012** (figure dash) or other range/space chars. Unprotected high chars get corrupted by the model to their low byte (`0x2012`→`0x12`) | A |
| 3 | Sanitizer silently deletes control chars | `_sanitize_for_xml` removes XML-illegal control chars with empty string, fusing neighbours. Substituting a space (or remapping a known dash low-byte) would preserve word/number boundaries | A |
| 4 | Double-edit compounding | The agent edited one paragraph twice; the second edit's "original" was already corrupted, so an original-anchored repair had nothing clean to anchor to | A (mitigated by 1–3) |
| 5 | Model garbled a digit (`2024`→`1024`); added an unsupported quantitative claim | Inherent LLM risk on number/claim-bearing prose with no guidance; no prompt eliminates it, but guidance + a check reduces it | B |

## 3. Scope

### 3.1 Track A — deterministic safety floor

**A1. Extend the Unicode protection map** (`src/agent/unicode_protection.py`) to cover the dash/space
characters a real manuscript uses, at minimum **figure dash U+2012**; audit and add the rest of the range
family we care about (e.g. U+2010 hyphen, U+2015 horizontal bar, U+2212 minus sign, and any space variants
already seen). Keep the agent map a **superset** of the card-UI map (M9d rule); card UI untouched.

**A2. Sanitizer substitutes, never fuses** (`src/document_model/serializer_common.py` `_sanitize_for_xml`).
Replace XML-illegal control characters with a **space** (not empty string) so stripping a stray control
char can never merge two tokens/numbers. (Consider, as an option in §7, remapping a control char whose value
equals a known protected dash's low byte back to that dash — decide at approval.)

**A3. Boundary control-char guard** at the LLM-output boundary (`restore_arguments` path in
`src/agent/unicode_protection.py` / `llm_tools.py`). After restoring tokens, any residual C0 control char in
a tool argument is handled deterministically (mapped to a protected char when the low byte matches, else
replaced with a space) so model-emitted control chars never reach the model/DOM as-is.

**A4. Keep the generalized numeric-range repair** (shipped in M9e QA) as the last-line backstop.

**Acceptance (Track A):** on a synthetic fixture whose ranges use **U+2012 and U+2013**, and a simulated
model reply that emits control chars / fused digits, the exported, *accepted* text preserves the ranges (or
at worst keeps a visible separator — never fused), and the document stays valid OOXML.

### 3.2 Track B — guidance issues log + campaign cadence

M9f only **stands up the mechanism and seeds it**; it does *not* build the eval harness or tune the prompt
(those are the first campaign's job).

**B1. The guidance issues log** — a single doc, `docs/guidance_issues_log.md`. One row per *probabilistic
model mistake* found in a run/QA/pilot. Fields: `id`, `date`, `mistake_class`, `example` (run/transcript ref
+ before→after text), `model`, `est_frequency`, `severity` (cosmetic / quality / safety-adjacent),
`candidate_fix` (guidance vs deterministic guard), `status` (open / campaign-N / resolved / wontfix).

**B2. Intake rule (what goes in the log vs fixed now).**
- *Deterministic bug* (reproducible, not model-variance) → **fix now** in the normal flow; do **not** log.
- *Probabilistic model mistake* (varies run to run) → **log it**, don't fix inline.
- *Safety-adjacent* model mistake (could corrupt or change meaning, e.g. a changed digit) → log **and** pull
  forward into a Track-A-style deterministic guard or the M9e safety net; don't wait for a campaign.

**B3. Campaign cadence (the "circle back" rule).** Run a **guidance campaign** at the **earlier of**:
(a) **before any pilot re-run**, or (b) when the log reaches **~8 open entries** (confirm the number at
approval — §7). A campaign: (1) builds/extends the opt-in eval harness as needed; (2) baselines the targeted
mistake classes (N runs, metric); (3) applies batched `AGENT_SYSTEM_PROMPT` changes and/or guards;
(4) re-measures the *full* metric suite (guard against cross-regression); (5) records prompt version + model
+ N + before/after in the campaign's report/decision-log entry. This is where the methodology in §4 runs.

**B4. Seed the log now** with the M9e-QA findings: dropped en dash in ranges, model-emitted control char for
a dash, garbled digit (`2024`→`1024`, safety-adjacent), unsupported quantitative claim added.

**Acceptance (Track B):** `docs/guidance_issues_log.md` exists, is seeded with the M9e findings, and the
cadence policy is documented (here + a pointer from the implementation plan). **No prompt change and no eval
harness ship in M9f.**

## 4. Methodology — the guidance campaign (standing practice, runs on cadence)

From the M9e QA discussion, executed **in batched campaigns** (§3.2 B3), not inline per milestone:

1. **Collect** — mistake classes accumulate in `docs/guidance_issues_log.md` as runs/QA/pilots surface them.
2. **Baseline** — at campaign time, measure the targeted classes with the eval harness (N runs, metric) on a
   curated adversarial set (synthetic fixtures + a few committed-safe real paragraphs).
3. **Change** — apply batched guidance edits (`AGENT_SYSTEM_PROMPT`) and/or deterministic guards.
4. **Re-measure** — same harness, *full* metric suite (dash-preservation %, citation-preservation %,
   numeric-fidelity, reply-correctness), to catch cross-regression.
5. **Record** — prompt version + model + N + before/after in the campaign report/decision log.
6. **Keep** only changes that improve the target metric without regressing others; else revert.

Rules: measure with **N runs and a metric** (never a one-shot eyeball); keep the prompt **curated** (don't
append endlessly); evaluate **per model** where it matters; **guards stay the floor**; and feature milestones
never wait on a campaign — the log decouples discovery from the fix.

## 5. Files (anticipated)

| File | Change |
|------|--------|
| `src/agent/unicode_protection.py` | **(Track A)** Add figure dash U+2012 (+ audited family) to the agent map; boundary control-char guard |
| `src/document_model/serializer_common.py` | **(Track A)** `_sanitize_for_xml` substitutes a space for illegal control chars (optionally remaps known dash low-bytes) |
| `test_data/synthetic/` | **(Track A)** Fixture with U+2012 + U+2013 ranges (and a citation) |
| `tests/` | **(Track A)** Protection-map, sanitizer, boundary-guard unit tests |
| `docs/guidance_issues_log.md` | **(Track B)** New central log, seeded with the M9e-QA findings; cadence policy recorded |
| `docs/stage1_implementation_plan.md` | **(Track B)** Pointer to the log + campaign cadence |

**Not in M9f (deferred to the first guidance campaign):** `src/agent/prompts.py` guidance tuning and the
opt-in eval harness (`tests/eval/`). Card UI (`src/llm_transport.py`) untouched; agent map stays a superset.

## 6. Tests

| Test | Asserts |
|------|---------|
| Protection map covers U+2012 | Figure dash round-trips through protect/restore; agent map ⊋ card map |
| Sanitizer substitutes, not fuses | An illegal control char between digits/words becomes a space, never empty |
| Boundary guard | A residual C0 control char in a tool arg is mapped/spaced, never passed through |
| Track A fixture round-trip | U+2012 + U+2013 ranges survive an edit+export to valid OOXML; accepted text never fused |

All tests here are **Track A** (deterministic, cheap, part of the default suite). Full suite stays green,
0 warnings. The eval harness (Track B) is **not built in M9f** — it arrives with the first campaign, opt-in
(env-gated, like the live-OpenAI/Ollama tests) so default CI cost is unchanged. Card UI and its tests
untouched.

## 7. Open questions (for approval)

1. **Sanitizer remap vs space.** A2/A3: always substitute a space (simple, safe), or additionally remap a
   control char whose value equals a known protected dash's low byte back to that dash (recovers the dash,
   slightly more magic)? Recommend: **space by default + remap for the specific protected-dash low bytes**.
2. **Campaign cadence number** (B3): confirm the "~8 open entries" trigger (and whether "before each pilot"
   is the right primary trigger). Recommend: **earlier of before-each-pilot or 8 open entries**.
3. **Scope of the dash-family audit** (A1): which exact codepoints beyond U+2012 to protect now.

Deferred to the first campaign (not M9f approval): eval harness location/model/N; the numeric-fidelity
visibility flag (candidate Track-A guard for the "garbled digit" log entry).

## 8. Out of scope (explicitly)

- Formatting-preserving edits, image reading, streaming/perf — unchanged Stage 2 backlog.
- The eval harness and any `AGENT_SYSTEM_PROMPT` tuning — deferred to the first guidance campaign, not M9f.
- A full LLM-judge quality evaluator — campaigns use mechanical metrics + targeted checks, not an LLM grader.
- The default-route flip / Stage 1 closeout — M9c, after M9f + a clean re-pilot.
- Replacing the M9e safety net or the generalized numeric-range repair — they stay as the floor.
