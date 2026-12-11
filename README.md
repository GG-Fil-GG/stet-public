# Stet

A local app for revising Word manuscripts with AI. An agent addresses reviewer comments and applies its changes
as valid tracked changes, keeping comment threads, replies and citation fields (EndNote, Zotero) intact. It works
with cloud models and with local models (Ollama), so a manuscript need not leave your machine.

**Scope:** Stet revises existing manuscripts; it does not write them from scratch or edit Excel/PowerPoint files.
You review its changes in Word. Direction, scope boundary and plans: [docs/agentic_stet_roadmap.md](docs/agentic_stet_roadmap.md).

> **stet** /stɛt/ — *Latin: "let it stand"* — A proofreader's term meaning "ignore the correction, keep the original." Ironically, this app helps you *address* corrections, but with the wisdom to know when the original was right all along.

## Quick Start

```bash
# Activate virtual environment and install dependencies (first time)
source .venv/bin/activate
pip install -r requirements.txt
```

The OpenAI API key goes in `.env` (`OPENAI_API_KEY=...`, gitignored).

### Desktop app (recommended)

```bash
python desktop_app.py
```

Opens Stet in a native window (pywebview) with the agentic workspace. Native dialogs such as the
**📂 Open folder** picker only work here. The previous card-based interface is reachable via the
**Legacy UI** link in the header.

### In a browser

```bash
python main.py
```

Then open **http://localhost:8000** — this opens the agentic workspace (`/workspace`). The card-based
interface is at **http://localhost:8000/legacy**. Without the desktop shell, the folder picker falls back to
typing a folder path.

### Packaged builds

`dist/Stet.app` / `Stet.exe` are PyInstaller builds (`Stet.spec`) and only reflect the code at the time they
were built — rebuild before using one. Windows build steps: [docs/BUILD_WINDOWS.md](docs/BUILD_WINDOWS.md).

## Project Structure

- `main.py` - FastAPI application entry point
- `src/` - Main application code
- `templates/` - Jinja2 HTML templates (HTMX partials)
- `static/` - Static files (CSS, JS, images)
- `docs/` - Specification and planning notes
- `tests/` - Test files
- `_archive/` - Old experimental code for reference
- `test_data/` - Sample .docx files (gitignored)
- `output/` - Generated outputs (gitignored)

## Technology Stack

- **Backend:** FastAPI (Python)
- **Frontend:** HTMX + Tailwind CSS; pywebview desktop shell
- **Templates:** Jinja2
- **LLM Integration:** OpenAI, Ollama (configurable)

## Features

**Agentic workspace** (`/workspace`, default):

- Open a project folder; the agent reads the manuscript and supporting files (PDF, XLSX, CSV, RTF, PPTX, text)
- One chat for instructions ("address the open reviewer comments", "reply to comment 5")
- Tracked or untracked edits, comment replies, new comments; existing tracked changes by other authors are kept
- Field code preservation (EndNote/Zotero citations maintained across edits)
- Checkpoints and undo; explicit Save / Save a copy (the original is never overwritten automatically)
- Model choice per run: OpenAI or a local Ollama model

**Legacy card UI** (`/legacy`): the original per-comment suggestion interface, kept as a regression baseline.

**Planned:** an MCP server so Claude and ChatGPT can use Stet's tools (Stage 2), and a read-only, Word-like
preview plus table structure editing (Stage 3). Hand-editing in the workspace viewer is being retired.
