# Stage 2 M4 Report: Packaging and client setup

**Spec:** [stage2_M4_spec.md](stage2_M4_spec.md) (approved 2026-11-27; separate `stet-mcp` executable; no expiry date)
**Result:** complete. Full suite **1193 passed, 7 skipped, 0 warnings** (baseline 1181 passed). macOS verification
passed.

---

## 1. What changed

- `stet_mcp.py` (new, repository root): entry point of the `stet-mcp` executable; runs the MCP server under the
  program name `stet-mcp`.
- `StetMCP.spec` (new): PyInstaller one-folder console build `dist/stet-mcp/`. Bundles `pyproject.toml` (for the
  version). Excludes pywebview, tkinter, pyarrow and mypy (not used by the server; pyarrow alone was ~110 MB).
- `src/mcp_server/version.py` (new): `stet_version()` reads `[project].version` from the bundled or repository
  `pyproject.toml` (currently 2.0.0).
- `src/mcp_server/__main__.py`: `--version`; `main(argv, prog=...)` so the help names the right program.
- `src/mcp_server/server.py`: the server reports `stet_version()` to clients.
- `packaging/mcpb/manifest.json` (new): Claude Desktop extension manifest 0.4, `binary` server, `--root` from the
  required `folder` setting (native folder picker), tool list. Author "Stet" (no author name or licence is recorded
  in the project; the owner can set them).
- `scripts/build_mcpb.py` (new): `build_mcpb(binary_dir, out_path, version, platform)` and a command line writing
  `dist/stet-<version>-<platform>.mcpb`; standard library only. Symbolic links in the PyInstaller output are stored
  as the files they point to; executable permissions are kept.
- `docs/connect_claude_chatgpt.md` (new): build, Claude Desktop install, ChatGPT setup (Settings and
  `config.toml`), first prompt, where things go, troubleshooting, Windows steps (not verified).
- The desktop app, `Stet.spec` and its beta date check are unchanged.

## 2. Tests

`tests/test_mcp_packaging.py` (12 new):

- version read from `pyproject.toml`, bundled copy preferred; the server reports it at connection;
- `stet-mcp --version` prints `stet-mcp <version>`; a missing `--root` folder exits non-zero;
- manifest: required 0.4 fields; command = `${__dirname}/` + `entry_point`; `--root ${user_config.folder}` from a
  required `directory` setting; tool list equals `MCP_TOOL_NAMES`;
- `build_mcpb` on a fake build: manifest version and platform filled in, executable bit kept, a symbolic link stored
  as its target's content; missing executable → error (exit code 1 from the command line); default output name.

## 3. Verification on macOS (Apple silicon, 2026-11-27)

- **Build:** `pyinstaller StetMCP.spec` ~45 s; `dist/stet-mcp/` 129 MB (249 MB before the excludes).
- **Server over stdio** (SDK stdio client, temporary folder with copies of the owner's `test.docx`, the Freeman
  PDF and `adsl.xlsx`): 13 tools listed, version 2.0.0; `read_file` on the PDF (58,641 characters) and the
  spreadsheet worked; open → edit (addressing a thread) → reply → save a copy succeeded; `.stet/mcp/` created.
- **Start time:** ~0.45 s from `dist/`. From a freshly unpacked `.mcpb`: **7.3 s on the first start** (macOS
  checking the new files), then ~0.5 s.
- **Extension:** `dist/stet-2.0.0-darwin-arm64.mcpb` 75 MB; `npx @anthropic-ai/mcpb validate` → "Manifest schema
  validation passes!"; the binary unpacked from it runs (`--version`, tools, spreadsheet, open).
- Not verified here: installing the extension in Claude Desktop and adding the server in the ChatGPT app (owner
  check / M5), Windows.

## 4. Deviations from the spec

- `StetMCP.spec` also excludes `pyarrow` and `mypy` (size; found during the build). Spec §3.1 named only
  pywebview/FastAPI/templates/static as not bundled.

## 5. Related observations (not fixed — out of scope)

- **First start after install takes ~7 s** on macOS. Within Claude's limits as far as known; ChatGPT's default
  startup limit is 10 s, so the guide sets 30 s.
- **Unsigned binary:** builds copied from another Mac or downloaded will be quarantined by macOS; the guide gives
  the `xattr` command. Signing and notarisation would remove this for other users.
- **The desktop app's beta date (2026-05-01) has passed**: a fresh build of the app shows "beta expired". Unchanged.
- **The old `desktop_app.spec`** (an unused PyInstaller spec next to `Stet.spec`) is still in the repository.

## 6. What to watch next

- M5 pilot: install the `.mcpb` in Claude Desktop and the ChatGPT entry per the guide; run the synthetic test
  document from both; confirm the menu paths in the guide.
