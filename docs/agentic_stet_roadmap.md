# Agentic Stet — Architecture Roadmap

## Vision

*Revised 2026-11-26 ([decision log](stage1_decision_log.md#2026-11-26--direction-revised-after-stage-1--revision-not-authoring-local-models-mcp-read-only-preview)).*

Stet revises existing Word manuscripts safely with AI, using any model, including local ones. An agent reads the manuscript and its supporting files, addresses comments, and applies changes as **valid tracked changes** with comment threads, replies and citation fields (EndNote, Zotero) intact. The user reviews the result in Word.

Stet is usable in two ways:

- **On its own:** the Stet desktop app (workspace, chat, read-only preview), with a local model when the manuscript must not leave the machine, or a cloud model.
- **As tools inside bigger services:** through an MCP server (Stage 2), so Claude or ChatGPT can use Stet's Word revision engine instead of ad-hoc scripts.

Stet started as a tool for addressing reviewer comments with local models, from a time when using Claude or ChatGPT meant copying text in and out. Those services now edit Office files themselves, usually by running scripts that rewrite the file. Stet's value is what such scripts tend to get wrong: other authors' tracked changes kept, deleted citations kept as fields, comment threads and replies Word can open, every change reviewable. The owner's hope is a product; a set of tools used by bigger services is an equally good outcome.

### Scope boundary

**In scope:**

- Revising existing `.docx` manuscripts: addressing reviewer and co-author comments, tracked and untracked edits, replies, new comments, accepting or rejecting existing changes on request
- Reading supporting files for context (PDF, XLSX, CSV, RTF, PPTX, text)
- Table edits that reviewers ask for (cell content, rows, whole tables)
- Text formatting that revision needs (bold, italic, underline, superscript, subscript, highlight), in the text as tracked formatting changes and in comments and replies (added 2026-12-01)
- Any model with tool calling, local models included
- A read-only preview that looks close to Word

**Out of scope:**

- Writing manuscripts from scratch (de novo authoring)
- Editing or creating Excel and PowerPoint files, generating figures or charts
- Editing the document by hand inside Stet (the user edits in Word)
- Letting the agent run its own scripts on the manuscript. All manuscript changes go through Stet's tools, which guarantee valid tracked changes. Scripts for read-only calculation (e.g. checking numbers against a data file) could be considered later as a separate, sandboxed tool.

Proposals outside this boundary need an explicit owner decision before they enter a plan.

### Definition of done

Stet is done when a medical writer can address a full round of reviewer comments on a real manuscript **with a local model**, the file opens in Word without repair, and every change is reviewable as a tracked change or reply. The same tools must be usable from Claude or ChatGPT through MCP.

### Order of work (after Stage 1 and hardening)

1. **Local-model pilot** — no code. The owner runs a real-manuscript task with a local model (Ollama) in the desktop app. Any fixes it shows follow the usual spec → approve cycle; the owner decides whether they come before Stage 2. *Done 2026-11-27 on the small synthetic test document (Qwen3.5 9B): 4 of 6 comments right; one defect fixed in [H11](specs/hardening_H11_report.md). A long real-manuscript run overheated the fanless laptop, so from now on: routine testing via cloud APIs, a local check on the small test document at major checkpoints ([decision log](stage1_decision_log.md)).*
2. **Stage 2 — MCP server** (below).
3. **Stage 3 — Preview and revision completeness** (below), starting with text formatting (owner, 2026-12-01), then the read-only preview.

### Before sharing builds with others

Not tied to a stage; each must be done before builds (the desktop app or `stet-mcp`) go to anyone other than the owner (owner, 2026-11-27).

| Item | Status |
|------|--------|
| **Code signing and notarisation (macOS).** Unsigned builds copied or downloaded to another Mac are blocked by macOS. Needs an Apple Developer Program membership in the owner's name; then the signing and notarisation steps are added to both builds by spec. Windows signing is a separate certificate, needed once Windows builds are shared. | Open — waiting on the owner's Apple Developer membership |
| **Desktop app beta expiry.** The hard-coded date (2026-05-01) has passed, so a fresh app build shows "beta expired". Done 2026-11-27 ([H13](specs/hardening_H13_report.md)): no expiry by default; `STET_EXPIRES=YYYY-MM-DD` at build time for tester builds |

### Design principles

- **Model-agnostic.** The agent loop must not be coupled to a specific LLM provider. Any model accessible via OpenAI-compatible API or Ollama should work. Tool schemas, prompts, and the dispatch layer must be provider-neutral.
- **Local models are first-class.** Features are judged by whether they work with a local model, not only with the best cloud model.
- **Incremental.** Each stage delivers standalone value. No stage depends on completing a later stage.
- **Local-first.** The application runs on the user's machine. Documents never leave the local environment unless the user chooses a cloud LLM or connects Stet to a cloud service.
- **Fidelity over breadth.** A smaller set of operations that always produce a file Word opens cleanly beats a larger set that sometimes doesn't.

---

## Stage 1: Agentic Workspace

**Status: ✅ Complete (2026-11-18), followed by the [hardening track](hardening_plan.md) (closed 2026-11-23).** The workspace is the default UI (`/` → `/workspace`; card UI at `/legacy`). Delivered per the [Stage 1 implementation plan](stage1_implementation_plan.md); closeout and carried-forward items in the [M9c report §5](specs/stage1_M9c_report.md).

*This section describes Stage 1 as planned and built. Since the 2026-11-26 direction, editing the document by hand in the viewer is being retired (see [Stage 3](#stage-3-preview-and-revision-completeness)); the rest stands.*

**Goal:** Transform Stet from a single-document card-based tool into an agentic workspace with a file sidebar, scrollable document view, unified chat, and multi-file support.

**Approach:** Define Stet's capabilities as tools, wrap them in a model-agnostic agent loop, build a new workspace UI as a separate route (`/workspace`) alongside the existing card-based UI, and add support for reading multiple file formats. The existing UI remains functional throughout development; the workspace becomes the default once ready.

### Tool definitions

Expose the following as callable tools:

| Tool | Description |
|------|-------------|
| `list_workspace_files()` | List all files in the project folder with types and sizes |
| `read_document(path)` | Parse a docx and return a summary: paragraph count, comment threads, metadata |
| `list_comments(path, filter)` | List comment threads with IDs, status, referenced text. Filterable by status (open/resolved) |
| `read_paragraph(doc, para_id)` | Return paragraph text, formatting, and any associated comments |
| `edit_paragraph(doc, para_id, new_text, track_changes)` | Apply a revision, optionally with track changes |
| `add_comment(doc, para_id, start, end, text)` | Add a new comment anchored to a text range |
| `add_comment_reply(doc, thread_id, text)` | Thread a reply under an existing comment |
| `remove_comment(doc, comment_id)` | Delete a comment and its range markers |
| `read_file(path)` | Read a reference document (PDF, XLSX, CSV, RTF, PPTX, plain text) for context |
| `export_document(doc, path)` | Serialize and export the modified docx |

These tools are thin wrappers around functions that already exist in `src/document_model/`, `src/file_parsers/`, and `src/routes/`.

### Supported file formats for `read_file`

| Format | Library | What is extracted |
|--------|---------|-------------------|
| PDF | `pdfplumber` or `PyMuPDF` | Text content, tables where detectable |
| CSV | built-in `csv` | Full tabular data |
| XLSX | `openpyxl` | Sheet names, tabular data, cell values |
| RTF | `striprtf` | Plain text content |
| PPTX | `python-pptx` | Slide text, notes |
| Plain text | built-in | Full content |

### Two editing modes

The `edit_paragraph` tool supports two modes via the `track_changes` parameter:

- **Tracked edits** (default): Revisions are wrapped in `w:ins`/`w:del` markup, visible as track changes in Word. Used for comment addressing and manuscript revision.
- **Plain edits**: Text is written directly without revision markup. Used for de novo content, drafting, and situations where track changes are not appropriate.

### Comment operations

Beyond the existing `add_comment_reply`, the agent can:

- **Add new comments** anchored to specific text ranges within a paragraph.
- **Remove comments** by deleting the `w:comment` element and its `w:commentRangeStart`/`w:commentRangeEnd` markers from the paragraph XML.

These require new serializer logic (writing comment XML), building on the existing parser's understanding of comment structure.

### Workspace concept

The workspace is a folder on disk that the user grants Stet access to. It contains:

- The manuscript(s) (`.docx`)
- Supporting files (style guides, submission checklists, reference PDFs, data tables)
- Agent session state (persisted across sessions)

The agent can browse this folder and decide which files to read for context. The user points Stet at a folder; Stet does not copy or duplicate files.

One workspace is active at a time. Switching workspaces means pointing Stet at a different folder.

### File mutation model

The agent works on an in-memory copy of the document (the `DocumentModel`). Changes are not written to disk until the user explicitly clicks **Export**. This prevents accidental overwrites and keeps the original file intact as a reference.

The export button is always visible in the UI. The agent does not export automatically.

### Natural language reference resolution

The agent must be able to resolve natural-language references to document elements:

- "Address comment #5" — resolve by comment/thread ID
- "Address the comment where the authors request a methods clarification" — resolve by searching comment text content
- "Fix the paragraph about inclusion criteria" — resolve by searching paragraph content

This is handled by the agent's reasoning over tool outputs (e.g., calling `list_comments` and matching), not by special infrastructure. It works naturally with any capable LLM.

### Agent autonomy model

The agent applies changes directly as tracked edits. The user reviews changes afterwards using the track-changes review flow: scroll through the document, see insertions and deletions, accept or reject each one. This mirrors how a human collaborator would work — they make edits in track changes, you review.

This is simpler to implement than a "propose then approve" model, and it uses infrastructure that already exists (the tracked-changes serializer).

### Agent error handling

When the agent encounters something it cannot handle (e.g., a comment it doesn't understand, a file format it can't read, an edit that fails), the default behaviour is to report the issue in the chat and skip to the next task. This can be configured to stop and ask the user for guidance before continuing.

### Undo model

Snapshot-based. The agent saves a serialized checkpoint of the `DocumentModel` (via `to_dict()`) before each action or batch of actions. The user can roll back to any checkpoint. The `DocumentModel` already supports full serialization and deserialization, so the infrastructure for this is largely in place.

### UI: workspace layout

The new workspace UI is built as a separate route (`/workspace`) alongside the existing card-based UI. The existing UI remains functional throughout development. Once the workspace is ready, it becomes the default.

```
┌──────────────────────────────────────────────────┐
│                  Stet Workspace                   │
│  ┌──────────┬────────────────────┬─────────────┐ │
│  │  File     │  Document Viewer   │   Agent     │ │
│  │  Sidebar  │  (scrolling docx)  │   Chat      │ │
│  │           │                    │             │ │
│  │  files    │  formatting        │  chat       │ │
│  │  types    │  track changes     │  actions    │ │
│  │  status   │  comments          │  history    │ │
│  └──────────┴────────────────────┴─────────────┘ │
│                        [Export]                    │
└──────────────────────────────────────────────────┘
```

**File sidebar** (left panel):

- Tree view of the workspace folder
- File type icons (docx, pdf, xlsx, csv, etc.)
- Click a docx to open it in the document viewer
- Click a reference file to show a basic preview (text content for PDFs, table for CSV/XLSX) — if effort is significant, defer non-docx previews and show docx files only initially

**Document viewer** (centre panel):

A continuous scrolling view of the active docx. This reuses and extends the existing HTML rendering from the card-based UI — the same paragraph-to-HTML conversion, just rendered sequentially in a scrollable container instead of split across cards.

The document viewer supports both reading and editing:

- **Reading:** Browse the document, see formatting, track changes, and comments.
- **Editing:** The user can click into the document and type directly, using the existing TipTap editor infrastructure (bold, italic, underline, superscript, subscript toolbar). This extends the current per-card editing to a whole-document editing experience.
- **Agent edits:** Changes made by the agent appear as tracked changes (insertions highlighted, deletions with strikethrough).

Supported formatting (all already parsed by the document model):

- Bold, italic, underline, superscript, subscript
- Text alignment (left, centre, right) — via CSS, if paragraph alignment properties are parsed
- Indentation — via CSS margins, if paragraph indent properties are parsed
- Track changes shown inline (insertions highlighted, deletions with strikethrough)
- Comments displayed alongside their anchored text

**Agent chat panel** (right panel):

- Single, unified chat interface for all instructions (comment addressing, formatting, restructuring, general questions)
- Configurable verbosity: summaries by default (e.g., "Addressing comment #3: added clarification about inclusion criteria"), with a "show details" toggle for step-by-step tracing
- The user can interrupt at any point
- Chat history persists across sessions as part of the workspace state

### What this gives us

- A proper workspace with visible file navigation
- Document-centric view instead of card-based fragments
- Both manual editing and agent-driven editing in the same view
- Multi-file context (agent reads style guides, checklists, data tables, etc.)
- Autonomous decision-making (agent decides which comments to address and how)
- Full track-change and formatting fidelity (unchanged — uses existing parser/serializer)
- Model-agnostic execution (any function-calling-capable model works)
- Snapshot-based undo for safe experimentation

### Effort estimate

Medium. Much of the rendering, editing, and parsing logic already exists. The main work is:

1. Define tool schemas (~1 day)
2. Implement model-agnostic agent loop with tool dispatch (~2–3 days)
3. Add workspace/project folder support (~1–2 days)
4. File sidebar UI (~2–3 days)
5. Document viewer — adapt existing card HTML rendering to continuous scrolling layout with TipTap editing (~3–5 days)
6. Agent chat panel with configurable verbosity (~2–3 days)
7. File format readers (PDF, XLSX, CSV, RTF, PPTX) (~2–3 days)
8. Comment write/delete serializer logic (~2 days)
9. Snapshot/checkpoint system (~1–2 days)

---

## Stage 2: MCP Server Architecture

**Goal:** Make Stet's Word revision tools usable from Claude and ChatGPT (and any other MCP client), while Stet's own app keeps working with local and cloud models. *Revised 2026-11-26: interoperability is now the main purpose, not only clean architecture.*

**Approach:** Package Stet's document-editing tools as an MCP server. The Stet UI becomes an MCP client, and the tools become accessible to any MCP-compatible agent. No new tools or behaviour changes: Stage 2 moves the existing tools behind a new interface.

**Decisions (owner, 2026-11-27; [decision log](stage1_decision_log.md)):**

- **Transport: local only (stdio).** Both Claude Desktop (`.mcpb` desktop extension or developer setting) and the ChatGPT desktop app (Settings → MCP servers, shared with Codex) run local MCP servers, checked 2026-11-27. chatgpt.com in the browser needs a remote server or OpenAI's tunnel (and a Business/Enterprise plan for write access) — not in Stage 2. Packaging should let the Stet app start in an MCP mode so users need no Python.
- **Document sessions: explicit tools.** An external client opens a document, edits it in memory, and saves a copy, mirroring the workspace model (checkpoints and the unsaved-work snapshot kept). The server is limited to one folder chosen at install.
- **Agent loop: one engine, two front doors.** Stet's app keeps its own agent loop calling the tools directly (needed for local models); the MCP server is a second entry point to the same tool code. The Stet UI does **not** become an MCP client of its own server (this replaces "The frontend communicates with tools via MCP" below). Stet's guidance travels in tool descriptions and the server's `instructions` field.
- Later options, not in Stage 2: a local web (HTTP) address for other clients; an MCP server inside the running app so external edits show live in Stet's viewer.

### What changes

- The tool definitions from Stage 1 are formalised as MCP tool descriptors
- The Stet backend exposes an MCP-compatible endpoint (stdio or HTTP transport)
- ~~The frontend communicates with tools via MCP rather than direct function calls~~ (superseded 2026-11-27: the app keeps direct calls; see Decisions above)
- The agent loop can be swapped or upgraded independently of the tool server

### What this enables

- **Interoperability.** Stet tools could be used from other MCP clients (Claude Desktop, ChatGPT, other agent frameworks) without code changes. Users who already work in Claude or ChatGPT get tracked-change fidelity there.
- **Clean architecture.** The document-manipulation engine is fully decoupled from the UI and the agent orchestration.
- **Composability.** Other MCP tools (web search, database lookup, etc.) can be added to the agent's toolkit alongside Stet's document tools.

### Effort estimate

Medium. Primarily a refactoring exercise — the tool implementations don't change, only their interface layer. MCP server scaffolding (~2 days), tool descriptor migration (~1–2 days), client-side adaptation (~2–3 days). With the 2026-11-27 decisions, client-side adaptation drops out; document-session tools and packaging for Claude Desktop and the ChatGPT desktop app come in. The Stage 2 plan re-estimates.

---

## Stage 3: Preview and revision completeness

**Goal:** A read-only preview that looks close to Word, and the revision operations real reviewer rounds need (text formatting and tables). *Revised 2026-11-26: Stage 3 was "Polish and Advanced Features" with an editable viewer, PowerPoint and Excel editing; those are now out of scope (see [Scope boundary](#scope-boundary)).*

Items are marked **core** (needed for the definition of done) or **optional** (only if the owner picks them).

### Text formatting (core, first)

*Added 2026-12-01 (owner), after the Stage 2 pilot: the owner's house style needs bold, highlighted replies, and reviewers ask for formatting changes ("italicise gene names").*

Today the agent cannot apply formatting: `edit_paragraph` takes plain text (inserted text inherits the formatting around it, [H1](specs/hardening_H1_report.md)), and comments and replies are written as plain text. The legacy card UI's editor can write tracked formatting changes, but only from hand edits, which are out of scope.

- **Comments and replies:** bold, italic and highlight in comment and reply text (e.g. a bold, yellow "MW response:").
- **Text:** a tool that applies or removes bold, italic, underline, superscript, subscript and highlight on a given piece of text, tracked as Word's own formatting change (`w:rPrChange`, shown in Word as "Formatted: …"), in the app and over MCP. Built like the M5 paragraph tools (XML transform on a base copy).
- Not included: fonts, sizes, colours other than highlight, and table layout (an optional item under Tables).

### Read-only, Word-like preview (core)

The user sees the document as Word would show it, with tracked changes and comments, but does not edit it in Stet.

1. **Spike first.** Evaluate LibreOffice (headless conversion to PDF or page images) as the leading candidate, on a real manuscript:
   - how tracked changes and comments appear (LibreOffice can export comments in the margin)
   - render time after each agent edit
   - packaging: bundle LibreOffice (~500 MB, see [Alternatives](#alternatives-considered-and-rejected)) or require a separate install; macOS and Windows
   - compare with keeping the current HTML viewer read-only, and with a browser-side docx renderer
   The spike ends with an owner decision; a new dependency needs explicit approval.
2. **Decide what stays interactive.** A rendered page loses clicking from text to comment and highlighting of the agent's changes. The current HTML view may stay alongside the preview (read-only) for that.
3. **Retire hand-editing in the workspace.** Remove paragraph editing from `/workspace` (`static/js/doc_editor.js`, the manual paragraph `PATCH` route, edit toolbar and affordances). Before removal, tag the last commit that has it as `editable-viewer-final` so the work stays retrievable. The legacy card UI has its own editor and is not affected.

### Tables

Tables are common in medical manuscripts (patient demographics, results, adverse events) and are important for the target audience. Reviewer comments on tables often ask for structural changes (delete a row, drop one of two alternative layouts, pool rows across editions), not just new cell values.

**Viewing.** Covered by the preview. If the HTML view is kept alongside it, it also needs proper table rendering (merged cells, column widths, borders).

**Editing content (core).** The agent can already edit or clear text in simple cells (tracked). Stage 3 extends this to:

- Complex cells (several paragraphs, text boxes, fields, nested tables). This needs a table model that holds every paragraph of a cell (known gap from hardening H9).

**Editing structure (core)** (all as tracked changes where Word supports it, e.g. row insertions and deletions):

- Add and delete rows and columns
- Delete a whole table
- Merge and split cells (optional)

**Creating tables (optional):**

- Insert a new table from agent-provided content, including converting a markdown table into a Word table
- Apply the document's existing table style so new tables match the rest of the manuscript

**Layout and style (optional):**

- Change column widths, alignment, borders, shading and table style
- Formatting changes are tracked where Word supports it (`w:tblPrChange`, `w:tcPrChange`)

See the [known gaps](hardening_plan.md#known-gaps) in the hardening plan for the limitations found during the Stage 1 pilots.

### Figures and images (optional)

Covered by the preview if it is a LibreOffice render. Only needed if the HTML view is kept: extract embedded images from the docx zip archive and render them inline. Images are stored as relationships in the docx package — the parser needs to resolve the relationship ID to the binary image data and serve it as a data URI or local file.

### Accept/reject review UI (optional)

Review normally happens in Word, and the agent can already accept or reject existing changes on request (`resolve_tracked_changes`, H5). Per-change controls in Stet would add:

- Inline buttons or a review panel next to each tracked change
- "Accept all" / "Reject all" for batch operations
- Visual feedback when a change is accepted or rejected (markup removed, text finalised)

This requires per-change granularity — the current system operates per-thread, so the review model needs to support individual tracked changes within a paragraph.

### Page and section breaks (optional)

Let the agent see, add and remove page breaks and section breaks, as tracked changes where Word tracks them. Today
breaks are invisible to the agent: a page break inside a paragraph is dropped from its text ("Before breakafter
break"), a paragraph holding only a page break reads as empty, and "page break before" and section breaks are not
shown. Edits next to a break keep it. The paragraph tools refuse a paragraph that ends a section.

- *Showing them:* as markers in the agent's text, like `[CITATION_n]` and `[TEXT_BOX_n]` (exact form settled in the
  spec, e.g. `[PAGE_BREAK]` where the break sits and `[SECTION_BREAK: next page]` at the end of the paragraph that
  ends a section), with "page break before" reported by `read_paragraph`.
- *Changing them:* adding or removing the marker in `edit_paragraph` inserts or deletes the break.
- *Section breaks need care:* a section holds page setup (orientation, margins, columns) and headers and footers,
  and removing a break changes the layout of the text before it (common with landscape pages for wide tables). A
  Word step settles what Word tracks before the spec.

### Multi-tab document viewing (optional)

Open multiple documents simultaneously in tabs, all read-only.

### Comment margin display (optional)

Move comments from inline display to a margin/sidebar position alongside the document text, similar to Word's comment balloons. Click or hover to expand. Partly covered by the preview if it shows comments in the margin.

### Headings (optional)

Parse heading styles (`w:pStyle` values like `Heading1`, `Heading2`) and render with appropriate HTML heading tags and styling. Enables a document outline / table of contents in the sidebar.

### Reference file previews (optional)

Show basic previews for non-docx files in the document viewer when clicked in the sidebar:

- PDF: extracted text content
- CSV/XLSX: rendered as an HTML table
- RTF/plain text: formatted text content

If this proves too complex, it can be deferred — the agent can still read these files via tools regardless of whether the user can preview them.

### Effort estimate

Each feature is independently deliverable. Core:

1. Text formatting: comments and replies, and a tracked formatting tool (~4–6 days)
2. Preview spike (~2–3 days), then the chosen preview and retiring hand-editing (~1–2 weeks, depends on the spike)
3. Tables: complex-cell editing (~1 week); row, column and table insert/delete (~1–2 weeks)

Optional: table creation, layout and style (~1–2 weeks); accept/reject UI (~1–2 weeks); page and section breaks (~1 week); figures/images in the HTML view (~3–5 days); multi-tab (~3–5 days); comment margins (~3–5 days); headings and outline (~2–3 days); reference file previews (~3–5 days).

---

## Out of scope: de novo creation, Excel and PowerPoint

*Decided 2026-11-26.* Writing manuscripts from scratch, and editing or creating Excel and PowerPoint files (including charts and figure slides, briefly planned for Stage 3 on 2026-11-23), are outside Stet's boundary. Claude, ChatGPT and Copilot already do this and are investing heavily. Stet reads these files as reference material only.

If de novo creation is ever reconsidered, the earlier idea stands: a small library of blank `.docx` templates populated through the existing serializer, rather than generating Word XML from scratch.

---

## Technology choices

| Component | Choice | Rationale |
|-----------|--------|-----------|
| Agent loop (Stage 1) | Function calling (provider-agnostic) | Works with OpenAI, Anthropic, Ollama models; no framework lock-in |
| Lightweight framework (optional) | PydanticAI or smolagents | Zero licensing cost; can be swapped; used only for convenience |
| MCP server (Stage 2) | Python MCP SDK (MIT) | Official SDK; matches existing Python backend |
| Frontend framework | Current stack (FastAPI + HTMX; TipTap in the legacy card UI) | Already working; HTMX handles dynamic updates. Workspace hand-editing (TipTap) is retired in Stage 3 |
| Document preview (Stage 3) | LibreOffice headless render — leading candidate, decided after a spike | Closest free renderer to Word's layout; size and speed to be evaluated |
| Desktop shell | pywebview (current) | Already working; no licensing cost |
| LLM providers | OpenAI, Anthropic, Ollama (local) | Already integrated (OpenAI + Ollama); Anthropic uses same interface pattern |
| File readers | pdfplumber, openpyxl, python-pptx, striprtf | All open-source, well-maintained, no licensing cost |

All choices are open-source or free-to-use. No licensing costs at any stage.

---

## Alternatives considered and rejected

| Path | Why rejected |
|------|-------------|
| **Cursor/VS Code plugin** | Poor fit — IDE paradigm designed for code, not documents. No native docx rendering. Cursor is proprietary. |
| **Fork open-source IDE** (Theia, Code-OSS) | Massive maintenance burden for infrastructure that doesn't serve the use case. Medical writers don't need a code editor. |
| **MS Word add-in** (Office.js) | API too limited — no field code access, no fine-grained XML control, no multi-file workspace. Sandboxed environment blocks agentic functionality. |
| **Build everything from scratch immediately** | Premature — the incremental path (Stages 1 → 2 → 3) delivers value at each step and validates assumptions before committing to the full build. |
| **LibreOffice as required dependency** | Adds ~500MB to the distributable (currently under 80MB). UNO API is complex and poorly documented. However, `libreoffice --headless` remains a potential **optional** enhancement for document rendering (DOCX → HTML conversion) and format conversion fallback — worth revisiting once the core workspace is functional. **Reopened 2026-11-26:** a Word-like preview is now a goal, and LibreOffice is the leading candidate for it; the Stage 3 preview spike weighs fidelity against size (bundled or separately installed). Only rendering is considered, not the UNO API. |
| **Paginated document rendering** | Docx files have no inherent pages — pagination is computed at render time by the application using font metrics, page size, and a layout engine. Reproducing this accurately in a web view is impractical and unnecessary. A continuous scrolling view provides sufficient fidelity. |
| **Auto-save to original file** | Too risky — accidental overwrites of the original manuscript. In-memory editing with explicit export is safer and matches the current workflow. |

---

## Decisions log

Decisions made during the design process, recorded for future reference.

| Decision | Choice | Rationale |
|----------|--------|-----------|
| Transition strategy | Parallel route (`/workspace`) | Keeps existing UI working during development; no broken intermediate state |
| File mutation model | In-memory, explicit export | Prevents accidental overwrites; original file is always safe |
| Agent verbosity | Configurable (summaries default, details toggle) | Traceability is important for testing and accuracy-sensitive work |
| Undo model | Snapshot-based (checkpoint before each agent action) | `DocumentModel` already supports full serialization; minimal new infrastructure |
| Project management | One workspace at a time | Simpler; switch by pointing to a different folder |
| Agent autonomy | Apply-then-review via tracked changes | Simpler implementation; uses existing tracked-changes infrastructure |
| Agent error handling | Report and skip (configurable to stop and ask) | Keeps the agent productive; user can tighten control when needed |
| Manual editing | ~~Supported (TipTap in document viewer)~~ **Superseded 2026-11-26:** read-only viewer; the user edits in Word. Last editable state kept as git tag `editable-viewer-final` | Hand-editing in Stet was a weak copy of Word and a separate source of bugs; reviewers use Word anyway |
| Product scope | Revise existing Word manuscripts; no authoring, Excel or PowerPoint (2026-11-26) | Where Stet beats Claude/ChatGPT is tracked-change fidelity; a finished small tool beats an unfinished large one |
| Agent scripts | Manuscript changes only through Stet's tools; no agent-run scripts on the manuscript (2026-11-26) | Scripts usually lose tracked changes and fields; local models write scripts poorly; sandboxing is a large build |

---

## Summary

The path from current Stet to agentic Stet is incremental:

1. **Stage 1** — Build the agentic workspace: model-agnostic agent loop, file sidebar, scrollable document viewer with editing (reusing existing rendering and TipTap), unified agent chat, multi-format file readers, comment write operations, and snapshot-based undo. *Medium effort, delivers the core vision.*
   Then the **hardening track** (closed 2026-11-23) and a **local-model pilot** (next, no code).
2. **Stage 2** — Refactor tools into an MCP server so Claude, ChatGPT and other MCP clients can use Stet's Word revision engine. *Medium effort; interoperability is the main payoff.*
3. **Stage 3** — Text formatting (first), read-only, Word-like preview (LibreOffice spike first; hand-editing retired) and table revision (complex cells, rows, whole tables). Optional extras only if the owner picks them. *Medium effort, completeness.*

Stet is done when the [definition of done](#definition-of-done) is met. Each stage is independently valuable and shippable. No stage requires licensing costs or abandoning prior work. The system remains model-agnostic throughout — any LLM with function calling support can drive the agent.
