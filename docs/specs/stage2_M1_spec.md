# Stage 2 M1 Spec: MCP server skeleton and read-only folder tools

**Status:** Approved 2026-11-27 (includes dependency sign-off for `mcp`)
**Plan:** [Stage 2 implementation plan](../stage2_implementation_plan.md) · **Depends on:** H11

---

## 1. Goal

`python -m src.mcp_server --root <folder>` starts a local MCP server over stdio that an MCP client can connect to,
list Stet's folder-level read tools, and call them, with the same results and the same folder containment as Stet's
agent loop.

## 2. Findings (checked 2026-11-27)

- **SDK:** the official MCP Python SDK is `mcp` 2.3.0 (MIT, Python ≥3.10). In 2.x, `FastMCP` became
  `mcp.server.mcpserver.MCPServer`; the low-level `mcp.server.lowlevel.Server` takes `on_list_tools` /
  `on_call_tool` handlers with explicit JSON input schemas. An in-memory client (`mcp.client`) can connect to a server
  in-process for tests.
- **Install check:** `pip install --dry-run mcp==2.3.0` in the project venv (Python 3.14) reports no conflicts. New
  packages: `mcp`, `mcp-types`, `PyJWT`, `httpx2`, `httpcore2`, `opentelemetry-api`, `sse-starlette`, `truststore`,
  `idna`. Existing `starlette` 0.50, `uvicorn` 0.40, `pydantic` 2.12, `anyio` 4.12 already satisfy it.
- **Registry:** each `ToolSpec` has `name`, `description`, `input_schema` (a Pydantic model), `requires_model`,
  `requires_workspace_root`, `path_args`. The agent loop injects `workspace_root` and resolves `path_args` inside the
  workspace (`AgentLoop._inject`, `resolve_in_workspace`), and validates arguments against the schema.
- The three folder-level read tools need no open document: `list_workspace_files` (root), `read_file` and
  `read_document` (path args).

## 3. Scope

### 3.1 Dependency

- Add `mcp>=2.3,<3` to `requirements.txt` (owner approval of this spec = dependency sign-off, per the architecture
  rule).

### 3.2 Package `src/mcp_server/`

- `server.py`: `build_server(workspace_root: Path) -> Server` builds a low-level MCP server named `stet` whose tool
  list is generated from the registry, **filtered in M1 to** `list_workspace_files`, `read_file`, `read_document`.
  - Tool name, description and input schema (`input_schema.model_json_schema()`) come from the `ToolSpec`
    unchanged.
  - A call validates arguments against the `ToolSpec` input schema, injects `workspace_root` and resolves
    `path_args` inside the folder with the same rules as the agent loop, runs the handler, and returns the result as
    JSON text.
  - `ToolError` (e.g. `outside_workspace`, `not_found`) and invalid arguments return an MCP tool error result whose
    text is the same error JSON the agent loop produces; the server keeps running.
  - Unknown tool names return a tool error.
- `__main__.py`: argument `--root <folder>` (required). Refuses to start, with a message on stderr and a non-zero
  exit code, if the folder does not exist. Runs the server over stdio.
- **Nothing is written to stdout except MCP messages.** Logging goes to stderr. (Anything else on stdout corrupts the
  protocol.)
- **M1 writes nothing to the folder** (no `.stet/` creation, no `workspace.json`).

### 3.3 No change to existing code

The registry, tools, agent loop, routes, app and legacy card UI are not modified. If reusing the loop's argument
checking or injection needs a change to `src/agent/loop.py`, that is reported, not done; M1 re-implements the small
amount needed in `src/mcp_server/`.

### 3.4 Tests (`tests/test_mcp_server.py`)

Using the SDK's in-memory client against `build_server(<synthetic folder>)`:

- the tool list has exactly the three tools, with names, descriptions and input schemas equal to the registry's;
- `list_workspace_files`, `read_file` (text file) and `read_document` (synthetic `.docx`) return the same result as
  calling the tool handler the way the agent loop does;
- a path outside the folder (`../x`, absolute path elsewhere) returns the `outside_workspace` error; a missing file
  returns `not_found`;
- invalid arguments and an unknown tool return tool errors, and a later valid call still works;
- the folder is unchanged after the calls (no `.stet/`).

One subprocess test: start `python -m src.mcp_server --root <folder>` with the SDK's stdio client, list tools, call
`list_workspace_files`, shut down cleanly. `--root` pointing at a missing folder exits non-zero.

## 4. Out of scope (later milestones)

- `open_document` and the document tools, `export_document`, `create_document`, checkpoints, `.stet/mcp/` state,
  the copies-only save rule (M2).
- Server `instructions` and description changes for external models (M3).
- Packaging, `--mcp` mode of the app, Claude/ChatGPT setup (M4).
- HTTP transport, MCP resources or prompts, authentication.

## 5. Acceptance

- New tests pass; full suite green with 0 warnings (baseline 1129 passed, 7 skipped).
- `python -m src.mcp_server --root "<Stet test folder>"` can be added to Claude Desktop (developer setting) or the
  ChatGPT desktop app and lists the three tools — optional owner check, not required for acceptance.

## 6. Deliverables

- `requirements.txt` (`mcp`), `src/mcp_server/__init__.py`, `server.py`, `__main__.py`, `tests/test_mcp_server.py`.
- `docs/specs/stage2_M1_report.md`; glossary (package, `build_server`, `--root`); decision log entry if a choice
  arises; plan status updated.
