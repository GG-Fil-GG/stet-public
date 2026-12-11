# Stage 3 M2 Report: Preview spike

**Spec:** [stage3_M2_spec.md](stage3_M2_spec.md) · **Date:** 2026-12-02 · **Status:** Complete. Owner decision 2026-12-02: docx-preview as the live preview plus an on-demand
LibreOffice page view when installed, not bundled (decision log)

## 1. Outcome

- **D (Word) stops at the first check.** Word for Mac's scripted PDF export gives the final view without tracked
  changes or comments, even with "print revisions" and "print comments" switched on. On Windows, Word's
  automation can export with markup (from documentation, not tested), but a Mac-only gap rules D out as the main
  preview.
- **A (LibreOffice) is the closest to Word**, with coloured changes, moves, formatting changes, a comment margin with
  formatted replies, real pages, tables and images. It is also **slow on real manuscripts**: 1.7–6.3 s for every
  re-render (0.7 s on the small sampler). It drops part of the comments when they are dense (about 77% of the comment
  text shown in a manuscript with 203 comments). It adds 808 MB if bundled, and it is a PDF, so clicking a comment to
  reach its place has to be rebuilt on top of it.
- **C (docx-preview) is fast and small**: 0.06–0.22 s to re-render after a change (serialize plus render) and about
  170 KB of JavaScript, running in the page, so it can stay interactive. It renders tables, images, headers and
  highlight, and its tracked changes look like Word's "simple" view in black. **As shipped, it drops moved text
  entirely.** That is fixed if Stet hands it a preview copy with moves rewritten as deletion plus insertion (tried
  in the spike: the moved paragraph then shows in both places). Formatting changes are not marked and pages break
  only at explicit breaks.
- **B (current view) is the fastest** (0.28 s to open the largest manuscript, about 30 ms to refresh after a change)
  and fully interactive, but **the furthest from Word**. It has no pages, tables come out as plain blocks, and there
  are no images, headers, highlight, heading styles or formatting-change markup. A move shows as a plain insertion
  plus deletion, and reply formatting is dropped.
- **Recommendation (section 7):** C as the workspace preview, wrapped by Stet (a preview copy with moves rewritten,
  Stet's own comment list kept, author colours added if feasible). Optionally, A on demand for a page-exact PDF when
  LibreOffice is installed, not bundled.

## 2. Documents

| | Paragraphs | Tables | Insertions, deletions, moves (XML marks) | Comments | Notes |
|---|---|---|---|---|---|
| Change sampler (`test.docx` after a Stet session) | 32 | 1 | 17 | 10 | every change type in the spec, plus 4 formatting/style change marks; formatted replies |
| `structure.docx` | 7 | 0 | 1 | 1 | synthetic |
| Real manuscript, most text | 1947 | 12 | 32 | 73 | 390 citation fields, 4 header references |
| Real manuscript, most tracked changes | 1258 | 6 | 1297 | 203 | |
| Real manuscript, largest file (1.1 MB) | 648 | 9 | 4 | 23 | images; 1 formatting change |

The sampler was built through Stet's own tools. It contains a tracked edit with italic `p<0.001`, highlight and bold
formatting changes, a split, a moved paragraph, a deleted empty paragraph, a style change to Heading 2, a table cell
edit, three formatted replies, a new comment and an inserted paragraph. The real manuscripts were measured locally,
and only numbers are reported. None of them contains a moved paragraph.

## 3. Fidelity (change sampler, compared with Word)

| What | A LibreOffice | B current view | C docx-preview | D Word (Mac, scripted PDF) |
|---|---|---|---|---|
| Insertions, deletions | Coloured by author, underline and strike | Green and red background | Black underline and strike, no author colour | Not shown |
| Formatting change (bold, highlight) | Shown as a change (coloured, bold) | Final formatting shown, highlight missing, not marked as a change | Final formatting and highlight shown, not marked as a change | Final only |
| Move | Green, at both places | Plain insertion plus deletion | **Moved text missing**; both places shown once moves are rewritten in the preview copy | Final only |
| Split, deleted empty paragraph, style change | Change bar only; Heading 2 style applied | Not marked; style not applied | Not marked; style applied | Final only |
| Table cell edit | Shown in the table | Shown, but the table is plain blocks | Shown in the table | Final only |
| Comments and replies | Margin balloons with author and date; **bold and highlight kept in replies**; dense comments cut off | Side list with replies; reply formatting dropped | Icons that open popovers; bold kept | Not shown |
| Citations | Rendered as text | Rendered as text | Rendered as text | Rendered |
| Images, headers and footers, page layout | Yes, real pages | No | Yes; pages break only at explicit breaks | Yes |
| Fonts | Substitutes: Carlito for Calibri and Liberation for Times/Arial (same metrics, so similar line breaks); Aptos and Palatino get non-matching serifs, which moved a table to the next page in the sampler | Browser font | Browser font (Times when the font is missing) | Exact |

Screenshots (synthetic files only):

- A: ![LibreOffice page 1](stage3_M2/A_libreoffice_p1.png) ![LibreOffice page 2](stage3_M2/A_libreoffice_p2.png)
- B: ![Current view](stage3_M2/B_current_view.png)
- C: ![docx-preview](stage3_M2/C_docx_preview.png)
- D: ![Word's scripted PDF, no markup](stage3_M2/D_word_pdf_p1.png)

Text completeness on the real manuscripts, as characters shown compared with characters in the file:
- **C:** 1.00–1.01 of the body text in all three manuscripts.
- **A:** all of the body text. With comments in the margin, the manuscript with 203 comments showed about 77% of
  the comment text; the rest is cut off where balloons pile up.
- **C's page counts are not real pagination:** 19 "pages" against LibreOffice's 77 for the manuscript with the most
  text, and 1 against 13 for the largest file.

## 4. Speed (development Mac, median of 5)

"After a change" is the time from the model changing to the view being updated:
- **A and C:** serialize a preview copy, then render it.
- **B:** fetch the snapshot, then render it in the browser.

| | Sampler / `structure.docx` | Most text | Most changes | Largest file |
|---|---|---|---|---|
| Serialize preview copy (A, C) | < 0.01 s | 0.09 s | 0.08 s | 0.03 s |
| **A** open (warm) / after a change | 0.72 s / 0.71 s | 3.4 s / 3.4 s | 6.2 s / 6.3 s | 1.7 s / 1.7 s |
| A first run of the session (cold) | 1.3–2.1 s | 3.5 s | 6.3 s | 1.8 s |
| **B** open / after a change | < 0.01 s server, 3–7 ms render | 0.28 s in the browser (12 ms of it rendering) / about 0.03 s | 0.13 s server / about 0.01 s server | 0.05 s server / about 0.01 s server |
| **C** render / after a change | 16–17 ms / about 0.02 s | 0.13 s / about 0.22 s | 0.08 s / about 0.16 s | 0.04 s / about 0.06 s |
| **D** (sampler only) | about 6 s to open plus about 6 s to export | | | |

A's time is dominated by LibreOffice's layout, and it grows with tracked changes and comments. It cannot be done for
part of a document, so every agent change pays the full time.

## 5. Packaging

| | Size added | Install | Licence | Windows (from documentation) |
|---|---|---|---|---|
| A | 808 MB installed on the Mac (the roadmap estimated about 500 MB bundled) | Bundle it, or ask the user to install LibreOffice and detect it | MPL-2.0 | Same command-line conversion; separate MSI install or bundle |
| B | none | none | own code | same |
| C | about 170 KB (`docx-preview` 75 KB, `JSZip` 98 KB), served locally | none | Apache-2.0 (the spec said MIT; it is Apache-2.0) and MIT for JSZip | same (runs in the browser) |
| D | none (uses the user's Word) | Word must be installed; macOS asks permission to automate Word | none needed | `pywin32` plus `ExportAsFixedFormat` with the "document with markup" item |

## 6. Use in the workspace

| | Click a comment to reach its place | Highlight the agent's latest change | Offline | Overlapping renders, failures |
|---|---|---|---|---|
| A | Must be rebuilt by mapping PDF text positions back to paragraphs | Same mapping needed; Stet's changes do get their own author colour | Yes | One LibreOffice profile runs one conversion at a time, so a queue and a timeout are needed; a crash or hang means no view until the next render |
| B | Works today | Works today | Yes | Works today |
| C | Possible: it is HTML in the page and marks comment anchors (`comment-ref`); linking them to Stet's comment list is M3 work, not tried | Possible but not tried: paragraphs carry no Stet ids, so it would need matching or markers in the preview copy | Yes | Ignore a stale render; fall back to B's view if rendering throws |
| D | No (PDF) | No | Yes | Word dialogs can block automation; a Word Save As outside its sandbox raised a file-access dialog; the user's own Word work is affected |

## 7. Recommendation

**C as the workspace preview, wrapped by Stet.** It is the only candidate that is both close enough to Word
(pages, tables, images, headers, highlight, tracked changes in place) and fast enough to refresh after every agent
change on a full manuscript. It also stays in the page, so the workspace can remain interactive. For M3:

- Stet renders a **preview copy** (as for export) in which moves are rewritten as deletion plus insertion. This was
  tried in the spike and closes the content-loss gap. Any other rewrite needed for fidelity goes in the same step.
- **Stet's comment list stays** (from the current view), with reply formatting added, rather than docx-preview's
  popover icons. Clicking a comment goes to its anchor.
- **What stays interactive:** the comment list (click to go to the anchor), highlighting the agent's latest change,
  selecting text to quote it in the chat, and the chat itself. Nothing in the document is editable (hand-editing is
  removed as planned).
- **To check in M3, not promised:** author colours and a visible mark for formatting changes (CSS on what
  docx-preview outputs). If it cannot be done, formatting changes stay unmarked, as in the current view.
- **Optional, owner's choice:** a "page view (PDF)" button that runs A on demand when LibreOffice is already
  installed. It would not be bundled or refreshed on every change, and it gives an exact-pages check before sending.
- Not recommended: A as the live view (seconds per change, PDF interactivity, 808 MB), B as it is (too far from
  Word), D (no markup on Mac).

## 8. Risks

- docx-preview is version 0.4.1 and its tracked-change and comment rendering is marked experimental. A future version
  may change its output. Mitigation: serve a fixed local copy and cover it with a test on the sampler.
- docx-preview does not paginate like Word, so page numbers in the preview are not Word's. The optional A button covers
  the cases where pages matter.
- Rewriting moves in the preview copy shows a move as a delete and an insert, not Word's green double underline. The
  saved file is unchanged.
- If A is added on demand, LibreOffice's font substitutes (Aptos, Palatino) can move tables and page breaks.

## 9. Observations (not changed)

- **The printer incident.** In the D check, Word's scripted `print out` sent the sampler to the owner's real printer.
  The job was cancelled and the queue is empty. Any future Word automation must never use printing commands, and
  must restore any Word setting it changes (the "print comments" setting was restored).
- **Word's sandbox.** Word for Mac can only save into its own container; a scripted Save As into `/tmp` raised a
  file-access dialog that hung the script.
- **The workspace's folder dialog** has no native picker in the embedded browser, so it falls back to typing a path.
  This was already known and is unchanged.
- **docx-preview is Apache-2.0, not MIT** as the spec said.

## 10. Tests

No code changed in `src/`, `static/` or `tests/`; the spike scripts stayed in `/tmp/m2`. The baseline is unchanged:
1355 passed, 7 skipped, 0 warnings.
