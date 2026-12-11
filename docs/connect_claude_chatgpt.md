# Using Stet from Claude Desktop and the ChatGPT desktop app

**Checked:** 2026-11-27. The build and the server were tested on macOS (Apple silicon); the Claude and ChatGPT
steps follow their documentation of that date and are confirmed in the Stage 2 pilot. Both apps change their MCP
setup often; if a menu name below has moved, look for "Extensions" (Claude) or "MCP servers" (ChatGPT) in Settings.

Stet runs on your computer as a small program, `stet-mcp`, that Claude or ChatGPT starts when needed. It works only
inside the one folder you choose. Stet itself makes no AI calls and needs no API key; the model of the app you use
does the thinking, Stet does the Word editing.

---

## 1. Build (developer, once per version)

From the project folder, with the virtual environment set up (`pip install -r requirements.txt`, plus
`pip install pyinstaller`):

```bash
.venv/bin/pyinstaller --noconfirm StetMCP.spec      # -> dist/stet-mcp/  (the program and its files)
.venv/bin/python scripts/build_mcpb.py               # -> dist/stet-<version>-darwin-arm64.mcpb
```

`dist/stet-mcp/` is about 130 MB; the `.mcpb` about 75 MB. Check the build with
`dist/stet-mcp/stet-mcp --version`.

## 2. Claude Desktop

1. Double-click the `.mcpb` file in Finder, or drag it onto the Claude Desktop window. Or: your name (bottom
   left) → **Settings → Desktop app → Extensions: Manage → Advanced settings → Install Extension…** and choose it.
   (The sidebar **Plugins** page is for plugins and skills and does not accept `.mcpb` files.)
2. When asked for **Manuscript folder**, choose the folder that holds your manuscript and its reference files.
3. Make sure the Stet extension is enabled. Its tools appear under the tools (slider) icon in a new chat.

To use another folder later: **Settings → Desktop app → Extensions: Manage → Stet → Configure**.

**One folder for all projects.** Stet only sees files inside the chosen folder, so rather than changing the setting for
each project, choose a parent folder that holds all of them (for example `Writing projects`) and name the document
by its path in the prompt, e.g. "Stet test/Editorial/test.docx". Stet then lists the whole parent folder when asked
for files, and keeps its unsaved work in the parent's `.stet/mcp/`.

**After installing a new build** of the same version, if the new tools do not appear: remove the Stet extension in
Extensions: Manage, then install the new `.mcpb` again.

## 3. ChatGPT desktop app

ChatGPT needs the `stet-mcp` folder somewhere permanent. Copy `dist/stet-mcp/` to, for example,
`~/Applications/stet-mcp/`.

**In the app:** **Settings → MCP servers → Add server**, choose **STDIO**, then

- Name: `stet`
- Command: `/Users/<you>/Applications/stet-mcp/stet-mcp`
- Arguments: `--root` and `/Users/<you>/path/to/your/manuscript folder`

**Or in `~/.codex/config.toml`** (shared by the ChatGPT desktop app and Codex):

```toml
[mcp_servers.stet]
command = "/Users/<you>/Applications/stet-mcp/stet-mcp"
args = ["--root", "/Users/<you>/path/to/your/manuscript folder"]
startup_timeout_sec = 30
```

`startup_timeout_sec = 30` matters: the first start after copying can take several seconds while macOS checks the
new files (later starts take about half a second); the default limit is 10 seconds.

## 4. First prompt

> Please address all comments in Editorial/test.docx. The Freeman paper is in References/ and the new data are in
> Resources/. Save the result as a copy.

The model should open the document, read the comments and sources, edit with tracked changes, reply to each comment
it addressed, and save a copy.

It can also change the paragraph structure as tracked changes: split, join, insert, delete or move paragraphs, and
change a paragraph's style (e.g. make it a heading). Word shows these as its own revisions; accept or reject them in
Word.

Formatting works the same way: ask for text to be made bold, italic, underlined, superscript, subscript or
highlighted (or for that formatting to be removed), and Word shows it as a tracked formatting change. Replies and new
comments can be formatted too, e.g. "start each reply with a bold, highlighted 'MW response:'".

## 5. Where things go

- **Saved copies:** wherever the model saves them inside the folder (it is told to use a new name). The original is
  never overwritten; Stet refuses.
- **Unsaved work and checkpoints:** in the folder's hidden `.stet/mcp/` subfolder. If the app or chat closes before
  saving, opening the same document again restores the unsaved edits. Stet's own app does not show these sessions.
- **One document at a time:** opening another document with unsaved changes is refused unless the model is told to
  discard them.

## 6. Troubleshooting

| Problem | What to try |
|---|---|
| Claude's file picker won't select the `.mcpb` | You are on the sidebar Plugins page; use double-click or Settings → Desktop app → Extensions (§2). |
| Stet's tools don't appear | Claude: check the extension is enabled and a folder is set. ChatGPT: check the command path points at the `stet-mcp` file itself, then restart the app. |
| ChatGPT says the server timed out | Add `startup_timeout_sec = 30` (§3). |
| macOS says the developer cannot be verified | Happens for builds copied from another Mac or downloaded. Run `xattr -dr com.apple.quarantine ~/Applications/stet-mcp` once (builds made on your own Mac are not affected). |
| "folder not found" | The folder was moved or renamed; choose it again (Claude: Configure; ChatGPT: edit the arguments). |
| Need the server's log | Claude: `~/Library/Logs/Claude/` (file names start with `mcp-server-`). ChatGPT: the MCP servers settings page shows the server's status. |

## 7. Windows (not yet verified)

Build on a Windows machine the same way (`.venv\Scripts\pyinstaller --noconfirm StetMCP.spec`, then
`.venv\Scripts\python scripts\build_mcpb.py`); the program is `dist\stet-mcp\stet-mcp.exe` and the extension
`dist\stet-<version>-win32-amd64.mcpb`. Claude adds `.exe` to the command automatically. For ChatGPT, use the full
path to `stet-mcp.exe` as the command. See also [BUILD_WINDOWS.md](BUILD_WINDOWS.md) for setting up Python.
