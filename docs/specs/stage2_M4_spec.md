# Stage 2 M4 Spec: Packaging and client setup

**Status:** Approved 2026-11-27 (separate `stet-mcp` executable; no expiry date)
**Plan:** [Stage 2 implementation plan](../stage2_implementation_plan.md) · **Depends on:** M3

---

## 1. Goal

A user without Python can connect Stet to Claude Desktop (install one `.mcpb` file, pick a folder) and to the
ChatGPT desktop app (one MCP server entry), following a short guide. Built and verified on macOS; Windows steps
documented.

## 2. Findings (checked 2026-11-27)

- **The desktop app** (`desktop_app.py`, `Stet.spec`) is a PyInstaller one-file, windowed build (`console=False`)
  that opens a pywebview window and starts FastAPI. In windowed builds PyInstaller sets `sys.stdout`/`sys.stderr`
  to `None` on Windows, so a stdio MCP server cannot run from that executable there. A one-file build also unpacks
  itself on every start.
- **Beta date check:** `desktop_app.py` refuses to start a packaged build after 2026-05-01
  (`_check_system_requirements`). That date has passed, so a fresh build of the app would show the "beta expired"
  window today.
- **Claude Desktop extensions (`.mcpb`):** a ZIP with `manifest.json` (current schema `manifest_version` "0.4";
  unknown keys rejected). `server.type: "binary"` runs a self-contained executable shipped inside the bundle;
  `mcp_config.command`/`args` support `${__dirname}` and `${user_config.<key>}`; a `user_config` entry of
  `type: "directory"` shows a native folder picker. Claude appends `.exe` on Windows. A `.mcpb` holds one
  platform's binary unless several are shipped. ([MCPB manifest](https://github.com/modelcontextprotocol/mcpb/blob/main/MANIFEST.md);
  Anthropic's v0.4 schema notes.) Directory listing of `.mcpb` files is deprecated; users install the file
  themselves.
- **ChatGPT desktop app:** MCP servers are shared with Codex and configured in Settings → MCP servers (STDIO:
  command and arguments) or `~/.codex/config.toml` (`[mcp_servers.<name>]`: `command`, `args`, `cwd`,
  `startup_timeout_sec`, default 10 s). ([ChatGPT MCP docs](https://learn.chatgpt.com/docs/extend/mcp))
- **Build tools:** PyInstaller 6.18 is in the project venv (not in `requirements.txt`, as for the app). Importing the
  MCP server takes ~0.4 s; Stet's MCP server makes no model calls and needs no API key.

## 3. Scope

### 3.1 `stet-mcp`: a separate command-line executable

- Entry script `stet_mcp.py` (repository root): calls `src.mcp_server.__main__.main()`; the help text names the
  program `stet-mcp`.
- `StetMCP.spec`: PyInstaller **one-folder**, **console** build named `stet-mcp` (fast start, stdio available on
  every platform); no pywebview, FastAPI, templates or static files. Output `dist/stet-mcp/`.
- No beta date check (owner, 2026-11-27).
- `--version` prints the version (from `pyproject.toml`'s `version`, recorded at build time); the server reports
  the same version to clients at connection.
- The desktop app and `Stet.spec` are unchanged.

### 3.2 Claude Desktop extension

- `packaging/mcpb/manifest.json` (manifest 0.4): name `stet`, display name "Stet", description, author, version,
  `server.type: "binary"`, `entry_point: "server/stet-mcp/stet-mcp"`,
  `mcp_config: {"command": "${__dirname}/server/stet-mcp/stet-mcp", "args": ["--root", "${user_config.folder}"]}`,
  `user_config.folder` (`type: "directory"`, required, title "Manuscript folder"),
  `compatibility.platforms` set to the build's platform, and the tool list (names and one-line descriptions).
- `scripts/build_mcpb.py`: `build_mcpb(binary_dir, out_path, version, platform)` writes the `.mcpb` ZIP (manifest
  with version and platform filled in, plus `server/stet-mcp/…` with executable permissions kept). Command line:
  `python scripts/build_mcpb.py` → `dist/stet-<version>-<platform>.mcpb`. No new dependency (standard-library
  `zipfile`); `npx @anthropic-ai/mcpb validate` is run during verification if available, not required by the
  build.

### 3.3 ChatGPT desktop app

- The guide gives both ways: Settings → MCP servers (STDIO, command = path to `stet-mcp`, arguments
  `--root <folder>`) and a `config.toml` snippet with `startup_timeout_sec = 30`.

### 3.4 User guide `docs/connect_claude_chatgpt.md`

Build (developer), install, choose the folder, first prompt, where saved copies go, how unsaved work and checkpoints
are kept (`.stet/mcp/`), where client logs are, troubleshooting (server not listed, startup timeout, macOS
"unidentified developer" for binaries copied from another machine), and Windows build steps (not verified). Dated,
since both clients change their MCP setup often.

### 3.5 Tests

- `tests/test_mcp_packaging.py`:
  - the manifest template parses and has the required 0.4 fields; command and `entry_point` point at the same
    file; `--root` comes from the required `directory` setting; its tool list equals `MCP_TOOL_NAMES`;
  - `build_mcpb` on a fake binary folder writes a ZIP with `manifest.json` (version and platform filled in) and the
    binary at `server/stet-mcp/stet-mcp` with its executable bit;
  - `stet_mcp.main(["--version"])` prints the version; `--root` on a missing folder exits non-zero.
- The server reports `version` at initialisation (in-memory client).

### 3.6 Verification on macOS (by the agent, recorded in the report)

- Build `dist/stet-mcp/` with PyInstaller; start it with the SDK's stdio client on a temporary folder; list tools;
  open → edit → save a copy of the synthetic `test.docx`; measure cold and warm start times.
- Build the `.mcpb`; validate it with `npx @anthropic-ai/mcpb validate` if available.
- Build outputs (`dist/`, `build/`) are not committed.

## 4. Out of scope

- Code signing and notarisation (macOS), Windows signing; distribution through plugin directories.
- Changing the desktop app, `Stet.spec` or its beta date check (reported, not changed).
- A Windows build (steps documented only) and Intel/Universal macOS builds.
- An `--mcp` mode inside the desktop app (replaced by the separate executable, owner 2026-11-27).
- Remote/HTTP access, chatgpt.com in the browser.

## 5. Acceptance

- New tests pass; full suite green with 0 warnings (baseline 1181 passed, 7 skipped).
- macOS verification (§3.6) passes.
- Owner check (part of M5 preparation): install the `.mcpb` in Claude Desktop and add the ChatGPT entry following
  the guide; both list Stet's tools.

## 6. Deliverables

- `stet_mcp.py`, `StetMCP.spec`, `packaging/mcpb/manifest.json`, `scripts/build_mcpb.py`, small change to
  `src/mcp_server/__main__.py`/`server.py` (program name, `--version`, server version), tests.
- `docs/connect_claude_chatgpt.md`; `docs/specs/stage2_M4_report.md`; glossary; decision log (separate
  executable instead of an app mode); plan status updated.
