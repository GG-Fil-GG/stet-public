"""Live runner for the guidance eval harness (M9g, opt-in).

Sends each case's paragraph through the real OpenAI chat API under a given system
prompt, N times, applying the same ``protect``/``restore`` boundary the agent edit
path uses, and aggregates the mechanical metrics. Hits the network — call it only
from an opt-in context (``RUN_EVAL=1``) or an explicit campaign script.
"""

from __future__ import annotations

import os

from src import llm_config
from src.agent import unicode_protection as up
from .cases import CASES, EvalCase
from .metrics import aggregate, new_quant_claims, score_output

DEFAULT_MODEL = "gpt-6.2-sol"
DEFAULT_N = 10


def _rewrite(client, model: str, system_prompt: str, case: EvalCase) -> str:
    """One rewrite through the protect/restore boundary (mirrors the edit path)."""
    messages = [
        {"role": "system", "content": up.protect(system_prompt)},
        {"role": "user", "content": f"{case.instruction}\n\n{up.protect(case.text)}"},
    ]
    params: dict = {"model": model, "messages": messages}
    if llm_config.supports_temperature("openai", model):
        params["temperature"] = 0.3
    resp = client.chat.completions.create(**params)
    return up.restore(resp.choices[0].message.content or "")


def run_eval(
    system_prompt: str,
    model: str = DEFAULT_MODEL,
    n: int = DEFAULT_N,
    cases: list[EvalCase] | None = None,
    api_key: str | None = None,
    outputs: list[dict] | None = None,
) -> dict[str, dict[str, float]]:
    """Run the harness; return ``{case_id: {metric: preservation_rate}}``.

    Also includes an ``"_overall"`` key averaging every metric across all runs.
    When ``outputs`` is given, every rewrite is appended to it as
    ``{case, output, scores, quant_flags}`` (Campaign 2 spot-check).
    """
    cases = cases if cases is not None else CASES
    from openai import OpenAI

    client = OpenAI(api_key=api_key or os.getenv("OPENAI_API_KEY"), timeout=120, max_retries=3)

    results: dict[str, dict[str, float]] = {}
    all_scores: list[dict[str, bool]] = []
    for case in cases:
        scores = []
        for _ in range(n):
            text = _rewrite(client, model, system_prompt, case)
            score = score_output(case.text, text)
            scores.append(score)
            if outputs is not None:
                outputs.append({
                    "case": case.id,
                    "output": text,
                    "scores": score,
                    "quant_flags": new_quant_claims(case.text, text),
                })
        results[case.id] = aggregate(scores)
        all_scores.extend(scores)
    results["_overall"] = aggregate(all_scores)
    return results
