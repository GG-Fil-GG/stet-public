"""Page view: an exact-pages PDF from LibreOffice, on demand (Stage 3 M3).

Uses LibreOffice only when it is already installed; it is never bundled. The
conversion runs with Stet's own LibreOffice profile so the user's LibreOffice
settings are never touched, one conversion at a time, with a timeout.
"""
from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import uuid
from pathlib import Path

logger = logging.getLogger(__name__)

TIMEOUT_SECONDS = 120
KEEP_PDFS = 5
_PDF_FILTER = 'pdf:writer_pdf_Export:{"ExportNotesInMargin":{"type":"boolean","value":"true"}}'

_CANDIDATES = (
    "/Applications/LibreOffice.app/Contents/MacOS/soffice",
    r"C:\Program Files\LibreOffice\program\soffice.exe",
)

_lock = threading.Lock()
_found: list[str | None] = []


class PageViewError(Exception):
    """A page view could not be made; ``status`` is the HTTP status to report."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def find_soffice(candidates: tuple[str, ...] = _CANDIDATES) -> str | None:
    """Path to LibreOffice's ``soffice``, or None when it is not installed."""
    for path in candidates:
        if Path(path).is_file():
            return path
    return shutil.which("soffice")


def soffice_path() -> str | None:
    """``find_soffice()``, looked up once per app start."""
    if not _found:
        _found.append(find_soffice())
        logger.info("LibreOffice for page view: %s", _found[0] or "not found")
    return _found[0]


def output_dir() -> Path:
    """Folder that holds page-view PDFs (in the user's temporary folder)."""
    return Path(tempfile.gettempdir()) / "stet-page-view"


def _profile_url() -> str:
    return (Path(tempfile.gettempdir()) / "stet-libreoffice-profile").as_uri()


def make_pdf(docx_bytes: bytes, soffice: str | None = None) -> Path:
    """Convert a ``.docx`` to a PDF with tracked changes and comments in the margin.

    Raises :class:`PageViewError`: 404 when LibreOffice is not installed, 409
    while another conversion runs, 504 on timeout, 500 when it fails.
    """
    soffice = soffice or soffice_path()
    if not soffice:
        raise PageViewError(
            404,
            "LibreOffice is not installed. Install it from libreoffice.org to use the page view.",
        )
    if not _lock.acquire(blocking=False):
        raise PageViewError(409, "A page view is already being made. Please wait for it to finish.")
    try:
        out = output_dir()
        out.mkdir(parents=True, exist_ok=True)
        name = f"page-view-{uuid.uuid4().hex[:12]}"
        with tempfile.TemporaryDirectory(prefix="stet-page-view-") as work:
            src = Path(work) / f"{name}.docx"
            src.write_bytes(docx_bytes)
            cmd = [
                soffice,
                f"-env:UserInstallation={_profile_url()}",
                "--headless",
                "--convert-to",
                _PDF_FILTER,
                "--outdir",
                work,
                str(src),
            ]
            try:
                subprocess.run(cmd, capture_output=True, timeout=TIMEOUT_SECONDS, check=False)
            except subprocess.TimeoutExpired:
                logger.warning("Page view timed out after %ss", TIMEOUT_SECONDS)
                raise PageViewError(504, "LibreOffice took too long to make the page view.")
            pdf = Path(work) / f"{name}.pdf"
            if not pdf.is_file():
                raise PageViewError(500, "LibreOffice could not make the page view.")
            target = out / pdf.name
            shutil.move(str(pdf), target)
        _prune(out)
        return target
    finally:
        _lock.release()


def _prune(folder: Path) -> None:
    pdfs = sorted(folder.glob("page-view-*.pdf"), key=lambda p: p.stat().st_mtime, reverse=True)
    for old in pdfs[KEEP_PDFS:]:
        old.unlink(missing_ok=True)


def is_page_view_pdf(path: str | Path) -> bool:
    """True when ``path`` is a PDF Stet made in the page-view folder."""
    p = Path(path).resolve()
    return p.suffix == ".pdf" and p.parent == output_dir().resolve() and p.is_file()


def open_in_default_viewer(path: str | Path) -> bool:
    """Open a page-view PDF in the system's PDF viewer; refuses any other file."""
    if not is_page_view_pdf(path):
        logger.warning("Refusing to open a file outside the page-view folder")
        return False
    if sys.platform == "darwin":
        subprocess.Popen(["open", str(path)])
    elif sys.platform.startswith("win"):
        os.startfile(str(path))  # type: ignore[attr-defined]
    else:
        subprocess.Popen(["xdg-open", str(path)])
    return True
