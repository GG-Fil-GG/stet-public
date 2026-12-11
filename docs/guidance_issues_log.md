# Guidance issues log

**Purpose.** A central, low-overhead record of *probabilistic model mistakes* (things an LLM does
inconsistently) so we fix them deliberately in **batched guidance campaigns** rather than taxing every
milestone with an eval cycle. Established by [M9f](specs/stage1_M9f_spec.md) (owner decision 2026-11-17).

## Intake rule — what belongs here

- **Deterministic bug** (reproducible, not model variance) → **fix now** in the normal flow. *Do not log.*
- **Probabilistic model mistake** (varies run to run) → **log it** below; do not fix inline.
- **Safety-adjacent** model mistake (could corrupt the document or change meaning, e.g. a changed digit) →
  **log it and pull forward** into a deterministic guard / the M9e safety net; don't wait for a campaign.

## Campaign cadence — when we circle back

Run a **guidance campaign** at the **earlier of**:
1. **before any pilot re-run**, or
2. when this log reaches **~8 open entries**.

A campaign (methodology in [M9f spec §4](specs/stage1_M9f_spec.md)): build/extend the opt-in eval harness →
baseline the targeted classes (N runs + metric on a curated adversarial set) → apply batched
`AGENT_SYSTEM_PROMPT` changes and/or guards → re-measure the *full* metric suite (catch cross-regression) →
record prompt version + model + N + before/after in the campaign report / decision log → keep only changes
that improve the target without regressing others.

Rules: measure with **N runs and a metric** (never a one-shot eyeball); keep the prompt **curated**; evaluate
**per model** where it matters; **guards stay the floor** (guidance reduces frequency, it does not guarantee).

## Severity key

- **cosmetic** — style/readability only.
- **quality** — weakens the edit but not correctness (e.g. vague phrasing, dropped nuance).
- **safety-adjacent** — could corrupt or change meaning (e.g. altered number, mangled citation). Candidate
  for a deterministic guard, not just guidance.

## Status key

`open` · `campaign-N` (picked up by campaign N) · `resolved` · `wontfix`

---

## Log

| id | date | mistake class | example (run / before→after) | model | est. freq | severity | candidate fix | status |
|----|------|---------------|------------------------------|-------|-----------|----------|---------------|--------|
| G1 | 2026-11-17 | Drops the en dash in a numeric range | M9e QA `20261117-135307`: `2013–2017` → `2013 2017` / `2013\n2017` | gpt-5-mini | ~1 per few rewrites of range-bearing paras | quality | Guidance + deterministic backstop (M9e numeric-range repair + M9f boundary guard/sanitizer) | **campaign-1** (dash preservation 88%→92%; still leans on the deterministic floor) |
| G2 | 2026-11-17 | Emits a dash as a C0 control char | M9e QA `20261117-141204`: figure dash → `2022\x122024` (U+0012) | gpt-5-mini | seen on the figure-dash manuscript | safety-adjacent | **Pulled forward to a guard in M9f** (protection map now covers U+2012 family; boundary guard + sanitizer remap/space). Guidance reinforcement optional | resolved (M9f guard) |
| G3 | 2026-11-17 | Garbles a digit in a number | M9e QA `20261117-140754` step18: `2022–2024` → `2022\x121024` (2024→1024) | gpt-5-mini | rare, 1 observed | safety-adjacent | Guidance + **deterministic `altered_numbers` flag shipped (M9g)** | **campaign-1** (numeric fidelity 57%→78%; + flag) |
| G4 | 2026-11-17 | Adds an unsupported quantitative claim | M9e QA `20261117-135307`: inserted "roughly doubled as AT and nearly tripled as NAC" not grounded in the source | gpt-5-mini | 1 observed | quality | Guidance ("do not introduce quantitative claims not present in the source; copy-edit, don't author findings") — applied in Campaign 1 | open. **Campaign 2:** now measured (`no_new_quant_claims`). The current prompt invents figures on the "quantify" trap in 1/40 rewrites. Both candidate prompts made it worse (up to 11/40), so nothing was adopted. Verify in the exit re-pilot. |
| G5 | 2026-11-17 | Writes a citation's literal number instead of keeping the `[CITATION_n]` placeholder | M9e QA `20261117-140754`: `[CITATION_4]` → literal `[1,4]` (serializer safety net then degraded the field to static text — valid, but the live field was lost) | gpt-5-mini | 1 observed on a multi-citation para | safety-adjacent | Guidance + backstop (M9e serialize-time safety net) | **campaign-1** (citation preservation 78%→90%). *2026-11-18: the logged example (same paragraph/citation recurred in the M9c re-pilot) was a deterministic parser bug — a field in a formatted run was captured unbalanced and degraded on any edit; fixed in [M9h](specs/stage1_M9h_spec.md). The class itself remains a valid eval target.* |
| G6 | 2026-11-18 | Ignores a user-specified scope | M9c re-pilot `20261118-114016`: task "address the comments on the Abstract" → 14 edits across 12 paragraphs, most outside the Abstract; when asked, the agent justified them as consistency / knock-on fixes from its Abstract edits (owner: some logic, but far more extensive than knock-on changes would need) | gpt-5-mini | 1 observed (whole run) | quality | Guidance ("when the user limits the scope, edit only inside it; propose out-of-scope changes in the reply instead of making them") | **wontfix** (owner, 2026-11-18). **Campaign 2:** guidance tried twice and not adopted. `scope_adherence` went from 33% to 50% at best, but the scope text raised G4 fabrication ([report](specs/hardening_campaign2_report.md)). Not pursued further: out-of-scope edits arrive as tracked changes, so the user can reject them. The tool and guard ideas in report §7 are parked, not planned. |

*Open entries: 1 (G4: measured in Campaign 2, rare under the current prompt, verify in the pilot). G6 wontfix (owner, 2026-11-18): unwanted edits are rejected as tracked changes. G1/G3/G5 addressed in Campaign 1 (see [M9g report §2](specs/stage1_M9g_report.md)); G2 resolved by the M9f guard.*

## Campaigns

| campaign | date | model / N | targets | outcome |
|----------|------|-----------|---------|---------|
| Campaign 1 | 2026-11-17 | gpt-5-mini / N=10 per case | G1, G3, G4, G5 | Adopted a consolidated numbers/dashes/claims guidance bullet. Overall: dash 88%→92%, numeric 57%→78%, citation 78%→90% (every metric up, none regressed). Shipped the `altered_numbers` guard (G3). See [M9g report](specs/stage1_M9g_report.md). |
| Campaign 2 | 2026-11-18 | gpt-5-mini / N=10 per case (+N=30 on "quantify") | G4, G6 | **Negative result, nothing adopted.** Added the G4 trap cases with the `no_new_quant_claims` metric, and an agent-run mode with `scope_adherence`/`task_done`. Baseline: scope 33%, quantify trap 100% (N=10). Candidate 1: scope 37%, quantify 60%. Candidate 2 (revision): scope 50%, but genuine fabrication on the quantify trap rose to 8/30 against 1/30 at baseline. Campaign 1 metrics within noise; `task_done` 100% throughout. See [Campaign 2 report](specs/hardening_campaign2_report.md). |
