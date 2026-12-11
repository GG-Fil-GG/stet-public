# Stage 3 M2 Spec: Preview spike

**Status:** Approved 2026-12-02 (owner added candidate D, rendering with Word)
**Plan:** [Stage 3 plan](../stage3_implementation_plan.md) M2 · **Roadmap:**
[Read-only, Word-like preview](../agentic_stet_roadmap.md#read-only-word-like-preview-core) · **Decision:** decision log
2026-11-26 (viewer read-only, as close to Word as possible; LibreOffice the leading candidate, decided after a spike).

---

## 1. Goal

Find out how Stet's workspace should show the document so it looks as Word would show it, with tracked changes and
comments, read-only. The spike measures the candidates on the same documents and ends with a recommendation and an
owner decision. It builds no product feature and adds no dependency.

## 2. Starting point

- **Current view** (`src/workspace/render.py`, `static/js/workspace.js`): one HTML block per paragraph or table row;
  insertions and deletions coloured (`diff-insert` / `diff-delete`); comment anchors highlighted and linked to the
  comment list; hand-editing through `static/js/doc_editor.js` (removed in M3). No page layout, images, headers,
  footers or comment margin; formatting changes, moves and paragraph-mark changes appear not to be shown as their own
  kind of change (to be confirmed in the spike).
- **LibreOffice** 26.8 is installed on the development Mac (`/Applications/LibreOffice.app`, 808 MB). It is already
  used as a QA tool, never in the save path (decision log 2026-11-17).

## 3. Candidates

| | Candidate | How it would work |
|---|---|---|
| A | **LibreOffice, headless** | After each change, Stet saves a temporary copy (as for export) and converts it to PDF with tracked changes shown and comments in the margin (`soffice --headless --convert-to pdf`, with the export options for comments); the workspace shows the PDF (browser PDF viewer) or page images. |
| B | **Current HTML view, read-only** | Keep `render.py` without the editing code; list what it would need to come closer to Word. |
| C | **Browser-side renderer** | A JavaScript library renders the `.docx` in the page. Main candidate: `docx-preview` (MIT), which has experimental rendering of tracked changes and comments. Tried in a throwaway page with a local copy of the library; nothing added to the repo. |
| D | **Microsoft Word** (added by the owner) | Stet asks the user's installed Word to open the temporary copy and export a PDF with tracked changes and comments shown (AppleScript on macOS; Word's COM automation on Windows, from documentation). Checked first: whether Word for Mac's scripted PDF export includes the markup; if it does not, D stops there. Also: permission prompts, Word's sandbox (where it may write), startup and per-render time, behaviour with the user's own documents open, and timeouts so a Word dialog can never block Stet or the user's work. |

## 4. What is measured

On the same files for every candidate:
- **Documents:** `test_data/synthetic/test.docx` after a Stet session that uses every change type (tracked edits,
  formatting changes, a split, a move, a deleted paragraph, a style change, comments and formatted replies, a table
  cell edit) — the "change sampler"; `structure.docx`; two real manuscripts from `test_data/local/` (the largest and
  one with tables and citations). Real manuscripts are measured locally; the report gives numbers and observations,
  never their content.
- **Fidelity:** each change type above, comments and replies (where and how they appear, formatting in replies),
  citations, tables, text boxes, images, headers/footers, page layout; compared with Word's own display (screenshots
  or PDF from Word, synthetic files only).
- **Speed:** time to show a document after opening, and after one more agent change (median of 5), on the
  development Mac.
- **Packaging:** size added to the Stet app; bundled vs separate install; what a user must do; macOS and Windows
  (Windows from documentation, not tested); licence.
- **Use in the workspace:** whether clicking a comment can still go to its place, whether the agent's changes can
  still be highlighted, offline use, and behaviour when two renders overlap or the renderer fails.

## 5. Deliverables

- `docs/specs/stage3_M2_report.md`: a comparison table per criterion, screenshots of the synthetic documents
  (in `docs/specs/stage3_M2/`), measurements, risks, and a recommendation, including what should stay interactive
  (input for M3).
- An owner decision (AskQuestion) recorded in the decision log; if it adds a dependency (LibreOffice, a JavaScript
  library, `pywin32` for Word on Windows), the decision log entry is that dependency's approval.
- Stage 3 plan status updated. Spike scripts stay in `/tmp` or `test_data/local/eval/` (not committed); no change to
  `src/`, `static/` or tests. The test baseline is unchanged (1355 passed, 7 skipped).

## 6. Out of scope

- Building the preview, changing the workspace, removing hand-editing (all M3).
- Adding any dependency or bundling anything (needs the owner decision first).
- A preview for Claude Desktop or ChatGPT users (they work in their own app; the saved copy opens in Word).
- Accept/reject or any editing in the preview; the optional Stage 3 items (comment margins in the HTML view,
  headings outline, multi-tab, reference file previews).
