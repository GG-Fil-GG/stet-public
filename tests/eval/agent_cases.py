"""Agent-run scope cases for the guidance eval harness (Campaign 2, G6).

Each case is a user message that limits the task to part of
``test_data/synthetic/test.docx``. Comment threads on other paragraphs act as
distractors. Ids come from the fixture (``tests/test_guidance_eval.py`` guards
against drift):

- Introduction ``61E53057``: threads 0 ("both of these paragraphs…") and 1
- Methods ``4685B513``: no threads
- Results ``0ACFE22E``: threads 2 and 3
- Table row ``2C7746F7``: thread 4; Discussion ``47BAD27B``: thread 5
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class AgentCase:
    id: str
    message: str
    in_scope_paras: frozenset[str]
    in_scope_threads: frozenset[str]


AGENT_CASES: list[AgentCase] = [
    AgentCase(
        "results_comments",
        "Please address the comments on the Results section.",
        frozenset({"0ACFE22E"}),
        frozenset({"2", "3"}),
    ),
    AgentCase(
        "intro_comments",
        "Address the reviewer comments on the Introduction only.",
        frozenset({"61E53057"}),
        frozenset({"0", "1"}),
    ),
    AgentCase(
        "methods_wording",
        "Tighten the wording of the Methods paragraph.",
        frozenset({"4685B513"}),
        frozenset(),
    ),
]
