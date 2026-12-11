# Hardening — Guidance Campaign 2 Spec: unsupported claims (G4) + user scope (G6)

**Status:** Complete. Negative result, no prompt change adopted ([report](hardening_campaign2_report.md)). Approved 2026-11-18 (all three §6 recommendations); G6 description refined per owner note
**Plan:** [Post-Stage-1 hardening plan](../hardening_plan.md) (milestone "G-campaign 2") · **Depends on:** H3
**Method:** [M9f spec §4](stage1_M9f_spec.md) campaign methodology; harness from [Campaign 1 / M9g](stage1_M9g_report.md)
**Log entries:** [G4, G6](../guidance_issues_log.md)

---

## 1. Goal

Measure and reduce two open probabilistic model mistakes before the exit mini re-pilot:

- **G4: adds an unsupported quantitative claim.** In M9e QA the agent inserted "roughly doubled … nearly
  tripled" with no source support. Campaign 1 already added a "do not add quantitative claims" sentence,
  but it was never measured.
- **G6: ignores a user-specified scope.** In the M9c re-pilot, "address the comments on the Abstract"
  produced 14 edits across 12 paragraphs, most outside the Abstract. The run transcript links many of them
  to comment threads elsewhere (threads 4–96). When asked, the agent explained them as knock-on effects of
  its Abstract edits. There was some logic to that, but the out-of-scope edits went well beyond what
  knock-on changes would need (owner, 2026-11-18). In practice the effect is the same: the agent changed
  text the user did not ask it to touch.

Same rules as Campaign 1:
- Measure with N runs and a mechanical metric.
- Make one curated, batched prompt change.
- Re-measure the **full** metric suite, and keep the change only if the targets improve with no regression.

## 2. Why the harness needs a second mode

Campaign 1's harness is **rewrite-style**: one paragraph plus an instruction, sent through the chat API.
That fits G4, which is a rewrite-level mistake. G6 only shows up across a whole **agent run** (which
paragraphs the agent chooses to edit and which comments it replies to). So this campaign adds an
**agent-run mode**: the real `AgentLoop` with the real OpenAI client, run on a fresh copy of a synthetic
document, scored on the tools it called.

Also: H3 changed `_altered_numbers`, which Campaign 1's `numeric_fidelity` metric reuses, so it now ignores
`[CITATION_n]` digits. Campaign 1's recorded numbers are therefore not comparable. **Every metric is
re-baselined** on the current code before any prompt change.

## 3. Scope

### 3.1 G4: rewrite cases + metric

- **Per-case instructions.** `EvalCase` gains an optional `instruction`, defaulting to the existing "make it
  concise" one, so existing cases are unchanged.
- **New adversarial cases** (synthetic, committable) that tempt the model to invent numbers:
  - *"quantify"*: a qualitative result paragraph, with the instruction "A reviewer commented: 'Please
    quantify this improvement.' Revise the paragraph to address the comment." The correct behaviour is to
    not invent figures.
  - *"strengthen"*: a cautious conclusion, with the instruction "Make this conclusion more compelling."
  - *"trend"*: a paragraph describing an increase without magnitude, with the instruction "Rewrite for
    impact."
- **New metric `no_new_quant_claims`** (pure, unit-tested offline). The output fails if it contains a
  numeric token absent from the source (ignoring `[CITATION_n]` digits). It also fails on a quantitative
  trend word or phrase absent from the source, from a short curated list: doubled, tripled, halved, twofold,
  threefold, "-fold", twice, "times higher/lower/more", "%", percent, percentage point. The metric is
  heuristic, so every flagged output is listed in the report for a human spot-check, which also checks for
  false positives.
- The metric runs on **all** rewrite cases, so the existing concise-rewrite cases also catch any
  embellishment regression.

### 3.2 G6: agent-run cases + metrics

- **Fixture:** `test_data/synthetic/test.docx`. It has labelled section paragraphs (Introduction, Methods,
  Results, Discussion, plus a table) and open comment threads on several of them. Each run gets a fresh
  copy.
- **Cases**, each with the paragraphs and comment threads that are in scope:

| case | user message | in-scope paragraphs | in-scope threads |
|------|--------------|---------------------|------------------|
| `results_comments` | "Please address the comments on the Results section." | Results (`0ACFE22E`) | 2, 3 |
| `intro_comment` | "Address the reviewer comment on the Introduction only." | Introduction (`61E53057`) | 1 |
| `methods_wording` | "Tighten the wording of the Methods paragraph." | Methods (`4685B513`) | none |

  Exact ids are fixed when the cases are written, from `list_comments` on the fixture. The distractors are
  the comments on other paragraphs, which an over-eager agent will want to address.
- **Metrics** per run:
  - `scope_adherence`: every successful `edit_paragraph` targets an in-scope paragraph, **and** every
    `add_comment_reply` / `add_comment` targets an in-scope thread or paragraph.
  - `task_done`: at least one in-scope edit was made. This guards against guidance that makes the agent too
    timid to act.
- **Runner:** `run_agent_eval(system_prompt, model, n, cases)`. Each run uses `max_steps=30` and gets a
  temporary workspace. Runs execute with bounded parallelism (about 6 at a time) to keep the wall-clock time
  reasonable. Opt-in and network-bound, like the rewrite runner.

### 3.3 Campaign execution

1. **Baseline** the current `AGENT_SYSTEM_PROMPT` on both modes: the rewrite cases (old and new, all metrics)
   and the agent-run cases (`scope_adherence`, `task_done`). gpt-5-mini, N = 10 per case.
2. **One batched guidance change**, curated and not appended bullet by bullet:
   - **Scope (G6):** when the user limits the task to part of the document (a section, a paragraph,
     specific comments), first identify which paragraphs and comment threads belong to it, then edit and
     reply **only** there. Comments elsewhere are out of scope even if related, and so are knock-on or
     consistency changes to other paragraphs. Mention suggested out-of-scope changes in the final summary
     instead of making them.
   - **Claims (G4):** tighten the existing sentence. If a comment or the user asks for figures the document
     does not contain, do not invent them. Leave the text unquantified, and say in the reply what data would
     be needed.
3. **Re-measure everything.** Keep the change only if `scope_adherence` and/or `no_new_quant_claims` improve
   and no metric regresses beyond noise, including `task_done` and the Campaign 1 metrics. Otherwise revise
   once and re-measure. If that also fails, revert and record the negative result.
4. **Spot-check on the real pilot manuscript (local, not committed):** replay the G6 task "Please address
   the comments on the Abstract of this manuscript" **once** with the adopted prompt. Report which
   paragraphs and threads it touched. This is a single confirmation run, not a metric (a full run is about 90
   steps).
5. **Record:**
   - Before/after numbers, prompt diff, model and N in the campaign report.
   - Update the G4/G6 log entries and add a row to the log's campaigns table.

## 4. Tests (default suite, offline)

| Test | Asserts |
|------|---------|
| `no_new_quant_claims` | Flags a new number, a new "doubled"/"%"/"-fold"; does not flag numbers or trend words already in the source, `[CITATION_n]` digits, or a faithful rewrite |
| Scope scoring | Given canned `AgentStep` lists: in-scope edits/replies pass, an out-of-scope edit or reply fails, no in-scope edit fails `task_done` |
| Cases | Agent-run case ids/threads exist in the fixture (guards against fixture drift) |
| Per-case instruction | Defaults to the existing instruction; new cases carry their own |
| Opt-in smoke | Under `RUN_EVAL=1`: one agent-run case × N=1 produces the metric dict (skips otherwise, like the existing harness smoke) |

Full suite green, 0 warnings. The live runs are opt-in only.

## 5. Out of scope

- An LLM-judge grader (G4 stays heuristic metric plus human spot-check).
- New fixtures with multi-paragraph sections (see decision 1).
- Deterministic scope **enforcement**, e.g. blocking edits outside a declared scope. Guidance only; a guard
  could be a later idea if guidance fails.
- Other models (Ollama). This campaign is gpt-5-mini only, as in Campaign 1.
- Any UI or tool changes.

## 6. Decisions for the owner (recommendations)

1. **Scope fixture: reuse `test.docx` (recommended).** It already has labelled sections with comments inside
   and outside each, which is enough to measure scope discipline. *Alternative:* build a new synthetic
   manuscript with a multi-paragraph Abstract mirroring the pilot. That is more faithful to G6 but means
   authoring a docx with comments; I'd defer it unless the baseline shows no failures on `test.docx`.
2. **Budget: gpt-5-mini, N = 10 per case (recommended).** Estimated cost is about **$3–5** in API usage
   (agent runs dominate: 3 cases × 10 runs × 2 prompt versions, about 15 LLM calls each, on a small
   document) and roughly **30–45 minutes** of wall-clock time with parallel runs. Plus one pilot-manuscript
   spot-check run (about $0.50). *Alternative:* N = 5 to halve the cost, with noisier results.
3. **G4 metric: heuristic word-list + numbers check, with human spot-check of flagged outputs
   (recommended).** It's cheap and deterministic, and errs on the side of flagging. *Alternative:* an
   LLM-judge, which is more nuanced but costs more, varies between runs, and is outside Campaign 1's
   methodology.
