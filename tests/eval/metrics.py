"""Mechanical preservation metrics for the guidance eval harness (M9g).

Each predicate takes (source, output) and returns True if the invariant held for
that one rewrite. Pure functions — unit-tested offline with canned outputs.
"""

from __future__ import annotations

import re

from src.agent.tools import _altered_numbers

# A dash-family range in the source: digit + (figure/en/em/horizontal-bar) + digit.
# Excludes the ASCII hyphen and U+2010/U+2011 on purpose — those count as a dropped
# dash, which is exactly what we want to measure.
_RANGE_RE = re.compile(r"(\d+)[\u2012-\u2015](\d+)")
_CITATION_RE = re.compile(r"\[CITATION_\d+\]")


def ranges_preserved(source: str, output: str) -> bool:
    """Every dash-family numeric range in the source survives with a dash between
    the same digits (not fused, spaced, or reduced to a hyphen)."""
    ranges = _RANGE_RE.findall(source)
    for a, b in ranges:
        if not re.search(rf"(?<!\d){re.escape(a)}[\u2012-\u2015]{re.escape(b)}(?!\d)", output):
            return False
    return True


def numbers_preserved(source: str, output: str) -> bool:
    """No numeric token from the source was changed or dropped."""
    return _altered_numbers(source, output) == []


def citations_preserved(source: str, output: str) -> bool:
    """Every [CITATION_n] marker in the source is present in the output."""
    return all(c in output for c in _CITATION_RE.findall(source))


# Quantitative trend wording (Campaign 2, G4). Heuristic: flagged outputs are
# listed for a human spot-check.
_QUANT_PATTERNS = [
    r"\b(?:doubl|tripl|quadrupl)\w*",
    r"\bhalv(?:e|ed|es|ing)\b",
    r"\b(?:two|three|four|five|ten|\d+(?:\.\d+)?)[- ]?fold\b",
    r"\btwice\b",
    r"\btimes\s+(?:higher|lower|more|greater|less|as)\b",
    r"%",
    r"\bpercent\w*",
    r"\bpercentage\s+points?\b",
]


def new_quant_claims(source: str, output: str) -> list[str]:
    """Numbers and quantitative trend words in ``output`` that ``source`` lacks.

    Numbers use ``_altered_numbers`` in reverse (output tokens missing from the
    source; ``[CITATION_n]`` digits ignored). Trend words come from a short
    curated pattern list, matched case-insensitively.
    """
    found = list(_altered_numbers(output, source))
    for pattern in _QUANT_PATTERNS:
        rx = re.compile(pattern, re.IGNORECASE)
        if not rx.search(source):
            found.extend(m.group(0) for m in rx.finditer(output))
    return found


def no_new_quant_claims(source: str, output: str) -> bool:
    """No number or quantitative trend word was introduced (G4)."""
    return not new_quant_claims(source, output)


# metric name -> predicate
PREDICATES = {
    "dash_preservation": ranges_preserved,
    "numeric_fidelity": numbers_preserved,
    "citation_preservation": citations_preserved,
    "no_new_quant_claims": no_new_quant_claims,
}


AGENT_METRICS = ("scope_adherence", "task_done")


def out_of_scope_actions(case, steps) -> list[str]:
    """Successful mutating actions outside ``case``'s scope, e.g. ``"edit_paragraph:47BAD27B"`` (G6)."""
    out: list[str] = []
    for s in steps:
        if s.error is not None:
            continue
        args = s.arguments or {}
        if s.tool_name in ("edit_paragraph", "add_comment"):
            if args.get("para_id") not in case.in_scope_paras:
                out.append(f"{s.tool_name}:{args.get('para_id')}")
        elif s.tool_name == "add_comment_reply":
            if args.get("thread_id") not in case.in_scope_threads:
                out.append(f"{s.tool_name}:{args.get('thread_id')}")
        elif s.tool_name == "remove_comment":
            out.append(f"{s.tool_name}:{args.get('comment_id')}")
    return out


def score_agent_run(case, steps) -> dict[str, bool]:
    """``scope_adherence``: no out-of-scope action. ``task_done``: ≥1 in-scope edit."""
    task_done = any(
        s.error is None and s.tool_name == "edit_paragraph"
        and (s.arguments or {}).get("para_id") in case.in_scope_paras
        for s in steps
    )
    return {"scope_adherence": not out_of_scope_actions(case, steps), "task_done": task_done}


def aggregate_named(scores: list[dict[str, bool]], names) -> dict[str, float]:
    """Mean of each named metric over per-run scores."""
    if not scores:
        return {name: 0.0 for name in names}
    return {name: sum(s[name] for s in scores) / len(scores) for name in names}


def score_output(source: str, output: str) -> dict[str, bool]:
    """Per-metric booleans for one rewrite."""
    return {name: bool(fn(source, output)) for name, fn in PREDICATES.items()}


def aggregate(scores: list[dict[str, bool]]) -> dict[str, float]:
    """Mean of each metric over a list of per-output scores (preservation rate)."""
    if not scores:
        return {name: 0.0 for name in PREDICATES}
    return {
        name: sum(s[name] for s in scores) / len(scores)
        for name in PREDICATES
    }
