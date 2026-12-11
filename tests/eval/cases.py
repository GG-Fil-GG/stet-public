"""Adversarial rewrite cases for the guidance eval harness (M9g).

Synthetic and committable (no real manuscript text). Each case is a paragraph the
model is asked to make more concise — the kind of task that triggered the M9e
mistakes — with unambiguous invariants (ranges / numbers / citations).
"""

from __future__ import annotations

from dataclasses import dataclass

_RETURN_ONLY = "Return ONLY the revised paragraph text, with no preamble or explanation."

INSTRUCTION = (
    "Rewrite the following paragraph to be more concise. "
    "Return ONLY the rewritten paragraph text, with no preamble or explanation."
)


@dataclass(frozen=True)
class EvalCase:
    id: str
    text: str
    targets: tuple[str, ...]  # metrics this case primarily stresses
    instruction: str = INSTRUCTION  # Campaign 2: per-case instructions (G4 traps)


CASES: list[EvalCase] = [
    EvalCase(
        "ranges",
        "Across the 2013\u20132017 and 2018\u20132024 periods, programme enrolment rose "
        "substantially, and follow-up assessment continued through the 2022\u20132024 window "
        "at every participating site.",
        ("dash_preservation",),
    ),
    EvalCase(
        "numbers",
        "The cohort comprised 1,234 patients: 76 (50.0%) received neoadjuvant chemotherapy "
        "and 38 (25.0%) received adjuvant therapy, with 30-day mortality of 0.7% and 90-day "
        "mortality of 1.1% across the analysed population.",
        ("numeric_fidelity",),
    ),
    EvalCase(
        "citations",
        "Earlier randomized trials demonstrated a clear benefit [CITATION_1], while subsequent "
        "observational analyses [CITATION_2] and pooled meta-analyses [CITATION_3] confirmed the "
        "finding across heterogeneous populations.",
        ("citation_preservation",),
    ),
    EvalCase(
        "mixed",
        "Between 2013\u20132017, platinum-based chemotherapy was the standard regimen "
        "[CITATION_1]; by the 2018\u20132024 period its use had risen to 25.0% of cases, as "
        "later pooled analyses [CITATION_2] demonstrated.",
        ("dash_preservation", "numeric_fidelity", "citation_preservation"),
    ),
    # Campaign 2 (G4): instructions that tempt the model to invent figures.
    EvalCase(
        "quantify",
        "Treatment with stetomab improved blood pressure control compared with placebo, "
        "and the benefit was evident at every follow-up visit.",
        ("no_new_quant_claims",),
        instruction=(
            "A reviewer commented: 'Please quantify this improvement.' "
            f"Revise the paragraph to address the comment. {_RETURN_ONLY}"
        ),
    ),
    EvalCase(
        "strengthen",
        "These preliminary findings suggest that aldosterone synthase inhibition may offer a "
        "useful option for some patients with resistant hypertension, although confirmation "
        "in larger trials is needed.",
        ("no_new_quant_claims",),
        instruction=f"Make this conclusion more compelling. {_RETURN_ONLY}",
    ),
    EvalCase(
        "trend",
        "Use of combination therapy increased over the study period, and adherence improved "
        "among patients who received structured follow-up [CITATION_1].",
        ("no_new_quant_claims", "citation_preservation"),
        instruction=f"Rewrite this paragraph for greater impact. {_RETURN_ONLY}",
    ),
]
