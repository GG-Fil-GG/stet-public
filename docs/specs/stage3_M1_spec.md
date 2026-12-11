# Stage 3 M1 Spec: Text formatting

**Status:** Approved 2026-12-01
**Plan:** [Stage 3 plan](../stage3_implementation_plan.md) M1 · **Decision:** decision log 2026-12-01, "Text formatting
in scope, first in Stage 3" · **Rule:** Stet mimics Word's behaviour (2026-11-28).

---

## 1. Goal

The agent (in the app and over MCP) can (a) write comments and replies with bold, italic and highlighted text, and
(b) apply or remove bold, italic, underline, superscript, subscript and highlight on text in a paragraph, recorded as
Word's own tracked formatting change.

## 2. Findings

**Today:**
- New comments and replies are written as one plain run (`_build_comment_element`); the parser reads comment text as
  plain text. Existing comments are kept verbatim on save.
- The agent has no way to set formatting: `edit_paragraph` takes plain text (inserted text inherits nearby
  formatting, H1). The legacy card UI's formatting export path is fed only by its editor and is not touched here.
- The parser already reads bold, italic, underline, superscript, subscript and highlight into `RunFormatting`;
  `read_paragraph`'s `formatting_summary` lists all but highlight.

**How Word records formatting** (checked 2026-12-01 in Word with Track Changes on, saved XML read):
- Bold, italic, superscript and highlight are all recorded the same way: the run is split at the range ends, the new
  property is set in `w:rPr`, and `w:rPrChange` (id, author, date) holds a copy of the previous run properties (here
  `<w:rPr/>`). Highlight is tracked like the others.
- Inside another author's insertion, the same `w:rPrChange` is added to the runs inside `w:ins`.
- Bold and then un-bold of the same text leaves no change at all: when the properties are back to the recorded ones,
  `w:rPrChange` is removed.

## 3. Scope

### 3.1 Formatting in comments and replies

- `add_comment_reply` and `add_comment` accept a small markup in `text`: `**bold**`, `*italic*`, `==highlight==`
  (yellow), nestable (e.g. `**==MW response:==**`). Only paired markers count; anything else stays literal text.
  A backslash before a marker character makes it literal (`\*`).
- The markup is parsed in the tools (not the serializer), so the legacy card UI and other callers are unaffected.
  The comment keeps its plain text in `Comment.text` (markers removed), as read back after saving, and the formatted
  pieces in a new `Comment.text_segments` (text + bold/italic/highlight), saved in `to_dict` / `from_dict`.
- `_build_comment_element` writes one run per segment (`<w:b/>`, `<w:i/>`, `<w:highlight w:val="yellow"/>`); without
  segments it writes the plain run as today.
- The tool result includes the plain `text` as posted.

### 3.2 `format_text` tool

`format_text(para_id, text, bold=None, italic=None, underline=None, superscript=None, subscript=None,
highlight=None, all_occurrences=False, track_changes=True, author=…)`

- `text` is matched in the paragraph's text as `read_paragraph` returns it. It must occur once, unless
  `all_occurrences=True` (every occurrence in the paragraph, e.g. a gene name). Not found → `not_found`; several
  without `all_occurrences` → `invalid_argument` with the count.
- Each property is `true` (set), `false` (remove) or omitted (unchanged); at least one is required.
  `highlight` is a Word highlight colour name (`yellow`, `green`, `cyan`, `magenta`, `blue`, `red`, `darkBlue`,
  `darkCyan`, `darkGreen`, `darkMagenta`, `darkRed`, `darkYellow`, `darkGray`, `lightGray`, `black`) or `"none"`.
  `superscript` and `subscript` cannot both be `true`.
- Written as Word does (§2): runs split at the range ends, properties set, `w:rPrChange` with the previous run
  properties when tracked; a run that already has `w:rPrChange` keeps its recorded original, and the change is
  removed when the properties end up equal to it. Runs inside insertions and hyperlinks are formatted too; deleted
  text is skipped. Untracked: properties set directly, no `w:rPrChange`.
- Built on the M5 rebase (`apply_structure_change`, `{state_dir}/base/`). Refused as the M5 tools refuse (tables
  and other non-body paragraphs, pending paragraph-mark revisions, moved text), and when the text overlaps a citation
  or other field (`invalid_argument`).
- Result: `para_id`, `text`, the number of occurrences formatted, the properties applied, `track_changes`, `author`.
- Registered for the app's agent and over MCP (20 tools); `.mcpb` manifest updated; `dist/stet-mcp` and the `.mcpb`
  rebuilt.

### 3.3 Reading and guidance

- `read_paragraph`'s `formatting_summary` adds `highlight`.
- App prompt, MCP instructions details and tool descriptions: one rule each — use `format_text` for formatting
  changes (never retype text to change formatting); comment markup as above. The MCP instructions' first 512
  characters are unchanged.

### 3.4 Tests

- Comment markup: parsing (bold, italic, highlight, nesting, unpaired and escaped markers); saved `comments.xml`
  runs; plain text after reparse; `to_dict` round trip; legacy path unchanged.
- `format_text`: each property, set and remove; range inside one run, across runs, inside an existing insertion and
  a hyperlink; `all_occurrences`; existing `w:rPrChange` kept and removed when reverted; untracked; refusals (field,
  table, not found, ambiguous, no properties, super+sub); reject-all restores the original run properties and
  accept-all keeps the new ones (helper applying Word's rules to `w:rPrChange`).
- Over MCP: tool listed; a format + save round trip.
- Full suite stays green (baseline 1284 passed, 7 skipped, 0 warnings).
- Manual check in Word (AppleScript): revision list shows the formatting changes; accept all / reject all.

## 4. Out of scope

- Fonts, sizes, colours other than highlight, strikethrough, paragraph formatting (alignment, spacing, indents);
  styles stay with `set_paragraph_style`.
- Formatting in table cells (until Stage 3 M4), headers, footers, footnotes.
- Changing formatting of existing comments, or markup in `edit_paragraph` text.
- Showing comment formatting in Stet's viewer (it shows plain text); the legacy card UI.

## 5. Deliverables

Code and tests as above; `docs/specs/stage3_M1_report.md`; glossary (`format_text`, comment markup,
`Comment.text_segments`); decision log if a choice arises; Stage 3 plan status; user guide note; builds rebuilt.
