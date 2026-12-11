# Stage 2 M1 Report: MCP server skeleton and read-only folder tools

**Spec:** [stage2_M1_spec.md](stage2_M1_spec.md) (approved 2026-11-27)
**Result:** complete. Full suite **1141 passed, 7 skipped, 0 warnings** (baseline 1129 passed).

---

## 1. What changed

- `requirements.txt`: `mcp>=2.3,<3` (installed 2.3.0; also pulled in `mcp-types`, `PyJWT`, `httpx2`, `httpcore2`,
  `opentelemetry-api`, `sse-starlette`, `truststore`, `idna`). No existing package changed version.
- New package `src/mcp_server/`:
  - `server.py`: `build_server(workspace_root)` (low-level `mcp.server.lowlevel.Server` named `stet`),
    `call_registry_tool`, `MCP_TOOL_NAMES` = `list_workspace_files`, `read_file`, `read_document`. Tool name,
    description and schema come from the registry (`ToolSpec.json_schema()`, the same schema the agent loop sends to
    its model).
  - `__main__.py`: `python -m src.mcp_server --root <folder>`; logs to stderr; missing folder → message on stderr,
    exit code 2.
- No existing code changed (registry, tools, loop, routes, app, legacy card UI).

## 2. Tests

`tests/test_mcp_server.py` (12 tests):

- tool list = the three M1 tools, descriptions and schemas equal to the registry's;
- each read tool returns the same result as calling the handler the way the agent loop does; real characters (`≥`)
  in results, not `\u2265`;
- `../` and absolute paths outside the folder → `outside_workspace`; missing file → `not_found`;
- invalid arguments → `invalid_arguments`, unknown tool → `unknown_tool`, and a later valid call works;
- the folder is unchanged after calls (no `.stet/`);
- subprocess over stdio (SDK stdio client): lists tools and calls `list_workspace_files`; missing `--root` folder
  exits non-zero with nothing on stdout.

## 3. Deviations from the spec

- **Argument checking.** The spec said calls are validated "against the `ToolSpec` input schema". The agent loop
  actually checks by binding arguments to the handler's signature (`_check_arguments`, H3), so the server does the
  same, giving identical `invalid_arguments` errors. The schema is still what the client sees.
- **JSON with real characters.** Results are serialised with `ensure_ascii=False`, so `≥` arrives as `≥`. Equivalent
  JSON; chosen so external models never see `\uXXXX` codes (see §5).

## 4. Suite

`.venv/bin/python -m pytest tests/` → 1141 passed, 7 skipped, 0 warnings.

## 5. Related issues found (not fixed — out of scope)

- **Root cause of the H11 defect, in Stet's own agent loop.** `AgentLoop._execute_tool_call` stores tool results
  with `json.dumps(result)` (`src/agent/loop.py`, line 347), whose default escapes every non-ASCII character. So the
  model receives `"aged \u226518 years"` in tool results, and the placeholder protection
  (`unicode_protection.protect`) never sees a `≥` to replace — it is a no-op for tool results on both providers.
  Qwen copied the escape it was shown; GPT models decode it silently. H11 now repairs such escapes on the way back,
  but the fix at the source would be `ensure_ascii=False` at that line (and probably line 218), which would make
  the placeholder protection work as designed. Owner decides whether this becomes a spec.

## 6. What to watch next

- M2 adds `open_document`, the document tools and `.stet/mcp/` state.
- Optional owner check: add `python -m src.mcp_server --root "<folder>"` in Claude Desktop (developer setting) or
  the ChatGPT desktop app (Settings → MCP servers) and see the three tools.
