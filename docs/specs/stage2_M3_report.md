# Stage 2 M3 Report: Guidance for external models

**Spec:** [stage2_M3_spec.md](stage2_M3_spec.md) (approved 2026-11-27; description fixes in the MCP listing only)
**Result:** complete. Full suite **1181 passed, 7 skipped, 0 warnings** (baseline 1177 passed).

---

## 1. What changed

- `src/mcp_server/guidance.py` (new):
  - `INSTRUCTIONS` (1,653 characters): the core rules in the first 481 characters (limit 512), then the remaining
    rules of Stet's system prompt in short form. No `__UNICODE_*__` text (external models get real characters).
  - `DESCRIPTION_OVERRIDES` for `read_document` and `export_document`; `FIELD_DESCRIPTION_OVERRIDES` for
    `export_document.overwrite`.
  - `open_document`'s description and schema, moved from `server.py` unchanged.
  - `INSTRUCTIONS_CORE_LIMIT` (512) and `INSTRUCTIONS_MAX_LENGTH` (2,500), used by the tests.
- `src/mcp_server/server.py`: `build_server` passes `instructions=INSTRUCTIONS`; the tool listing applies the
  overrides.
- Registry, system prompt, agent loop and app unchanged.

### Final instructions text

```
Stet revises existing Word (.docx) manuscripts with real tracked changes. Workflow: open_document, then
list_comments / find_in_document / read_paragraph, then edit_paragraph with the full revised paragraph (tracked by
default; leave author unset), then export_document to a NEW file name (the original is never overwritten). When an
edit answers a reviewer comment, set addresses_thread_id and add a short add_comment_reply. Copy every [CITATION_n]
token and every number exactly.

More rules:
- Never guess a para_id: get it from list_comments, find_in_document or read_paragraph.
- Do not reply to a comment for edits made on the user's direct instruction; leave addresses_thread_id unset there.
- [CITATION_n] stands for a real Word citation field (e.g. EndNote). Drop a token only when deleting the cited
  material. If edit_paragraph returns degraded_citations, redo the edit keeping each token in its original wording.
- Keep every number, year, percentage and statistic exactly, and keep the dash between the two numbers of a range.
  Add no count, percentage or trend the source does not state.
- Tabs and line breaks in a paragraph's text are part of it; keep them.
- Tracked changes already in the document are kept when you edit. Accept or reject them with
  resolve_tracked_changes only when the user asks.
- Ask the user before calling export_document with overwrite=true.
- Write special characters (≥, ±, –) as the characters themselves.
- Reference files in the folder (PDF, spreadsheets, text) are read with read_file; list_workspace_files lists them.
- When finished, give a short summary of what you changed and the name of the saved copy.
```

(Line breaks inside paragraphs above are for display; in the code the first paragraph and each rule are one line.)

### MCP-only descriptions

| Tool / field | Description over MCP |
|---|---|
| `read_document` | Summarize a .docx without opening it (counts, title, author, existing tracked changes). To read or edit a document, call open_document. |
| `export_document` | Save the open document, with its tracked changes and comments, as a copy (.docx) under a new path in the folder. The original file is never overwritten. |
| `export_document.overwrite` | Replace an existing copy at this path. Ask the user before setting this. |

## 2. Tests

`tests/test_mcp_server.py` (47 tests, 4 new, 2 updated):

- the client receives `INSTRUCTIONS` at connection, in-memory and over the stdio subprocess (subprocess test
  updated);
- the first 512 characters contain the core phrases; total length within the limit;
- the overrides appear in the MCP listing and the registry's own descriptions are unchanged (listing test
  updated to expect the overrides);
- no `__UNICODE_` text in instructions, descriptions, schemas, or the results of open → read → edit → read on
  `dash_family.docx`; the real en dash comes back.

## 3. Deviations from the spec

None.

## 4. Suite

`.venv/bin/python -m pytest tests/` → 1181 passed, 7 skipped (the opt-in live/local tests), 0 warnings.

## 5. Related observations (not fixed — out of scope)

- Whether Claude Desktop passes `instructions` to its model is not documented in the sources checked; tool
  descriptions carry the most important rules either way (`edit_paragraph`'s schema covers citations and
  `addresses_thread_id`; `export_document` now covers copies). M5 will show it.

## 6. What to watch next

- M4: packaging (`--mcp --root` mode of the app), Claude Desktop `.mcpb`, ChatGPT desktop config, user guide.
- M5: whether each client's model opens the document first, replies to addressed comments and saves a copy.
