# Hardening H3 Spec: Safety-net visibility & tool-call robustness

**Status:** Approved 2026-11-18 (all three §6 recommendations) · implemented — [report](hardening_H3_report.md)
**Plan:** [Post-Stage-1 hardening plan](../hardening_plan.md) · **Depends on:** H2

---

## 1. Goal

Make the agent's safety nets visible instead of silent, and stop two sources of noise or crashes:

1. A citation the M9e safety net turns into **static text** is reported to the agent (in the edit result) and
   to the user (in the chat, and when saving).
2. `altered_numbers` no longer flags a removed citation placeholder's own digits.
3. A tool call with missing or unknown arguments becomes a normal tool error the model can correct, instead of
   crashing the run (added by the owner from the H2 report §7).

## 2. Findings (2026-11-18)

### 2.1 Degrades are decided at save time, not edit time

`_restore_field_codes` (M9e safety net, `serializer_field_codes.py`) runs only when the document is
**serialized** — on save, export, checkpoint, or working snapshot. When restoring a field would unbalance
the paragraph's runs, it writes the citation's display text as plain text and logs a warning. Nothing
else records it. So today:

- `edit_paragraph` cannot report a degrade, because it never serializes; it only updates the in-memory model.
- The save/export result does not mention it either. The only trace is a server log line.

Restoring one paragraph is self-contained: it needs that paragraph's original XML from the source file, the
diff against its current text, and its `field_codes`. A per-paragraph **probe** at edit time can therefore
predict exactly what saving will do to that paragraph.

### 2.2 `altered_numbers` false positive

`_altered_numbers(original, new)` tokenizes all digit runs in the original text, and `[CITATION_24]`
contains `24`. When an edit removes the placeholder (reported separately in `removed_citations`), `24` is
also reported as an altered number. This is pure noise.

### 2.3 Bad tool arguments crash the run

`AgentLoop._execute_tool_call` catches only `ToolError`. If the model omits a required argument (e.g.
`read_document()` without `path`) or invents one, the handler call raises `TypeError`. The run then ends with a
server error instead of passing the problem back to the model. Edits made earlier in the run stay in memory,
but the turn is not recorded in the chat.

## 3. Scope

### 3.1 Degrade probe and reporting

- **Serializer:** the safety net records each degrade (placeholder, display text, paragraph id) on the
  serializer instance, in addition to the existing log warning. The save output is unchanged.
- **Probe:** a new serializer method, `probe_field_degrades(model, para_id) -> list[dict]`, runs the
  existing diff-and-restore path for **one** paragraph against the source XML and returns what would degrade.
  It never writes a file. The source `document.xml` is read once and cached per model/source path, so repeated
  edits don't re-read the zip.
- **`edit_paragraph` result:** when the probe finds degrades, add
  `degraded_citations: [{"placeholder": "[CITATION_3]", "display_text": "[4,7]"}]`. The edit is still applied
  (the file stays valid; this is visibility, like `removed_citations`). The per-step log line gains
  `[degraded citations: …]`.
- **`export_document` result** (also used by the workspace **Save** / **Save a copy** route):
  `degraded_citations: [{"para_id", "placeholder", "display_text"}]` collected during the real
  serialization.
- **Chat UI:**
  - `edit_paragraph` step rows show a warning badge, e.g. "⚠ citation [4,7] will be saved as plain text".
  - The H2 per-turn summary line adds "N citation warnings" when non-zero, so the warning shows even with
    Details off.
- **Save UI:** when the save response contains `degraded_citations`, the success toast becomes a warning
  naming the count and paragraph(s).

### 3.2 `altered_numbers` fix

Strip `[CITATION_n]` placeholders from both texts before tokenizing. Real numbers next to a placeholder are
still checked.

### 3.3 Argument validation

Before calling a handler, `_execute_tool_call` checks the LLM-supplied arguments, plus the arguments the loop
adds itself, against the handler's signature (`inspect.signature(...).bind`). A mismatch becomes
`ToolError("invalid_arguments", "<tool>: missing required argument 'path'")`. That error goes back to the model
like any other tool error and follows the configured tool-error policy. A `TypeError` raised *inside* a
handler is not caught, so real bugs still surface.

## 4. Tests

| Area | Test |
|------|------|
| Probe | A synthetic paragraph whose edit is known to unbalance a field restore (built like the M9e safety-net tests) reports its placeholder and display text. A safe citation edit and a no-citation paragraph report nothing. The probe doesn't modify the model or write files. |
| `edit_paragraph` | `degraded_citations` is present only when the probe finds degrades; the edit is still applied |
| Export / save | `export_document` and the workspace save route return `degraded_citations` with `para_id` when a degrade happens, and omit it otherwise; the saved file still opens (valid OOXML) |
| `altered_numbers` | Removing `[CITATION_24]` → no `24` in `altered_numbers`; changing a real `24` next to a placeholder is still flagged |
| Arguments | Missing required argument → step error `invalid_arguments` and the run continues to the next LLM call. An unknown extra argument is also `invalid_arguments`. Under `stop_and_ask`, the run stops with that error. A handler that raises `TypeError` internally still propagates. |
| UI | Page/JS asset tests for the step warning badge, the summary count, and the save warning hook |

Full suite green, 0 warnings, and the `/legacy` card UI tests unchanged. Manual check: on the pilot
manuscript, an agent edit that degrades a citation (if one can be reproduced; otherwise the synthetic
fixture) shows the chat warning, and saving shows the save warning.

## 5. Out of scope

- **Preventing** degrades, i.e. smarter restore or repairing the run structure. H3 only makes them
  visible. The known cause was fixed in M9h; no current repro is known on the pilot manuscript.
- Showing `removed_citations` or `altered_numbers` in the chat UI (they stay in the edit result and log).
  See decision 2.
- Catching *all* unexpected handler exceptions as tool errors (see §3.3; real bugs should stay loud).
- Prompt/guidance changes. These belong to guidance campaign 2 (G4/G6). See decision 3 for the one possible
  exception.
- Probing manual (TipTap) paragraph edits in the workspace or the card UI. The save warning covers those
  paths.

## 6. Decisions for the owner (recommendations)

1. **Edit-time probe vs. save-time report only: both (as specified).** The probe lets the agent and user see a
   degrade on the step that caused it. The save-time report is the ground truth for what was actually
   written. *Alternative:* save-time only. That is simpler (no probe), but the warning arrives after the run,
   with no link to the edit that caused it.
2. **Also show `removed_citations` in the chat: yes, as a softer note** ("citation [4,7] removed"). It uses the
   same badge mechanism at almost no extra cost, and removing a citation is either intended or a serious
   accident, so the user should see it. `altered_numbers` stays log-only for now, because it is still noisy on
   legitimate rewording. *Alternative:* keep H3 strictly to degrades (and move this into §5).
3. **Tell the model what to do with `degraded_citations`: one sentence in the `edit_paragraph` tool
   description** ("if present, re-issue the edit keeping each placeholder in its original word context").
   This lets the agent self-correct in the same turn. *Alternative:* no guidance change (visibility only) and
   handle it in guidance campaign 2.
