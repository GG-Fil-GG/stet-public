# Stage 3 M3 Spec: Preview and retiring hand-editing

**Status:** Approved 2026-12-02
**Plan:** [Stage 3 plan](../stage3_implementation_plan.md) M3 · **Roadmap:**
[Read-only, Word-like preview](../agentic_stet_roadmap.md#read-only-word-like-preview-core) · **Decision:** decision log
2026-12-02 (docx-preview as the live preview, LibreOffice page view on demand) · **Spike:**
[M2 report](stage3_M2_report.md)

---

## 1. Goal

The workspace shows the open document as Word would show it, with tracked changes in place, using docx-preview. It
refreshes after every agent change, keeps the comment list and the links from the chat, and offers an exact-pages
PDF from LibreOffice when it is installed. The user can no longer edit paragraphs by hand in the workspace.

## 2. Starting point

- **Document pane** (`static/js/workspace.js`, `renderBlocks`): HTML blocks from `GET /document` (`src/workspace/render.py`),
  one per paragraph or table row, with an **Edit** button per paragraph that opens a TipTap editor
  (`static/js/doc_editor.js`, loaded from esm.sh) and saves through `PATCH /document/paragraph/{para_id}`.
- **Comment list** (`renderComments`): one card per thread; the text is plain (formatting in replies is not shown).
  Clicking a card scrolls to and flashes its anchor (`.ws-comment-ref` spans); clicking an anchor flashes its card.
- **Chat links**: steps in the chat link to a paragraph (`data-para-id`) or a comment thread; clicking scrolls there
  and flashes it.
- **Live refresh**: during an agent run the document is refreshed quietly after changes, keeping the scroll position
  (H2).
- **docx-preview** (spike findings, M2 report):
  - It turns a Word bookmark into a `<span id="name">`.
  - It drops moved text unless moves are rewritten as deletion plus insertion.
  - It keeps no author on insertions and deletions.
  - It does not mark formatting changes.
  - It draws comment anchors with the browser's CSS Custom Highlight API, not with elements.

## 3. Scope

### 3.1 Preview copy (server)

New route `GET /api/workspace/{id}/document/preview` returns a `.docx` built from the open model for display only:

- Built from the model as Save would write it, with tracked changes (the same serializer as `export_document`), into
  a temporary file. It is never written to the workspace folder and never touches the open model, the unsaved
  flag, checkpoints or the working-model snapshot.
- Then rewritten for display (XML only, on the temporary copy):
  - **Moves become a deletion and an insertion:** `w:moveFrom` becomes `w:del`, `w:moveTo` becomes `w:ins`, and the
    move range markers are removed.
  - **Paragraph markers:** a hidden bookmark at the start of every paragraph (table cells included), named from its
    `para_id`, so chat links can find it.
  - **Comment markers:** a pair of bookmarks at the start and end of every comment range, named so the workspace can
    match them to the thread ids in the comment list.
  - **Change markers:** a pair of bookmarks around every insertion, deletion and formatting change (`w:rPrChange`).
    Each is named with an index into a change list that the route returns alongside the file, in a response header
    or in a small JSON route. The list gives each change's kind (inserted, deleted, formatted) and author.
- Errors: 404 with no open document; a failure in the rewrite step returns the copy without markers (logged), so the
  preview still shows the document.

### 3.2 Document pane (browser)

- **docx-preview 0.4.1 and JSZip 3.10.2** are served from `static/vendor/` (fixed versions, with their licence
  files). No CDN.
- The pane fetches the preview copy and renders it with docx-preview: tracked changes on, its own comment rendering
  off (Stet's list is used instead), headers, footers and footnotes on.
- **Refresh:** on opening a document, after Save, Revert and checkpoint restore, and during agent runs (where the
  current quiet refresh is), keeping the scroll position. A newer refresh supersedes an older one still rendering
  (an older result is discarded, never shown over a newer one).
- **Author colours:** each change from the change list is coloured by author (a small fixed palette, one colour per
  author in order of first appearance; Stet's own changes always get the same colour). Coloured with the CSS
  Custom Highlight API on the ranges between the change markers.
- **Formatting changes** get a visible mark: a dotted underline in the author's colour, with "Formatted" and the
  author on hover where the browser allows.
- **Commented text** is shaded, as today, using the comment markers. A resolved thread's text gets a lighter shade.
- **If the Highlight API is missing** in the window, changes stay as docx-preview draws them (black underline and
  strike), formatting changes are unmarked, and commented text is unshaded. Everything else still works. This is
  logged once in the browser console.
- **Fallback:** if fetching or rendering the preview copy fails, the pane shows the current HTML view (`render.py`
  blocks, read-only) with a one-line notice. `GET /document` and `render.py` stay for this.

### 3.3 Comment list and links

- **Card to anchor:** clicking a card scrolls to its comment's start marker and flashes the commented text.
- **Anchor to card:** clicking inside commented text flashes its card, found by checking which comment ranges contain
  the click point.
- **Chat links** to a paragraph scroll to its paragraph marker and flash the paragraph; links to a thread behave
  like clicking its card.
- **Formatting in comments and replies:** cards show bold, italic and highlight.
  - For comments Stet writes, the formatting comes from `text_segments` (M1).
  - For comments read from a file, the parser records the bold, italic and highlight of each comment run in a
    display-only field. The serializer never uses this field, so comments from the file are written back unchanged.
  - `GET /document` returns the formatted segments with each comment, and the card renders them escaped.

### 3.4 Page view (LibreOffice, on demand)

- A **"Page view (PDF)"** button in the document toolbar, shown only when LibreOffice is found:
  - macOS: `/Applications/LibreOffice.app/Contents/MacOS/soffice`.
  - Windows: `C:\Program Files\LibreOffice\program\soffice.exe`.
  - Either system: `soffice` on `PATH`.
  - Detection runs once per app start; a new route reports whether it was found.
- New route `POST /api/workspace/{id}/document/page-view`:
  - Serializes the model, as Save would, to a temporary copy (no display rewrites; LibreOffice shows moves itself).
  - Converts it with `soffice --headless`, with tracked changes and comments in the margin. The LibreOffice profile
    is Stet's own, in the user's temporary folder, so the user's LibreOffice settings are never touched.
  - Returns the PDF.
  - Never touches the open model or the workspace folder.
- **Limits:**
  - One conversion at a time; a second request while one runs gets 409 with a clear message.
  - A timeout of 120 s stops the process and returns an error.
  - If LibreOffice is not found: 404 with a message saying how to install it.
- **Showing the PDF:**
  - In the desktop app, Stet opens the PDF in the system's default PDF viewer, through a new `desktop_app.py` API
    method, from a temporary file.
  - In a browser, it opens in a new tab.
- While converting, the button shows that it is working; the rest of the workspace stays usable.
- Not tested on Windows (documentation only, as before).

### 3.5 Retiring hand-editing

- **First,** tag the last commit before any M3 removal as `editable-viewer-final` and push the tag.
- **Then remove** from the workspace:
  - `static/js/doc_editor.js` and its script tag;
  - the Edit buttons, `startEditParagraph` and `replaceBlockContent`;
  - the editor CSS;
  - the `PATCH /document/paragraph/{para_id}` route and its request model;
  - anything left unused by these removals.
- **Tests** of the PATCH route are replaced by one test that the route no longer exists.
- The legacy card UI keeps its own editor and is not changed.

### 3.6 Tests

- **Preview copy route:**
  - Returns a valid `.docx` that Stet can parse.
  - No `w:moveFrom`/`w:moveTo` remain, and moved text appears as `w:del` plus `w:ins`.
  - One paragraph marker per paragraph, table cells included.
  - Comment markers for every thread.
  - The change list matches the changes in the copy (count, kind, author).
  - The model, the unsaved flag and the files in the workspace folder are unchanged after the call.
  - 404 without a document.
  - A failing rewrite still returns a copy.
- **Comment formatting:**
  - Formatted segments are returned for Stet-written replies and for formatted comments read from a file.
  - Saving a document whose comments came from a file leaves `comments.xml` unchanged for them.
- **Page view:**
  - LibreOffice detection, tested with a fake path.
  - The route with the conversion mocked: success returns a PDF; 409 while one runs; timeout; not installed.
  - No new opt-in or skipped tests.
- **Hand-editing:**
  - The PATCH route is gone.
  - `/workspace` no longer serves `doc_editor.js`.
  - The legacy card UI tests still pass.
- **Browser check** (manual, in the report, synthetic files only):
  - The change sampler from M2 and `structure.docx` in the workspace.
  - Every change type is visible, with author colours and the formatting-change mark.
  - Clicking cards and anchors, chat links, live refresh during an agent run, the fallback (forced), and the page
    view.
  - Screenshots in `docs/specs/stage3_M3/`.
- **Speed check** on the two real manuscripts from M2 (numbers only): time from an agent change to the refreshed
  preview.

## 4. Out of scope

- Accept/reject or any editing in the preview; selecting text in the preview to quote it in the chat (not an
  existing feature).
- Bundling LibreOffice, or showing the page view inside the workspace pane.
- Word-like pagination in the live preview (docx-preview breaks pages only at explicit breaks), Word's
  move styling (green double underline), and change bars for paragraph-mark changes.
- Comment balloons in a margin; the comment list stays a side list.
- Removing `render.py` or `GET /document` (kept for the fallback and the API).
- The legacy card UI, the MCP server and Claude Desktop/ChatGPT use (they do not use the workspace preview).
- Moving Tailwind (loaded from a CDN by the workspace page) to a local copy.
- Tables work (M4, M5).

## 5. Deliverables

- The preview, page view and retirement above, with tests; full suite passing with 0 warnings (baseline 1355 passed,
  7 skipped; the count goes up).
- Tag `editable-viewer-final` pushed before the removal commit.
- `docs/specs/stage3_M3_report.md` with the browser check, screenshots and speed numbers; glossary entries for
  "preview copy" and "page view"; Stage 3 plan status; a decision log entry only if implementation forces a choice
  this spec does not settle.
- The desktop app rebuilt (it must ship `static/vendor/`). The `.mcpb` and `stet-mcp` are not affected.
