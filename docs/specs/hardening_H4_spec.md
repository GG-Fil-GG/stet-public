# Hardening H4 Spec: Exit re-pilot fixes (tabs, invisible replies, reply honesty, comment bubbles)

**Status:** Approved 2026-11-19 (all three §6 recommendations; §3.2 fallback wording clarified per owner question) · implemented — [report](hardening_H4_report.md)
**Plan:** [Post-Stage-1 hardening plan](../hardening_plan.md) · **Depends on:** H3, G-campaign 2
**Origin:** exit mini re-pilot, 2026-11-19 (pilot manuscript, task "Please address all comments in this manuscript")

---

## 1. Goal

The exit re-pilot found no corruption, but it found two deterministic bugs and one trust problem. H4 fixes
them, plus one UI simplification the owner asked for:

1. **Tabs (and soft line breaks) are dropped.** Text containing a tab reaches the agent as "MethodsThis…".
   Editing such a paragraph silently removes the tab, without a tracked change.
2. **Some comment replies are invisible in Word.** The reply exists in `comments.xml` but has no anchor in
   the document body, so Word does not show it. This is why the Conclusions comment looked unanswered.
3. **Replies can claim edits that were never made.** Make that visible to the agent and to the user, and say
   plainly when an edit changed nothing.
4. **Comment bubbles show the referenced text.** Hide it in the UI; the model still receives it.

## 2. Findings (2026-11-19)

### 2.1 Tabs and soft line breaks

- **Parser drops them.** `parser.py` reads only `<w:t>` from runs. `<w:tab/>` and `<w:br/>` contribute
  nothing, so "Methods⇥This retrospective…" becomes the model text "MethodsThis retrospective…".
- **Editing deletes them, untracked.** When the agent rewrites such a paragraph, the serializer rebuilds the
  runs from model text. The tab is not there, so it disappears without a `<w:del>`. In draft_3, the Abstract's
  Methods paragraph now reads "MethodsThis", and nothing in Word's markup shows it was changed.
- **It misleads the agent.** The "Funding" heading is a separate paragraph followed by "<<TBC>>". The agent
  rewrote the heading itself as "FundingThis study was funded…", apparently copying the run-in pattern it
  sees in the Abstract ("MethodsThis…", "ResultsAmong…").
- **Prevalence:** 12 tab-bearing body paragraphs in the pilot manuscript and up to 120 in other local
  manuscripts. Soft line breaks are rarer (0–4 paragraphs per file), but they are lost the same way.
- **Sanitizer is fine:** `_sanitize_for_xml` already keeps `\t` and `\n`.

### 2.2 Invisible replies: `_anchor_exists` false positive

`DocumentSerializer._anchor_exists(doc_xml, comment_id)` checks for the string `w:id="<id>"` anywhere in
`document.xml`. Tracked changes (`<w:ins>`, `<w:del>`) and bookmarks use the same attribute. A new reply
whose comment id matches an existing revision id is treated as already anchored and skipped. In draft_3:
- Replies 131 and 141 matched `<w:del w:id="131">` / `w:id="141"`.
- The *second* reply on each of those threads (660 and 7233) also failed. It is placed after the previous
  reply's range start, which was never written.

Result: 4 of 119 comments have no anchor, covering both replies on thread 96 (Conclusions) and both on
thread 94. Any document with tracked changes can hit this, and the more revisions it has, the more often.

### 2.3 Replies that claim unmade edits

In the main run, the agent made applied edits for about 12 threads, then replied to 32 threads in one step.
At least 9 replies describe changes that were never made. Examples:
- "Changed 'strongly influenced' to 'likely influenced'". The text is unchanged.
- "adjusted phrasing to 'finding'". "This evidence suggests" is still there.
- "Adjusted wording…" after an edit whose result was `edit_count: 0`.

Nothing in a reply's tool result tells the agent whether the thread has actually been edited. Edits already
carry the linkage (`edit_paragraph.addresses_thread_id`, M9e).

Separately, when an edit's `new_text` equals the current text, the result is `applied: true, edit_count: 0`.
In the table follow-up, the agent "updated" 12 cells to the values they already had. It then reported this
as a failure to edit tables.

### 2.4 Comment bubbles

`workspace.js` renders `t.referenced_text` as a quote block (`.ws-comment-quote`) in every bubble. Clicking a
bubble already jumps to its anchor, and the anchor highlight already marks the text. The quote takes up space
and repeats what the document shows.

## 3. Scope

### 3.1 Tabs and soft line breaks round-trip

- **Parser:** a `<w:tab/>` inside a run becomes `\t` in the run text, at its position among the `<w:t>`
  elements. A text-wrapping `<w:br/>` (no `w:type`, or `w:type="textWrapping"`) becomes `\n`. Page and
  column breaks are out of scope (§5). Run offsets, field-code placeholders and comment anchor offsets stay
  consistent, because the characters count like any other.
- **Serializer:** wherever run text is written as `<w:t>` (or `<w:delText>` in a deletion), `\t` is written
  as `<w:tab/>` and `\n` as `<w:br/>`. One shared helper is used at every write site, so the plain-edit,
  revision-diff and field-restore paths all get it. A tab the agent removes becomes a tracked deletion, like
  any other character.
- **Agent view:** `read_paragraph` / `read_document` show the tab as `\t`, like any other character, so
  the model sees "Methods\tThis…". One prompt sentence: tabs and line breaks inside a paragraph are part of
  the text; keep them unless the edit is about them.
- **Viewer:** the document viewer renders a tab as a visible wide space and a soft line break as a line break.

### 3.2 Reply anchors

- `_anchor_exists` matches only comment markers: `commentRangeStart`, `commentRangeEnd` or
  `commentReference` with that id.
- A reply always covers the root comment's range; this is what Word writes. Its markers go right after the
  previous reply's markers, to keep the order. If those markers are missing (the cascade in §2.2), place the
  reply right after the root's markers instead, which is still the same range. If the root itself has no
  markers, which should not happen, log a warning.
- Existing documents are not repaired. Replies already saved without anchors stay as they are (§5).

### 3.3 Reply honesty and no-op edits (visibility, not blocking)

- **No-op edits.** When `edit_paragraph` changes nothing, the result adds `unchanged: true` and a short
  `note`: "new_text is identical to the current text; nothing was changed." The chat step shows "no change".
- **Reply linkage.** `add_comment_reply` results add `thread_edited: true|false`. It is true when either:
  - an applied edit with `edit_count > 0` named this thread in `addresses_thread_id` during the current
    session; or
  - the thread's anchor paragraph has a pending tracked change.

  When false, the result adds a `note`: "No edit has been made for this comment yet. If your reply says you
  changed the text, make the edit first or reword the reply."
- **Chat UI.** A reply step with `thread_edited: false` gets a neutral "reply only, no edit" note; it is not a
  warning, because many replies legitimately need no edit. The summary line counts them, e.g. "12 replies
  without an edit". The user can then check those replies quickly.
- **Linkage storage.** A per-session record on the workspace's `DocumentModel` (in memory, not saved to the
  docx). After a checkpoint restore, only the tracked-change rule applies.
- Never blocks or rewrites a reply. The agent can still post "No change made, because…".

### 3.4 Comment bubbles: hide the referenced text

- Remove the quote block from comment bubbles in the workspace UI. Click-to-anchor and anchor highlighting
  stay as they are.
- `list_comments`, the API and the agent are unchanged; `referenced_text` is still sent to the model.

### 3.5 Docs

- Record these future UI improvements in `docs/_legacy/future_improvements.md`:
  - comments collapsed or expanded by default (Word-style first line plus "…", click to expand);
  - a "hide comments" toggle for reading the text;
  - the Details checkbox versus clickable step lists.
- Usual report, plan, glossary and decision-log updates.

## 4. Tests (default suite, offline)

| Area | Asserts |
|------|---------|
| Tab parse | A paragraph with `<w:tab/>` parses to text containing `\t` at the right offset; soft `<w:br/>` → `\n` |
| Tab round-trip | Unedited tab paragraph saves byte-identical runs; an edit elsewhere in the paragraph keeps `<w:tab/>`; removing the tab produces a tracked deletion containing `<w:tab/>` |
| Tab + fields | A paragraph with a tab and a `[CITATION_n]` keeps both through an edit (field restore path) |
| Reply anchor | A new reply whose comment id collides with a `<w:del w:id>` gets range start, end and reference; so does a second reply in the same thread |
| Reply anchor fallback | Previous reply's markers missing → new reply placed right after the root's markers (same range); root markers missing → warning logged |
| No-op edit | `edit_paragraph` with identical text → `unchanged: true` + note |
| Reply linkage | Reply after a linked applied edit → `thread_edited: true`; reply with no edit → false + note; reply on a thread whose anchor paragraph has a tracked change → true |
| UI | Bubble HTML has no `.ws-comment-quote`; the step note and summary count render for `thread_edited: false` (asset tests, as in H2/H3) |
| Legacy | `/legacy` card UI tests still pass |

Plus a local check on the pilot manuscript (not committed): re-save `second draft.docx` unedited, and with one
edit to the Abstract Methods paragraph. Confirm the tab is kept and the file opens cleanly (LibreOffice
read-only QA).

## 5. Out of scope

- Repairing existing files that already have unanchored replies or lost tabs. Re-running the task on the
  original is the fix.
- Page/column breaks, `<w:cr/>`, `<w:ptab/>` and other special run content.
- Blocking or auto-rewriting replies. Guidance changes beyond the one tab sentence (Campaign 2 showed prompt
  text has side effects).
- Duplicate replies on the same thread (the agent replying twice). Visible, but cosmetic; record only.
- Tables: making table editing a first-class operation (roadmap Stage 3). The no-op note covers the confusion
  seen here.
- The future UI items in §3.5 (recorded, not built).

## 6. Decisions for the owner (recommendations)

1. **Include soft line breaks with tabs (recommended).** Same mechanism, small extra cost, same silent-loss
   bug. *Alternative:* tabs only.
2. **What counts as "edited" for a reply (recommended: either signal).** A linked applied edit in this
   session, *or* a pending tracked change in the thread's anchor paragraph. That avoids false "no edit" notes
   when the agent forgets `addresses_thread_id`. *Alternative:* linkage only, which is stricter and noisier.
3. **Hide the quote entirely (recommended)**, as asked. *Alternative:* show it as a hover tooltip on the
   bubble.
