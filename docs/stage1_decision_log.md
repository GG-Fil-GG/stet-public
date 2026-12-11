# Stage 1 Decision Log

**Chronological record of decisions made *during* Stage 1 implementation**, and since then of the hardening track and later direction decisions (kept in one file so there is one place to look).

This document captures choices that arise mid-implementation and are not already covered by the up-front [Resolved decisions](stage1_implementation_plan.md#resolved-decisions) section of the implementation plan.

**Why a separate doc?** The implementation plan's "Resolved decisions" section is the constitution — finalized before coding starts. This log is the running record of follow-up choices: what to do when a spec is ambiguous, what naming convention to pick when the glossary is silent, what trade-off was taken when two acceptable paths existed.

---

## How to use this document

- **For me (the AI assistant):** When a non-trivial decision arises during implementation that is not pre-decided in the plan, log it here as part of the milestone report. Future sessions read this before starting work to avoid re-litigating settled questions.
- **For the project owner:** This is where to spot decisions you would have wanted to weigh in on. If an entry surprises you, raise it.

Each entry follows this format:

```
### YYYY-MM-DD — Milestone N — Short title

**Question:** What was unclear or required a choice.

**Choice:** What was decided.

**Rationale:** Why, in one paragraph.

**Alternatives considered:** Brief list, if any were realistic.

**Reversible?** Yes / No / Costly. (Helps future sessions know how serious it is to change.)
```

If a decision is later overturned, add a new dated entry that supersedes the older one and link both ways.

---

## Decisions

### 2026-12-03 — Stage 3 M5a — Tables as a text grid; rows through merges as Word allows

**Question:** How should the agent change table structure, and what should Stet do where Word cannot track a change
(the M5 Word step showed that Word does not track deleting a row through a vertical merge, or column, merge and
split changes)?

**Choice:** The agent reads a table as a text grid with positional ids and a version, and changes it by editing the
grid (`edit_table`); M5a covers cell text, rows and deleting a table, and M5b (own spec) columns, merges and splits.
Deleting a row through a vertical merge is refused with tracking on and done with `track_changes=False`, adjusting
the merge as Word does; the merged cell's text is kept and reported (Word loses it). `edit_table` has `dry_run`, and
both write tools have `track_changes` (default true). Found during the local check: accepting the deletion of a
table's last row removes the table, as Word does.

**Rationale:** One text form for reading and writing lets the agent see a table whole and change it in one step,
and the version keeps positional ids safe without writing ids into the file. Refusing what Word cannot track keeps
every tracked change one the user can review in Word.

**Alternatives considered:** One tool per operation (add row, delete row) on cell paragraph ids; making untracked
merge changes silently; letting merged-cell text be lost, as Word does.

**Reversible?** Yes: the grid is internal to the tools, and the refusals can be relaxed.

### 2026-12-03 — Hardening H18 — Comment ids in Word's range; existing ones repaired on save

**Question:** About half of Stet's comments were collapsed to a point in Word because their `durableId` was above
the limit in Microsoft's specification. Should Stet only make new ids correct, or also replace out-of-range ids
already in files it saved before?

**Choice:** Both. New `durableId` and `textId` values stay in range, and every out-of-range `durableId` of a comment
by Stet (author "Stet") is replaced when Stet saves the file. Comments by anyone else are never changed (owner, after
the first implementation: Stet should never touch a comment it did not write). Existing `textId` values are left as
they are.

**Rationale:** Files Stet saved before the fix still hold the comments' ranges until Word saves over them, so a
repair brings those comments back. No effect of an out-of-range `textId` is known, and changing one would touch
paragraphs the edit did not.

**Alternatives considered:** Fix new comments only; repair every out-of-range comment whoever wrote it (first
implementation); also rewrite existing `textId` values.

**Reversible?** Yes.

---

### 2026-12-03 — Hardening H17 — Text boxes shown as markers; deleted boxes as Word writes them; comment positions in the agent's text

**Question:** H16 kept a text box at its old position, so replacing the word before a box put the new word after
it, and a tracked deletion left the box's own text unmarked. How should the agent see a text box, how should a
deleted box be written, and should `add_comment` positions count markers?

**Choice:** A text box shows as a `[TEXT_BOX_n]` marker in the agent's text; the agent keeps, moves or removes it
(removing deletes the box; unknown, repeated or added markers are refused). A deleted box is written as Word writes
it, checked against one owner save in Word: the box run inside the deletion, its own text unchanged. `add_comment`
positions count in the agent's text (with citation and box markers), as `format_text` and `split_paragraph` do.

**Rationale:** Word places a replaced word where it was typed; only a marker lets the agent's text say which side
of the box a word is on. Matching Word's own XML avoids a deletion that looks different from Word's. Positions the
agent computes from the text it is given must mean the same thing in every tool.

**Alternatives considered:** Keep the zero-width box and guess its side from spacing; mark the box's text as
deleted too; keep `add_comment` in visible-text positions and tell the agent.

**Reversible?** Yes. Work saved before H17 (no markers) keeps the H16 handling.

---

### 2026-12-02 — Hardening H16 — Text-box paragraphs editable; citations joined to a word kept unchanged

**Question:** H16 fixes the body text-box bug found in M4 and the stray text and citation churn in edits next to
author-year citations. Should paragraphs holding a text box (body and cell) become editable around the box, or be
refused like the M4 cells? And should the diff also keep a citation joined to the word before it ("word.(Author
2019)") when only that word changes?

**Choice:** Text boxes editable: the paragraph's own text is edited and the box is kept unchanged at its position
(also when all the text around it is deleted); cell paragraphs with a text box become editable too, and only cells
recorded in work saved before M4 stay read-only. Joined citations: included; editing "word" changes only "word",
and "(Author 2019)" stays unchanged (owner: "editing word should not affect the citation").

**Rationale:** Word lets the user edit text around a text box; the box's text itself stays out of the model. A
citation the agent did not change should not appear as deleted and re-inserted in Word's revision list.

**Alternatives considered:** Text boxes read-only (`unsupported`, as the M4 cells); leave joined citations as one
diff token (the citation deleted and re-inserted with the word).

**Reversible?** Yes.

---

### 2026-12-02 — Stage 3 M4 — Table cell paragraphs holding a text box stay read-only

**Question:** The M4 spec made every cell paragraph editable, including those holding a text box. During
implementation, editing a body paragraph that holds a text box turned out to delete the box and save broken XML
(and the box text is read twice). Should cell paragraphs with a text box become editable anyway?

**Choice:** No. They keep the H9 refusal (`unsupported`), with their text read without the text-box content. The
body-paragraph bug is reported ([M4 report §8](specs/stage3_M4_report.md#8-observations-not-changed)) for a
separate hardening fix. Nested tables stay unmodelled as the spec planned. The known gap is narrowed to these two.

**Rationale:** Making them editable would carry the body bug into tables. Keeping the refusal protects the file, and
the agent already leaves such changes to the user in Word.

**Alternatives considered:** Fix the body-paragraph text-box handling within M4 (outside the approved spec); make
cell text boxes editable and accept the risk.

**Reversible?** Yes (once text-box paragraphs are handled, the parser stops recording them as read-only).

---

### 2026-12-02 — Stage 3 M2 — Workspace preview: docx-preview, LibreOffice page view on demand

**Question:** How should the workspace show the document read-only, as Word would? Spike candidates
([M2 report](specs/stage3_M2_report.md)): LibreOffice headless to PDF, the current HTML view read-only,
docx-preview in the browser, and Word (added by the owner).

**Choice:** M3 builds the live preview with `docx-preview` (Apache-2.0, with `JSZip`, MIT; about 170 KB, served
from a local copy). Stet renders a preview copy in which moves are rewritten as deletion plus insertion (as shipped,
docx-preview drops moved text). Stet's own comment list stays. In addition, a "page view (PDF)" runs LibreOffice on
demand when it is already installed on the user's machine; LibreOffice is not bundled. This entry approves both
dependencies on those terms. Supersedes "LibreOffice the leading candidate" (2026-11-26).

**Rationale:** docx-preview is close enough to Word (pages, tables, images, headers, highlight, tracked changes in
place) and refreshes in 0.06–0.22 s on real manuscripts, staying in the page so comments and agent changes can stay
interactive. LibreOffice is the closest to Word but takes 1.7–6.3 s per change on real manuscripts, cuts off dense
comments, is a PDF and would add 808 MB, so it fits an occasional exact-pages check, not the live view. Word's
scripted PDF on the Mac has no markup.

**Alternatives considered:** LibreOffice as the live view; the current HTML view improved; docx-preview without the
LibreOffice page view; Word.

**Reversible?** Yes (the preview is display only; the save path is unchanged).

---

### 2026-12-01 — Stage 3 — Text formatting in scope, first in Stage 3

**Question:** The Stage 2 pilot showed the agent cannot format replies (the owner's house style uses a bold, yellow
"MW response:") or text. Is formatting in scope, and when should it be built?

**Choice:** In scope (scope boundary updated): bold, italic, underline, superscript, subscript and highlight, in the
text as tracked formatting changes and in comments and replies. It is the first milestone of Stage 3, before the
preview spike ([Stage 3 plan](stage3_implementation_plan.md), approved 2026-12-01). Not included: fonts, sizes,
other colours.

**Rationale:** Needed in every real run, and independent of the preview. The earlier complication (the legacy card
UI's live editable diff interfering with formatting edits) came from hand-editing, which is out of scope; the agent
path can use the M5 approach (XML transform on a base copy, Word's own `w:rPrChange`).

**Alternatives considered:** After the preview and tables; as a hardening milestone before Stage 3 planning.

**Reversible?** Yes.

---

### 2026-11-28 — Stage 2 — Official Claude / ChatGPT plugin listing deferred

**Question:** Should Stet become a listed Claude / ChatGPT plugin, to simplify installation and for credibility?

**Choice:** Not now; revisit after the M6 pilot (owner, 2026-11-28).

**Rationale:** As of 2026-11-28: Claude's directory no longer accepts `.mcpb` desktop extensions; a local server can
only be listed inside a plugin bundle, and a plugin's local server is ignored in regular Claude chat (it runs in
Cowork on the user's computer and in Claude Code). ChatGPT accepts local (desktop-only) plugins only from
allowlisted partners; others must submit a remote HTTPS server. A remote Stet would mean manuscripts leave the
user's computer (hosting, sign-in, privacy policy), a product-direction change. Installation friction can instead
be reduced by code signing/notarization (waiting on the Apple Developer membership), a one-step ChatGPT installer,
and a download page.

**Alternatives considered:** A plugin bundle for Cowork / Claude Code; a remote server; applying for OpenAI's
local-plugin allowlist. All left for the revisit.

**Reversible?** Yes.

---

### 2026-11-28 — Hardening H14 — Stet mimics Word's behaviour

**Question:** When Stet records a change that Word could also record (a move, a split, a deletion), whose behaviour
sets the standard, and may Stet refuse a change Word allows?

**Choice:** Word's. Owner rule (2026-11-28): "we're trying to mimic Word's behaviour." Stet writes the markup Word
writes for the same action, checked by doing the action in Word and reading the saved XML, and does not refuse
changes Word accepts.

**Rationale:** Users review Stet's work in Word; anything Word would do differently looks wrong to them, and a refusal
Word doesn't have (the M5 refusal to move an edited paragraph) blocks ordinary work.

**Alternatives considered:** Stet-specific simplifications with refusals for awkward cases (the M5 approach for moves)
— rejected by the owner.

**Reversible?** Yes, but it is a product rule; change only by owner decision.

---

### 2026-11-28 — Hardening H14 — How a paragraph with tracked changes is moved

**Question:** How should a tracked `move_paragraph` record a paragraph that already holds tracked changes (refused
in M5)?

**Choice:** As Word does (checked 2026-11-28 by cut and paste in Word with Track Changes on): a paragraph with no
tracked changes or only insertions is recorded as a move (existing insertions stay inside the moved-from text; the
moved-to copy is its current text, unmarked inside the move); a paragraph containing a tracked deletion is recorded
as a deletion at the source plus an inserted paragraph at the destination. The tool result says which
(`recorded_as`).

**Rationale:** Follows the rule above; both forms open, accept and reject correctly in Word.

**Alternatives considered:** Always delete + insert (simpler, but not what Word does for an unedited paragraph);
keep the refusal — rejected by the owner.

**Reversible?** Yes.

---

### 2026-11-27 — Stage 2 M5 — Paragraph tools by rebase; Word's own revision markup

**Question:** How should split, merge, insert, delete, move and style changes be implemented, given that the
serializer patches the original `document.xml` paragraph by paragraph and cannot reorder or cut paragraphs?

**Choice:** Rebase: each paragraph tool saves the current work to a base copy, changes that copy's XML directly
(paragraph-mark `ins`/`del`, `moveFrom`/`moveTo`, `pPrChange`, as Word writes them) and re-reads it into the open
document. Details: an untracked merge keeps the first paragraph's id and properties; comments go with a moved
paragraph to its destination; a tracked move of a paragraph that already has tracked changes is refused (move first,
then edit); a new paragraph after one takes the style Word gives the next paragraph (`w:next`), before one it copies
that paragraph's properties.

**Rationale:** Each transform works on a complete, valid document and composes with every edit before and after it,
without teaching the patcher about cuts and reordering. Checked in Microsoft Word: accept-all gives the intended
structure, reject-all the original.

**Alternatives considered:** A structure pass inside the serializer (offsets in edited paragraphs would have to be
mapped back to the original); reusing `edit_paragraph`'s `\n\n` path or the unused model split/merge (neither writes
paragraph-mark revisions; the model helpers flatten formatting).

**Consequences:** After a paragraph tool, Stet's earlier edits from the session are ordinary tracked changes in the
base copy: `resolve_tracked_changes` can resolve them, and an export without tracked changes still carries them.

**Reversible?** Yes (the tools are additive; the base copy is internal).

---

### 2026-11-27 — Stage 2 — One parent folder for Claude Desktop (no code change)

**Question:** The Claude Desktop extension sees one folder, set deep in Settings. Change the code so the folder need
not be reconfigured per project?

**Choice (owner):** No code change; choose a parent folder (e.g. `Writing projects`) and name documents by path in
prompts. Recorded in the [user guide](connect_claude_chatgpt.md).

**Consequences:** `list_workspace_files` lists the whole parent folder; MCP state is kept in the parent's `.stet/mcp/`.

**Reversible?** Yes.

---

### 2026-11-27 — Hardening H13 / roadmap — Expiry per build; signing waits for an Apple Developer membership

**Question:** The desktop app's hard-coded beta expiry (2026-05-01) had passed, and builds are unsigned. Both must be handled before builds go to anyone else.

**Choice:** (1) Expiry becomes a build-time setting: no expiry by default, `STET_EXPIRES=YYYY-MM-DD` for tester builds (owner; H13). (2) Code signing and notarisation are recorded as a must-do before sharing builds, in a new roadmap list, to be specified once the owner has an Apple Developer Program membership (owner).

**Rationale:** The owner's own builds should not expire, while tester builds may need an end date. Signing needs a certificate in the owner's name, which this machine does not have.

**Alternatives considered:** (1) Remove the check; a new hard-coded date. (2) Enrol now and specify signing immediately.

**Reversible?** Yes.

### 2026-11-27 — Stage 2 M4 — Separate `stet-mcp` executable instead of an MCP mode in the app; no expiry date

**Question:** The Stage 2 plan said the packaged app would start in MCP mode (`--mcp --root`). Should it, and should the MCP program carry the app's beta expiry check?

**Choice:** A separate console program, `stet-mcp` (PyInstaller one-folder build from the same code), shipped inside the Claude extension and used by ChatGPT. No expiry date (owner, M4 approval). The desktop app and its build are unchanged.

**Rationale:** The app is a windowed one-file build: on Windows a windowed build has no standard input/output, which a stdio MCP server needs, and a one-file build unpacks itself on every start (ChatGPT's default startup limit is 10 s). A console one-folder build starts in about half a second and works the same on every platform. The app's expiry date (2026-05-01) has already passed; the owner is the only user for now.

**Alternatives considered:** `--mcp` mode in the desktop app (the plan's wording; macOS only in practice).

**Reversible?** Yes.

### 2026-11-27 — Stage 2 M2 — After a save the MCP open document stays the original; `create_document` not exposed

**Question:** (1) In the app, Save As switches the open document to the saved copy. Over MCP, with copies-only saving, should it? (2) The plan's M2 row listed `create_document` for MCP; the 2026-11-26 direction puts authoring out of scope.

**Choice:** (1) The open document stays the original; after a save it is marked clean and its unsaved-work snapshot is deleted, and later saves can update the same copy with `overwrite=true`. (2) `create_document` is not exposed over MCP (owner, M2 approval).

**Rationale:** (1) If the copy became the open document, it would also become the protected "original" and the client could not update it. The work lives in the copy, so re-opening the original after a save gives the pristine file. (2) Stet revises existing manuscripts; a blank-document tool serves authoring only.

**Alternatives considered:** (1) Switch to the copy as the app does (not put to the owner; conflicts with copies-only).

**Reversible?** Yes.

### 2026-11-27 — Hardening H12 — Model-bound JSON keeps real characters

**Question:** Tool results were serialised with Python's default `ensure_ascii=True`, so special characters reached the model as `\uXXXX` codes and the M9a placeholder protection never applied to them. Fix at the source, or rely on H11's decoding?

**Choice:** Fix at the source: `ensure_ascii=False` at the six places that serialise JSON into model-bound text (owner: "a small fix spec (H12) before continuing Stage 2"). H11's decoding stays as a safety net. Conversations saved before H12 are not rewritten.

**Rationale:** The model should never see an escape code it might copy; with real characters, `protect` swaps mapped characters for placeholders as designed. This matches the MCP server (Stage 2 M1), which already serialises with `ensure_ascii=False`.

**Alternatives considered:** None put to the owner.

**Reversible?** Yes.

### 2026-11-27 — Stage 2 M1 — MCP results use real characters; argument checks match the loop

**Question:** How should the MCP server serialise tool results and check arguments?

**Choice:** Results are JSON with real characters (`ensure_ascii=False`), so external models see `≥`, not `\u2265`. Arguments are checked by binding them to the handler's signature, exactly as the agent loop does (H3), rather than validating against the JSON schema as the spec worded it.

**Rationale:** Identical errors on both front doors; no escape codes for external models to copy (the cause of the H11 defect in the app, reported in the M1 report).

**Alternatives considered:** Default `json.dumps` (escapes); Pydantic validation against the input schema (different error messages from the loop).

**Reversible?** Yes.

See [Stage 2 M1 report](specs/stage2_M1_report.md).

### 2026-11-27 — Stage 2 design — local stdio, explicit document sessions, one engine with two front doors

**Question:** The roadmap left three questions for the Stage 2 (MCP) plan: how Claude and ChatGPT connect, how an external client opens, edits and saves a document, and where the agent loop runs.

**Choice:**
- **Transport:** local only (stdio), for Claude Desktop and the ChatGPT desktop app. The roadmap's earlier note that ChatGPT needs a remote server was out of date: its desktop app runs local MCP servers (checked 2026-11-27); only chatgpt.com in the browser needs a remote server or tunnel.
- **Sessions:** explicit open / edit / save-a-copy tools, mirroring the workspace model; server limited to one folder chosen at install.
- **Agent loop:** Stet's app keeps its own loop with direct tool calls; the MCP server is a second entry point to the same tools. The Stet UI does not become an MCP client.

**Rationale:** The smallest Stage 2 that makes Stet usable from Claude and ChatGPT while keeping documents local and the app working with local models. The other options stay open for later.

**Alternatives considered:** Transport: also a local HTTP address; also chatgpt.com via remote server or tunnel. Sessions: every edit writes the file; automatic open with immediate saves to a copy. Loop: Stet UI as an MCP client of its own server (original roadmap); MCP server inside the running app with live viewing.

**Reversible?** Yes.

### 2026-11-27 — Hardening H11 — Decode `\uXXXX` escapes in model output; local-model testing approach

**Question:** In the first local-model pilot (Qwen3.5 9B via Ollama, synthetic test document), the model wrote `≥` as the literal text `\u2265`, which reached the document as a tracked insertion. Fix it, and how should local models be tested from now on?

**Choice:**
- **H11:** `unicode_protection.restore` decodes literal `\uXXXX` escapes (U+00A0 and up; surrogate pairs; ASCII/control and lone surrogates left as written), on both providers. Legacy card UI untouched.
- **Testing approach (owner):** routine testing through cloud APIs; a local-model check at major checkpoints on the small synthetic test document (`Stet test/Editorial/test.docx`), whose comments have known answers. Better hardware is needed for local use at scale; the fanless 16 GB MacBook Air overheats on long runs.

**Rationale:** The fix is one function at the existing boundary that already handles model character corruption. A long local run on a real manuscript is not practical on current hardware; the small document gives a comparable, minutes-long check.

**Alternatives considered (by the agent, not put to the owner):** a prompt instruction not to escape characters (unreliable with small models); also decoding ASCII/control escapes (would bypass the M9f guard).

**Reversible?** Yes.

See [H11 report](specs/hardening_H11_report.md).

### 2026-11-26 — Direction revised after Stage 1 — revision, not authoring; local models; MCP; read-only preview

**Question:** Stet began as a tool for addressing reviewer comments with local models, when using Claude or ChatGPT meant copying text in and out. Both now edit Word, Excel and PowerPoint themselves, and the roadmap had grown towards a single app for creating manuscripts with AI. The owner raised three concerns: hand-editing in Stet's viewer is weak, and LibreOffice-style viewing may be enough; whether the agent should run its own scripts, as Claude does; and where Stet's scope should end.

**Choice:**
- **Boundary:** Stet revises existing Word manuscripts (comments, tracked edits, replies, reading supporting files, the table edits reviewers ask for). Out of scope: authoring from scratch, Excel and PowerPoint editing or creation, figures, hand-editing in Stet. This reverses the 2026-11-23 entry that planned PowerPoint and Excel editing for Stage 3.
- **Viewer:** read-only, as close to Word as possible. LibreOffice is the leading candidate, decided after a Stage 3 spike (owner prefers it for fidelity). The "manual editing supported" roadmap decision is superseded.
- **TipTap work kept:** before workspace hand-editing is removed, the last commit with it is tagged `editable-viewer-final`. The legacy card UI's own editor is unaffected.
- **Scripts:** manuscript changes go only through Stet's tools. Read-only calculation scripts may be considered later as a separate sandboxed tool.
- **Local models are first-class.** A real-manuscript local-model pilot comes next (no code).
- **Stage 2 (MCP)** is kept, with interoperability with Claude and ChatGPT as its main purpose. ChatGPT may require a remote server; the Stage 2 plan checks this.
- **Order:** local-model pilot, then Stage 2, then Stage 3 (preview first, then table revision).
- **Definition of done:** a full reviewer round on a real manuscript with a local model, the file opens in Word without repair, every change reviewable; the same tools usable from Claude or ChatGPT.

**Rationale:** Tracked-change fidelity, with any model including local ones, is where Stet does better than the scripts Claude and ChatGPT run; breadth (authoring, Excel, PowerPoint) is where they will stay ahead. Owner: it is better to finish a small project than to dream about a large one. The owner hopes for a product, and a set of tools used by bigger services is an equally good outcome; local-model use matters even though recent pilots used a cloud model.

**Alternatives considered:** Keep the editable viewer in main behind a setting (rejected: keeps its tests and upkeep); an archive branch instead of a tag; committing to LibreOffice before a spike; MCP or the viewer before the local-model pilot.

**Reversible?** Yes. Recorded in the [roadmap](agentic_stet_roadmap.md) (Vision, Scope boundary, Definition of done, Stages 2–3).

### 2026-11-23 — Hardening track closed; leftovers recorded, no H11

**Question:** The table-only re-run confirmed H10 and opened cleanly in Word, which meets the exit criterion. The H8–H10 reports listed further observations (agent-raised, not owner requests). Fix any of them in an H11 first, or record them and move on?

**Choice:** No more hardening milestones. All the observations go to a minor backlog in the hardening plan as nice-to-haves; they become work only if the owner picks them. The track is closed and Stage 2 planning starts next.

**Rationale:** Owner decision: none was requested, and none blocks the Stage 2 refactor. Proposing an H11 for them was scope creep.

**Alternatives considered:** An H11 for an EndNote bibliography guard (proposed by the agent); an H11 covering all items.

**Reversible?** Yes. Any item can become a spec later.

### 2026-11-23 — Table structure and PowerPoint/Excel editing assigned to Stage 3

*PowerPoint/Excel part superseded by the [2026-11-26 direction](#2026-11-26--direction-revised-after-stage-1--revision-not-authoring-local-models-mcp-read-only-preview): out of scope. Table structure stays in Stage 3.*

**Question:** The table-only re-run after H10 showed that the agent cannot change table structure (delete a row, delete an alternative table layout, pool rows across TNM editions); it replied with the needed changes instead. Where does this work belong, together with the owner's earlier requests for creating tables, changing table layout and style, and making PowerPoint figures and Excel charts?

**Choice:**
- **Stage 3**, not Stage 2: Stage 2 only moves the existing tools to MCP.
- The roadmap's Stage 3 Tables section now covers viewing, complex-cell editing, structural edits (rows, columns, whole tables, merges), creating tables (including from markdown), and layout and style.
- A new Stage 3 section covers PowerPoint and Excel editing, including native charts and figure slides.
- The hardening plan's known gaps add "table structure cannot be changed" and now say each gap goes to the stage that owns it, not "Stage 2".

**Rationale:** The agent's fallback (a reply describing the change) works and is safe, so this is a capability to add, not a defect to harden.

**Alternatives considered:** Stage 2 (proposed, then corrected by the owner: Stage 2 is the MCP conversion).

**Reversible?** Yes.

### 2026-11-23 — Hardening H10 — `list_comments` gives comment locations, with table and point context

**Question:** In the 2026-11-23 exit re-pilot, two comments spanning Table 1's `n` row came back from `list_comments` with no quoted text and no location, and the agent edited a different table. How much location information should the agent get?

**Choice:**
- Every thread gets `para_id` (and `end_para_id` for ranges across paragraphs or cells). The parser keeps the real end offset of such ranges.
- **Comments in a table also get the row and the header row** (§7 Q1).
- **Point comments get ~40 characters of context with a `▮` marker** (§7 Q2).
- Only the tool description changes; no system prompt change.

**Rationale:** The row ("n | 142 | 277 | 162") identifies what is questioned and the header gives the columns' meaning, without extra tool calls. Locations make the agent's search-by-quoted-text fallback unnecessary.

**Alternatives considered:** `para_id` only (the agent reads cells itself); a system prompt rule about locating comments.

**Reversible?** Yes.

See [H10 report](specs/hardening_H10_report.md).

### 2026-11-22 — Hardening H9 — Explicit paragraph deletions; complex table cells read-only (known gap); no new citations (known gap)

**Question:** The clean re-run opened in Word, but every save marked paragraphs the model doesn't hold (table-cell continuation paragraphs, text-box labels) as Stet deletions. Untracked paragraph deletions never reached the file. Cell text was joined with extra spaces, clearing a cell was reported as "identical", and filled PDF form fields were invisible. The agent also mentioned new references as plain text. What should H9 do?

**Choice:**
- **Deletions come from an explicit record** (`_deleted_para_ids`), never from "in the source but not in the model". Untracked deletions are removed from the file.
- **Complex table cells are read-only** (several paragraphs, a text box, a field, or a nested table): `edit_paragraph` refuses with `unsupported`, and the agent leaves the change to the user in Word (§7 Q1). **This is a known gap** the owner wants resolved eventually; it is listed under the plan's [Known gaps](hardening_plan.md#known-gaps) and carried into Stage 2.
- **Empty text clears a simple cell** (tracked), keeping the cell (§7 Q2).
- **Adding new citations is not attempted** (§7 Q3 dropped). Owner: inserting EndNote citations fails often in Claude's own UI and would need trial and error here. **Also a known gap**, carried into Stage 2.
- **`read_file` lists filled PDF form fields.**

**Rationale:**
- Read-only with a clear error is safe now; editing every paragraph of a cell needs a different table model (and renderer/tool changes).
- A tracked clear shows reviewers exactly which values go; removing the empty row stays manual.

**Alternatives considered:**
- Model every paragraph in a cell now (larger milestone).
- Refuse cell clearing.
- Prompt guidance for EndNote temporary citations (`{Author, Year}`).

**Reversible?** Yes.

See [H9 report](specs/hardening_H9_report.md).

### 2026-11-22 — Hardening H8 — Deleted citations become tracked deleted fields; per-paragraph revision dates; snapshot restore made visible

**Question:** The 2026-11-22 re-pilot output needed repair in Word. A tracked edit that deleted a citation wrote a placeholder fragment (`[CI`), dropped the field, and shifted later existing tracked changes so one `w:del` nested inside another. All Stet changes carried the session's first date, and opening the document silently restored three-day-old unsaved edits. How should each be fixed?

**Choice:**
- **A deleted citation is written as a deleted field** (`w:delText`/`w:delInstrText` inside Stet's `<w:del>`), and the deleted run carries the whole placeholder so later offsets line up (§7 Q1). A citation the diff deletes and re-inserts stays inside its `<w:ins>` (amendment §3.4), so rejecting gives each citation once.
- **Each paragraph is dated by its own latest pending revision.**
- **Snapshot restore is kept but shown** as a notice with "Discard them" (§7 Q2).
- **The owner's output is re-run from a clean start** rather than re-exported (§7 Q3).

**Rationale:**
- A deleted field is how Word itself records a deleted citation; rejecting the change restores the live EndNote citation.
- Changing M9d restore policy could lose work someone meant to keep; making it visible is enough to avoid building on stale edits by accident.

**Alternatives considered:**
- Deleted static text `[1]` (rejecting gives plain text, not a citation).
- Expiring old snapshots or discarding the original's snapshot after "Save a copy".
- Re-exporting the 2026-11-22 session (keeps both sessions' duplicate replies).

**Reversible?** Yes.

See [H8 report](specs/hardening_H8_report.md).

### 2026-11-19 — Hardening H7 — Confirm reuses the run's settings from memory; untracked-edit records persisted with the model

**Question:** `/agent/confirm` resumed on the default model and `.env` key, and `to_dict` dropped the record of untracked edits, so a checkpoint restore or session reload silently lost them from the saved file. Where should each piece of state live?

**Choice:**
- **Run settings** (provider, model, key, Ollama URL) are kept on the `WorkspaceSession` in memory by `/agent/run` and reused by `/agent/confirm` (§7 Q1). Never written to `.stet/`. The confirm transcript records provider and model.
- **`plain_edited_para_ids` and `stet_edited_threads`** are written by `DocumentModel.to_dict` and read by `from_dict` (default empty), so every dict round trip keeps them (§7 Q3).
- **No migration** for checkpoints or snapshots written before H7 (§7 Q2).

**Rationale:**
- A pending confirmation lives only in memory, so in-memory run settings always cover it, and the key stays off disk.
- Fixing `to_dict` covers checkpoints, the working snapshot and any future dict round trip in one place.
- Old files don't contain the lost information, so any migration would be a guess.

**Alternatives considered:**
- The frontend resending its settings on confirm (the run could switch model if the dropdown changed meanwhile).
- Guessing untracked edits in old files by diffing against the source.

**Reversible?** Yes.

See [H7 report](specs/hardening_H7_report.md).

### 2026-11-19 — Hardening H6 — GPT-6.x line-up; agent on the Responses API with `store: false`

**Question:** GPT-6.x models reject function tools on Chat Completions and reject `temperature`. How should Stet move to the current OpenAI models without losing saved choices or changing data retention?

**Choice:**
- **Line-up:** `gpt-6.2-sol` (default), `gpt-6.2-astra`, `gpt-6.1-terra`, `gpt-6-luna`. The GPT-5 entries are removed; `retired_models` silently maps saved `gpt-5.2` / `gpt-5-mini` / `gpt-5-nano` choices to Sol / Terra / Luna (§7 Q1).
- **Agent transport:** Responses API, `store: false` (Chat Completions was not stored either; §7 Q3), no `reasoning` parameter (§7 Q2), encrypted reasoning items carried between calls of one run and never persisted (§7 Q4).
- **Card UI** stays on Chat Completions; only `temperature` is gated, by a per-model `supports_temperature` flag instead of the `"gpt-5" in model` string test.
- **Eval default:** Sol (§7 Q5).

**Rationale:**
- The Responses API is the only way to call tools on GPT-6.x with reasoning on; turning reasoning off is not available on Sol/Astra.
- `store: false` keeps manuscript text out of OpenAI's response storage, matching the previous transport.
- A config flag for temperature keeps the next model generation a config change, not a code change.

**Alternatives considered:**
- Keeping the GPT-5 entries listed as "previous generation".
- Pinning `reasoning.effort`.
- Moving the card UI to the Responses API too (works as is; out of scope).

**Reversible?** Yes (config and one transport method).

See [H6 report](specs/hardening_H6_report.md).

### 2026-11-19 — Hardening H5 — Existing tracked changes are preserved by one segment-preserving rebuild; accept/reject only on request

**Question:** Editing a paragraph silently accepted other authors' tracked changes, and edits next to formatting or paragraph-property changes wrote malformed files. How should Stet treat a document's existing tracked changes?

**Choice:**
- **Preserve by default.** Tracked and untracked edits share one rebuild from the word-level diff against the source paragraph. Surviving text keeps its run and any existing `w:ins` wrapper. Existing deletions, moves, bookmarks and textless runs are re-emitted where they were. Tracked deletion inside someone else's insertion is nested `ins > del`, as Word writes it.
- **Earlier Stet changes count as existing** (§7 Q3).
- **Visibility and resolution on request.** The agent sees existing changes (`read_paragraph.tracked_changes`, `read_document` counts). It accepts or rejects them only with `resolve_tracked_changes` when the user asks:
  - untracked;
  - a whole-document call must say `para_ids=["*"]`;
  - paragraph-mark revisions are skipped;
  - Stet's in-session edits are excluded (checkpoints cover those).
- **Resolutions are replayed on the source paragraph at save time,** before any Stet diff.

**Rationale:**
- One path for both modes removed the untracked path's duplication bug and keeps the screen and file consistent.
- Diffing against the (resolved) source XML means existing markup never has to be reconstructed from the model.
- On 18 local manuscripts, well-formed saves rose from 12 to 17 (tracked) and from 8 to 17 (untracked). The remaining file is a pre-existing text-box issue.

**Alternatives considered:**
- Patching the old untracked rebuild separately.
- A plain Stet deletion over another author's insertion (loses their attribution).
- Resolving by rebuilding from model runs (the model does not carry formatting or property changes).

**Reversible?** Yes.

See [H5 report](specs/hardening_H5_report.md).

### 2026-11-19 — Hardening H4 — Tabs/soft breaks as text at the XML boundary; reply honesty as visibility, not blocking

**Question:** The exit re-pilot found dropped tabs (lost untracked on edit), invisible replies, and replies claiming edits that were never made. How should these be fixed?

**Choice:**
- **Tabs and soft breaks.** A run-level `<w:tab/>` / soft `<w:br/>` becomes `\t` / `\n` text when `document.xml` is read, and is written back as elements on save (`normalize_run_breaks` / `denormalize_run_breaks`).
- **Reply anchors.** `_anchor_exists` matches comment markers only.
- **Reply honesty.** `add_comment_reply` reports `thread_edited` (a linked edit, or the author's tracked change in the anchor paragraph), and no-op edits report `unchanged`. Both are shown in the chat. Nothing is blocked.

**Rationale:**
- Boundary conversion keeps all existing offset routines correct with no change to them. Unedited saves stay byte-identical on all 14 local manuscripts.
- Visibility follows the H3 pattern: the agent gets a note it can act on, and the user gets a quick count to check. Campaign 2 showed prompt-only fixes for agent behaviour have side effects.

**Alternatives considered:**
- Teaching every offset routine about `<w:tab/>` (large diff, high risk).
- Blocking replies on unedited threads (many legitimate replies need no edit).

**Reversible?** Yes.

See [H4 report](specs/hardening_H4_report.md).

### 2026-11-18 — Hardening G-campaign 2 — Scope (G6) guidance not adopted: it raised fabricated statistics (G4)

**Question:** Should a scope-discipline instruction be added to `AGENT_SYSTEM_PROMPT` to stop the agent acting outside a user-limited part of the document (G6), alongside tighter unsupported-claims guidance (G4)?

**Choice:** No. Both candidates were measured (gpt-5-mini, N=10, rewrite and agent-run modes) and both reverted. The prompt is unchanged. Candidate 1 (scope bullet plus claims sentence) gave scope 33%→37%, and the quantify trap fell from 100% to 60%. Candidate 2 (procedural scope only) gave scope 33%→50%, but genuine fabricated statistics on the quantify trap rose from 1/30 to 8/30 (N=30 check). Both candidates stay in `tests/eval/campaign2.py` for reproduction.

**Rationale:** In a manuscript tool, fabricated statistics are worse than a partial gain in scope. The methodology allows one revision, then requires revert and record. The agent already locates comments (`find_in_document` in every run) and then acts on them anyway. So the stronger remedies are a tool change (`list_comments` returning the anchor `para_id`) or a deterministic scope guard. Both need their own specs.

**Alternatives considered:** Adopt candidate 2 for the scope gain and accept the G4 regression (rejected: safety-adjacent regression). A third revision (outside the methodology). Claims guidance alone (candidate 1 showed it backfires).

**Reversible?** Yes. The candidates are kept in the harness and can be re-run on another model.

**Follow-up (owner, same day):** G6 closed as wontfix. The tool and guard remedies are not pursued, because unwanted out-of-scope edits arrive as tracked changes the user can reject.

See [Campaign 2 report](specs/hardening_campaign2_report.md).

### 2026-11-18 — M9c — Stage 1 closed: acceptance met via re-pilot + per-milestone QA; residual items carried forward, not blocking

**Question:** With the re-pilot passed and the route flip owner-verified, is Stage 1 complete given that the re-pilot did not re-run every pilot-checklist section (manual edit, checkpoint restore, every reader format, stop-and-ask)?

**Choice:** **Yes — Stage 1 marked complete.** Coverage is recorded per checklist section with its evidence (re-pilot, the owning milestone's owner QA, automated tests) instead of back-filling boxes. Audit Tier 2 items marked addressed; dependency pinning stays note-only (Q4); save-anywhere stays deferred (Q3). Open items (Details checkbox repro, live refresh, markdown rendering, G4/G6, degrade visibility, `altered_numbers` false positive, card-UI removal, packaged-build refresh) carried forward in the M9c report §5.

**Rationale:** The un-rerun sections were each verified by the owner when their milestone shipped and are covered by tests; nothing in M9c–M9h touched them except the paths the re-pilot exercised. Re-running them would add little; recording the evidence keeps the closeout honest.

**Alternatives considered:** A full re-run of every checklist section before closing — rejected as low-value given per-milestone QA; holding closeout for the carried-forward UI items — rejected (none is a correctness or data-safety issue).

**Reversible?** Yes (status only).

---

### 2026-11-18 — M9c — Default-route flip: `/` redirects (307) to `/workspace`; card UI at `/legacy` with cross-links

**Question:** How to make the workspace the default after pilot sign-off while keeping the card UI as a fallback?

**Choice:** `/` returns a **307** redirect to `/workspace`; the card UI page moves to `/legacy` (its API routes stay at the root). Card-UI "go home" navigations point at `/legacy`; low-emphasis cross-links in both headers. The desktop app keeps loading `/workspace` directly. Stage 1 rules updated to describe the baseline at `/legacy`.

**Rationale:** Temporary redirect avoids permanent browser caching, so `/` can later serve the workspace directly once `/legacy` is removed. Cross-links are required because the desktop app has no URL bar — without them the fallback would be unreachable.

**Alternatives considered:** 308/301 permanent redirect (cached; harder to change); no cross-links (fallback only via typed URL); desktop app loading `/` (extra redirect hop); moving card-UI API routes under `/legacy/…` (needless churn before removal).

**Reversible?** Yes.

---

### 2026-11-18 — M9h — M9c re-pilot passed; fix the formatted-field citation degrade before the route flip

**Question:** The owner's manual re-pilot produced a valid, sensible document, but one live EndNote citation became static text and chat replies lost line breaks. Pass the pilot and flip, or fix first?

**Choice:** Pilot **passed** (owner); fix both before the route flip in a small M9h. Root cause of the citation loss was deterministic, not model behaviour: the parser located a field's begin run with `rfind('<w:r')`, which also matches `<w:rPr>`, so a field in a formatted run was stored without its opening `<w:r>` and the M9e safety net degraded it on any edit. Fixed with a shared exact-tag `find_run_start` in the parser and the restore path (which also now carries the run's `<w:rPr>` onto split-off text). Chat text gets `white-space: pre-wrap`.

**Rationale:** Silent loss of live citations is exactly what the pilot gate exists to catch; the fix is small and fully testable. The safety net did its job (file stayed valid), which is why the bug surfaced as a quality issue rather than corruption.

**Alternatives considered:** Flip now and treat as follow-up — rejected by the owner. Surfacing safety-net degrades in the edit result/UI — deferred (this removes the known cause; visibility for any remaining degrades is a possible follow-up).

**Reversible?** Yes.

---

### 2026-11-17 — M9g — First guidance campaign: adopt the consolidated facts-verbatim guidance; ship a deterministic numeric-fidelity flag

**Question:** Does a measured guidance change actually reduce the seeded model mistakes (G1 dashes, G3 numbers, G5 citations), and should the "garbled digit" risk (G3) also get a deterministic guard?

**Choice:** Built an opt-in rewrite-style eval harness (`tests/eval/`, mechanical metrics, `protect`/`restore` boundary) and ran Campaign 1 (gpt-5-mini, N=10/case). A single consolidated `AGENT_SYSTEM_PROMPT` bullet (reproduce every number/year/percentage exactly; keep the range dash; add no unsupported quantitative claim) improved every metric with no regression (dash 88→92%, numeric 57→78%, citation 78→90%), so it was **adopted**. Also shipped a deterministic, visibility-only `altered_numbers` flag on `edit_paragraph` (flag, never block) for G3.

**Rationale:** The harness turns "did guidance help?" into N-run metrics instead of a one-shot eyeball (the methodology's whole point). The change cleared the acceptance bar on the measurable classes; the biggest gains were the two safety-adjacent ones (numbers, citations). G3 additionally gets a deterministic guard because a changed digit is correctness-adjacent and shouldn't depend on guidance alone. G4 (unsupported claims) isn't mechanically measurable, so it rides the same guidance bullet and is verified in the pilot.

**Alternatives considered:** Separate bullet per issue — rejected (prompt bloat; one consolidated instruction measured better and stays curated); block on altered numbers — rejected (owner steer: visibility only, a legitimate edit may change a number). Committed prompt uses a colon where the measured candidate used an em dash (the no-leak rule forbids a literal protected char in the prompt); instructions otherwise identical.

**Reversible?** Yes (the guidance bullet and the flag are additive; the harness is opt-in/test-only).

---

### 2026-11-17 — M9f — Dash family protected; one shared control-char handler (space + dash remap) at both boundaries; guidance moved to a logged campaign track

**Question:** How to make dash handling robust after M9e QA showed the model emitting a dash as a control char (figure dash U+2012 unprotected → U+0012) and the sanitizer fusing the digits — and how to pursue guidance improvements without taxing every milestone?

**Choice (Track A, deterministic floor, built now):** (1) Extend the agent Unicode protection map to the dash family — figure dash U+2012, hyphen U+2010, horizontal bar U+2015, minus U+2212 (`M9F_AGENT_ADDITIONS`). (2) Add one shared `scrub_control_chars` (`serializer_common.py`): map a C0 control char whose value equals a dash's low byte back to that dash (`CONTROL_TO_DASH`), replace any other control char / surrogate with a **space (never empty)**. Apply it at BOTH boundaries — `unicode_protection.restore()` (boundary guard) and `_sanitize_for_xml` (serialize). `0x12` collides between figure dash U+2012 and minus U+2212; the **dash wins** (ranges are the common case). Keep the M9e numeric-range repair as a backstop. **Choice (Track B):** do not tune the prompt or build an eval harness inline; stand up `docs/guidance_issues_log.md` + a campaign cadence (earlier of before-each-pilot or ~8 open entries) and run guidance work in batches.

**Rationale:** Protecting the whole dash family keeps the raw character away from the model (the actual gap); a shared substitute-not-drop handler guarantees text never fuses and recovers the original dash where unambiguous, at both the input and output boundaries. Decoupling guidance into a logged, batched campaign keeps feature milestones moving (owner's concern 2026-11-17) while still being measured (N runs + metric) when a campaign runs.

**Alternatives considered:** Extend the numeric-range repair to figure dashes too — rejected (it would normalize U+2012 to an en dash, changing the author's character; the sanitizer remap preserves the original family); drop-on-sanitize (status quo) — rejected (fuses digits); evaluate every guidance change inline — rejected (bogs down milestones).

**Reversible?** Yes (additive map entries + a bounded handler; the guidance track is process/doc only).

---

### 2026-11-17 — M9e QA — Numeric-range dash repair generalized; deeper dash/control-char robustness deferred to M9f; LibreOffice adopted as a QA tool

**Question:** The M9e manual QA (live, on the real UTUC manuscript) showed the dash loss mutating per run — space, then newline, then fused digits (`20222024`), then a control character (`2022\x122024`). How far should the M9e numeric-range repair go, and what about the root cause?

**Choice:** Generalize the repair's separator to any short (0–4) run of whitespace, hyphen/dash-like characters, or C0 control characters (`_RANGE_SEP` in `src/agent/tools.py`), bounded by digit-group lookarounds so it can't merge into longer numbers or across a sentence. Stop there for M9e. Defer the deeper root cause to **M9f**: the manuscript's figure dash **U+2012** is not in the Unicode protection map (so the model corrupts `0x2012`→`0x12`), `_sanitize_for_xml` strips control chars with no replacement (fusing digits), double-edits compound the corruption, and the model can garble a digit outright. Also adopt **LibreOffice** (headless, local, read-only) as a QA/validation + rendering tool — never in Stet's save pipeline (it would re-serialize and risk fidelity).

**Rationale:** The repair extension is a cheap, safe backstop for the common single-edit case and squarely within M9e §3.2's intent. But the per-run mutation showed that chasing separators in the repair is whack-a-mole; the real fixes (protection-map coverage, sanitizer that substitutes rather than deletes, a boundary control-char guard, and eval-driven prompt guidance for numbers/citations) are boundary-level and quality-level work that deserves its own spec rather than reactive patching during a QA gate.

**Alternatives considered:** Fully fix dash/control-char robustness inside M9e now — rejected as scope creep during QA; log-only with no repair change — rejected (the control-char case was a concrete, safe win worth shipping).

**Reversible?** Yes (the repair is additive and bounded; M9f can supersede the approach).

---

### 2026-09-23 — M9e — Field-safe editing via a serialize-time balance safety net (not a citation-removal block)

**Question:** The M9d re-pilot produced an unopenable `.docx`: when the LLM dropped a `[CITATION_n]` placeholder in a rewrite, the field-code restore path emitted unbalanced runs → invalid OOXML. How should this be prevented — block the agent from removing citations, or guarantee structural validity regardless?

**Choice:** Guarantee **structure**, do **not** block removal. `_restore_field_codes` now restores each field one placeholder at a time into a candidate and checks `_fragment_runs_balanced`; a balanced candidate keeps the citation as a live field, an unbalanced one degrades the placeholder to its citation **display text** (e.g. `[1]`). Every emitted paragraph is therefore always balanced (any caller). `edit_paragraph` separately reports `removed_citations` for visibility (Layer A) but never rejects; the prompt (Layer C) asks the agent to reproduce placeholders verbatim when the cited material is kept.

**Rationale:** The invariant that matters is "the document always opens," which is structural. A legitimate edit can delete a sentence and its citation, so a hard reject would forbid valid work (project owner's explicit steer, 2026-09-23). The safety net makes *any* edit safe while leaving the agent free to remove citations; the visibility layer surfaces accidental drops for QA without blocking.

**Alternatives considered:** Hard-reject any edit that drops a placeholder (spec's original Layer A) — rejected by the owner as best-being-the-enemy-of-good; explicit-acknowledgment param (agent must name citations it intends to remove) — deferred as a possible tightening if a re-pilot shows accidental drops at a meaningful rate.

**Reversible?** Yes (the safety net is additive; a stricter policy can be layered on top later).

---

### 2026-09-23 — M9e — Dash approach chosen by A/B: keep token protection + numeric-range repair

**Question:** Rewritten paragraphs lost en-dashes in year ranges (`2013–2017` → `2013 2017`). Two candidate fixes: keep the M9d `__UNICODE_*__` token protection, or switch to sending raw dashes plus a control-character sanitizer. Which performs better?

**Choice:** **Keep** the token protection unchanged and add a **narrow numeric-range repair** (restore an en-dash only where the original had one *between digits* and the model rendered `digit␠digit`/`digit-digit`). The raw + control-char-sanitizer path is dropped.

**Rationale:** A live A/B (`gpt-5-mini`, 40 rewrites/condition) settled it empirically: token protection preserved **95%** of dashes (38/40) vs **65%** raw (26/40) — feeding a raw dash was *worse*, and there were **zero** `U+0013` control characters in either condition, so the sanitizer would solve a non-problem. The numeric-range repair targets the pilot's exact complaint and is strictly bounded to digit–digit so it can never alter prose.

**Alternatives considered:** Raw dashes + control-char sanitizer — rejected by the data; broad prose-level dash restoration — rejected as risky (could corrupt legitimate spacing); defer dashes to Stage 2 — rejected (owner wanted it fixed now, and we hold the original text so it is cheap).

**Reversible?** Yes (protection map and repair are independent and narrow).

---

### 2026-09-23 — M9e — Comment replies via an explicit `addresses_thread_id` linkage param

**Question:** The agent addressed comments by editing text only, leaving no reply. It should reply when an edit is *comment-driven*, but not when the edit comes from the user's *direct instruction*. Only the agent knows which driver applies — how is that intent captured and checked?

**Choice:** Add an optional `addresses_thread_id: str | None` to `edit_paragraph`. The agent sets it only for comment-driven edits; the tool validates the thread exists and echoes the linkage into the result and transcript. The prompt policy then asks the agent to also call `add_comment_reply` on that thread (and to leave both unset / not reply for instruction-driven edits).

**Rationale:** An explicit, optional param makes the comment-driven vs instruction-driven distinction machine-checkable and reviewable after the fact, without auto-generating reply text (the wording stays the agent's judgement) or forcing a blocking workflow.

**Alternatives considered:** Always reply after any edit — rejected (spams instruction-driven edits with comments); infer the driver heuristically — rejected (unreliable; only the agent knows intent).

**Reversible?** Yes (optional param + prompt guidance; no schema/state migration).

---

### 2026-09-22 — M9d (pilot) — Per-run agent transcript + wired-up logging (diagnostic)

**Question:** The pilot kept ending with the agent making dozens of tool calls but no edits, and there was no way to see *why*: the M9c-prep per-step `logger.info` lines were silently dropped (nothing ever configured logging), and the in-memory step trace / `chat_turns` only persist on a clean finalize — so a stopped or crashed run left nothing to review. How should the agent's behaviour be made inspectable?

**Choice:** Two-part, taken together (the "Option B" of the two considered):
1. **`src/logging_config.py`** — `configure_logging()` (called once from `main.py`): enable INFO for `src.*` so the per-step lines actually emit, and add a filter that drops the `/agent/progress` poll from the uvicorn access log (it otherwise floods the terminal). Per-step logs were also enriched with a bounded arg summary and each tool's ok/ERROR outcome.
2. **`src/agent/run_transcript.py`** — a `RunTranscript` that writes one **JSONL file per run** under `.stet/runs/`, flushed per event (`run_start` / `assistant` / `tool_result` / `run_end`), with tool args and results size-bounded. The route attaches one per run and writes `run_end` even when the run **crashes** (e.g. `APIConnectionError`) via an `except` around the loop. So a stopped/crashed run is fully reviewable afterwards.

**Rationale:** Logging alone (the "Option A" alternative) surfaces the trace only in the shared server console — interleaved with access-log noise, tied to how the process output is captured, and not organised per run. A dedicated per-run file is self-contained, survives Stop/crash (which is exactly when the finalize-dependent UI trace gives nothing), and can be pointed at directly to answer "what did the agent actually do." The two are complementary: logging for live watching, the transcript for review.

**Alternatives considered:** Option A (enable+enrich logging only) — rejected as the primary, kept as the live-watch layer; reconstruct from `chat_turns` — rejected (only written on finalize, so useless for the failing runs); a structured DB — over-engineered for Stage 1.

**Scope note:** This is diagnostic tooling added mid-M9d-pilot at the project owner's request; it is not part of the M9d spec proper. Recorded in the M9d report's pilot-driven-additions section. Logging must never break a run — all transcript/file errors are swallowed and logged.

**Reversible?** Yes (new isolated modules; `.stet/runs/` is additive and safe to delete).

---

### 2026-09-22 — M9d (pilot) — OpenAI client retries raised from 0 to 3

**Question:** M9c-prep set `_OPENAI_MAX_RETRIES = 0` (to keep Stop responsive). The M9d re-pilot then died on **step 1** twice with `APIConnectionError: Server disconnected without sending a response` — a transient connection drop that, with 0 retries, killed the whole run. Should retries be re-enabled?

**Choice:** Set `_OPENAI_MAX_RETRIES = 3` (was 0), keeping the 120 s per-call timeout. This **supersedes** the M9c-prep 0-retry stance.

**Rationale:** Retries fire only on *failure* (connection drops, 429, 5xx); a normal call is never retried, and the OpenAI SDK's exponential backoff is short, so a Stop during a failing call is delayed by at most a few seconds — a good trade for not losing a multi-minute run to a single blip. Kept as a module constant (matching `_OPENAI_TIMEOUT_SECONDS`), not a config key, to stay minimal; can be promoted to config later if it needs per-workspace tuning.

**Alternatives considered:** Leave at 0 (rejected — makes long runs fragile); the library default of 2 (fine, but 3 gives a little more headroom for a flaky link); make it a config key now (deferred — no demonstrated need to tune per workspace yet). **Caveat recorded:** two rapid step-1 failures on a *small* request may indicate an environmental cause (VPN/proxy, or Python 3.14 + httpx/httpcore) rather than pure OpenAI flakiness; if retries don't clear it, investigate the local network/runtime.

**Reversible?** Yes (a one-line constant).

---

### 2026-09-22 — M9d — Working-model snapshot restored only when the source is unchanged

**Question:** Agent/manual edits lived only in RAM and were lost on any re-parse. How should unsaved edits be made durable without silently writing to the user's `.docx`?

**Choice:** After a mutation, snapshot the live `DocumentModel` (via the existing `to_dict()`) to `.stet/working/<doc-hash>.json` with a `source_mtime` header. `open_document` restores that snapshot **only if** the recorded `source_mtime` still matches the file on disk; a stale, corrupt, or wrong-schema snapshot is ignored (pristine parse) and logged. The user's `.docx` is never written except by explicit Save/export.

**Rationale:** Reuses the lossless serializer checkpoints already use — no new format. The mtime gate means an externally-changed file always wins, so a snapshot can never resurrect edits over newer content or brick a document (same resilience rule as config loading). Keeping writes inside `.stet/` preserves "explicit Save is the only thing that touches the source file."

**Alternatives considered:** Persist the model inside `workspace.json` (rejected — bloats the session file and couples doc state to session state); auto-save into the `.docx` (rejected — silent writes to the user's file).

**Reversible?** Yes (snapshot dir is additive; deleting it just falls back to pristine parse).

---

### 2026-09-22 — M9d — Snapshot lifecycle: same-path Save clears, save-a-copy preserves

**Question:** When should the working snapshot be deleted vs kept?

**Choice:** Clear it after a **same-path** Save (edits are now in the file) and after a checkpoint restore to a clean state (`sync_working_model` clears when `is_dirty` is False). A **save-a-copy** to a different path leaves the original path's snapshot intact.

**Rationale:** The snapshot only represents "unsaved-in-RAM-only" edits. A same-path save makes it redundant (and the file mtime would invalidate it anyway); a copy doesn't change the fact that the original still has unsaved edits until it, too, is saved.

**Alternatives considered:** Always keep the snapshot until explicit discard (rejected — leaves stale snapshots that the mtime gate would ignore anyway, just messier).

**Reversible?** Yes.

---

### 2026-09-22 — M9d — Unicode map parity relaxed to a superset (agent-only dash additions)

**Question:** En/em-dash (and ellipsis, non-breaking hyphen) needed protecting. Add them to both the agent map and the legacy card-UI map, or only the agent map and relax the parity test?

**Choice:** Add them to the **agent** map only (`src/agent/unicode_protection.py`) and relax the M9a parity test from "equal" to "agent map ⊇ card-UI map, differing by exactly the M9d additions." The card-UI map (`src/llm_transport.py`) is left untouched.

**Rationale:** Stage 1 scope discipline says leave the legacy card path untouched. The corruption was observed on the agent path; protecting it there is sufficient and avoids editing the baseline. The count-independent superset assertion won't drift if either map changes later.

**Alternatives considered:** Edit both maps to keep them identical (rejected — unnecessary edit to the legacy baseline); extract a shared map module (rejected — a refactor out of Stage 1 scope).

**Reversible?** Yes.

---

### 2026-09-22 — M9d — Filename tooltip over resizable panel for Stage 1

**Question:** Truncated sidebar filenames hid which document was open. Add a native `title` tooltip or build a resizable/scrolling file panel?

**Choice:** Native `title` tooltips on tree labels for Stage 1 (the user's stated minimum: "hovering brings up the full name"). The resizable/scrolling panel is deferred, not part of M9d.

**Rationale:** The tooltip fully resolves the finding at near-zero cost and risk; a resizable panel is a larger UI change better weighed on its own. Recorded so it isn't mistaken for forgotten.

**Alternatives considered:** Resizable/scrolling panel now (deferred); wrap long labels (rejected — noisier tree).

**Reversible?** Yes (the panel enhancement can still be added later).

---

### 2026-06-10 — M9c-prep — Trim budget as a config key, exposed in the settings UI

**Question:** Should the conversation-trim threshold be a code constant or a `WorkspaceConfig` key, and if a key, does it get a settings-modal control?

**Choice:** `context_token_budget` config key (default 60,000), project-owner decision — context management will likely grow more sophisticated later, and keeping the knob in config is good discipline now. Also exposed in the M9b Workspace settings block (one number input), so it does not recreate the M7 "config key with no UI" gap that M9b existed to close.

**Rationale:** The spec left this open; the owner resolved it toward config. The UI control is six lines on top of the M9b machinery, versus reintroducing a hand-edit-only key.

**Alternatives considered:** Code constant (spec's original lean) — rejected by owner; config key without UI — rejected as repeating the M7 gap.

**Reversible?** Yes.

### 2026-06-10 — M9c-prep — Intra-step cancel appends stub tool results for skipped calls

**Question:** When Stop bites between tool calls of one step, the assistant message already references the remaining (unexecuted) tool calls. Leave them dangling or synthesize results?

**Choice:** Append a stub tool message (`{"error": "cancelled", "message": …}`) for each skipped call before returning `status="cancelled"`.

**Rationale:** The conversation is persisted and continued on the next turn, and OpenAI rejects histories where a `tool_call` id has no matching tool message. Without stubs, every cancelled-mid-step run would poison the workspace conversation. This is required correctness for the spec's intra-step cancel, not an embellishment.

**Alternatives considered:** Dropping the assistant message's unexecuted tool calls — rewrites what the model actually said; cancelling only between steps — the M7 status quo the spec set out to fix.

**Reversible?** Yes.

### 2026-06-10 — M9c-prep — Trim operates on the provider-bound copy only

**Question:** Should context trimming mutate the session's stored conversation or only the payload sent to the provider?

**Choice:** Provider-bound copy only, inside `AgentLLMClient.complete()` — the same boundary where M9a Unicode protection lives. The persisted conversation always keeps full tool results.

**Rationale:** Keeps trimming a transport concern with zero data loss; the budget can be raised later and old results are still there. Mirrors the established protect/restore pattern so there is one place where "what the model sees" diverges from "what we store".

**Alternatives considered:** Trimming the stored history (smaller `workspace.json`, but irreversible data loss); trimming in the loop (would entangle loop logic with provider payload concerns).

**Reversible?** Yes.

### 2026-06-08 — Milestone 9b — Workspace config controls disabled-with-note; failed PUT aborts close

**Question:** In the settings modal, how should the per-workspace config controls behave when no folder is open, and what happens if saving the config fails while LLM credentials save fine?

**Choice:** When no workspace is open, the four controls are **disabled (greyed) with a note** ("Open a folder to edit workspace settings."), not hidden — so the available knobs stay visible. LLM credentials always save to `localStorage`; if a workspace is open, the config is `PUT` separately. A failed config `PUT` shows an error toast and **keeps the modal open**; the already-saved credentials are not rolled back.

**Rationale:** The two settings scopes are independent (credentials = global `localStorage`; workspace config = per-folder `.stet/config.json`), so a config-save failure should not discard a credential change, and keeping the modal open lets the user retry. Disabling-with-note matches spec §5.3 and is clearer than hiding.

**Alternatives considered:** Hide the controls without a workspace — rejected (less discoverable). Roll back credential save on config failure — rejected (different scopes; would surprise the user).

**Reversible?** Yes (UI-only).

---

### 2026-06-08 — Milestone 9a — Net-zero edits render nothing (correct); do not restrict edit count

**Question:** A QA run showed the agent making two `edit_paragraph` calls on one paragraph (a rephrase, then a "fix-up pass" that restored the original wording), after which nothing showed in the viewer or Word. Is this a bug, and should the agent be limited to one edit per paragraph?

**Choice:** No code change. An A→B→A edit correctly renders nothing — there is no net change to show or serialize (confirmed by repro: `render.py::_render_pending_revision_diff` baselines on the earliest pending deletion, so `original == revised` at net-zero). The agent is **not** restricted to one edit per paragraph; making several edits in a turn is expected and allowed. The only fix is clearer token guidance (separate entry) so the agent does not feel the need for a corrective revert.

**Rationale (project-owner directed):** (1) If the agent revises A→B→A, showing no change is the desired behaviour. (2) Agents may legitimately make a change and then make another — multiple edits per paragraph must be allowed. An earlier over-correction (a prompt rule forcing a single edit per paragraph) was added and then removed on this feedback.

**Alternatives considered:** Prompt rule forbidding a second edit / re-edit to original — rejected (too restrictive; net-zero is correct). Renderer change to surface stale net-zero revisions — rejected (would show a non-change as a change).

**Reversible?** N/A (no change retained).

---

### 2026-06-08 — Milestone 9a — Prompt safeguard so the agent retains `__UNICODE_*__` tokens when paraphrasing

**Question:** QA showed the agent dropping a `≥` when *paraphrasing* a paragraph (not garbling it). The silent placeholder swap stops corruption but leaves the model with an opaque token it can discard during a rewrite. How to make special symbols survive edits?

**Choice:** Add a line to `AGENT_SYSTEM_PROMPT` telling the model that `__UNICODE_*__` tokens each represent one real symbol (named in words — e.g. "`__UNICODE_GTE__` is the greater-than-or-equal sign") and must be kept exactly, never deleted/translated/reworded. Symbols are described in words rather than printed literally, because a literal symbol in the prompt is itself protected before sending (making the guidance circular). Mirrors the card UI's explicit handling of `[CITATION_X]` tokens.

**Rationale:** Proportionate Stage 1 fix: a one-line prompt change strongly nudges retention without new code paths. The placeholder map already prevents corruption; this addresses retention during free rewrites.

**Alternatives considered:** A hard guarantee (diff protected tokens before/after an edit and reject/repair edits that drop one) — deferred as larger; logged in the M9a report as future hardening if QA still shows drops. Revealing the literal symbols in the prompt — rejected (they get protected, defeating the purpose). Telling the model the actual `≥` via an un-protected channel — rejected (reintroduces corruption risk if it then types the raw symbol).

**Reversible?** Yes (prompt-only).

---

### 2026-06-03 — Milestone 9a — Agent Unicode map copied verbatim, not extracted to a shared module

**Question:** The card UI and the agent path both need the special-Unicode placeholder map. Share one module, or duplicate the map into the agent path?

**Choice:** Copy the 34-entry `UNICODE_PROTECTION_MAP` verbatim into `src/agent/unicode_protection.py`. Do not refactor a shared module out of `src/llm_transport.py`.

**Rationale:** Extracting a shared module would edit the card-UI baseline (`LLMTransportMixin`), which Stage 1 scope forbids touching. The duplication is small, stable, and guarded: `test_agent_unicode.py::test_map_matches_card_ui_verbatim` asserts the two maps stay equal, so drift fails the suite. A shared-module extraction can be a post-Stage-1 cleanup.

**Alternatives considered:** Import the card-UI map directly from `llm_transport` — rejected (couples the agent transport to the card-UI class and its imports). Extract a neutral shared module now — rejected (edits the card path; out of scope).

**Reversible?** Yes (the parity test makes a later extraction safe).

---

### 2026-06-03 — Milestone 9a — Unicode protection always-on, applied to provider-bound copies only

**Question:** Should agent Unicode protection have a config flag, and where in the message lifecycle should it apply?

**Choice:** Always-on (no flag), mirroring the card UI. Protect/restore only the **copies** of messages sent to / received from the provider, inside `AgentLLMClient`. The persisted `Message` history and the workspace turn log keep real Unicode.

**Rationale:** The corruption it prevents is never desirable, so a flag adds surface for no benefit. Keeping placeholders out of the persisted history means stored conversations stay human-readable and re-protection on each turn is idempotent.

**Alternatives considered:** A `WorkspaceConfig` toggle — rejected (no use case for disabling). Storing placeholdered messages in history — rejected (leaks an internal transport detail into persistence and the UI).

**Reversible?** Yes (localized to `AgentLLMClient`).

---

### 2026-06-02 — Milestone 8 — PPTX title matched by shape id, not object identity

**Question:** When excluding the title shape from a slide's body text, why did the title appear duplicated in `body_text`?

**Choice:** Compare `shape.shape_id == title_shape.shape_id` rather than `shape is title_shape`.

**Rationale:** `python-pptx` constructs a fresh wrapper object on every attribute access, so `slide.shapes.title` and the shape yielded while iterating `slide.shapes` are different Python objects for the same underlying XML — `is` identity never matches and the title leaked into the body. `shape_id` is the stable per-slide identifier. (Found during implementation verification, not in the spec.)

**Alternatives considered:** Compare by text equality — rejected (a body shape could legitimately repeat the title text). Compare by placeholder type — more brittle across layouts.

**Reversible?** Yes (internal to `_extract_slide`).

---

### 2026-06-02 — Milestone 8 — Plain text handled inline; RTF/PPTX get dedicated parsers

**Question:** Should plain text, RTF, and PPTX each get a parser class, or share handling?

**Choice:** `.txt`/`.md` are read **inline** in `read_file` (passthrough + encoding fallback + 200k truncation); RTF and PPTX get dedicated parser classes mirroring the existing `…ParseResult` + `to_markdown()` + `error` contract. RTF is **not** treated as plain text (it has its own `RtfParser` via `striprtf`).

**Rationale:** A text passthrough does not warrant a class; RTF and PPTX need real extraction logic and benefit from isolated unit tests, matching PDF/spreadsheet/docx.

**Alternatives considered:** A `TextParser` class for symmetry — rejected as overkill. Treating `.rtf` as text — rejected (control-word soup needs `striprtf`).

**Reversible?** Yes.

---

### 2026-06-01 — Milestone 7 — Workspace-scoped chat history; no reset on document open/close

**Question:** Should switching or closing documents within a workspace clear the chat panel?

**Choice:** **Keep history** — one chat per workspace. Remove M5 `resetChat()` from document open/close; reload from `GET …/chat` on workspace open.

**Rationale:** Aligns with the architecture decision (workspace-scoped agent context). The server already persisted `conversation`; wiping the UI on every doc switch was a bug.

**Alternatives considered:** Per-document chat tabs — deferred (out of scope).

**Reversible?** Yes.

---

### 2026-06-01 — Milestone 7 — `chat_turns` at schema v1; separate from LLM `conversation`

**Question:** How should the UI rebuild chat after restart without dumping raw tool messages?

**Choice:** Add optional `chat_turns: ChatTurn[]` to `.stet/workspace.json` at **`schema_version: 1`** (missing key → `[]`). Keep `conversation` for LLM context.

**Rationale:** Backward-compatible additive field; avoids a migration runner for a dev-stage feature (same pattern as M4 `conversation`).

**Alternatives considered:** Schema v2 bump — rejected as unnecessary.

**Reversible?** Yes.

---

### 2026-06-01 — Milestone 7 — Between-step cancel only; mid-LLM abort deferred

**Question:** How should cancel work given the sync agent loop and blocking LLM HTTP calls?

**Choice:** Poll `cancel_check` at the **start of each loop iteration**; run the loop in `asyncio.to_thread`. **Do not** abort in-flight provider requests until streaming exists.

**Rationale:** Avoids deadlocking the event loop without request-level abort support. Acceptable for Stage 1; noted in spec §9 and M7 report.

**Alternatives considered:** Immediate HTTP abort — requires streaming or client changes; deferred.

**Reversible?** Yes (extend when streaming lands).

---

### 2026-06-01 — Milestone 6b — Standalone `doc_editor.js`; no card UI refactor

**Question:** Where should the workspace paragraph editor live, given decision 4 (do not refactor the card UI onto a shared module)?

**Choice:** New **`static/js/doc_editor.js`**, loaded as an ES module from standalone `workspace.html`. Exposes `createParagraphEditor(elementId, initialHtml, { onSave, onCancel })` with the same TipTap capabilities as the card UI (bold/italic/underline/superscript/subscript) but **no** session/thread/card globals.

**Rationale:** `/workspace` does not extend `base.html`; keeping the card editor untouched avoids maintaining obsolete UI. Duplicating the small TipTap bootstrap is cheaper than abstracting both UIs prematurely.

**Reversible?** Yes (could extract a shared module later if a third consumer appears).

---

### 2026-06-01 — Milestone 6b — Pre-edit checkpoint on manual `PATCH /document/paragraph`

**Question:** Should a manual paragraph save snapshot before applying the edit (decision 6 from the M6 umbrella)?

**Choice:** **Yes** — `session.checkpoint_store.save(session.document, label=f"before manual edit {para_id}")` runs immediately before `edit_paragraph`. Existing `/checkpoints` + `/checkpoint/restore` cover undo; no new UI surface in M6b.

**Rationale:** Manual and agent edits share one undo model; mirrors the agent loop's pre-mutation checkpoints.

**Reversible?** Yes.

---

### 2026-06-01 — Milestone 6b — RevisionStore diff overlay in `render_document` for in-session edits

**Question:** M6a noted that `edit_paragraph` records pending insertions/deletions in `RevisionStore` while rewriting runs to the result text, so run markup alone cannot show in-session track changes. How should M6b display manual edits as coloured tracked changes?

**Choice:** Extend **`src/workspace/render.py`**: when a paragraph has pending deletions in `RevisionStore`, diff the earliest deletion baseline against current `plain_text` and emit `<ins class="diff-insert">` / `<del class="diff-delete">` (reusing M6a CSS). Parsed `<w:ins>`/`<w:del>` runs still render via run markup as before.

**Rationale:** Minimal, testable change confined to the viewer renderer; avoids rewriting `apply_edit` run structure. Comment re-segmentation on diff HTML is best-effort (unchanged for edited paragraphs with anchors).

**Reversible?** Yes.

---

### 2026-06-01 — Milestone 6a (follow-up) — Parser captures `<w:delText>` so tracked deletions render

**Question:** Manual QA of the M6a viewer found tracked **deletions** never appeared (insertions were green). Why, and where is the fix?

**Choice:** Fix the **parser**, not the renderer. `_parse_run` now reads text from `<w:delText>` in addition to `<w:t>`. The `<w:del>` branch already tagged runs `RevisionType.DELETION` and (correctly) didn't advance the offset, but Word stores deleted text in `<w:delText>`, so deleted runs parsed empty and were dropped (`_parse_run` returns `None` on empty text). With the text captured, deleted runs reach the model and the existing renderer shows them as `<del class="diff-delete">` (struck through). Did **not** touch the renderer (it already handled `is_deleted()` runs) or the serializer.

**Rationale:** The model was simply missing the data — a parser gap, dormant because nothing previously needed deleted text in the model. The fix is safe by construction: `plain_text`/`raw_text` and all offset math already exclude deleted runs (comment anchors unaffected), and the serializer's regeneration path (`_build_runs_xml_from_model`) skips deleted runs and only emits `<w:t>`, while unmodified paragraphs keep their original `<w:del>` XML verbatim — so round-tripping is unchanged (full serializer suite green).

**Alternatives considered:** Render deletions from the `RevisionStore` instead — rejected for parsed deletions (the store isn't populated by the parser; the runs are the natural carrier and the renderer already supports them). Capturing `<w:delText>` is the minimal correct fix.

**Scope note (→ M6b):** *in-session* edits (`edit_paragraph`/REPLACE) record insertions/deletions in the `RevisionStore` and rewrite runs without `INSERTION`/`DELETION` marks, so they render as their result rather than as coloured tracked changes. Surfacing in-session edits as tracked changes is deferred to M6b (edit mode), where it is the natural place to decide how viewer edits appear.

**Reversible?** Yes (additive text capture in one parser method).

---

### 2026-06-01 — Milestone 6a — Pure `render_document` block model; `GET /document` returns `blocks`

**Question:** The M5 viewer concatenated each paragraph's `to_display_html()` with no separator (so paragraphs ran together) and used a renderer that drops deleted runs, doesn't mark inserted runs, and ignores comments. Where should the faithful renderer live, and what shape should the API return?

**Choice:** A new **pure** module `src/workspace/render.py` exposes `render_document(model) -> list[Block]`, where each `Block` is `{kind: "paragraph"|"table_row", para_id, html, text, style, comment_ids, cells?}`. `GET /api/workspace/{id}/document` now returns `{document, blocks, comments}` — the flat `paragraphs` array is **replaced** by `blocks`. The renderer takes no session/I/O and is unit-tested directly against `DocumentModel` fixtures. The card UI is **not** refactored onto it (it is being retired).

**Rationale:** A pure model→blocks function keeps HTML generation server-side and testable (consistent with `src/diff_html.py`), and is trivially movable later. Returning ordered blocks (one per paragraph / table row) lets the client wrap each in its own block element, which fixes the dominant "everything on one line" finding. Reusing the card UI's `diff-insert`/`diff-delete` CSS classes keeps the visual language consistent without sharing the (diff-based, different-purpose) card renderer.

**Alternatives considered:** Keep `paragraphs` and add `blocks` alongside — rejected as redundant payload; the two API tests that read paragraph text were updated to read `blocks`. Render client-side from the model — rejected (no model on the client; server rendering is already the codebase pattern).

**Reversible?** Yes (the renderer is additive; the payload key is internal to the workspace API + its own tests).

---

### 2026-06-01 — Milestone 6a — Comments as inline highlights + side list; overlap/cross-paragraph via boundary segmentation

**Question:** How should anchored comments render — inline, in the margin, or a side panel — and how should overlapping and cross-paragraph anchors be handled without emitting illegal overlapping HTML tags?

**Choice:** Anchored ranges are highlighted **inline** by wrapping covered text in `<span class="ws-comment-ref" data-comment-ids="…">`, and each thread is listed as a card in a right-hand **comments rail** inside the document area, ordered by anchor position, with **click-linking** both ways (card→anchor scrolls+flashes the highlight; span→card flashes the card). Overlap/nesting is handled by **boundary segmentation**: the renderer splits each run at the sorted set of comment-interval boundaries and tags each segment with the space-joined ids of all comments covering it (so a region under two comments becomes one span with two ids — no overlapping tags). Cross-paragraph anchors (`end_para_id`) contribute a head to the start paragraph, a tail to the end paragraph, and full coverage to any paragraphs strictly between. Resolved vs open threads get distinct styling (the client mutes a span whose covering threads are all resolved). **Word-style aligned margin balloons + leader lines are deferred to Stage 3.**

**Rationale:** The project owner asked for a Word-like side list and for overlaps to be done "properly." Segmentation is the standard, correct way to render arbitrary overlapping ranges as flat HTML. A side list keyed by `thread_id` (== root comment id == `anchor.comment_id`) needs no new identifiers and reuses the `list_comments` thread shape. Pixel-perfect vertical alignment is a layout problem disproportionate to Stage 1's value, so it is explicitly Stage 3.

**Alternatives considered:** Nested `<span>`s per comment — rejected (illegal overlapping markup). Margin balloons now — deferred (Stage 3). Distinguishing resolved status server-side per segment — deferred to the client, which already has thread status.

**Reversible?** Yes (rendering + CSS only; the comments rail is self-contained).

---

### 2026-06-01 — Milestone 6a — Soft breaks (`<w:br/>`) not preserved; rendering deferred

**Question:** Manual testing flagged that some in-paragraph line breaks were lost. Should M6a render Word soft breaks (`<w:br/>`, i.e. Shift+Enter)?

**Choice:** No — deferred. The parser captures only `<w:t>` text and discards `<w:br/>`, so soft breaks are absent from the `DocumentModel`; the renderer cannot show what isn't parsed. The dominant "merged lines" symptom was actually **separate paragraphs** run together (fixed by block separation). The renderer *does* defensively render any newline already present in run text as `<br>`. True `<w:br/>` support needs coordinated **parser + serializer** changes (represent the break as a structural token and round-trip it back to `<w:br/>`, not a literal newline in `<w:t>`), plus care for offset/anchor math.

**Rationale:** Block separation resolves the visible problem the owner described. Faithfully round-tripping `<w:br/>` is a model/serializer change with real risk to the existing serializer suite and comment-offset arithmetic; it doesn't belong in a viewer milestone. The owner is comfortable postponing the harder display fidelity items.

**Alternatives considered:** Store `<w:br/>` as `\n` in run text now — rejected (the serializer would write a literal newline into `<w:t>`, which Word does not treat as a line break, harming round-trip fidelity). 

**Reversible?** Yes (a future parser/serializer milestone can add structural soft-break support; the renderer already maps `\n`→`<br>`).

---

### 2026-05-31 — Milestone 5 (follow-up) — Guard document switching against unsaved edits

**Question:** Manual testing found that opening another document (the only way to "leave" the current one — there is no explicit close action in the M5 UI yet) silently re-parsed it from disk and discarded the in-memory edits, with no warning. `POST /document/open` had no unsaved-changes guard, unlike `POST /close`. How should switching behave?

**Choice:** Mirror the `/close` contract on `document/open`: add `force: bool = False`; if the currently open document `is_dirty` and `force` is false, return **409 `unsaved_changes`**. The workspace UI catches the 409 and shows a confirm ("…has unsaved changes that will be lost… open anyway?"); on confirm it retries with `force=true`, otherwise it keeps the current document highlighted. The guard fires for any open while dirty (switching to a different file *or* re-opening the same one), since both re-parse and lose edits. Auto-reopen on workspace open is unaffected (it calls the session method directly with a freshly-parsed, clean model).

**Rationale:** Keeps "pristine re-open" (the M4 decision) while honoring the project owner's requirement that closing/leaving an unsaved document warns first — consistent with the card UI. Reusing the `/close` pattern (409 + `force`) makes the backend the single source of truth and keeps it unit-testable; the UI stays a thin reactor.

**Alternatives considered:** Frontend-only confirm (no backend guard) — rejected as not enforceable or testable. Persist the working model so switching is non-destructive — that is the deferred "durable working copies" idea (M4 decision), out of scope here.

**Reversible?** Yes (additive `force` flag; default preserves the guard).

**Follow-up (same day):** added an explicit **Close** document action — `POST /document/close` (`WorkspaceSession.close_document()`) clears the active document while the workspace stays open, reusing the identical `{force}` + 409 guard; the header gained a Close button. This resolves the "switching is the only exit" gap noted here.

---

### 2026-05-31 — Milestone 5 (follow-up) — Add `find_in_document` so the agent can locate a paragraph by text

**Question:** Manual testing surfaced that when the user pastes a sentence and says "edit this," the agent cannot apply the edit — it has no way to map sentence text to a `para_id`. The read tools are `read_document` (summary only — no body, no ids), `read_paragraph` (needs a `para_id` already), and `list_comments` (threads only). The agent guessed a `para_id` and `edit_paragraph` returned `not_found` twice. How should the agent discover paragraph ids?

**Choice:** Add a document-bound, non-mutating `find_in_document(query, max_results=10)` tool returning `{query, matches:[{para_id, text, style}], count, truncated}`. Matching is **case-insensitive and whitespace-normalized** (collapse whitespace runs + lowercase) substring search over `Paragraph.plain_text`, in document order. The system prompt now instructs the model to call `find_in_document` (not guess) before `edit_paragraph`.

**Rationale:** A search tool scales to long documents (returns only matches, capped by `max_results`) and directly serves the dominant "edit this pasted sentence" workflow, where the query is verbatim from the document — so a normalized substring match is reliable. The M5 `GET /document` route already exposes paragraph ids+text to the *UI*, but the agent loop's tool surface did not; this closes that gap on the agent side. Chose search over a full `get_paragraphs` dump (which could be large) for the primary fix; a paginated browse tool can still be added later if needed.

**Alternatives considered:** Extend `read_document` to return the full body (every paragraph) — rejected as the primary fix (unbounded payload on long docs); still viable as a future paginated `get_paragraphs`. Fuzzy/token-overlap matching — deferred; normalized substring covers the verbatim-paste case without false positives.

**Reversible?** Yes (additive tool + schema + one prompt line; no change to existing tools).

---

### 2026-05-31 — Milestone 5 (follow-up) — Render tool errors by message, not the raw object

**Question:** During the same test the chat step list showed `✗ [object Object]` instead of a readable error. Tool errors cross the API as a structured object (`{error: code, message}`); `workspace.js` was stringifying the whole object.

**Choice:** Add an `errorText(err)` helper in `workspace.js` that extracts `err.message` (then `err.error`, then a JSON fallback) and use it wherever a tool error is shown. Now a failed step reads e.g. "✗ Paragraph not found: …".

**Rationale:** The information was already present and correct in the response; only the client rendering was wrong. Showing the human-readable message makes failures self-explanatory (had it been rendered, the missing-`para_id` cause would have been obvious immediately).

**Reversible?** Yes (display-only helper).

---

### 2026-05-30 — Milestone 5 — `pick_folder` returns a bare path string, not a result dict

**Question:** The M5 spec sketched `Api.pick_folder() -> dict` (`{success, path, error}`, mirroring `save_export`). What does the implementation return?

**Choice:** `pick_folder()` returns the chosen absolute folder path as a **plain `str`**, or `None` on cancel/error/unavailable. The frontend treats a falsy result as "no selection" and, when `window.pywebview` is absent entirely, falls back to a path text input.

**Rationale:** A folder pick has no copy/IO side effect to report (unlike `save_export`, which copies a file and can fail mid-operation), so the richer result envelope adds no value. A `str | None` is the simplest contract the JS needs, and "cancelled" and "error" both collapse to "user must pick again."

**Alternatives considered:** Match `save_export`'s dict shape for consistency — rejected; the extra structure is unused and the JS would just read `.path` anyway.

**Reversible?** Yes (single method + its one JS caller).

---

### 2026-05-30 — Milestone 5 — `/workspace` is a standalone page; overwrite confirm uses native `confirm()`

**Question:** Should the workspace page extend `base.html`, and how should the "always ask before overwriting" guard prompt in the UI?

**Choice:** `/workspace` is a **standalone** template (its own `<html>`, Tailwind CDN + `static/css/workspace.css` + `static/js/workspace.js`), not a `base.html` extension. Save-over-existing uses a blocking `window.confirm()`; "Save a copy" and the folder-picker fallback use a small in-app prompt modal. Document rendering is read-only via `Paragraph.to_display_html()`.

**Rationale:** `base.html`'s header/Export/settings are card-session-specific and its `<main>` is centered `max-w-7xl` — a poor fit for a full-bleed three-panel app (already noted in the spec). `window.confirm()` is the lightest native-feeling yes/no for the overwrite guard and works identically in the browser and pywebview; the richer prompt modal is reserved for free-text input (copy filename, folder path).

**Alternatives considered:** Force-fit `base.html` — rejected (layout mismatch). A bespoke confirm modal for overwrite — deferred; `confirm()` is sufficient for Stage 1.

**Reversible?** Yes (page is self-contained; modals can be upgraded in M6/M7).

---

### 2026-05-30 — Milestone 4 — Workspace sessions are a parallel system, keyed by id

**Question:** How does the workspace backend relate to the legacy upload `sessions` dict, and should it hold one or many open folders?

**Choice:** A new in-memory `WorkspaceSession` registry (`src/workspace/state.py`), keyed by an opaque `workspace_id`, running **parallel** to the untouched legacy `sessions` dict. It can hold multiple open workspaces at once (always one agent per workspace). A workspace is one granted folder; its arbitrary nested subfolders are already walked recursively (`list_workspace_files`) and reachable via contained path resolution.

**Rationale:** Keying by id is nearly free and lets project-switching land later without a rewrite; the M5 UI uses one at a time. Keeping the card UI's `sessions` untouched preserves the regression baseline (it is the long-term replacement target, not an M4 migration).

**Alternatives considered:** Single global active workspace (simpler routes, no id) — rejected as a needless future rewrite. Migrate the card UI now — out of scope.

**Reversible?** Yes (additive registry; nothing else depends on it).

---

### 2026-05-30 — Milestone 4 — Only conversation + open-doc pointer persist; pristine re-open

**Question:** What survives a server restart — just the conversation, or the in-progress (unsaved) document too?

**Choice:** `.stet/workspace.json` persists `{schema_version, open_document, conversation, updated_at}` only. The in-memory `DocumentModel` (with unsaved edits) is not durable; re-opening parses the pristine file. The loop owns the system prompt, so `conversation` is stored **without** it. The backend exposes `unsaved_changes` (`is_dirty`) and `/close` returns `409` unless `force=true`; the actual close warning is the M5 UI's job.

**Rationale:** Durable working copies add real complexity; checkpoints already capture within-session states. Storing conversation without the system message avoids double-prepending it on the next run.

**Alternatives considered:** Persist the working model / auto-checkpoint on shutdown — deferred. Store the system message too — rejected (would duplicate on reload).

**Reversible?** Yes (schema is versioned; durable working copies can be added later).

---

### 2026-05-30 — Milestone 4 — Path resolution via declarative `path_args`, reads contained

**Question:** `read_document` / `read_file` take a bare `path` (no workspace_root), so LLM-supplied relative paths would resolve against the process CWD. How to fix without entangling the loop with workspace internals?

**Choice:** Add `path_args: tuple[str,...]` to `ToolSpec` (`("path",)` for the two read tools). The loop resolves those against `workspace_root` (contained to it via the shared `tools.resolve_in_workspace`) inside the tool-call try/except, so an out-of-workspace path surfaces as a normal `ToolError`. Writers already resolve + contain internally, so they have no `path_args`.

**Rationale:** Mirrors the `mutating` flag — declarative, lives in the registry, keeps the loop generic. Resolving inside the try means containment failures follow the same error policy as any tool error. Sharing `resolve_in_workspace` (extracted from `_guard_write_target`) keeps one resolver.

**Alternatives considered:** Resolve only in the route layer — rejected; loop-driven reads would stay CWD-relative. Let reads escape the workspace — rejected for safety in Stage 1.

**Reversible?** Yes (additive field, default `()`).

---

### 2026-05-30 — Milestone 4 — "Save" replaces "export"; save-as-copy switches the active document

**Question:** What is the contract for saving, and how does "save a copy" behave?

**Choice:** One `save` operation (no separate "export"): serialize the current model (via `export_document`) to a target path. No `path` → the open document's own path (exists → overwrite guard → confirm with `overwrite=true`). New `path` → written directly (original untouched). After any successful save, mark the model clean and **switch the active document to the saved path** (Word-like "Save As"). Agent-driven exports during a run get the same treatment in `_finalize`.

**Rationale:** It is the same M2 mechanism with a different destination — zero new serialization work. Switching the active document on save-as-copy matches user expectation (continue editing the copy). Defaulting in-place save to the existing path naturally triggers the "always ask before overwriting" guard.

**Alternatives considered:** Keep editing the original after a copy (copy is a frozen snapshot) — rejected as less intuitive. Separate save/export verbs — rejected; no real difference at this stage, and "export" confuses users.

**Reversible?** Yes (endpoint-level behavior).

---

### 2026-05-30 — Milestone 3 — Standalone tool-calling client, untouched legacy stack

**Question:** The agent loop needs a tool-calling LLM client. Extend the existing `LLMTransportMixin` (card-UI path), or build a new one?

**Choice:** New standalone `AgentLLMClient` in `src/agent/llm_tools.py`. It reuses `src/llm_config` only for provider/model/url defaults and builds its own provider client; `LLMHandler` and `src/llm_transport.py` are untouched.

**Rationale:** The card-UI suggestion/chat path is the regression baseline (633 existing tests). Tool-calling is a different request shape (tools, tool_choice, tool-result messages). Keeping it in a separate module isolates risk and keeps each path readable.

**Alternatives considered:** Add `_call_*_with_tools` to the mixin — rejected; entangles two response-handling regimes in the hot card-UI path.

**Reversible?** Yes (the client is additive; nothing depends on it yet outside M3 tests).

---

### 2026-05-30 — Milestone 3 — Ollama tool-calling confirmed on the existing local model

**Question:** Does tool-calling require a new local model, or does the already-downloaded `llama3.1` work?

**Choice:** Use the existing `llama3.1:latest` via Ollama `/api/chat` with `tools=…`. Verified live (Ollama 0.24.0): a single call returned a correct structured `tool_calls` response, and a full loop round-trip (`list_comments` → tool result → summary) completed successfully. No new model needed.

**Rationale:** Avoids a multi-GB download and keeps the local provider working out of the box. Llama 3.1 8B tool selection is "Good" (less reliable than OpenAI on long chains), so the deterministic loop tests use a mock and the live Ollama test is opt-in (`RUN_OLLAMA_TESTS=1`), tolerating transient cold-load hiccups by skipping.

**Alternatives considered:** Ship OpenAI-only and add Ollama later — unnecessary once the live check passed; the provider-neutral seam made dual support nearly free. Download `qwen2.5` for more reliable local tool use — deferred; not needed for M3.

**Reversible?** Yes (provider/model are constructor args).

---

### 2026-05-30 — Milestone 3 — `mutating` flag on `ToolSpec`

**Question:** The `per_mutating_tool` checkpoint policy needs to know which tools change the document. How is that expressed?

**Choice:** Add a `mutating: bool` field to `ToolSpec` (default `False`); flag `edit_paragraph`, `add_comment_reply`, `add_comment`, `remove_comment`. The guarded file writers (`create_document`, `export_document`) are deliberately **not** mutating — they write files, and a model snapshot would not undo a file write.

**Rationale:** A declarative per-tool flag keeps the policy logic trivial (`if spec.mutating: checkpoint`) and lives next to the other injection metadata. Treating file writers as mutating would create misleading checkpoints that cannot actually roll back the side effect.

**Alternatives considered:** Hard-code a mutating-tool name set in the loop — rejected; drifts from the registry. Infer from `requires_model` — wrong (read tools also require the model).

**Reversible?** Yes (additive field with a safe default).

---

### 2026-05-30 — Milestone 3 — Overwrite confirmation pauses the loop (no auto-confirm)

**Question:** When a guarded writer raises `overwrite_requires_confirmation` mid-loop, what should the loop do?

**Choice:** Pause and return `status="awaiting_confirmation"` with a `PendingConfirmation`. The caller decides; `resume(pending, confirmed, history)` either re-issues the write with `overwrite=True` (on confirm) or appends a decline note, then continues the loop. The loop never sets `overwrite=True` on its own. To keep the provider message list valid, the confirmation tool-call still receives a tool-result message (the error payload) before the pause.

**Rationale:** Matches the project-owner decision that Stet always asks before overwriting. Surfacing the decision to the caller (and ultimately the user) keeps the agent from silently clobbering files.

**Alternatives considered:** Auto-retry with `overwrite=True` — rejected; defeats the guard. Abort the whole turn — rejected; loses the in-progress work and conversation.

**Reversible?** Yes (policy lives entirely in the loop).

---

### 2026-05-30 — Milestone 3 — Loop is stateless per call; conversation returned, not persisted

**Question:** Should the M3 loop own conversation persistence and path resolution?

**Choice:** No. `run()` takes optional prior `history` and returns the full `messages` list for the caller to persist; the loop prepends its own system prompt each call. LLM-supplied `path` arguments are passed through unresolved. Both persistence and workspace-relative path resolution are M4 (workspace session).

**Rationale:** Keeps M3 a pure, mock-testable engine with no I/O ownership creep. M4 (workspace session) is the right home for path↔model mapping and conversation storage.

**Alternatives considered:** Persist into `.stet/workspace.json` now — rejected; the session schema is an M4 deliverable.

**Reversible?** Yes (the loop already returns everything M4 needs to persist).

---

### 2026-05-29 — Milestone 2 (follow-up) — Shared run-splitter bug fixed; comment anchoring delegates to it

**Question:** During M2 the shared `_split_run_and_insert` (revisions mixin) was found to emit invalid XML on a mid-run split — dropping the closing `</w:t>` and the run's `<w:rPr>`. M2 worked around it with a local splitter in `serializer_comments.py` and reported the bug. With project-owner approval (before M3), fix the shared helper?

**Choice:** Fixed `_split_run_and_insert` to replicate the run opening + `<w:rPr>` on both halves and keep `<w:t>` balanced (with `xml:space="preserve"`), plus a well-formed fallback for runs without a `<w:t>`. Removed the now-redundant local splitter (`_insert_marker_at_offset` / `_split_run_with_marker`) from `serializer_comments.py`; `_inject_root_anchor` now delegates to `_insert_at_offset` — the spec's original intent.

**Rationale:** The helper is only reached via `_insert_at_offset` for tracked **insertions** at a mid-run offset — a latent path the revisions suite did not exercise, so the bug was dormant rather than active. Fixing it once removes the duplication and benefits both the revisions and comment paths. Added direct regression tests (`tests/test_serializer.py::TestInsertAtOffsetRunSplit`) locking in well-formedness, rPr preservation on both halves, and the no-`<w:t>` fallback. Full suite stays green (607 passed, 0 warnings).

**Alternatives considered:** Keep two splitters (the M2 state) — rejected as needless duplication once the shared one is correct.

**Reversible?** Yes.

---

### 2026-05-29 — Milestone 2 — Comment removal is diffed at serialize time

**Question:** `remove_comment` drops a comment from the in-memory model, but the source DOCX parts still contain it. How/when are the five comment parts (document.xml anchors + comments/Extended/Ids/Extensible) stripped?

**Choice:** At serialize time, `_compute_removed_comments` diffs the ids present in the source `comments.xml` against `model.comments`, then recovers each removed comment's paraId (from comments.xml) and durableId (from commentsIds.xml). Each part's serializer strips its own entries by the appropriate key (comment id / paraId / durableId).

**Rationale:** The serializer already *adds* new comments by patching the original parts; mirroring that with a *strip* pass keeps all comment-XML logic in one place and needs no extra state on the model (removed comments are simply absent). Recovering paraId/durableId from the source parts means the model doesn't have to retain tombstones.

**Alternatives considered:** Track tombstones (removed ids + their paraId/durableId) on the model — rejected as extra mutable state for no benefit; the source parts already hold the mapping.

**Reversible?** Yes.

---

### 2026-05-29 — Milestone 2 — `CheckpointMetadata` carries a `sequence` field

**Question:** The spec's `CheckpointMetadata` had `checkpoint_id`, `created_at`, `label`. FIFO ordering by `created_at` can tie for snapshots taken in the same microsecond (rapid agent turns / tests). How is newest-first ordering made deterministic?

**Choice:** Added an integer `sequence` to `CheckpointMetadata` (next = max existing + 1, computed from files on disk). `list()` sorts by `sequence` descending; pruning is FIFO by `sequence`.

**Rationale:** A monotonic per-store sequence is robust against timestamp collisions and survives across `CheckpointStore` instances (read from existing files). `created_at` is retained for display.

**Alternatives considered:** Sort by `created_at` only — rejected (collisions); embed `time.time_ns()` in the id — rejected (still collision-prone in tight loops, and couples ordering to the id format).

**Reversible?** Yes (additive field; ordering key is internal).

---

### 2026-05-29 — Milestone 1 — Document binding before the workspace session exists

**Question:** Document-bound tools (`edit_paragraph`, `read_paragraph`, etc.) need to act on an open document, but the workspace session that tracks "which document is open" is not built until M4. How do tools reference the document in M1?

**Choice:** Document-bound handlers take an explicit `model: DocumentModel`; filesystem-bound handlers take `workspace_root` / `path`. The LLM-facing **schemas** expose only JSON params (path, para_id, …); resolving `path`→open-model and injecting the active `model` is deferred to the loop (M3) and workspace session (M4). The registry records `requires_model` / `requires_workspace_root` so M3/M4 know what to inject.

**Rationale:** Keeps M1 pure-Python and unit-testable with no session, no LLM, no registry-of-open-docs, while leaving a clean seam for M3/M4 to populate. Avoids prematurely building M4's state.

**Alternatives considered:** Build an open-document registry now (keyed by path) — rejected as M4 scope creep; tools taking a path and re-parsing each call — rejected because it loses in-memory edits between calls.

**Reversible?** Yes (the injection seam can change without altering tool logic).

---

### 2026-05-29 — Milestone 1 — `export_document` / `create_document` shipped unguarded

**Question:** The plan lists these tools in both M1 and M2 (guarded save/export). What ships in M1?

**Choice:** M1 ships both as functional writers with **no overwrite confirmation and no strict workspace-containment check**. Both create parent directories as needed. The guards (mandatory overwrite confirmation, path-inside-workspace enforcement, unified UI/agent save path) are M2.

**Rationale:** Lets the post-M4 demo already write files end-to-end, while keeping the safety rails as a focused M2 deliverable. Matches the plan's "Defer to Milestone 2" note for path validation/overwrite.

**Alternatives considered:** Defer both tools wholly to M2 (M1 read/edit-only) — rejected; project owner confirmed sequence is flexible and prefers functional tools early.

**Reversible?** Yes (guards are additive in M2).

---

### 2026-05-29 — Milestone 1 — Blank template location

**Question:** `create_document` needs a bundled blank docx; none existed. Where does it live?

**Choice:** Project owner created a blank `template.docx` (no text, standard Word styles). Verified it parses (1 empty paragraph, 0 comments/revisions) and round-trips through the serializer. Relocated from repo root to `assets/template.docx`; `create_document` copies it.

**Rationale:** A committed, fixed-baseline template gives predictable styles and avoids regenerating a blank doc on every call. `assets/` keeps the repo root clean.

**Alternatives considered:** Generate a blank doc in code via `python-docx` on each call — rejected for less control over baseline styles and added per-call work.

**Reversible?** Yes (the template file or the creation mechanism can change without API changes).

---

### 2026-05-29 — Milestone 0 — `config_version` field in `.stet/config.json`

**Question:** Should the initial config schema include a `config_version` field, or add one only when a migration is first needed?

**Choice:** Include `config_version: 1` from the start.

**Rationale:** A version field is near-zero cost now and lets M4+ migrate config schemas gracefully as keys are added or changed. Retrofitting a version field after configs already exist in the wild is more awkward (have to treat "absent" as version 0).

**Alternatives considered:** Omit until needed — rejected as a false economy.

**Reversible?** Yes (trivially — it is an additive field).

---

### 2026-05-29 — Milestone 0 — Per-workspace config only (no global config)

**Question:** Should Stage 1 support a global, user-level config that per-workspace `.stet/config.json` overrides, or per-workspace config only?

**Choice:** Per-workspace `.stet/config.json` only, with code constants as the default fallback. No global user-level config file in Stage 1.

**Rationale:** Keeps the model simple while the conventions settle. Each workspace is self-contained and portable (config travels with the folder). A global layer can be layered underneath later (global defaults → per-workspace overrides → code defaults) without breaking existing per-workspace files.

**Alternatives considered:** Global + per-workspace override layering now — deferred as premature; adds resolution-order complexity before there is demand.

**Reversible?** Yes (a global layer can be added later without changing the per-workspace format).

---

### 2026-05-29 — Milestone 0 — Include audit-doc hygiene in M0

**Question:** The M0 hygiene task (fixing stale `pre_transition_audit.md` references) was marked optional. Include it in M0 or leave the audit as a historical record?

**Choice:** Include it. Updated the "Codebase context" section: removed the stale `thread_objects` cache description in favor of the on-demand `get_thread_object()` reality (Tier 1 item #3), and corrected the test note (`test_data/synthetic/test.docx`; removed the resolved known-failure note).

**Rationale:** Low-risk doc-only edits that prevent future sessions from acting on outdated architecture statements. The audit's *Tier checklists* remain intact as the historical record; only the forward-looking "context" prose was corrected.

**Alternatives considered:** Leave as-is for historical fidelity — rejected; the context section is meant to orient current work, not archive past state.

**Reversible?** Yes.
