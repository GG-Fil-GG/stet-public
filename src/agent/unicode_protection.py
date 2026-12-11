"""Special-Unicode protection for the agent transport seam (Stage 1, Milestone 9a).

Some LLMs corrupt special Unicode characters (``≥`` → garbled bytes) when they
re-type a paragraph. The card UI guards against this in
``src/llm_transport.py`` by swapping those characters for ``__UNICODE_*__``
placeholders before the provider call and restoring them after. The agent edit
path (``edit_paragraph``) had no equivalent, so this module adds the same
protection at the ``AgentLLMClient`` boundary (``src/agent/llm_tools.py``).

The placeholder map is **based on**
``llm_transport.LLMTransportMixin.UNICODE_PROTECTION_MAP`` (34 entries) rather than
refactored into a shared module: extracting it would edit the card-UI baseline,
which is out of scope for Stage 1. As of M9d the agent map is a **superset** of
the card-UI map — it adds punctuation that the pilot saw the model corrupt
(en/em dash, ellipsis, non-breaking hyphen) without touching the legacy card map.
The card-UI entries must stay in sync; the parity test enforces the superset.

Only **string values** are transformed — never tool names, JSON keys, numbers,
or booleans. Placeholders are alphanumeric + underscore, so they survive intact
inside JSON tool-call arguments. Transforms operate on copies: the loop's
persisted ``Message`` history and turn log keep real Unicode; only the payload
sent to the provider carries placeholders.

H11: some models (first seen with a local Qwen model) write a character as a
literal JSON escape (``\\u2265``) inside an already-decoded string. ``restore``
decodes such escapes for characters from U+00A0 upwards.
"""

from __future__ import annotations

import re
from typing import Any

from src.document_model.serializer_common import scrub_control_chars

# Based on llm_transport.LLMTransportMixin.UNICODE_PROTECTION_MAP (no shared
# module by design — see docstring). The card-UI entries below must stay in sync;
# the M9d additions at the end are agent-only (superset, enforced by the parity test).
UNICODE_PROTECTION_MAP: dict[str, str] = {
    "≥": "__UNICODE_GTE__",
    "≤": "__UNICODE_LTE__",
    "±": "__UNICODE_PM__",
    "≠": "__UNICODE_NEQ__",
    "≈": "__UNICODE_APPROX__",
    "°": "__UNICODE_DEG__",
    "×": "__UNICODE_TIMES__",
    "÷": "__UNICODE_DIV__",
    "µ": "__UNICODE_MU__",
    "α": "__UNICODE_ALPHA__",
    "β": "__UNICODE_BETA__",
    "γ": "__UNICODE_GAMMA__",
    "δ": "__UNICODE_DELTA__",
    "Δ": "__UNICODE_DELTA_CAP__",
    "→": "__UNICODE_RARROW__",
    "←": "__UNICODE_LARROW__",
    "↑": "__UNICODE_UARROW__",
    "↓": "__UNICODE_DARROW__",
    "∞": "__UNICODE_INF__",
    "∑": "__UNICODE_SUM__",
    "∏": "__UNICODE_PROD__",
    "√": "__UNICODE_SQRT__",
    "∫": "__UNICODE_INT__",
    "∂": "__UNICODE_PARTIAL__",
    "∈": "__UNICODE_IN__",
    "∉": "__UNICODE_NOTIN__",
    "⊂": "__UNICODE_SUBSET__",
    "⊃": "__UNICODE_SUPERSET__",
    "∪": "__UNICODE_UNION__",
    "∩": "__UNICODE_INTERSECT__",
    "∧": "__UNICODE_AND__",
    "∨": "__UNICODE_OR__",
    "¬": "__UNICODE_NOT__",
    "∀": "__UNICODE_FORALL__",
    "∃": "__UNICODE_EXISTS__",
    # --- M9d additions (agent-only; not in the card-UI map) -----------------
    # Publishing punctuation the M9c pilot saw the model corrupt (en dash
    # U+2013 arrived as the control char U+0013). Protecting them keeps the raw
    # character away from the model entirely.
    "\u2013": "__UNICODE_NDASH__",       # – en dash
    "\u2014": "__UNICODE_MDASH__",       # — em dash
    "\u2026": "__UNICODE_HELLIP__",      # … horizontal ellipsis
    "\u2011": "__UNICODE_NBHYPHEN__",    # ‑ non-breaking hyphen
    # --- M9f additions (agent-only) -----------------------------------------
    # The rest of the dash family. The M9e pilot used a figure dash U+2012 in
    # ranges; unprotected, the model corrupted it to the control char U+0012.
    # Protecting the whole family keeps the raw characters away from the model.
    "\u2010": "__UNICODE_HYPHEN__",      # ‐ hyphen
    "\u2012": "__UNICODE_FIGDASH__",     # ‒ figure dash
    "\u2015": "__UNICODE_HBAR__",        # ― horizontal bar
    "\u2212": "__UNICODE_MINUS__",       # − minus sign
}

# Characters added by the agent path on top of the card-UI baseline.
M9D_AGENT_ADDITIONS = frozenset({"\u2013", "\u2014", "\u2026", "\u2011"})
M9F_AGENT_ADDITIONS = frozenset({"\u2010", "\u2012", "\u2015", "\u2212"})
# All agent-only additions (superset over the card-UI map); enforced by a test.
AGENT_ONLY_ADDITIONS = M9D_AGENT_ADDITIONS | M9F_AGENT_ADDITIONS

# Reverse map for restoration (placeholder → character).
RESTORATION_MAP: dict[str, str] = {v: k for k, v in UNICODE_PROTECTION_MAP.items()}

# A surrogate pair first, so its two halves decode together; otherwise one escape.
_ESCAPE_RE = re.compile(
    r"\\u([dD][89abAB][0-9a-fA-F]{2})\\u([dD][c-fC-F][0-9a-fA-F]{2})|\\u([0-9a-fA-F]{4})"
)
# Below this, escapes are left as written: ASCII and C0/C1 control characters
# (decoding the latter would bypass the M9f control-character guard).
_MIN_DECODED_CODE_POINT = 0xA0


def _decode_escape(match: re.Match[str]) -> str:
    high, low, single = match.groups()
    if high is not None:
        code_point = 0x10000 + ((int(high, 16) - 0xD800) << 10) + (int(low, 16) - 0xDC00)
        return chr(code_point)
    code_point = int(single, 16)
    if code_point < _MIN_DECODED_CODE_POINT or 0xD800 <= code_point <= 0xDFFF:
        return match.group(0)
    return chr(code_point)


def decode_unicode_escapes(text: str) -> str:
    """Replace literal ``\\uXXXX`` escapes with the characters they encode.

    Only characters from U+00A0 upwards are decoded; a surrogate pair decodes to
    one character and a lone surrogate escape is left as written.
    """
    if not text or "\\u" not in text:
        return text
    return _ESCAPE_RE.sub(_decode_escape, text)


def protect(text: str) -> str:
    """Replace special Unicode characters with ``__UNICODE_*__`` placeholders."""
    if not text:
        return text
    result = text
    for char, placeholder in UNICODE_PROTECTION_MAP.items():
        if char in result:
            result = result.replace(char, placeholder)
    return result


def restore(text: str) -> str:
    """Restore special Unicode characters from their placeholders.

    Also runs the M9f boundary guard: any residual C0 control character the model
    emitted (e.g. a dash corrupted to ``U+0013``) is mapped back to its dash or
    replaced with a space, so a stray control char never reaches the DOM.
    Literal ``\\uXXXX`` escapes are decoded first (H11).
    """
    if not text:
        return text
    result = decode_unicode_escapes(text)
    for placeholder, char in RESTORATION_MAP.items():
        if placeholder in result:
            result = result.replace(placeholder, char)
    return scrub_control_chars(result)


def protect_arguments(obj: Any) -> Any:
    """Return a copy of ``obj`` with every string value protected.

    Recurses into dicts (values only — keys are left untouched) and lists.
    Non-string scalars pass through unchanged.
    """
    if isinstance(obj, str):
        return protect(obj)
    if isinstance(obj, dict):
        return {key: protect_arguments(value) for key, value in obj.items()}
    if isinstance(obj, list):
        return [protect_arguments(item) for item in obj]
    return obj


def restore_arguments(obj: Any) -> Any:
    """Return a copy of ``obj`` with every string value restored.

    Inverse of :func:`protect_arguments`.
    """
    if isinstance(obj, str):
        return restore(obj)
    if isinstance(obj, dict):
        return {key: restore_arguments(value) for key, value in obj.items()}
    if isinstance(obj, list):
        return [restore_arguments(item) for item in obj]
    return obj
