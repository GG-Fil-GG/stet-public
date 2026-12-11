# Stage 3 M1 Report: Text formatting

**Spec:** [stage3_M1_spec.md](stage3_M1_spec.md) · **Date:** 2026-12-01 · **Status:** Complete

## 1. Outcome

- **Comments and replies** take a small markup: `**bold**`, `*italic*`, `==highlight==` (yellow), nestable, so
  `**==MW response:==** Done.` gives the owner's house style. Only paired markers count; `\*` and `\=` are literal;
  `2*3*4`, `p<0.05*` and `x == y` stay as written. The comment's plain text is what reads back after saving.
- **`format_text`** sets or removes bold, italic, underline, superscript, subscript and highlight on exact text in a
  paragraph (once, or every occurrence with `all_occurrences`). Tracked, it is written as Word writes a formatting
  change: runs split at the text's ends, the property set, `w:rPrChange` holding the previous run properties.
  Formatting text and then putting it back leaves no change, as in Word. In the app's agent and over MCP (20 tools).
- `read_paragraph`'s `formatting_summary` reports `highlight`.

## 2. Verified in Microsoft Word

A file with five Stet formatting changes (italic across three runs including an already bold word, bold partly
inside a co-author's insertion, superscript + highlight, underline), one untracked bold, and a formatted reply was
opened in Word (AppleScript):

| Check | Result |
|---|---|
| Revision list | 5 "property" revisions by Stet, plus the Reviewer's insertion; text and ranges as intended |
| Accept all | New formatting kept, no revisions left |
| Reject all | Original formatting back ("common" bold again, nothing else formatted except the untracked bold) |
| Reply formatting | "MW response:" bold and yellow-highlighted, "as asked" italic, the rest plain |

## 3. Changes

- `src/document_model/comments.py`: `parse_comment_markup(text) -> (plain, segments | None)`; `Comment.text_segments`
  (saved in `to_dict` / `from_dict`).
- `src/document_model/serializer_comments.py`: `_build_comment_element` writes one run per segment
  (`_comment_text_run`); without segments the run is written exactly as before.
- `src/document_model/structure.py`: `format_text_xml` (split runs at the range ends, then `_format_run` per run:
  set or remove the properties in `w:rPr` order, add `w:rPrChange` with the previous properties, keep an existing
  one's recorded original, remove it when the properties return to it); `HIGHLIGHT_COLORS`.
- `src/document_model/parser.py`: reads `w:highlight` into `RunFormatting.highlight` (see §5, first point).
- `src/agent/tools.py`: `format_text`; `add_comment` / `add_comment_reply` parse the markup and return the plain
  `text`; `read_paragraph` adds `highlight`.
- `src/agent/tool_schemas.py`, `src/agent/registry.py`: `FormatTextInput` and the tool; the comment tools' text
  descriptions mention the markup.
- `src/mcp_server/server.py` (`MCP_TOOL_NAMES`, 20), `src/mcp_server/guidance.py` (one rule in the details; the first
  512 characters unchanged; `open_document`'s tool list), `src/agent/prompts.py` (one rule),
  `packaging/mcpb/manifest.json`.
- Tests: new `tests/test_text_formatting.py` (61: each property set and removed, several at once, across runs,
  inside an insertion, a hyperlink, around deleted text, `all_occurrences`, existing change kept / removed, no-op,
  untracked, unique revision ids with an edit, refusals; markup parsing, saved runs, plain text after reparse,
  `to_dict`, plain and model-API paths unchanged, formatting kept through a later paragraph change; registry, MCP
  listing, manifest, MCP format + save). Accept-all / reject-all are checked by a helper that applies Word's rules
  to `w:rPrChange`. Tool lists updated in `tests/test_agent_tools.py` and `tests/test_mcp_server.py`.
- Builds: `dist/stet-mcp` and `dist/stet-2.0.0-darwin-arm64.mcpb` (74.9 MB) rebuilt; the packaged binary lists 20
  tools and a `format_text` call over stdio saves the expected `w:rPrChange`.
- Docs: glossary, Stage 3 plan status, user guide (§4), test baseline (quality rule, Stage 3 plan §4).

## 4. Tests

`.venv/bin/python -m pytest tests/`: **1345 passed, 7 skipped, 0 warnings** (baseline 1284). The 7 skips are the
expected opt-in live/local tests.

## 5. Observations (not changed)

- **Spec correction:** the spec said the parser already read highlight; it did not, so `read_paragraph` could not
  report it. The parser now reads `w:highlight` (four lines). Side effects, both matching Word: runs that differ only
  in highlight are no longer merged in the model, and text inserted untracked into highlighted text keeps the
  highlight.
- The parser counts `<w:b w:val="0"/>` as bold and `<w:u w:val="none"/>` as underlined (pre-existing). `format_text`
  itself handles these values correctly; only `read_paragraph`'s summary can be wrong for such runs.
- After a paragraph tool or `format_text` runs, comments are re-read from the base copy, so a new comment's
  `text_segments` are dropped from the model; its formatted runs are already in the base copy's `comments.xml` and
  are saved unchanged (tested).
- Word on macOS cannot "Save as" into `/tmp` from AppleScript without a file-access prompt; the Word check read
  formatting through AppleScript instead of saving.
