# Post-Stage-1 Hardening Plan

**Status:** Approved 2026-11-18 · H1 complete ([report](specs/hardening_H1_report.md)) · H2 complete ([report](specs/hardening_H2_report.md)) · H3 complete ([report](specs/hardening_H3_report.md)) · G-campaign 2 complete, negative result ([report](specs/hardening_campaign2_report.md)) · exit re-pilot run 2026-11-19 → H4 complete ([report](specs/hardening_H4_report.md)) · H5 complete ([report](specs/hardening_H5_report.md)) · H6 complete ([report](specs/hardening_H6_report.md)) · H7 complete ([report](specs/hardening_H7_report.md)) · exit re-pilot run 2026-11-22 → H8 complete ([report](specs/hardening_H8_report.md)) · re-run review 2026-11-22 → H9 complete ([report](specs/hardening_H9_report.md)) · exit re-pilot run 2026-11-23 (opened cleanly) → H10 complete ([report](specs/hardening_H10_report.md)) · table-only re-run 2026-11-23 confirmed H10 (opened cleanly) · **Exit complete 2026-11-23 — track closed** · local-model pilot 2026-11-27 → H11 complete ([report](specs/hardening_H11_report.md)) · Stage 2 M1 finding → H12 complete ([report](specs/hardening_H12_report.md)) · Stage 2 M4 finding → H13 complete ([report](specs/hardening_H13_report.md)) · Stage 2 M5 review → H14 complete ([report](specs/hardening_H14_report.md)) · Stage 3 M1 Claude run → H15 complete ([report](specs/hardening_H15_report.md)) · Stage 3 M4 findings → H16 complete ([report](specs/hardening_H16_report.md)) · H16 review → H17 complete ([report](specs/hardening_H17_report.md)) · H17 Word check → H18 complete ([report](specs/hardening_H18_report.md)) · [known gaps](#known-gaps) and [minor backlog](#minor-backlog) carried into later stages
**Position:** between [Stage 1](stage1_implementation_plan.md) (complete 2026-11-18) and [Stage 2 — MCP server](agentic_stet_roadmap.md#stage-2-mcp-server-architecture)
**Owner decision (2026-11-18):** "short hardening pass first (formatting preservation + quick UI fixes), then Stage 2"
**Next (roadmap revised 2026-11-26):** a local-model pilot, then Stage 2, then Stage 3 (read-only preview, table revision). See the roadmap's [order of work](agentic_stet_roadmap.md#order-of-work-after-stage-1-and-hardening) and [scope boundary](agentic_stet_roadmap.md#scope-boundary).

---

## 1. Why

The M9c re-pilot passed, but the gaps that matter for real manuscripts are quality/usability, not
architecture. This track fixes the highest-value ones before the Stage 2 refactor, keeping the Stage 1
process (spec → approve → implement → report; full suite green, 0 warnings).

## 2. Naming fix

During Stage 1, several items were logged as "**Stage 2** backlog" (formatting preservation, images,
flexible document selection). The roadmap's Stage 2 is the **MCP refactor**, which contains none of them.
From here on: items picked up by this plan are referred to by milestone (**H1…**); the rest stay in
[`_legacy/future_improvements.md`](_legacy/future_improvements.md) or map to roadmap **Stage 3** (tables,
images, accept/reject UI). Existing "Stage 2 backlog" mentions are updated as each H-milestone lands.

## 3. Milestones

| # | Milestone | Scope (one line) | Origin |
|---|-----------|------------------|--------|
| **H1** | Formatting inheritance for inserted text | Text the agent (or any plain-text edit) inserts takes the formatting of what it replaces / where it is typed, instead of always plain | M9a QA ("bold Methods: stripped"); re-diagnosed 2026-11-18 — [H1 spec](specs/hardening_H1_spec.md) |
| **H2** | Quick chat/viewer UI fixes | Details checkbox (repro + fix); safe markdown rendering of agent replies (bold/italic/lists/code, escape-first); live document refresh while a run is in flight | M9c re-pilot notes; backlog "Live Viewer Refresh" — [H2 spec](specs/hardening_H2_spec.md) |
| **H3** | Safety-net visibility | Surface citations the M9e safety net degraded to static text (edit result + chat step); fix `altered_numbers` false positive on a removed placeholder's digits | M9h report §4; + tool-argument crash (H2 report §7) — [H3 spec](specs/hardening_H3_spec.md) |
| **G-campaign 2** | Guidance campaign | G4 (unsupported claims) + G6 (ignores user scope), per the campaign methodology | [Guidance issues log](guidance_issues_log.md) — [spec](specs/hardening_campaign2_spec.md), [report](specs/hardening_campaign2_report.md): no prompt change adopted; G6 closed as wontfix (owner: reject unwanted tracked changes) |
| **H4** | Exit re-pilot fixes | Tabs/soft line breaks round-trip; replies always anchored (visible in Word); reply-vs-edit and no-op-edit visibility; hide referenced text in comment bubbles | Exit re-pilot 2026-11-19 — [H4 spec](specs/hardening_H4_spec.md) |
| **H5** | Keep existing tracked changes on edit | Tracked and untracked edits keep other authors' (and earlier Stet) insertions, deletions, formatting and paragraph-property changes intact; fix three corruption bugs on the same paths (malformed XML with `w:rPrChange` / `w:pPrChange`; untracked edits duplicating text); agent sees existing changes and can accept/reject them on request | H4 report §7; owner request 2026-11-19 — [H5 spec](specs/hardening_H5_spec.md) |
| **H6** | OpenAI model line-up update | Move the agent to the Responses API (GPT-6.x requires it for tool calling) and replace the GPT-5-era entries in `config/llm_providers.yaml`. Owner-approved mapping (2026-11-19): gpt-5.2 → `gpt-6.2-sol` (new default), gpt-5-mini → `gpt-6.1-terra`, gpt-5-nano → `gpt-6-luna`, plus `gpt-6.2-astra` (premium) | Owner request 2026-11-19 — [H6 spec](specs/hardening_H6_spec.md), [report](specs/hardening_H6_report.md) |
| **H7** | Confirm keeps the run's model; untracked edits survive restore/reload | `/agent/confirm` resumes with the provider, model and key the run started with; `DocumentModel.to_dict` persists untracked-edit and Stet-edited-thread records so checkpoint restore and session reload no longer drop untracked edits from the saved file | H5/H6 reports §7; owner 2026-11-19 — [H7 spec](specs/hardening_H7_spec.md), [report](specs/hardening_H7_report.md) |
| **H8** | Exit re-pilot 2026-11-22 fixes | Tracked deletion of a citation keeps the field (as a deleted field) and no longer misplaces later tracked changes (the Word repair prompt); each edit keeps its own revision date; restoring unsaved edits from an earlier session is shown with a discard action | Exit re-pilot 2026-11-22 — [H8 spec](specs/hardening_H8_spec.md), [report](specs/hardening_H8_report.md) |
| **H9** | Re-run review 2026-11-22 fixes | Saving no longer deletes paragraphs the model doesn't represent (table-cell continuation paragraphs, text-box labels); untracked paragraph deletions reach the file; table cell text matches the document, complex cells are read-only, simple cells can be cleared; `read_file` shows PDF form fields | Re-run review 2026-11-22 — [H9 spec](specs/hardening_H9_spec.md), [report](specs/hardening_H9_report.md) |
| **H10** | Comment locations for the agent | `list_comments` returns each comment's paragraph (and end paragraph for ranges across paragraphs or table cells), the text of cross-cell ranges, table row/header context and point-comment context; the parser keeps the real end offset of cross-paragraph ranges | Exit re-pilot 2026-11-23 — [H10 spec](specs/hardening_H10_spec.md), [report](specs/hardening_H10_report.md) |
| **H11** | Decode `\uXXXX` escapes in model output | A model writing `≥` as the literal text `\u2265` no longer puts that text in the document; `restore` decodes such escapes on both providers | Local-model pilot 2026-11-27 (after track close) — [H11 spec](specs/hardening_H11_spec.md), [report](specs/hardening_H11_report.md) |
| **H12** | Tool results reach the model with real characters | Tool results are serialised with `ensure_ascii=False`, so mapped characters reach the model as placeholders instead of `\uXXXX` codes (the cause of the H11 defect) | Found during Stage 2 M1 — [H12 spec](specs/hardening_H12_spec.md), [report](specs/hardening_H12_report.md) |
| **H13** | Desktop app expiry as a build-time setting | Packaged app builds never expire unless built with `STET_EXPIRES=YYYY-MM-DD`; the passed hard-coded date (2026-05-01) is removed | Found during Stage 2 M4 — [H13 spec](specs/hardening_H13_spec.md), [report](specs/hardening_H13_report.md) |
| **H14** | Paragraph changes the way Word records them | Tracked `move_paragraph` of an edited paragraph follows Word (move, or deletion + insertion when it holds a deletion) instead of being refused; paragraphs added or removed by `edit_paragraph` have tracked paragraph marks and keep the original's style; untracked blank-line edits no longer lose the new paragraph; several new paragraphs keep their order | Owner review of Stage 2 M5 — [H14 spec](specs/hardening_H14_spec.md), [report](specs/hardening_H14_report.md) |
| **H15** | Characters next to a citation escaped twice | `<`, `>` and `&` written next to a citation are saved as written (were shown as `&lt;` etc. in Word); `split_paragraph` and `format_text` refuse with `text_mismatch` instead of acting at the wrong place if the working copy differs from the text the agent saw | Owner's Claude Desktop run 2026-12-02 — [H15 spec](specs/hardening_H15_spec.md), [report](specs/hardening_H15_report.md) |
| **H16** | Edits next to author-year citations; paragraphs holding a text box | Edits in paragraphs whose citation shows more characters than its placeholder no longer leave stray text; a kept citation is no longer deleted and re-inserted (appends, words joined to it); body and cell paragraphs holding a text box read their own text once and are edited around the box, which is kept | Stage 3 M4 findings — [H16 spec](specs/hardening_H16_spec.md), [report](specs/hardening_H16_report.md) |
| **H17** | Text boxes the agent can see | A text box shows as a `[TEXT_BOX_n]` marker the agent keeps, moves or removes, so editing the word next to a box no longer moves it; a deleted box is written as Word writes it; `add_comment` positions count in the agent's text (comments after a citation or box land on the intended words) | H16 report review — [H17 spec](specs/hardening_H17_spec.md), [report](specs/hardening_H17_report.md) |
| **H18** | Comment and paragraph ids in Word's range | New comment `durableId` values stay below `0x7FFFFFFF` (about half were above it, and Word collapsed those comments to a point); out-of-range ones on Stet's comments in existing files are replaced when Stet saves (comments by others are never changed); new `textId` values stay below `0x80000000` | H17 Word check — [H18 spec](specs/hardening_H18_spec.md), [report](specs/hardening_H18_report.md) |
| **Exit** | Mini re-pilot | Owner runs one real-manuscript task in the desktop app; then Stage 2 planning | Complete 2026-11-23: full re-pilot and table-only re-run both opened cleanly in Word; remaining issues recorded under [Known gaps](#known-gaps) |

Each milestone gets a spec + report under `docs/specs/` (`hardening_H{N}_spec.md` / `_report.md`).
H2 and H3 specs are written when their turn comes (not now).

## 4. Out of scope for this track

- Stage 2 (MCP) itself, Stage 3 features (tables, images, accept/reject UI, headings, multi-tab).
- Paragraph **splits** keeping multi-run formatting (Tier 3 audit "`split_paragraph` collapses formatting").
- Flexible document selection / `@`-mentions; save-anywhere dialog; dependency pinning; card-UI removal.
- Agent-run performance work (streaming, prompt caching, parallel tool calls).

## Known gaps

Accepted limitations the owner wants resolved eventually. They are not hardening milestones; each is carried into
the planning of the stage that owns it and must be picked up there or explicitly re-deferred. Table gaps belong to
roadmap Stage 3 ([Tables](agentic_stet_roadmap.md#tables)); Stage 2 (MCP) only moves the existing tools.

| Gap | Today's behaviour | Recorded |
|-----|-------------------|----------|
| **Complex table cells are not editable.** ~~A cell with several paragraphs or a field~~ resolved by [Stage 3 M4](specs/stage3_M4_report.md) (2026-12-02); ~~a cell paragraph holding a text box~~ resolved by [H16](specs/hardening_H16_report.md) (2026-12-02). Still open: nested tables. | Cells with several paragraphs, citation fields or text boxes are edited paragraph by paragraph (a text box shows as a `[TEXT_BOX_n]` marker since H17; the text inside it is not editable and is saved unchanged); a nested table's text is not in the model and is saved unchanged. | H9 (owner decision 2026-11-22, [spec §7](specs/hardening_H9_spec.md#7-decisions-owner-2026-11-22)); narrowed by Stage 3 M4 and H16 (owner decisions 2026-12-02) |
| **Table structure cannot be changed.** ~~Adding or deleting rows, deleting a table~~ resolved by [Stage 3 M5a](specs/stage3_M5_report.md) (2026-12-03). Still open: adding or deleting columns, merging or splitting cells (M5b), creating a table, layout and style. | The agent reads a table as a grid and edits cell text and rows through it, as tracked changes. For columns, merges and splits it replies with what to change and leaves it to the user in Word. | Exit re-pilot 2026-11-23, table-only re-run (comments asking to delete a row, drop an alternative table layout, and pool rows across TNM editions); narrowed by Stage 3 M5a (owner decisions 2026-12-03) |
| **Adding new citations.** The agent cannot insert an EndNote (or other) citation for a reference not already cited. | References the agent wants to add appear as plain text (author, title); the user inserts the citation in Word. Owner: needs trial and error to get right (it often fails in Claude's own UI). Stage not yet assigned. | H9 (owner decision 2026-11-22) |
### Minor backlog

Agent observations from the milestone reports, recorded at close (owner decision 2026-11-23). These are
nice-to-haves, not owner requirements; none blocks Stage 2. Any of them becomes work only if the owner picks it.

| Item | Source |
|------|--------|
| The agent can edit text inside the EndNote bibliography field; EndNote overwrites it on the next citation update. | [H10 report §7](specs/hardening_H10_report.md) |
| The workspace comment panel (`routes/workspace.py`) quotes from the start paragraph only, so comments spanning table cells show an empty quote. Could reuse `_anchor_location` from `src/agent/tools.py`. | [H10 report §7](specs/hardening_H10_report.md) |
| ~~Diff churn around citations: changing a word or punctuation next to an unchanged citation deletes and re-inserts the citation as tracked changes.~~ Resolved by [H16](specs/hardening_H16_report.md) (2026-12-02). | [H8 report §7](specs/hardening_H8_report.md) |
| ~~Comment `textId` values ≥ `0x80000000` are outside the range Word writes (not known to cause problems).~~ New ones resolved by [H18](specs/hardening_H18_report.md) (2026-12-03); existing ones are left as they are. | [H8 report §7](specs/hardening_H8_report.md) |
| ~~A comment `durableId` ≥ `0x80000000` (about half of Stet's new comments) makes Word collapse the comment to a point at the end of its range; the comment text is kept.~~ Resolved by [H18](specs/hardening_H18_report.md) (2026-12-03). | [H17 report §5](specs/hardening_H17_report.md#5-observations-not-changed) |
| Checkpoint labels truncate so that several look identical. | H7 report; [H8 report §7](specs/hardening_H8_report.md) |
| `remove_element`'s docstring says it removes the whole table for a cell; the code removes nothing. | [H9 report §7](specs/hardening_H9_report.md) |
| `apply_revision_from_plain_text` uses `print` instead of logging for "Failed to apply edit". | [H9 report §7](specs/hardening_H9_report.md) |
| The agent prompt does not mention read-only complex cells (since H16: only cells recorded in work saved before Stage 3 M4); the agent learns about them only from the `unsupported` error. | [H9 report §7](specs/hardening_H9_report.md) |
| An untracked deletion of a paragraph holding one end of a cross-paragraph comment removes that end's marker. Untested; untracked deletions are rare. | [H9 report §7](specs/hardening_H9_report.md) |

## 5. Process

Same as Stage 1. The always-applied scope rule (`.cursor/rules/stage1-scope.mdc`) is extended so that during
this track the **active spec** is `docs/specs/hardening_H{N}_spec.md`; the quality rule (full suite, 0
warnings, tests for new public functions, `/legacy` card UI must keep working) applies unchanged.
