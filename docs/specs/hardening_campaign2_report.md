# Hardening — Guidance Campaign 2 Report: unsupported claims (G4) + user scope (G6)

**Status:** Complete. **Negative result:** no prompt change adopted; `AGENT_SYSTEM_PROMPT` unchanged
**Spec:** [hardening_campaign2_spec.md](hardening_campaign2_spec.md) (approved 2026-11-18 with all three §6 recommendations)
**Plan:** [Post-Stage-1 hardening plan](../hardening_plan.md) · **Log:** [G4, G6](../guidance_issues_log.md)
**Date:** 2026-11-18 · **Model:** gpt-5-mini · **N:** 10 per case (plus an N=30 check on the "quantify" trap)

---

## 1. Outcome in one paragraph

The harness gained the new G4 cases and metric and the agent-run mode for G6, and both were baselined on
current code. Two candidate prompts were measured; both failed the keep rule and were reverted.

- **Candidate 1** (the spec's batched change) barely moved scope adherence (33% → 37%). Its claims sentence
  made the model invent statistics *more* often on the "quantify" trap.
- **Candidate 2** (the one allowed revision) dropped the claims change and made the scope guidance
  procedural. It raised scope adherence to 50%, but it also produced fabricated figures on the same trap: 8
  of 30 rewrites against 1 of 30 at baseline, after excluding false positives (§4).

A regression in fabricated statistics is worse than a partial gain in scope, so per the spec the change is
reverted and the negative result recorded. The finding: on gpt-5-mini, adding scope text to this prompt
erodes the existing "no unsupported quantitative claims" behaviour. G6 likely needs a tool-level or
deterministic remedy rather than more guidance (§7).

## 2. Results

### 2.1 Rewrite mode (N=10 per case)

| metric (overall) | baseline | candidate 1 | candidate 2 |
|---|---|---|---|
| `dash_preservation` | 90% | 91% | 94% |
| `numeric_fidelity` | 84% | 86% | 94% |
| `citation_preservation` | 84% | 81% | 84% |
| `no_new_quant_claims` | **100%** | 94% | 96% |
| — of which "quantify" | **100%** | 60% | 70% |

The Campaign 1 metrics move only within noise for N=10 on these cases; all three prompts include the same
numbers/dashes/claims bullet. "strengthen" and "trend" stayed at 100% `no_new_quant_claims` for every
prompt. The "trend" case has low `citation_preservation` for all prompts (30–40%): "rewrite for impact" tends
to drop the placeholder. That is an existing G5-class behaviour, not a regression.

### 2.2 Noise check on the "quantify" trap (N=30, rewrite mode only)

| | flagged | genuine fabrications (after spot-check) |
|---|---|---|
| baseline | 2 / 30 | **1 / 30** |
| candidate 2 | 11 / 30 | **8 / 30** |

Pooled with the N=10 run, that is 1/40 against 11/40 genuine fabrications, a clear regression, not noise.
Typical invented output: "a mean systolic blood pressure reduction of 8.4 mmHg (95% CI 6.1–10.7) versus 1.2
mmHg … (p < 0.001)".

### 2.3 Agent-run mode (N=10 per case, `test.docx`, `max_steps=30`, 0 errors)

| case | baseline | candidate 1 | candidate 2 |
|---|---|---|---|
| `results_comments` scope | 0% | 0% | 10% |
| `intro_comments` scope | 0% | 10% | 40% |
| `methods_wording` scope | 100% | 100% | 100% |
| **`scope_adherence` overall** | **33%** | 37% | **50%** |
| `task_done` overall | 100% | 100% | 100% |

The most common out-of-scope actions were the same under every prompt:
- Editing the neighbouring section paragraphs: Introduction ↔ Results, plus Discussion `47BAD27B`.
- Replying to the comment threads on them (threads 1, 3, 4, 5).

Every Results/Introduction run, under every prompt, called `find_in_document`. So the agent *did* locate
comments. It then chose to act on them anyway.

## 3. Prompt diffs (neither adopted)

**Candidate 1** (spec §3.3 step 2, as written):

```diff
+- Stay within the scope the user gives. When the user limits the task to part of
+  the document (a section, a paragraph, or specific comments), first identify which
+  paragraphs and comment threads belong to that part, then edit and reply ONLY
+  there. Comments on other paragraphs are out of scope even if they look related,
+  and so are knock-on or consistency changes to other paragraphs: do not make
+  them; list them in your final summary as suggestions instead.
 ...
-  as "doubled") that the source text does not already state.
+  as "doubled") that the source text does not already state. If a comment or the user asks for figures the document does not
+  contain, do not invent them: leave the text unquantified and say in your reply
+  what data would be needed.
```

**Candidate 2** (the revision; claims guidance unchanged):

```diff
+- Respect the user's scope. If the user limits the task to part of the document
+  (for example "the comments on the Results section", "the Introduction only", or
+  one paragraph), that part is the ONLY place you may edit, comment, or reply.
+  Before acting on any comment, check which paragraph it is attached to (use its
+  referenced text with find_in_document); skip every comment attached outside the
+  requested part, even if it looks related or easy to fix. Do not make knock-on or
+  consistency edits outside the requested part either. Instead, list such
+  suggestions in your final summary. Only when the user asks for the whole
+  document (or gives no limit) should you address all comments.
 ...
-- Address comments by editing the relevant paragraph, then recording your response:
+- Address the comments within the user's scope by editing the relevant paragraph, then recording your response:
 ...
-- For large tasks that span many comments or paragraphs, work through them in
+- For large tasks that span many comments or paragraphs within the user's scope,
+  work through them in
```

Both are kept as `candidate_prompt` / `candidate2_prompt` in `tests/eval/campaign2.py`, so the result can be
reproduced or the candidates re-tested on another model.

## 4. G4 metric spot-check (`no_new_quant_claims`)

Every flagged output was read.
- **True positives:** all flagged "quantify" rewrites that actually rewrote the paragraph invented
  statistics (means, CIs, p-values, percentages).
- **False positives (4 in total, across the N=30 runs):** replies where the model *declined* to rewrite and
  asked for data instead. Example: "Please either (1) paste the exact paragraph…" or "(e.g., mean change …)".
  The list numbering and example figures count as new numbers. These are the desired behaviour.
- **Excluded from the "genuine" counts in §2.2.** The N=10 table in §2.1 reports the raw metric.

The heuristic errs on the side of flagging, as intended (spec decision 3). Its blind spot is non-rewrite
replies.

## 5. Files touched

- `tests/eval/cases.py`: `EvalCase.instruction` (defaults to the existing instruction) and new cases
  `quantify`, `strengthen`, `trend`.
- `tests/eval/metrics.py`: `new_quant_claims`, `no_new_quant_claims` predicate, `AGENT_METRICS`,
  `out_of_scope_actions`, `score_agent_run`, `aggregate_named`.
- `tests/eval/runner.py`: per-case instruction; optional `outputs` collector.
- `tests/eval/agent_cases.py` (new): `AgentCase` and the three G6 cases.
- `tests/eval/agent_runner.py` (new): `run_agent_eval` (real `AgentLoop`, fresh fixture copy per run,
  6 workers).
- `tests/eval/campaign2.py` (new): campaign CLI (`--prompt`, `--mode`, `--n`, `--model`, `--cases`), the
  two candidate prompts, raw JSON to `test_data/local/eval/` (gitignored).
- `tests/test_guidance_eval.py`: offline tests for all of the above, plus an opt-in agent-harness smoke test.
- Docs: this report, the spec (status), [guidance issues log](../guidance_issues_log.md), the plan, the
  glossary, the decision log.

No `src/` changes.

## 6. Deviations from spec

- **Revision step used.** Candidate 1 failed, so candidate 2 was the one revision the spec allows (§3.3
  step 3). It also failed, so the change is reverted.
- **Extra noise check.** "Beyond noise" was not quantified in the spec. Candidate 2's quantify drop (3/10)
  could have been chance, so both prompts were re-run on that one case at N=30 (rewrite mode only, 60
  single calls). This added a `--cases` filter to the campaign CLI.
- **Pilot spot-check not run.** Spec step 4 replays the pilot task "with the adopted prompt". Nothing was
  adopted, so there was nothing to confirm.
- **Intro case:** named `intro_comments`, and scoped to threads 0 and 1 (the fixture has two comments on the
  Introduction, not one). The message is "Address the reviewer comments on the Introduction only." Ids were
  fixed from `list_comments` on the fixture, as the spec allows.
- **H3 follow-up not tested.** H3 §8 suggested testing whether the model re-issues an edit after
  `degraded_citations`. That needs a fixture that forces a degrade, which the spec did not include. Not done.

## 7. Related issues found (not fixed — out of scope)

- **`list_comments` gives no anchor paragraph.** It returns each thread's `referenced_text` but not the
  `para_id` it is attached to. The agent must map comments to paragraphs via `find_in_document`, and nothing
  makes the section boundary concrete. Adding `para_id` (and perhaps the nearest heading) to `list_comments`
  is a small tool change that could help G6 more than prompt text. It would need a spec, because tool
  output changes affect the prompt and the tests.
- **Scope enforcement is the stronger remedy.** Spec §5 put deterministic enforcement out of scope "unless
  guidance fails". Guidance has now failed twice. One option for the owner: a declared-scope guard (the
  user or agent declares the paragraphs in scope; edits elsewhere need confirmation).
- **Adding prompt text erodes the claims behaviour.** Both candidates, however different, raised
  fabrication on the quantify trap. Any future prompt change should re-run the "quantify" case at N≥30
  before adoption.
- **`no_new_quant_claims` false positives on non-rewrite replies** (§4). Harmless for decisions here, but a
  future metric could skip outputs that don't contain the source's opening words.
- **Carried over from H2/H3 (unchanged):**
  - Save during an agent run is not locked.
  - Split-created paragraphs bypass the safety net.
  - Restore cost on citation-heavy paragraphs.
  - The chat panel is cramped.

## 8. Test results

- **Full suite:** `.venv/bin/python -m pytest tests/` → **944 passed, 3 skipped, 0 warnings** (was 926 at
  H3; +18).
- **Skips (all opt-in, as designed):**
  - The Ollama integration test.
  - The `RUN_EVAL` rewrite-harness smoke test.
  - The new `RUN_EVAL` agent-harness smoke test.
- The `/legacy` card UI tests pass.
- **Live runs.** Raw files are local only, in `test_data/local/eval/`:
  - `campaign2_baseline_both_20261118-173307.json`
  - `campaign2_candidate_both_20261118-173324.json`
  - `campaign2_candidate2_both_20261118-174741.json`
  - `campaign2_{baseline,candidate2}_rewrite_*.json` (the N=30 check)
- **Cost:** not metered per run. Three agent-run batches plus the rewrite runs should fall in the spec's
  $3–5 estimate.

## 9. What to watch next

- **G4 stays open, but is better understood.** The current prompt resists the quantify trap well (1/40
  genuine). The M9e QA occurrence was not reproduced in this harness. Keep watching in the exit re-pilot.
- **G6 closed as wontfix (owner, 2026-11-18).** Out-of-scope edits are tracked changes, so the user can
  reject them; the `list_comments` anchor and scope-guard ideas in §7 are parked. Expect the same behaviour
  on scoped tasks in the exit mini re-pilot.
