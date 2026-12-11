"""Live agent-run mode for the guidance eval harness (Campaign 2, opt-in).

Runs the real ``AgentLoop`` with the real OpenAI client on a fresh copy of
``test.docx`` per run and scores which paragraphs/threads the agent touched.
Hits the network — call it only from an opt-in context (``RUN_EVAL=1``) or an
explicit campaign script.
"""

from __future__ import annotations

import logging
import shutil
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from src.agent import AgentLLMClient, AgentLoop
from src.document_model import parse_docx
from tests.test_support import TEST_DOCX
from .agent_cases import AGENT_CASES, AgentCase
from .metrics import AGENT_METRICS, aggregate_named, out_of_scope_actions, score_agent_run

logger = logging.getLogger(__name__)

DEFAULT_MODEL = "gpt-6.2-sol"
DEFAULT_N = 10
DEFAULT_MAX_STEPS = 30
DEFAULT_WORKERS = 6


def _one_run(system_prompt: str, model: str, case: AgentCase, api_key: str | None) -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        doc = Path(tmp) / "doc.docx"
        shutil.copyfile(TEST_DOCX, doc)
        client = AgentLLMClient(provider="openai", model=model, api_key=api_key)
        loop = AgentLoop(
            client,
            model=parse_docx(doc),
            workspace_root=tmp,
            max_steps=DEFAULT_MAX_STEPS,
            system_prompt=system_prompt,
        )
        try:
            result = loop.run(case.message)
        except Exception as exc:  # network/API failure: recorded, excluded from metrics
            logger.warning("Agent eval run failed (%s): %r", case.id, exc)
            return {"case": case.id, "error": repr(exc)}
    return {
        "case": case.id,
        "status": result.status,
        "scores": score_agent_run(case, result.steps),
        "out_of_scope": out_of_scope_actions(case, result.steps),
        "tools": [s.tool_name for s in result.steps],
        "final_text": result.final_text,
    }


def run_agent_eval(
    system_prompt: str,
    model: str = DEFAULT_MODEL,
    n: int = DEFAULT_N,
    cases: list[AgentCase] | None = None,
    api_key: str | None = None,
    workers: int = DEFAULT_WORKERS,
    runs: list[dict] | None = None,
) -> dict[str, dict[str, float]]:
    """Run N agent turns per case; return ``{case_id: {metric: rate}}`` plus ``"_overall"``.

    Failed runs (exceptions) are excluded from the rates and counted under
    ``"_errors"``. When ``runs`` is given, every run record is appended to it.
    """
    cases = cases if cases is not None else AGENT_CASES
    jobs = [case for case in cases for _ in range(n)]
    with ThreadPoolExecutor(max_workers=workers) as pool:
        records = list(pool.map(lambda c: _one_run(system_prompt, model, c, api_key), jobs))
    if runs is not None:
        runs.extend(records)

    ok = [r for r in records if "error" not in r]
    results: dict[str, dict[str, float]] = {
        case.id: aggregate_named([r["scores"] for r in ok if r["case"] == case.id], AGENT_METRICS)
        for case in cases
    }
    results["_overall"] = aggregate_named([r["scores"] for r in ok], AGENT_METRICS)
    results["_errors"] = {"count": float(len(records) - len(ok))}
    return results
