# Stage 3 Implementation Plan — Preview and revision completeness

**Status:** Approved 2026-12-01 · M1 (text formatting) complete 2026-12-01 ([report](specs/stage3_M1_report.md)) ·
M2 (preview spike) complete 2026-12-02 ([report](specs/stage3_M2_report.md)): docx-preview as the live
preview, LibreOffice page view on demand (decision log 2026-12-02) · M3 (preview and retiring hand-editing)
complete 2026-12-02 ([report](specs/stage3_M3_report.md)) · M4 (tables: complex cells) complete
2026-12-02 ([report](specs/stage3_M4_report.md)): every cell paragraph editable, text-box cells and nested tables
still read-only (decision log 2026-12-02) · Hardening H16 complete 2026-12-02
([report](specs/hardening_H16_report.md)): author-year citation edits fixed, text-box paragraphs (body and cell)
editable around the box · Hardening H17 complete 2026-12-03 ([report](specs/hardening_H17_report.md)): text boxes
shown to the agent as `[TEXT_BOX_n]` markers, comment positions count in the agent's text · Hardening H18 complete
2026-12-03 ([report](specs/hardening_H18_report.md)): comment and paragraph ids in Word's range, so comments cover
their words in Word · M5a (tables: the table grid) complete 2026-12-03 ([report](specs/stage3_M5_report.md)):
tables read and edited as a grid, cell text and rows as tracked changes, row changes accepted and rejected (decision
log 2026-12-03)
**Roadmap:** [Stage 3 — Preview and revision completeness](agentic_stet_roadmap.md#stage-3-preview-and-revision-completeness)
**Process:** as before: one spec per milestone (`docs/specs/stage3_M{N}_spec.md`) → owner approval → implement →
full suite (0 warnings) → report, glossary, decision log, this plan → commit and push.

---

## 1. Goal

The agent can make the formatting and table changes that real reviewer rounds ask for, all as tracked changes Word
opens cleanly, and the user sees the document in Stet as Word would show it (read-only).

**Done when:** on the synthetic test document and one real manuscript, the agent (in the app and from Claude
Desktop) applies the requested formatting and table changes as tracked changes, replies use the owner's house style
(bold, highlighted "MW response:"), the saved copy opens in Word without repair, and the preview shows it close to
Word.

## 2. Milestones

| # | Milestone | Scope (one line) | Est. |
|---|-----------|------------------|------|
| **M1** | Text formatting | Bold, italic and highlight in comments and replies; a `format_text` tool that applies or removes bold, italic, underline, superscript, subscript and highlight on a piece of text as a tracked formatting change; in the app and over MCP | 4–6 days |
| **M2** | Preview spike | Evaluate LibreOffice headless rendering (fidelity of tracked changes and comments, render time, size, bundled vs separate install, macOS and Windows) against the current HTML view kept read-only and a browser-side renderer; ends with an owner decision (a new dependency needs approval) | 2–3 days |
| **M3** | Preview and retiring hand-editing | Build the chosen preview; decide what stays interactive; remove workspace hand-editing (tag `editable-viewer-final` first) | 1–2 weeks (depends on M2) |
| **M4** | Tables: complex cells | A table model that holds every paragraph of a cell, so cells with several paragraphs, fields or text boxes can be read and edited (the H9 gap) | ~1 week |
| **M5a** | Tables: the table grid | Read a table as a text grid; through the grid edit cell text and add and delete rows; delete a whole table; all as tracked changes as Word writes them; accept and reject row changes ([spec](specs/stage3_M5_spec.md)) | ~1 week |
| **M5b** | Tables: columns, merges, splits | Delete and insert columns, merge and split cells, through the same grid; Word tracks none of these, so the spec decides between untracked-only and leaving them out | own spec |
| **M6** | Stage 3 pilot | Owner runs the test document and a real manuscript in the app and from Claude Desktop; review against known answers | owner run + review |

Optional items (table creation, layout and style; accept/reject UI; page and section breaks
([roadmap](agentic_stet_roadmap.md#page-and-section-breaks-optional)); images in the HTML view; multi-tab; comment
margins; headings outline; reference file previews) only if the owner picks them; each gets its own spec.

### Milestone details

**M1 — Text formatting** (detail settled in the M1 spec)
- *Comments and replies:* the text parameter of `add_comment_reply` and `add_comment` accepts a small markup for
  bold, italic and highlight (exact form decided in the spec, e.g. `**bold**`, `*italic*`, `==highlight==`); written
  as formatted runs in `comments.xml`; plain text elsewhere (reading comments back shows the markup or plain text, as
  the spec decides).
- *Text:* `format_text(para_id, text, bold/italic/underline/superscript/subscript/highlight, track_changes=True)`;
  `text` must occur once in the paragraph (as in `split_paragraph`); tracked as `w:rPrChange` with the previous run
  properties, as Word records a formatting change; untracked sets the properties directly. Built on the M5 rebase
  (`apply_structure_change`). Refused in fields/citations and in tables (until M4), as the M5 tools are.
- Guidance and tool descriptions (app prompt, MCP instructions) mention both; the `.mcpb` and `stet-mcp` are
  rebuilt.
- Verified in Word: "Formatted: Bold" etc. in the revision list; reject restores the original formatting.

**M2–M5** — as in the roadmap; specs written when their turn comes.

## 3. Out of scope for Stage 3

- Fonts, font sizes, colours other than highlight, paragraph spacing and indents (styles are already covered by
  `set_paragraph_style`).
- Anything outside the [scope boundary](agentic_stet_roadmap.md#scope-boundary): authoring, Excel/PowerPoint
  editing, hand-editing in Stet, agent-run scripts.
- Distribution work (code signing, a ChatGPT installer, plugin listings) and the postponed ChatGPT half of the
  Stage 2 pilot; tracked separately (decision log, 2026-11-28 and 2026-12-01).
- The legacy card UI (unchanged).

## 4. Quality gates

Unchanged ([quality rule](../.cursor/rules/stage1-quality.mdc)): full suite before every commit, 0 warnings (baseline
1626 passed, 7 skipped, after M5a); every new public function tested; the legacy card UI and `/workspace` tests keep passing
(until M3 retires workspace hand-editing by spec). New names go in the glossary. Changes to the document format are
verified in Word, as in M5 and H14.

## 5. Risks

- **Formatting markup in comments confuses models** (literal asterisks in replies). Mitigated by a small, documented
  markup and tests; the pilot checks it.
- **The preview spike may favour a large dependency** (LibreOffice ~500 MB). The spike ends with an owner decision;
  keeping the HTML view read-only is the fallback.
- **The table model change (M4) touches the parser and serializer** used everywhere. Done after M1–M3 so the preview
  can show table results; covered by the existing table tests plus new ones.
