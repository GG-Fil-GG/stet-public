# Stage 3 M3 Report: Preview and retiring hand-editing

**Spec:** [stage3_M3_spec.md](stage3_M3_spec.md) · **Date:** 2026-12-02 · **Status:** Complete

## 1. Outcome

- **The workspace shows the open document as Word would**, rendered by docx-preview from a display-only copy of the
  model: real fonts, headings, tables, headers and footers, with tracked changes in place. Each change is coloured by
  its author (Stet always green), deletions struck through, formatting changes dotted-underlined, with "Inserted by …",
  "Deleted by …" or "Formatted by …" on hover. Commented text is shaded, lighter when the thread is resolved.
- **It refreshes after every agent change** (the existing quiet refresh during runs, and after open, Save, Revert and
  checkpoint restore), keeping the scroll position. A newer refresh discards an older one still rendering.
- **Links still work both ways:** clicking a comment card scrolls to and flashes its text; clicking commented text
  scrolls to and flashes its card; chat links scroll to and flash the paragraph.
- **Comment cards show formatting** (bold, italic, highlight), both for Stet's own replies and for comments read from
  the file. Comments from the file are written back unchanged.
- **Page view (PDF):** when LibreOffice is installed, a toolbar button makes an exact-pages PDF with tracked changes
  and comments in the margin. The desktop app opens it in the system's PDF viewer; a browser opens it in a new tab.
- **Fallback:** if the preview cannot be fetched or rendered, the pane shows the previous simple view with a one-line
  notice.
- **Hand-editing is gone from the workspace:** the Edit buttons, `doc_editor.js`, the editor CSS and the
  `PATCH …/document/paragraph/{para_id}` route are removed. The last version with them is tag
  `editable-viewer-final` (pushed before the removal). The legacy card UI keeps its own editor.

![Workspace preview of the change sampler](stage3_M3/A_workspace_preview.png)

## 2. Browser check (synthetic files)

In the Cursor browser against `uvicorn main:app`, with the M2 change sampler (`test.docx` after Stet's tracked edit,
highlight, move and formatted reply) and `structure.docx` (a Reviewer's existing insertion).

| Check | Result |
|---|---|
| Change types | Sampler: 7 insertions, 5 deletions, 3 formatting changes marked; the moved Affiliations line shows as deleted at the source and inserted at the destination |
| Author colours | Stet's changes green (#059669); the Reviewer's insertion in `structure.docx` blue |
| Comment shading | Commented text shaded in the sampler (screenshot above) and both threads in `structure.docx`; the formatted replies show bold "MW response:" with highlight and italic "tracked" in the cards |
| Card → text | Clicking "Please remove age from this list" flashed "This effect was consistent across all prespecified subgroups, including age, sex…" |
| Text → card | Clicking the Discussion paragraph scrolled the list to "Please split this paragraph into two…"; clicking Methods found the first thread |
| Chat links | `revealParagraph` on the Results paragraph scrolled to and flashed it; an unknown id returns false and the workspace shows "That paragraph is not shown in the preview." |
| Live refresh | A real agent run (OpenAI) on `structure.docx`: "change 'randomised' to 'randomized' as a tracked change, and add a comment on 'Final paragraph.'". The preview re-rendered three times during the run, as each change landed; the new deletion/insertion appeared in green and the new comment shaded |
| Fallback (forced) | With docx-preview removed from the page, opening the sampler showed the simple view with the notice |
| Page view | 2.6 s for `structure.docx`; the PDF shows the tracked changes and both comments in the margin; served by the PDF route; opened in the system viewer (Adobe Acrobat here) through the desktop code path |

![Live refresh after an agent run](stage3_M3/B_live_refresh_after_agent_run.png)

![Fallback: the simple view with the notice](stage3_M3/C_fallback_simple_view.png)

![Page view PDF from LibreOffice](stage3_M3/D_page_view_pdf.png)

## 3. Speed (real manuscripts, numbers only)

The three real manuscripts from M2 (copies in `/tmp`), median of four runs after the first.

| | Most text | Most tracked changes | Largest file (1.1 MB) |
|---|---|---|---|
| Server: build the preview copy after an edit | 0.17 s | 0.14 s | 0.06 s |
| Browser: fetch the copy, render, colour changes, shade comments | 0.38 s | 0.28 s | 0.12 s |
| `GET /document` (comment list), also fetched on refresh | 0.02 s | 0.02 s | 0.01 s |
| Changes marked | 34 | 860 | 5 |

So an agent change shows in the preview about 0.1–0.4 s after the tool finishes. The browser figure includes the
server build. It is higher than M2's 0.06–0.22 s because it now includes the marker rewrite and the colouring.

## 4. Changes

- `src/workspace/preview.py` (new): the preview copy. Serialize as Save would to a temp file; rewrite
  `word/document.xml` with lxml: `w:moveFrom`/`w:moveTo` → `w:del`/`w:ins`, move range markers removed;
  zero-length bookmark markers for paragraphs (`_stet_p_{paraId}`, after `w:pPr`), comment ranges
  (`_stet_c_{threadId}_s/_e`) and changes (`_stet_r_{index}_{i|d|f}_{authorIdx}_s/_e` around each `w:ins`, `w:del` and
  each run with a `w:rPrChange`). A failed rewrite logs and returns the unmarked copy.
- `src/workspace/page_view.py` (new): LibreOffice detection (macOS and Windows paths, then `PATH`, cached per app
  start), `make_pdf` (Stet's own profile in the temp folder, one conversion at a time, 120 s timeout, newest five PDFs
  kept), `open_in_default_viewer` (refuses files outside Stet's page-view folder).
- `src/routes/workspace.py`: `GET …/document/preview`, `GET /page-view/available`, `POST …/document/page-view`,
  `GET /page-view/{name}`; `GET …/document` adds `segments` to each comment (`_comment_segments`); the PATCH route,
  `ParagraphEditRequest` and `_block_for_para_id` removed.
- `src/document_model/comments.py`, `parser.py`: `Comment.display_segments` (bold, italic, highlight per run of a
  comment read from the file; display only, never written).
- `desktop_app.py`: `Api.open_page_view(path)`.
- `static/vendor/docx-preview/` (new): docx-preview 0.4.1, JSZip 3.10.2 and their licences.
- `static/js/preview.js` (new): `window.StetPreview` (render with docx-preview, author colours, comment shading with
  the CSS Custom Highlight API, card/text/paragraph links, fit to the pane width, refit when the pane resizes).
- `static/js/workspace.js`, `templates/workspace.html`, `static/css/workspace.css`: the preview pane, notice and
  fallback, formatted comment cards, the Page view button; the editor, Edit buttons and editor CSS removed.
- `static/js/doc_editor.js`: deleted.
- Tests: new `tests/test_preview.py` (39); `tests/test_workspace_api.py`: the PATCH tests replaced by
  `TestParagraphEditRetired` (route gone, no editor on the page, `doc_editor.js` 404, and the revert / reopen tests
  that used a hand edit now use a scripted agent edit).
- Build: `dist/Stet.app` rebuilt (no expiry); the archive contains `static/vendor/docx-preview/` and `preview.js`, and
  no `doc_editor.js`. The `.mcpb` and `stet-mcp` are not affected and were not rebuilt.
- Docs: glossary (modules, routes, "preview copy", "page view", `Comment.display_segments`, retirement notes), Stage 3
  plan status and test baseline, quality rule baseline.

## 5. Tests

`.venv/bin/python -m pytest tests/`: **1393 passed, 7 skipped, 0 warnings** (baseline 1355). The 7 skips are the
expected opt-in live/local tests. `tests/test_workspace_api.py` has one test fewer than before (the PATCH tests
became the retirement tests); the total still goes up.

## 6. Deviations from the spec

- **Author colours use classes, not the Highlight API.** The change markers bracket whole `ins`/`del` elements and
  runs, so the workspace sets a class and the author's colour on those elements. This also works where the Highlight
  API is missing; there, only comment shading is lost (logged once in the console).
- **The change list travels in the marker names plus one header.** Kind and author index are in each change
  marker's name, and `X-Stet-Change-Authors` holds only the author list. One real manuscript has about 1,300 changes,
  too many for a header listing each.
- **The page view route returns the PDF's location** (`{path, url}`), and a second route serves the PDF. The
  desktop app needs a file path for the system viewer, and the browser needs a URL.
- **Routes without an open document return 400**, as the existing workspace routes do, not the 404 the spec named.
- **In a browser the Page view tab is opened at the click**, then sent to the PDF when it is ready. Browsers block a
  new tab opened seconds after the click, and conversion takes 2–6 s. Where the browser gives no handle to that tab,
  the PDF is opened directly.
- **Three real manuscripts measured**, not two (the M2 set).

## 7. Observations (not changed)

- **Fit to width needs a visible pane.** In a very narrow window, the sidebar, comment list and chat can leave the
  document pane 0 px wide. The page is then fitted when the pane gets room again.
- **Paragraphs without a `w14:paraId`** (Stet generates a `NOID…` id) get no paragraph marker, so a chat link to one
  shows "That paragraph is not shown in the preview."
- **Paragraph-mark changes are not marked** (no change bars, out of scope); the sampler's 15 marked changes exclude
  them.
- **Serialization is not byte-identical between calls** when the model has new comments (a random rsid), so tests
  compare model state rather than bytes.
- **The workspace still loads Tailwind from a CDN** (out of scope), and the legacy card UI loads TipTap from esm.sh.
- **The comment list and the document share one scroll area**, so clicking text whose card is far down scrolls the
  whole pane (as before M3).
- **`README.md` still says hand-editing "is being retired"** and lists Stage 2 as planned; not in this spec's
  deliverables.
