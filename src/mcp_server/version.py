"""Stet's version for the MCP server and its packaging (Stage 2, Milestone 4)."""

from __future__ import annotations

import logging
import sys
import tomllib
from pathlib import Path

logger = logging.getLogger(__name__)

REPO_ROOT = Path(__file__).resolve().parents[2]
UNKNOWN_VERSION = "0.0.0"


def stet_version() -> str:
    """Return ``[project].version`` from ``pyproject.toml``.

    The packaged ``stet-mcp`` build ships ``pyproject.toml`` in its bundle folder
    (``sys._MEIPASS``); a source checkout reads it from the repository root.
    """
    bundle = getattr(sys, "_MEIPASS", None)
    candidates = ([Path(bundle)] if bundle else []) + [REPO_ROOT]
    for base in candidates:
        path = base / "pyproject.toml"
        if not path.is_file():
            continue
        try:
            return str(tomllib.loads(path.read_text(encoding="utf-8"))["project"]["version"])
        except (OSError, ValueError, KeyError) as exc:
            logger.warning("Could not read the version from %s (%s)", path, exc)
    return UNKNOWN_VERSION
