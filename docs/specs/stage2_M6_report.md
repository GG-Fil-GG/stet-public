# Stage 2 M6 Report: Stage 2 pilot

**Plan:** [Stage 2 implementation plan](../stage2_implementation_plan.md) §3 M6 · **Date:** 2026-12-01 ·
**Status:** Complete for Claude Desktop; ChatGPT half postponed (owner, 2026-12-01)

## 1. Outcome

Claude Desktop, using Stet through the `.mcpb` extension, addressed all six comments in the synthetic test
manuscript correctly and saved a copy that opens cleanly in Word, with every change tracked and a reply in each
thread. On request it then split a paragraph as a real tracked paragraph split. This meets the Stage 2 goal for
Claude Desktop.

The ChatGPT half was not run: setup stopped at copying `stet-mcp` to `~/Applications`. It is postponed together with
the distribution work (decision log, 2026-11-28, "Official Claude / ChatGPT plugin listing deferred").

## 2. Runs

| Run | Build | Result |
|---|---|---|
| 2026-11-27, `test_MW.docx` | M4 (before the paragraph tools) | Five of six comments done well. The Discussion "split" was a line break within one paragraph, since no paragraph tool existed yet. This led to M5 (paragraph tools) and H14. |
| 2026-12-01, `test_MW_rev1.docx` | After H14; folder set to `Writing projects` | All six comments done; the Discussion split with `split_paragraph`. |
| 2026-12-01, `test_MW_rev2.docx` | Same | Follow-up prompt "Split the Discussion paragraph before 'However', save as a new copy": one tracked split, new copy; rev1 unchanged. |

Prompt (run 2): "Please address all comments in Stet test/Editorial/test.docx. The Freeman paper is in References/
and the new data are in Resources/. Save the result as a copy."

## 3. Review of run 2 against the known answers

| Comment | Result | Verdict |
|---|---|---|
| Tone down marketing; focus on mechanism | Promotional sentence replaced by "an aldosterone synthase inhibitor that reduces aldosterone production"; author query to confirm | Correct |
| Revise Introduction and Methods for clarity | Light rewording; Methods content unchanged; "≥" signs intact | Correct |
| Add LS mean difference −11.2 mmHg and p<0.001 | Added to the overall ITT sentence (not the subgroup sentence), with the reason in the reply; author query for the 95% CI | Correct (same placement as run 1) |
| Remove age from the subgroup list | Removed | Correct |
| Check Table 1 against the updated ADSL dataset | Female, stetomab 10 mg: 75 (49.3) → 76 (50.0); the only cell that differs | Correct and complete |
| Split the Discussion; add context from Freeman 2023 | Real paragraph split; missing "stetomab" filled in; BrigHTN effects −11.0 mmHg (2 mg) and −8.1 mmHg (1 mg), entry criterion 130/80 mmHg, conducted mainly in the United States, no adrenocortical insufficiency, potassium ≥6.0 mmol/L in 2 patients without recurrence | Correct; every figure checked against the PDF |

**File checks (rev1 and rev2):** every XML part parses; 18 / 20 tracked insertions and 15 tracked deletions;
6 replies by "MW", one per thread, each starting "MW response:"; both EndNote fields intact; no `\uXXXX` or
placeholder text. In Word (AppleScript), rev2 "accept all" gives three Discussion paragraphs (16 paragraphs in the
body) and "reject all" gives the original exactly (14 paragraphs, original text and Table 1 values). The owner
confirmed both files open without problems.

**Parent folder:** with the extension's folder set to `Writing projects` and the document named by its path
("Stet test/Editorial/test.docx"), opening, reading the reference files and saving all worked
(decision log, "one parent folder").

## 4. Observations (not changed)

1. **Reply formatting.** Claude reported that it could not make the replies bold and highlighted in yellow, as the
   owner's house style asks. Replies and comments are plain text. Adding formatting to them would be a new feature.
2. **Citation style.** The new Freeman citation was typed as "(Freeman et al, 2023)", in author-year style. The
   document uses numbered EndNote citations, and Freeman is already reference [1]. Stet cannot insert an EndNote
   field, so plain text is expected, but a "[1]" placeholder would match the document better. This could be added
   to the guidance.
3. **Trailing space after a split.** Splitting before "However" leaves the space at the end of the previous
   paragraph, as Word does when you press Enter there. It is invisible.
4. **Unclear tool warning.** Claude mentioned that a tool "flagged" the age deletion because the edit was tagged to
   another comment. The pasted screenshots do not show the tool result, so it is not known which warning this was.
   The deletion itself is correct.
5. Carried over from run 1: the extension's log does not list tool calls; the first start after installing takes
   several seconds.

## 5. Tests

No code changes in M6. The suite is unchanged at 1284 passed, 7 skipped, 0 warnings (after H14).
