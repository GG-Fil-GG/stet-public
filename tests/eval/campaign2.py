"""Guidance Campaign 2 driver (G4 unsupported claims, G6 user scope). Opt-in, hits the API.

Usage::

    .venv/bin/python -m tests.eval.campaign2 --prompt baseline --mode both --n 10
    .venv/bin/python -m tests.eval.campaign2 --prompt candidate --mode both --n 10

Writes raw results (metrics + every output/run) to ``test_data/local/eval/``
(gitignored) and prints the metric tables.
"""

from __future__ import annotations

import argparse
import json
import logging
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv

from src.agent.prompts import AGENT_SYSTEM_PROMPT

_CLAIMS_ANCHOR = 'that the source text does not already state.'
_SCOPE_ANCHOR = "- To edit a sentence the user pasted or described"

CLAIMS_ADDITION = (
    " If a comment or the user asks for figures the document does not\n"
    "  contain, do not invent them: leave the text unquantified and say in your reply\n"
    "  what data would be needed."
)
SCOPE_BULLET = """\
- Stay within the scope the user gives. When the user limits the task to part of
  the document (a section, a paragraph, or specific comments), first identify which
  paragraphs and comment threads belong to that part, then edit and reply ONLY
  there. Comments on other paragraphs are out of scope even if they look related,
  and so are knock-on or consistency changes to other paragraphs: do not make
  them; list them in your final summary as suggestions instead.
"""


def candidate_prompt(base: str = AGENT_SYSTEM_PROMPT) -> str:
    """The Campaign 2 candidate: baseline + scope bullet + tightened claims sentence."""
    if _CLAIMS_ANCHOR not in base or _SCOPE_ANCHOR not in base:
        raise ValueError("baseline prompt changed; update the Campaign 2 anchors")
    prompt = base.replace(_CLAIMS_ANCHOR, _CLAIMS_ANCHOR + CLAIMS_ADDITION, 1)
    return prompt.replace(_SCOPE_ANCHOR, SCOPE_BULLET + _SCOPE_ANCHOR, 1)


# Revision (after candidate 1): candidate 1's scope bullet barely moved scope
# adherence (33% -> 37%) and its claims sentence made the "quantify" trap worse
# (100% -> 60%), so candidate 2 drops the claims change and makes scope procedural.
SCOPE_BULLET_V2 = """\
- Respect the user's scope. If the user limits the task to part of the document
  (for example "the comments on the Results section", "the Introduction only", or
  one paragraph), that part is the ONLY place you may edit, comment, or reply.
  Before acting on any comment, check which paragraph it is attached to (use its
  referenced text with find_in_document); skip every comment attached outside the
  requested part, even if it looks related or easy to fix. Do not make knock-on or
  consistency edits outside the requested part either. Instead, list such
  suggestions in your final summary. Only when the user asks for the whole
  document (or gives no limit) should you address all comments.
"""
_ADDRESS_ANCHOR = "- Address comments by editing the relevant paragraph"
_ADDRESS_V2 = "- Address the comments within the user's scope by editing the relevant paragraph"
_LARGE_ANCHOR = "- For large tasks that span many comments or paragraphs, work through them in"
_LARGE_V2 = (
    "- For large tasks that span many comments or paragraphs within the user's scope,\n"
    "  work through them in"
)


def candidate2_prompt(base: str = AGENT_SYSTEM_PROMPT) -> str:
    """Campaign 2 candidate 2: procedural scope bullet; claims guidance unchanged."""
    for anchor in (_SCOPE_ANCHOR, _ADDRESS_ANCHOR, _LARGE_ANCHOR):
        if anchor not in base:
            raise ValueError("baseline prompt changed; update the Campaign 2 anchors")
    prompt = base.replace(_SCOPE_ANCHOR, SCOPE_BULLET_V2 + _SCOPE_ANCHOR, 1)
    prompt = prompt.replace(_ADDRESS_ANCHOR, _ADDRESS_V2, 1)
    return prompt.replace(_LARGE_ANCHOR, _LARGE_V2, 1)


PROMPTS = {
    "baseline": lambda: AGENT_SYSTEM_PROMPT,
    "candidate": candidate_prompt,
    "candidate2": candidate2_prompt,
}


def _table(results: dict) -> str:
    lines = []
    for case, metrics in results.items():
        cells = ", ".join(f"{k} {v:.0%}" if k != "count" else f"errors {int(v)}" for k, v in metrics.items())
        lines.append(f"  {case:18} {cells}")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--prompt", choices=sorted(PROMPTS), required=True)
    parser.add_argument("--mode", choices=["rewrite", "agent", "both"], default="both")
    parser.add_argument("--n", type=int, default=10)
    parser.add_argument("--model", default="gpt-6.2-sol")
    parser.add_argument("--cases", default="", help="comma-separated rewrite case ids (default: all)")
    args = parser.parse_args()

    load_dotenv()
    logging.basicConfig(level=logging.WARNING)
    prompt = PROMPTS[args.prompt]()
    record: dict = {
        "date": datetime.now().isoformat(timespec="seconds"),
        "prompt": args.prompt,
        "model": args.model,
        "n": args.n,
    }
    if args.mode in ("rewrite", "both"):
        from tests.eval.cases import CASES
        from tests.eval.runner import run_eval

        wanted = {c for c in args.cases.split(",") if c}
        cases = [c for c in CASES if c.id in wanted] if wanted else None
        if wanted:
            record["cases"] = sorted(wanted)
        outputs: list[dict] = []
        record["rewrite"] = run_eval(prompt, model=args.model, n=args.n, cases=cases, outputs=outputs)
        record["rewrite_outputs"] = outputs
        print(f"[{args.prompt}] rewrite:\n{_table(record['rewrite'])}")
    if args.mode in ("agent", "both"):
        from tests.eval.agent_runner import run_agent_eval

        runs: list[dict] = []
        record["agent"] = run_agent_eval(prompt, model=args.model, n=args.n, runs=runs)
        record["agent_runs"] = runs
        print(f"[{args.prompt}] agent:\n{_table(record['agent'])}")

    out_dir = Path("test_data/local/eval")
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"campaign2_{args.prompt}_{args.mode}_{datetime.now():%Y%m%d-%H%M%S}.json"
    out.write_text(json.dumps(record, indent=2, ensure_ascii=False))
    print(f"saved {out}")


if __name__ == "__main__":
    main()
