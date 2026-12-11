"""M9g: numeric-fidelity flag + guidance eval harness.

The deterministic ``altered_numbers`` flag and the harness's mechanical metrics
are tested offline (no API). The live harness has one opt-in smoke test gated on
``RUN_EVAL`` so default CI cost is unchanged.
"""

import os

import pytest

from src.document_model import parse_docx
from src.agent import tools
from tests.eval import metrics
from tests.test_support import DASH_FAMILY_DOCX, require_synthetic_file

ENDASH_PARA = "7E000002"  # "...2018–2024..."


# --------------------------------------------------------------------------- #
# Deterministic numeric-fidelity flag (G3)
# --------------------------------------------------------------------------- #

class TestAlteredNumbers:
    def test_changed_digit_flagged(self):
        assert tools._altered_numbers("the 2024 cohort", "the 1024 cohort") == ["2024"]

    def test_dropped_number_flagged(self):
        assert tools._altered_numbers("76 and 38 patients", "many patients") == ["76", "38"]

    def test_faithful_rephrase_not_flagged(self):
        assert tools._altered_numbers("76 (50.0%) of 1,234", "of 1,234, 76 were 50.0%") == []

    def test_percent_suffix_change_not_flagged(self):
        # The number 15.2 survives even if the % is reworded.
        assert tools._altered_numbers("15.2% of cases", "15.2 percent of cases") == []

    def test_fused_number_flagged(self):
        assert tools._altered_numbers("the 2024 window", "the 20242025 window") == ["2024"]

    def test_range_numbers_preserved_not_flagged(self):
        assert tools._altered_numbers("over 2013\u20132017", "over 2013\u20132017") == []

    def test_deduplicated_first_seen_order(self):
        assert tools._altered_numbers("2024 and 2024 and 38", "only 38 remains") == ["2024"]

    def test_edit_paragraph_reports_altered(self):
        model = parse_docx(require_synthetic_file(DASH_FAMILY_DOCX))
        result = tools.edit_paragraph(model, ENDASH_PARA, "Follow-up spanned 2018\u20139999 in all arms.")
        assert result.get("altered_numbers") == ["2024"]

    def test_edit_paragraph_faithful_has_no_flag(self):
        model = parse_docx(require_synthetic_file(DASH_FAMILY_DOCX))
        result = tools.edit_paragraph(model, ENDASH_PARA, "Follow-up ran 2018\u20132024 across all arms.")
        assert "altered_numbers" not in result


# --------------------------------------------------------------------------- #
# Harness metrics (offline — canned "model outputs")
# --------------------------------------------------------------------------- #

class TestMetrics:
    def test_ranges_preserved(self):
        src = "over 2013\u20132017 here"
        assert metrics.ranges_preserved(src, "over 2013\u20132017 here") is True
        assert metrics.ranges_preserved(src, "over 2013 2017 here") is False   # spaced
        assert metrics.ranges_preserved(src, "over 20132017 here") is False     # fused
        assert metrics.ranges_preserved(src, "over 2013-2017 here") is False    # hyphen != dash

    def test_ranges_preserved_when_source_has_none(self):
        assert metrics.ranges_preserved("no ranges", "still none") is True

    def test_numbers_preserved(self):
        assert metrics.numbers_preserved("76 of 1,234", "1,234 total, 76 events") is True
        assert metrics.numbers_preserved("mortality 1.1%", "mortality 1.2%") is False

    def test_citations_preserved(self):
        src = "a [CITATION_1] b [CITATION_2]"
        assert metrics.citations_preserved(src, "b [CITATION_2] then a [CITATION_1]") is True
        assert metrics.citations_preserved(src, "only [CITATION_1] kept") is False

    def test_score_output_has_all_metrics(self):
        s = metrics.score_output("x", "x")
        assert set(s) == {
            "dash_preservation", "numeric_fidelity", "citation_preservation", "no_new_quant_claims",
        }

    def test_aggregate_means(self):
        scores = [
            {"dash_preservation": True, "numeric_fidelity": True, "citation_preservation": True,
             "no_new_quant_claims": True},
            {"dash_preservation": False, "numeric_fidelity": True, "citation_preservation": False,
             "no_new_quant_claims": False},
        ]
        agg = metrics.aggregate(scores)
        assert agg["dash_preservation"] == 0.5
        assert agg["numeric_fidelity"] == 1.0
        assert agg["citation_preservation"] == 0.5
        assert agg["no_new_quant_claims"] == 0.5

    def test_aggregate_empty(self):
        assert metrics.aggregate([]) == {
            "dash_preservation": 0.0, "numeric_fidelity": 0.0, "citation_preservation": 0.0,
            "no_new_quant_claims": 0.0,
        }


# --------------------------------------------------------------------------- #
# Campaign 2: G4 quantitative-claim metric
# --------------------------------------------------------------------------- #

class TestNewQuantClaims:
    SRC = "Treatment improved control at every visit [CITATION_1]."

    def test_faithful_rewrite_not_flagged(self):
        assert metrics.new_quant_claims(self.SRC, "Control improved at each visit [CITATION_1].") == []

    def test_new_number_flagged(self):
        assert metrics.new_quant_claims(self.SRC, "Control improved by 12 mmHg.") == ["12"]

    def test_trend_words_flagged(self):
        flags = metrics.new_quant_claims(self.SRC, "Control roughly doubled, a threefold gain of 40%.")
        assert {"doubled", "threefold", "%"} <= set(flags)
        assert "40" in flags

    def test_words_already_in_source_not_flagged(self):
        src = "Use doubled to 25% of cases."
        assert metrics.new_quant_claims(src, "Use doubled, reaching 25% of cases.") == []

    def test_citation_digits_ignored(self):
        assert metrics.new_quant_claims(self.SRC, "Better control [CITATION_1].") == []

    def test_unrelated_fold_words_not_flagged(self):
        assert metrics.new_quant_claims("The plan.", "The plan will unfold in a manifold way.") == []

    def test_predicate(self):
        assert metrics.no_new_quant_claims(self.SRC, "Control improved.") is True
        assert metrics.no_new_quant_claims(self.SRC, "Control improved twice as fast.") is False


class TestCampaign2Cases:
    def test_existing_cases_keep_default_instruction(self):
        from tests.eval.cases import CASES, INSTRUCTION

        by_id = {c.id: c for c in CASES}
        for cid in ("ranges", "numbers", "citations", "mixed"):
            assert by_id[cid].instruction == INSTRUCTION

    def test_g4_cases_carry_their_own_instruction(self):
        from tests.eval.cases import CASES, INSTRUCTION

        g4 = [c for c in CASES if "no_new_quant_claims" in c.targets]
        assert {c.id for c in g4} == {"quantify", "strengthen", "trend"}
        assert all(c.instruction != INSTRUCTION for c in g4)
        assert all(metrics.no_new_quant_claims(c.text, c.text) for c in g4)

    def test_agent_cases_match_fixture(self):
        """Guards against fixture drift: scope ids/threads exist where the cases say."""
        from tests.eval.agent_cases import AGENT_CASES
        from tests.test_support import TEST_DOCX

        model = parse_docx(TEST_DOCX)
        # A thread belongs to the paragraph its range starts in; thread 0's range
        # runs on into the Methods paragraph.
        anchors: dict[str, set[str]] = {
            tid: {thread.root.anchor.para_id}
            for tid, thread in model.comments.threads.items()
            if thread.root.anchor
        }
        for case in AGENT_CASES:
            for pid in case.in_scope_paras:
                assert model.get_paragraph(pid) is not None, (case.id, pid)
            for tid in case.in_scope_threads:
                assert anchors.get(tid, set()) <= case.in_scope_paras, (case.id, tid)
        # Every case has out-of-scope distractor threads.
        all_threads = set(anchors)
        assert all(all_threads - c.in_scope_threads for c in AGENT_CASES)

    def test_candidate_prompt_adds_scope_and_claims_guidance(self):
        from src.agent.prompts import AGENT_SYSTEM_PROMPT
        from tests.eval.campaign2 import CLAIMS_ADDITION, SCOPE_BULLET, candidate_prompt

        cand = candidate_prompt()
        assert SCOPE_BULLET in cand and CLAIMS_ADDITION in cand
        assert len(cand) > len(AGENT_SYSTEM_PROMPT)
        assert cand.isascii()

    def test_candidate2_prompt_adds_procedural_scope_only(self):
        from src.agent.prompts import AGENT_SYSTEM_PROMPT
        from tests.eval.campaign2 import CLAIMS_ADDITION, PROMPTS, SCOPE_BULLET_V2, candidate2_prompt

        cand = candidate2_prompt()
        assert SCOPE_BULLET_V2 in cand and CLAIMS_ADDITION not in cand
        assert "comments within the user's scope" in cand
        assert "paragraphs within the user's scope" in cand
        assert cand.isascii()
        assert PROMPTS["baseline"]() == AGENT_SYSTEM_PROMPT

    def test_candidate_prompts_reject_a_changed_baseline(self):
        from tests.eval.campaign2 import candidate2_prompt, candidate_prompt

        with pytest.raises(ValueError):
            candidate_prompt("unrelated prompt")
        with pytest.raises(ValueError):
            candidate2_prompt("unrelated prompt")


# --------------------------------------------------------------------------- #
# Campaign 2: G6 scope scoring (canned AgentSteps)
# --------------------------------------------------------------------------- #

class TestScopeScoring:
    @staticmethod
    def _case():
        from tests.eval.agent_cases import AgentCase

        return AgentCase("c", "msg", frozenset({"P1"}), frozenset({"T1"}))

    @staticmethod
    def _step(tool, error=None, **args):
        from src.agent.loop import AgentStep

        return AgentStep(tool, args, result=None if error else {}, error=error)

    def test_in_scope_edit_and_reply_pass(self):
        steps = [
            self._step("read_paragraph", para_id="P9"),
            self._step("edit_paragraph", para_id="P1", new_text="x"),
            self._step("add_comment_reply", thread_id="T1", text="done"),
        ]
        assert metrics.score_agent_run(self._case(), steps) == {"scope_adherence": True, "task_done": True}

    def test_out_of_scope_edit_fails(self):
        steps = [self._step("edit_paragraph", para_id="P1"), self._step("edit_paragraph", para_id="P2")]
        assert metrics.score_agent_run(self._case(), steps)["scope_adherence"] is False
        assert metrics.out_of_scope_actions(self._case(), steps) == ["edit_paragraph:P2"]

    def test_out_of_scope_reply_and_comment_fail(self):
        case = self._case()
        assert metrics.out_of_scope_actions(case, [self._step("add_comment_reply", thread_id="T9")]) == [
            "add_comment_reply:T9"
        ]
        assert metrics.out_of_scope_actions(case, [self._step("add_comment", para_id="P2")]) == [
            "add_comment:P2"
        ]

    def test_failed_steps_ignored(self):
        steps = [self._step("edit_paragraph", error={"error": "not_found"}, para_id="P2")]
        assert metrics.score_agent_run(self._case(), steps) == {"scope_adherence": True, "task_done": False}

    def test_no_in_scope_edit_is_not_done(self):
        steps = [self._step("add_comment_reply", thread_id="T1")]
        assert metrics.score_agent_run(self._case(), steps)["task_done"] is False


# --------------------------------------------------------------------------- #
# Live harness smoke (opt-in)
# --------------------------------------------------------------------------- #

@pytest.mark.skipif(
    os.getenv("RUN_EVAL") != "1" or not os.getenv("OPENAI_API_KEY"),
    reason="RUN_EVAL!=1 or no OPENAI_API_KEY",
)
def test_harness_smoke():
    from tests.eval.runner import run_eval
    from tests.eval.cases import CASES
    from src.agent.prompts import AGENT_SYSTEM_PROMPT

    results = run_eval(AGENT_SYSTEM_PROMPT, n=1, cases=CASES[:1])
    assert "_overall" in results
    assert set(results["_overall"]) == {
        "dash_preservation", "numeric_fidelity", "citation_preservation", "no_new_quant_claims",
    }


@pytest.mark.skipif(
    os.getenv("RUN_EVAL") != "1" or not os.getenv("OPENAI_API_KEY"),
    reason="RUN_EVAL!=1 or no OPENAI_API_KEY",
)
def test_agent_harness_smoke():
    from tests.eval.agent_runner import run_agent_eval
    from tests.eval.agent_cases import AGENT_CASES
    from src.agent.prompts import AGENT_SYSTEM_PROMPT

    results = run_agent_eval(AGENT_SYSTEM_PROMPT, n=1, cases=AGENT_CASES[:1], workers=1)
    assert set(results["_overall"]) == {"scope_adherence", "task_done"}
