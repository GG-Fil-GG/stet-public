"""Build-time settings bundled into the packaged desktop app (Hardening H13).

``Stet.spec`` writes ``build_info.json`` into the bundle; the packaged app reads
it at start-up. Today it holds only the optional expiry date for tester builds
(``STET_EXPIRES`` at build time); no date means the build never expires.
"""

from __future__ import annotations

import json
import logging
from datetime import date
from pathlib import Path

logger = logging.getLogger(__name__)

BUILD_INFO_FILENAME = "build_info.json"
EXPIRES_ENV_VAR = "STET_EXPIRES"


def write_build_info(directory: Path | str, expires_on: str | None) -> Path:
    """Write ``build_info.json`` to ``directory``; ``expires_on`` is ``YYYY-MM-DD`` or empty/None for no expiry.

    Raises ``ValueError`` for a date that is not ``YYYY-MM-DD``.
    """
    value = (expires_on or "").strip() or None
    if value is not None:
        try:
            value = date.fromisoformat(value).isoformat()
        except ValueError:
            raise ValueError(f"{EXPIRES_ENV_VAR} must be a date like 2027-03-31 (got {expires_on!r})") from None
    path = Path(directory) / BUILD_INFO_FILENAME
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"expires_on": value}), encoding="utf-8")
    return path


def read_expiry(bundle_dir: Path | str) -> date | None:
    """The expiry date bundled in ``bundle_dir``, or ``None`` (missing or unreadable file means no expiry)."""
    path = Path(bundle_dir) / BUILD_INFO_FILENAME
    if not path.is_file():
        return None
    try:
        value = json.loads(path.read_text(encoding="utf-8")).get("expires_on")
        return date.fromisoformat(value) if value else None
    except (OSError, ValueError, TypeError, AttributeError) as exc:
        logger.warning("Ignoring unreadable %s (%s); no expiry", path, exc)
        return None


def is_expired(bundle_dir: Path | str, today: date) -> bool:
    """True only when an expiry date is bundled and ``today`` is after it."""
    expires_on = read_expiry(bundle_dir)
    return expires_on is not None and today > expires_on
