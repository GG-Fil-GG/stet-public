"""Opt-in guidance eval harness (Stage 1, M9g).

A small, repeatable harness for the guidance-campaign methodology: it measures,
over N runs, how well a given system prompt makes the model preserve dashes,
numbers, and citation markers when it rewrites a paragraph. Mechanical metrics
only — no LLM judge.

The live runner (``runner.run_eval``) hits the real OpenAI API and is **opt-in**:
nothing here runs in the default suite. The metric functions (``metrics``) are
pure and are unit-tested offline with canned model outputs.
"""
