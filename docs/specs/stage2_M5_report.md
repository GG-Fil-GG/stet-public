# Stage 2 M5 Report: Paragraph structure tools

**Spec:** [stage2_M5_spec.md](stage2_M5_spec.md) · **Status:** complete 2026-11-27

## Outcome

Six new tools, in Stet's app and over MCP, change paragraph structure as Word's own revisions: `split_paragraph`,
`merge_paragraphs`, `insert_paragraph`, `delete_paragraph`, `move_paragraph`, `set_paragraph_style`. Checked in
Microsoft Word (via AppleScript on the saved files): the files open without repair; accept-all gives the intended
structure and reject-all the original paragraphs, order and styles; on the pilot document `test.docx` a split of the
Discussion paragraph is one revision (34 → 35 paragraphs after accept) and both EndNote citation fields survive.

## What changed

- `src/document_model/structure.py` (new): rebase (`apply_structure_change`: save to a base copy, XML transform,
  parse back into the same `DocumentModel`), the six transforms, `StructureDocument` (id allocation, styles),
  `StructureError`, `prune_base_copies`, `citation_placeholders`.
- `src/agent/tools.py`: the six tool functions; `read_paragraph` / `find_in_document` report the style **name** and
  `read_paragraph` adds `mark_revision` (+ a note) when a structure change is pending; `edit_paragraph` refuses a
  paragraph with moved text; `style_name`.
- `src/agent/tool_schemas.py`, `src/agent/registry.py`: schemas and entries (`requires_state_dir`, `mutating`);
  `edit_paragraph`'s description points to the paragraph tools.
- `src/agent/loop.py`: `state_dir` (default `<workspace>/.stet`), injected into tools that need it;
  `src/routes/workspace.py` passes the session's `.stet/`.
- `src/mcp_server/server.py`: six names added to `MCP_TOOL_NAMES`; `state_dir` = `.stet/mcp/`.
  `guidance.py`: one rule after the first 512 characters (instructions now 1,922 characters; limit 2,500);
  `open_document`'s description mentions the paragraph tools. `packaging/mcpb/manifest.json`: six tools listed.
- `src/document_model/parser.py`: `Paragraph.style_id` from `pStyle`; `mark_revision`; `moveTo` text read as visible
  and `moveFrom` text as deleted (`has_moved_text`); paragraph styles from `styles.xml` into `model.styles`
  (`parse_paragraph_styles`). `paragraph.py`: the two new fields, saved in `to_dict`.
- `src/workspace/state.py`: unused base copies pruned when a document is opened.
- `src/agent/prompts.py`: one sentence pointing to the paragraph tools.
- `test_data/synthetic/structure.docx` (new, synthetic): headings, bold run, EndNote-style field, a comment spanning
  two paragraphs, a tracked insertion by "Reviewer".

## Tests

- `tests/test_paragraph_structure_tools.py` (new, 61 tests): each tool tracked and untracked, with an accept-all /
  reject-all helper applying Word's rules to the saved XML; formatting, citation field and comment preservation;
  refusals; reading (style names, `mark_revision`, moved text); composition (edit → split → edit → merge → save,
  original unchanged); checkpoint restore and unsaved-work restore after a restart; base-copy pruning; registry,
  loop and MCP wiring (MCP state under `.stet/mcp/base/`).
- Updated tool lists in `tests/test_agent_tools.py` and `tests/test_mcp_server.py`.
- **Full suite: 1268 passed, 7 skipped (the opt-in live/local tests), 0 warnings** (was 1206).
- `dist/stet-mcp` and `dist/stet-2.0.0-darwin-arm64.mcpb` (74.9 MB) rebuilt; the packaged binary lists 19 tools and
  splits a paragraph over stdio.

## Limitations (as designed)

- After a paragraph tool, Stet's earlier edits from the session are ordinary tracked changes in the base copy:
  `resolve_tracked_changes` can resolve them, the viewer shows them as existing changes, and an export with
  `include_track_changes: false` still carries them.
- `add_comment_reply`'s `thread_edited` check after a rebase sees only edits made with `addresses_thread_id`
  (kept across the rebase); an edit without it made before the rebase no longer counts.
- A tracked move of a paragraph that has tracked changes is refused (move first, then edit; or move untracked).
- `set_paragraph_style` accepts only styles defined in the document's `styles.xml`. Word adds built-in styles such
  as "Heading 2" to that file only once used, so in a document without any Heading 2 yet, "Heading 2" is refused
  (with the list of available styles).
- Paragraph-mark revisions and moves are resolved in Word, not by `resolve_tracked_changes`.

## Observations (for the owner; not acted on)

- `edit_paragraph` with `\n\n` or empty text still produces paragraph insertions/deletions whose paragraph marks are
  untracked (spec §6); these paths could now be routed through the paragraph tools.
- Word shows the synthetic fixture and Stet's base copies in "Compatibility Mode" when the source has no
  `settings.xml` compatibility setting; this comes from the source file, not from the tools.
- The `.mcpb` version is still 2.0.0, so Claude Desktop may need the extension removed and reinstalled to pick up
  the new tools (noted in the user guide).
