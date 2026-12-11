"""Agent tool handlers (Stage 1, Milestone 1).

Each function wraps existing document/file code behind a typed, JSON-serializable
interface so the agent loop can call it. Tools split into two families:

- **Filesystem-bound** tools take a ``workspace_root`` and/or a ``path``.
- **Document-bound** tools take an already-loaded ``DocumentModel`` (the open
  document). Resolving a path to an open model, and tracking which document is
  active, is the workspace session's job (Milestone 4); these handlers receive
  the resolved model directly so they stay pure-Python testable.

Success returns are plain JSON-serializable dicts. Failures raise
:class:`~src.agent.errors.ToolError`.

Milestone 2 update: ``export_document`` and ``create_document`` are now
**guarded** — both require a ``workspace_root`` and enforce path containment,
and both refuse to overwrite an existing file unless ``overwrite=True``. The
caller (UI in M5, agent loop in M3) is responsible for confirming and
re-invoking with ``overwrite=True``.
"""

from __future__ import annotations

import html
import re
import shutil
import tempfile
from pathlib import Path
from typing import Any, Optional

from src.document_model import (
    DocumentEdit,
    DocumentModel,
    DocumentSerializer,
    Table,
    parse_docx,
)
from src.document_model.comments import parse_comment_markup
from src.document_model.plain_text_edits import apply_revision_from_plain_text
from src.document_model.serializer import _read_source_document_xml
from src.document_model.serializer_common import TEXT_BOX_MARKER_RE, element_end, is_text_box_marker
from src.document_model.structure import (
    HIGHLIGHT_COLORS,
    StructureError,
    apply_structure_change,
    citation_placeholders,
    delete_paragraph_xml,
    format_text_xml,
    insert_paragraph_xml,
    merge_paragraphs_xml,
    move_paragraph_xml,
    set_paragraph_style_xml,
    split_paragraph_xml,
)
from src.document_model.table_grid import table_cell_ref, tables_of
from src.document_model.table_layout import kept_rows
from src.document_model.table_structure import find_table, resolve_row_xml
from src.document_model.tracked_changes import PARAGRAPH_MARK_REASON, list_tracked_changes
from src.document_model.utils import is_valid_para_id
from .errors import ToolError

# Default author for agent-authored edits and replies. The author is overridable
# per call (the app already supports author-name editing on export); "Stet" is the
# default identity. A configurable default can be added later via .stet/config.json.
DEFAULT_AUTHOR = "Stet"

# Bundled minimal blank template used by create_document.
ASSETS_DIR = Path(__file__).resolve().parents[2] / "assets"
TEMPLATE_PATH = ASSETS_DIR / "template.docx"

# Files/directories the workspace scan never treats as user content.
RESERVED_DIR = ".stet"

# read_file dispatch by extension.
_PDF_EXTS = {".pdf"}
_SPREADSHEET_EXTS = {".xlsx", ".xls", ".csv"}
_DOCX_EXTS = {".docx"}
_RTF_EXTS = {".rtf"}
_PPTX_EXTS = {".pptx"}
_TEXT_EXTS = {".txt", ".md"}

# Plain-text read guards (M8). RTF/PPTX cap inside their own parsers.
_TEXT_ENCODINGS = ("utf-8", "latin-1", "cp1252")
_TEXT_MAX_CHARS = 200_000
_TEXT_TRUNCATION_MARKER = "\n\n[... truncated]"

_WS_RE = re.compile(r"\s+")

# Numeric ranges written with an en dash in the source (e.g. "2013–2017", "30–90").
# The model sometimes drops the protected en-dash token when it rewrites a
# sentence, leaving "2013 2017" or "2013-2017" (M9e finding #2). We restore the
# en dash only for digit–digit pairs that were an en-dash range in the original,
# so prose is never touched.
_NUMERIC_RANGE_RE = re.compile(r"(\d+)\u2013(\d+)")
# A short run (0-4 chars) of the junk a model substitutes for a dropped en dash:
# whitespace (space/newline/tab), hyphen/dash-like characters (hyphen-minus,
# non-breaking hyphen, figure dash, en/em dash, horizontal bar, minus sign), and
# C0 control characters (the model sometimes emits a low-byte control char such
# as U+0012 for a dash, which the XML sanitizer would otherwise strip and fuse
# the digits). Zero-length covers the fully fused case ("2022–2024" -> "20222024");
# bounded at 4 (plus digit-group lookarounds) so a repair can never join numbers
# across a sentence or merge into a longer number.
_RANGE_SEP = r"[\s\x00-\x1f\u2010-\u2015\u2212\-]{0,4}"


def _normalize_ws(text: str) -> str:
    """Lowercase and collapse runs of whitespace — for tolerant text matching."""
    return _WS_RE.sub(" ", text).strip().lower()


def _restore_numeric_range_dashes(original_text: str, new_text: str) -> tuple[str, list[str]]:
    """Restore en dashes the model dropped from numeric ranges (M9e).

    Bounded strictly to digit–digit pairs that appeared as an en-dash range in
    ``original_text``: if the revision rendered such a pair with any short run of
    whitespace and/or hyphen/dash-like separators in place of the en dash (e.g.
    ``a b``, ``a-b``, ``a - b``, ``a‑b``, or even ``a\nb``), the en dash is put
    back. Digit-group boundaries are enforced so partial numbers are never
    touched, and prose / pairs that were not en-dash ranges are left untouched.

    Returns the (possibly) repaired text and the list of restored ranges.
    """
    ranges = set(_NUMERIC_RANGE_RE.findall(original_text))
    if not ranges:
        return new_text, []
    repaired = new_text
    restored: list[str] = []
    for a, b in ranges:
        good = f"{a}\u2013{b}"
        pattern = re.compile(rf"(?<!\d){re.escape(a)}{_RANGE_SEP}{re.escape(b)}(?!\d)")
        # Record a repair only when a non-canonical separator was actually
        # present (an already-correct ``a–b`` is normalized but not reported).
        if any(m.group(0) != good for m in pattern.finditer(repaired)):
            restored.append(good)
        repaired = pattern.sub(good, repaired)
    return repaired, restored


# A numeric token: a run of digits with optional internal . or , (1,234 / 0.7 / 2024).
_NUMERIC_TOKEN_RE = re.compile(r"\d+(?:[.,]\d+)*")
# Citation placeholders and text-box markers carry their own digits; they are
# tracked by ``removed_citations`` / ``removed_text_boxes``, not as numbers (H3, H17).
_CITATION_PLACEHOLDER_RE = re.compile(r"\[(?:CITATION|TEXT_BOX)_\d+\]")


def _altered_numbers(original_text: str, new_text: str) -> list[str]:
    """Numeric tokens present in ``original_text`` but changed/dropped in ``new_text``.

    Visibility only (M9g): surfaces the "garbled a digit" risk (e.g. 2024→1024)
    like ``removed_citations`` surfaces dropped citations. Bounded by digit/decimal
    lookarounds so a token is "present" only when it survives as a whole number —
    a fused or altered number (``20242025``, ``1024``) counts as altered, while a
    legitimate rephrase that keeps the number verbatim does not. Returns the
    altered tokens in first-seen order (deduplicated).
    """
    original_text = _CITATION_PLACEHOLDER_RE.sub(" ", original_text)
    new_text = _CITATION_PLACEHOLDER_RE.sub(" ", new_text)
    altered: list[str] = []
    seen: set[str] = set()
    for match in _NUMERIC_TOKEN_RE.finditer(original_text):
        tok = match.group(0)
        if tok in seen:
            continue
        seen.add(tok)
        # Present as a whole number: not glued to another digit, and not extended
        # by a decimal/thousands group. A trailing grammatical "." or "," (not
        # followed by a digit) is fine, so "1,234," still counts as present.
        if not re.search(rf"(?<![\d.,]){re.escape(tok)}(?!\d)(?![.,]\d)", new_text):
            altered.append(tok)
    return altered


# --------------------------------------------------------------------------- #
# Write guards (shared by export_document / create_document)
# --------------------------------------------------------------------------- #

def resolve_in_workspace(workspace_root: Path | str, path: Path | str) -> Path:
    """Resolve ``path`` against ``workspace_root`` and enforce containment.

    Relative paths resolve against the workspace root; absolute paths are used
    as-is. Either way the result must lie inside the workspace root. This is the
    shared read-side resolver (the agent loop uses it for ``path_args`` tools and
    ``folder.resolve_path`` delegates to it).

    Raises:
        ToolError("outside_workspace"): the resolved path escapes the workspace.
    """
    root = Path(workspace_root).resolve()
    target = Path(path)
    if not target.is_absolute():
        target = root / target
    target = target.resolve()

    try:
        target.relative_to(root)
    except ValueError as exc:
        raise ToolError(
            "outside_workspace",
            f"Path is outside the workspace: {target}",
        ) from exc
    return target


def _guard_write_target(
    path: Path | str,
    workspace_root: Path | str,
    overwrite: bool,
) -> Path:
    """Resolve a write target and enforce containment + overwrite policy.

    - Relative ``path`` is resolved against ``workspace_root``; absolute paths
      are used as-is. Either way the result must lie inside ``workspace_root``.
    - If the target exists and ``overwrite`` is False, refuse.

    Raises:
        ToolError("outside_workspace"): target escapes the workspace.
        ToolError("overwrite_requires_confirmation"): target exists, no overwrite.
    """
    target = resolve_in_workspace(workspace_root, path)

    if target.exists() and not overwrite:
        raise ToolError(
            "overwrite_requires_confirmation",
            f"{target} already exists. Re-invoke with overwrite=True to replace it.",
        )

    return target


# --------------------------------------------------------------------------- #
# Filesystem-bound tools
# --------------------------------------------------------------------------- #

def list_workspace_files(workspace_root: Path | str) -> dict[str, Any]:
    """List user files in the workspace folder (excludes the .stet/ namespace).

    Returns a dict: ``{"files": [{"name", "path", "type", "size_bytes"}], "count"}``
    where ``path`` is workspace-relative (POSIX). Recurses into subfolders.
    """
    root = Path(workspace_root)
    if not root.is_dir():
        raise ToolError("not_found", f"Workspace folder not found: {root}")

    files: list[dict[str, Any]] = []
    for entry in sorted(root.rglob("*")):
        if not entry.is_file():
            continue
        rel = entry.relative_to(root)
        if RESERVED_DIR in rel.parts:
            continue
        suffix = entry.suffix.lower().lstrip(".")
        files.append({
            "name": entry.name,
            "path": rel.as_posix(),
            "type": suffix or "unknown",
            "size_bytes": entry.stat().st_size,
        })

    return {"files": files, "count": len(files)}


def read_document(path: Path | str) -> dict[str, Any]:
    """Parse a docx and return a summary (no content body).

    Returns ``{"path", "paragraph_count", "comment_count", "thread_count",
    "revision_count", "title", "author", "tracked_change_count",
    "tracked_change_authors"}``. The last two describe the tracked changes the
    file already carries (H5).
    """
    docx_path = Path(path)
    if not docx_path.is_file():
        raise ToolError("not_found", f"Document not found: {docx_path}")
    try:
        model = parse_docx(docx_path)
    except Exception as exc:  # noqa: BLE001 - surface parse failures as ToolError
        raise ToolError("parse_failed", f"Could not parse document: {exc}") from exc

    props = model.properties
    existing = list_tracked_changes(_read_source_document_xml(docx_path))
    return {
        "path": str(docx_path),
        "paragraph_count": model.paragraph_count,
        "comment_count": model.comment_count,
        "thread_count": model.thread_count,
        "revision_count": model.revision_count,
        "title": props.title,
        "author": props.author,
        "tracked_change_count": len(existing),
        "tracked_change_authors": sorted({c["author"] for c in existing if c["author"]}),
    }


def _read_text_file(file_path: Path) -> str:
    """Read a plain-text file with an encoding fallback + truncation guard."""
    raw = file_path.read_bytes()
    text = None
    for encoding in _TEXT_ENCODINGS:
        try:
            text = raw.decode(encoding)
            break
        except Exception:  # noqa: BLE001 - try the next encoding
            continue
    if text is None:
        text = raw.decode("utf-8", errors="replace")
    if len(text) > _TEXT_MAX_CHARS:
        text = text[:_TEXT_MAX_CHARS] + _TEXT_TRUNCATION_MARKER
    return text


def read_file(path: Path | str) -> dict[str, Any]:
    """Read a reference file and return its extracted text.

    Dispatches by extension to the ``file_parsers`` (PDF, XLSX/XLS/CSV, DOCX,
    RTF, PPTX) or an inline plain-text reader (TXT/MD). Returns
    ``{"path", "file_type", "content", "meta"}``.
    """
    file_path = Path(path)
    if not file_path.is_file():
        raise ToolError("not_found", f"File not found: {file_path}")

    suffix = file_path.suffix.lower()
    file_type = suffix.lstrip(".") or "unknown"

    if suffix in _PDF_EXTS:
        from src.file_parsers import PDFParser
        parser = PDFParser()
        result = parser.parse(str(file_path))
        return {
            "path": str(file_path),
            "file_type": file_type,
            "content": result.to_markdown(),
            "meta": {"page_count": parser.get_page_count(str(file_path))},
        }

    if suffix in _SPREADSHEET_EXTS:
        from src.file_parsers import SpreadsheetParser
        parser = SpreadsheetParser()
        result = parser.parse(str(file_path))
        if result.error:
            raise ToolError("parse_failed", result.error)
        return {
            "path": str(file_path),
            "file_type": file_type,
            "content": result.to_markdown(),
            "meta": {
                "sheet_count": result.sheet_count,
                "sheet_names": [s.name for s in result.sheets],
            },
        }

    if suffix in _DOCX_EXTS:
        from src.file_parsers import DocxParser
        parser = DocxParser()
        result = parser.parse(str(file_path))
        if result.error:
            raise ToolError("parse_failed", result.error)
        return {
            "path": str(file_path),
            "file_type": file_type,
            "content": result.to_markdown(),
            "meta": {
                "paragraph_count": result.paragraph_count,
                "table_count": result.table_count,
            },
        }

    if suffix in _RTF_EXTS:
        from src.file_parsers import RtfParser
        parser = RtfParser()
        result = parser.parse(str(file_path))
        if result.error:
            raise ToolError("parse_failed", result.error)
        return {
            "path": str(file_path),
            "file_type": file_type,
            "content": result.to_markdown(),
            "meta": {"char_count": len(result.text)},
        }

    if suffix in _PPTX_EXTS:
        from src.file_parsers import PptxParser
        parser = PptxParser()
        result = parser.parse(str(file_path))
        if result.error:
            raise ToolError("parse_failed", result.error)
        return {
            "path": str(file_path),
            "file_type": file_type,
            "content": result.to_markdown(),
            "meta": {
                "slide_count": result.slide_count,
                "total_slides": result.total_slides,
            },
        }

    if suffix in _TEXT_EXTS:
        content = _read_text_file(file_path)
        return {
            "path": str(file_path),
            "file_type": file_type,
            "content": content,
            "meta": {"line_count": content.count("\n") + 1 if content else 0},
        }

    raise ToolError(
        "unsupported_format",
        f"Unsupported file type '{suffix}'. "
        "Supported: pdf, xlsx, xls, csv, docx, rtf, pptx, txt, md.",
    )


def create_document(
    path: Path | str,
    workspace_root: Path | str,
    overwrite: bool = False,
) -> dict[str, Any]:
    """Create a new blank docx from the bundled template (guarded).

    The target must lie inside ``workspace_root`` and must not exist unless
    ``overwrite=True``.
    """
    if not TEMPLATE_PATH.is_file():
        raise ToolError("template_missing", f"Blank template not found: {TEMPLATE_PATH}")
    target = _guard_write_target(path, workspace_root, overwrite)
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(TEMPLATE_PATH, target)
    return {"path": str(target), "created": True}


# --------------------------------------------------------------------------- #
# Document-bound tools
# --------------------------------------------------------------------------- #

def list_comments(model: DocumentModel, comment_filter: str = "open") -> dict[str, Any]:
    """List comment threads, optionally filtered by status.

    ``comment_filter`` is one of ``"all"``, ``"open"``, ``"resolved"``.
    """
    if comment_filter not in ("all", "open", "resolved"):
        raise ToolError(
            "invalid_argument",
            f"comment_filter must be 'all', 'open', or 'resolved' (got '{comment_filter}').",
        )

    layout = _ParagraphLayout(model)
    threads_out: list[dict[str, Any]] = []
    for thread in model.comments.threads.values():
        resolved = thread.is_resolved
        if comment_filter == "open" and resolved:
            continue
        if comment_filter == "resolved" and not resolved:
            continue

        referenced_text = ""
        location: dict[str, Any] = {}
        root_anchor = thread.root.anchor
        if root_anchor:
            para = model.get_paragraph(root_anchor.para_id)
            if para:
                referenced_text, location = _anchor_location(model, layout, root_anchor, para)

        threads_out.append({
            "thread_id": thread.thread_id,
            "root_comment_id": thread.root.comment_id,
            "status": "resolved" if resolved else "open",
            "author": thread.root.author,
            "referenced_text": referenced_text,
            **location,
            "comment_count": len(thread.all_comments),
            "comments": [
                {
                    "comment_id": c.comment_id,
                    "author": c.author,
                    "text": c.text,
                    "is_reply": c.is_reply,
                }
                for c in thread.all_comments
            ],
        })

    return {"threads": threads_out, "count": len(threads_out)}


_REFERENCED_TEXT_CAP = 300
_POINT_CONTEXT_CHARS = 40


class _ParagraphLayout:
    """Document order of the model's paragraphs, and the table row of each cell."""

    def __init__(self, model: DocumentModel) -> None:
        self.order: list[str] = []
        self.cell_rows: dict[str, tuple[Table, int]] = {}
        self.cells: dict[str, object] = {}
        for element in model.body.elements:
            if isinstance(element, Table):
                for r, row in enumerate(element.rows):
                    for cell in row:
                        for para in cell.paragraphs:
                            self.cell_rows[para.para_id] = (element, r)
                            self.cells[para.para_id] = cell
                            self.order.append(para.para_id)
            elif getattr(element, "para_id", None):
                self.order.append(element.para_id)
        self.index = {pid: i for i, pid in enumerate(self.order)}

    def same_row(self, a: str, b: str) -> bool:
        ra, rb = self.cell_rows.get(a), self.cell_rows.get(b)
        return ra is not None and rb is not None and ra[0] is rb[0] and ra[1] == rb[1]

    def same_cell(self, a: str, b: str) -> bool:
        return a in self.cells and self.cells.get(a) is self.cells.get(b)


def _row_text(row) -> str:
    return " | ".join(cell.text for cell in row)


def _anchor_location(model: DocumentModel, layout: _ParagraphLayout, anchor, para) -> tuple[str, dict[str, Any]]:
    """``referenced_text`` and the location fields of a comment anchor (H10)."""
    raw = para.raw_text
    location: dict[str, Any] = {"para_id": anchor.para_id}
    end_para = model.get_paragraph(anchor.end_para_id) if anchor.spans_paragraphs else None

    if end_para is not None and anchor.end_para_id in layout.index and anchor.para_id in layout.index:
        location["end_para_id"] = anchor.end_para_id
        start, end = layout.index[anchor.para_id], layout.index[anchor.end_para_id]
        text = raw[anchor.start_offset:]
        previous = anchor.para_id
        for pid in layout.order[start + 1:end + 1]:
            piece = model.get_paragraph(pid).raw_text
            if pid == anchor.end_para_id:
                piece = piece[:anchor.end_offset]
            joint = " | " if layout.same_row(previous, pid) and not layout.same_cell(previous, pid) else "\n"
            text += joint + piece
            previous = pid
        referenced_text = text
    elif anchor.spans_paragraphs:
        referenced_text = raw[anchor.start_offset:]
    else:
        referenced_text = raw[anchor.start_offset:anchor.end_offset]

    if len(referenced_text) > _REFERENCED_TEXT_CAP:
        referenced_text = referenced_text[:_REFERENCED_TEXT_CAP] + "…"

    if anchor.is_collapsed:
        at = max(0, min(anchor.start_offset, len(raw)))
        before = raw[max(0, at - _POINT_CONTEXT_CHARS):at]
        after = raw[at:at + _POINT_CONTEXT_CHARS]
        location["context"] = (
            ("…" if at > _POINT_CONTEXT_CHARS else "") + before + "▮" + after
            + ("…" if at + _POINT_CONTEXT_CHARS < len(raw) else "")
        )

    cell = layout.cell_rows.get(anchor.para_id)
    if cell is not None:
        table, row_index = cell
        location["table"] = table_cell_ref(model, anchor.para_id)["table"]
        location["table_row"] = _row_text(table.rows[row_index])
        location["table_header"] = _row_text(table.rows[0])
    return referenced_text, location


def find_in_document(
    model: DocumentModel, query: str, max_results: int = 10
) -> dict[str, Any]:
    """Find paragraphs whose text contains ``query`` (the para_id discovery tool).

    Matching is case-insensitive and whitespace-normalized, so a sentence pasted
    from the document matches even when spacing differs. Returns paragraphs in
    document order with their ``para_id`` so the caller can then ``read_paragraph``
    or ``edit_paragraph``.

    Returns ``{"query", "matches": [{"para_id", "text", "style"}], "count",
    "truncated"}``.
    """
    if not query or not query.strip():
        raise ToolError("invalid_argument", "query must be a non-empty string.")
    if max_results < 1:
        raise ToolError("invalid_argument", "max_results must be >= 1.")

    needle = _normalize_ws(query)
    matches: list[dict[str, Any]] = []
    total = 0
    for para in model.body.iter_paragraphs():
        if needle in _normalize_ws(para.plain_text):
            total += 1
            if len(matches) < max_results:
                match = {
                    "para_id": para.para_id,
                    "text": para.plain_text,
                    "style": style_name(model, para.style_id),
                }
                cell = table_cell_ref(model, para.para_id)
                if cell is not None:
                    match["table_cell"] = cell
                matches.append(match)

    result = {
        "query": query,
        "matches": matches,
        "count": total,
        "truncated": total > len(matches),
    }
    if any("table_cell" in m for m in matches):
        result["note"] = _TABLE_MATCH_NOTE
    return result


_TABLE_MATCH_NOTE = (
    "Some matches are in table cells (table_cell). Call read_table with the table id to see the whole table "
    "before changing it."
)


def read_paragraph(model: DocumentModel, para_id: str) -> dict[str, Any]:
    """Return a paragraph's text, style, formatting summary, comments, revisions.

    ``tracked_changes`` lists the tracked changes the paragraph brought from the
    file (H5); ``has_revisions`` reflects Stet's in-session changes.
    """
    para = model.get_paragraph(para_id)
    if para is None:
        raise ToolError("not_found", f"Paragraph not found: {para_id}")

    formatting_summary = {
        "bold": any(r.formatting.bold for r in para.runs),
        "italic": any(r.formatting.italic for r in para.runs),
        "underline": any(r.formatting.underline for r in para.runs),
        "superscript": any(r.formatting.superscript for r in para.runs),
        "subscript": any(r.formatting.subscript for r in para.runs),
        "highlight": any(r.formatting.highlight for r in para.runs),
    }

    comment_ids = [
        c.comment_id
        for c in model.comments.comments.values()
        if c.anchor and c.anchor.para_id == para_id
    ]

    has_revisions = bool(model.revisions.get_revisions_in_paragraph(para_id))

    result = {
        "para_id": para_id,
        "text": para.plain_text,
        "display_text": para.raw_text,
        "style": style_name(model, para.style_id),
        "formatting_summary": formatting_summary,
        "comment_ids": comment_ids,
        "has_revisions": has_revisions,
        "tracked_changes": model.existing_tracked_changes(para_id),
    }
    box_markers = para.text_box_markers()
    if box_markers:
        result["text_boxes"] = [
            {"marker": marker, "text": text_box_text(para.field_codes[marker])} for marker in box_markers
        ]
    if para.mark_revision:
        result["mark_revision"] = para.mark_revision
        result["mark_revision_note"] = _MARK_REVISION_NOTES[para.mark_revision]
    cell = _table_cell_location(model, para_id)
    if cell is not None:
        result["table_cell"] = cell
    return result


def _table_cell_location(model: DocumentModel, para_id: str) -> dict[str, Any] | None:
    """1-based row, column and paragraph of a table cell paragraph, and the cell's paragraph count (M4).

    M5: also the table id, row id and grid column used by read_table.
    """
    index = model.body.get_element_index(para_id)
    table = model.body.elements[index] if index >= 0 else None
    if not isinstance(table, Table):
        return None
    r, c, p = table.locate(para_id)
    ref = table_cell_ref(model, para_id)
    return {
        "row": r + 1, "column": c + 1, "paragraph": p + 1, "paragraphs": len(table.rows[r][c].paragraphs),
        "table": ref["table"], "row_id": ref["row"], "grid_column": table.rows[r][c].grid_col + 1,
    }


_MARK_REVISION_NOTES = {
    "inserted": "A paragraph break here is a pending tracked insertion (e.g. a split); resolve it in Word.",
    "deleted": "This paragraph's break is a pending tracked deletion (a merge or deletion); resolve it in Word.",
    "moved_from": "This paragraph was moved away (tracked move); the moved copy is elsewhere. Resolve it in Word.",
    "moved_to": "This paragraph was moved here (tracked move). Resolve it in Word.",
}


def style_name(model: DocumentModel, style_id: str | None) -> str | None:
    """The Word style name for ``style_id`` (e.g. "heading 1"), else the id itself."""
    if not style_id:
        return None
    return model.styles.styles.get(style_id, {}).get("name", style_id)


def resolve_tracked_changes(
    model: DocumentModel,
    action: str,
    para_ids: list[str] | None = None,
    authors: list[str] | None = None,
    change_ids: list[str] | None = None,
    state_dir: Path | str | None = None,
) -> dict[str, Any]:
    """Accept or reject the document's existing tracked changes (H5).

    Applies only to changes the file already carried, not Stet's in-session
    edits, and is itself untracked. With no filter at all the call is refused:
    a whole-document resolution needs ``para_ids=["*"]``. Paragraph-mark
    revisions are left alone and listed in ``skipped``.

    M5: a table row's tracked insertion or deletion is resolved with the row
    (``rows``): accepting a deleted row removes it, rejecting it restores the
    row; accepting an inserted row keeps it, rejecting it removes it. A row
    matches when one of its paragraphs is covered and its author passes
    ``authors``; with ``change_ids``, when its own id is given or a change in
    it was resolved.
    """
    if action not in ("accept", "reject"):
        raise ToolError("invalid_argument", "action must be 'accept' or 'reject'")
    if not para_ids and not authors and not change_ids:
        raise ToolError(
            "invalid_argument",
            "Give para_ids, authors or change_ids; use para_ids=[\"*\"] to resolve every change in the document.",
        )
    whole_document = para_ids is None or para_ids == ["*"]
    if not whole_document:
        missing = [pid for pid in para_ids if model.get_paragraph(pid) is None]
        if missing:
            raise ToolError("not_found", f"Paragraph not found: {', '.join(missing)}")
    result = model.resolve_tracked_changes(
        action,
        para_ids=None if whole_document else para_ids,
        authors=authors or None,
        change_ids=change_ids or None,
    )
    rows = _matching_row_changes(
        model, None if whole_document else set(para_ids), authors, change_ids, set(result["para_ids"])
    )
    row_refs: list[str] = []
    if rows:
        row_para_ids = set()
        for position, table, row_indexes in rows:
            for r in row_indexes:
                kind = "row_" + ("deletion" if table.row_changes[r]["kind"] == "deleted" else "insertion")
                result["by_kind"][kind] = result["by_kind"].get(kind, 0) + 1
                row_refs.append(f"t{position + 1} r{r + 1}")
                row_para_ids.update(p.para_id for cell in table.rows[r] for p in cell.paragraphs)
        _apply_structure(model, state_dir, lambda doc: _resolve_rows(doc, rows, action), DEFAULT_AUTHOR, False)
        result["resolved"] += len(row_refs)
        result["skipped"] = [
            s for s in result["skipped"]
            if not (s.get("para_id") in row_para_ids and s.get("reason") == PARAGRAPH_MARK_REASON)
        ]
    past = "accepted" if action == "accept" else "rejected"
    out = {
        past: result["resolved"],
        "by_kind": result["by_kind"],
        "skipped": result["skipped"],
        "para_ids": result["para_ids"],
    }
    if row_refs:
        out["rows"] = row_refs
    return out


def _matching_row_changes(
    model: DocumentModel,
    para_ids: set[str] | None,
    authors: list[str] | None,
    change_ids: list[str] | None,
    resolved_para_ids: set[str],
) -> list[tuple[int, Table, list[int]]]:
    """``(table position, table, rows)`` whose row-level tracked change the call covers (M5)."""
    matches = []
    for position, table in enumerate(tables_of(model)):
        row_indexes = []
        for r, change in enumerate(table.row_changes):
            if not change:
                continue
            ids = {p.para_id for cell in table.rows[r] for p in cell.paragraphs}
            if para_ids is not None and not ids & para_ids:
                continue
            if authors and change["author"] not in authors:
                continue
            if change_ids and change["id"] not in change_ids and not ids & resolved_para_ids:
                continue
            row_indexes.append(r)
        if row_indexes:
            matches.append((position, table, row_indexes))
    return matches


def _resolve_rows(doc, rows: list[tuple[int, Table, list[int]]], action: str) -> None:
    for position, table, row_indexes in rows:
        tbl = find_table(doc, position, [p.para_id for p in table.iter_paragraphs()])
        trs = kept_rows(tbl)
        for r in sorted(row_indexes, reverse=True):
            resolve_row_xml(tbl, trs[r], action)


def edit_paragraph(
    model: DocumentModel,
    para_id: str,
    new_text: str,
    track_changes: bool = True,
    author: str = DEFAULT_AUTHOR,
    addresses_thread_id: str | None = None,
) -> dict[str, Any]:
    """Replace a paragraph's text via the unified plain-text revision path.

    Wraps ``apply_revision_from_plain_text``, which handles diffing, paragraph
    splits/merges, and field-code preservation. ``track_changes=True`` records
    tracked changes; ``False`` applies a plain edit.

    M9e:
    - **Citation visibility (Layer A).** Any ``[CITATION_n]`` placeholder present
      on the original paragraph but absent from ``new_text`` is reported in
      ``removed_citations``. Removal is *allowed* (a legitimate edit can delete a
      cited sentence); the serializer guarantees a valid document either way. The
      report makes accidental drops visible in the run transcript/QA.
    - **Text boxes (H17).** A ``[TEXT_BOX_n]`` marker removed from ``new_text``
      deletes that text box and is reported in ``removed_text_boxes``; a moved
      marker moves the box. Unknown or repeated markers, or a marker in an added
      paragraph, are refused (``invalid_argument``).
    - **Numeric-range dash repair.** En dashes the model dropped from numeric
      ranges are restored before applying (digit–digit only).
    - **Comment linkage.** ``addresses_thread_id`` records that this edit was made
      to address a specific comment thread; set it only for comment-driven edits.

    H3: ``degraded_citations`` lists citations that saving would keep as static
    text (M9e safety net), predicted by a serializer probe right after the edit.
    ``removed_citation_texts`` gives the visible text of each ``removed_citations``
    entry (same order) for the chat UI.

    H4: an edit that changes nothing adds ``unchanged: true`` and a ``note``.

    H9: a cell recorded as complex in work saved before Stage 3 M4 is read-only;
    an empty ``new_text`` clears a cell paragraph's text.
    """
    paragraph = model.get_paragraph(para_id)
    if paragraph is None:
        raise ToolError("not_found", f"Paragraph not found: {para_id}")
    if para_id in model._complex_cell_para_ids:
        raise ToolError("unsupported", _COMPLEX_CELL_MESSAGE)
    if _is_table_cell(model, para_id) and len([p for p in new_text.split("\n\n") if p.strip()]) > 1:
        raise ToolError("invalid_argument", _CELL_BREAK_MESSAGE)
    if paragraph.has_moved_text:
        raise ToolError(
            "unsupported",
            "This paragraph contains moved text (a pending tracked move). Resolve the move in Word before editing it.",
        )

    original_text = paragraph.plain_text

    if addresses_thread_id is not None and model.get_thread(addresses_thread_id) is None:
        raise ToolError(
            "not_found", f"Comment thread not found: {addresses_thread_id}"
        )

    box_markers = paragraph.text_box_markers()
    _check_text_box_markers(new_text, box_markers)

    # Layer A: which citation placeholders did the revision drop?
    removed_citations = sorted(
        ph for ph in (paragraph.field_codes or {}) if ph not in new_text and ph not in box_markers
    )
    removed_text_boxes = [ph for ph in box_markers if ph not in new_text]

    # Restore en dashes dropped from numeric ranges (bounded to digit–digit).
    new_text, restored_ranges = _restore_numeric_range_dashes(original_text, new_text)

    # Visibility (M9g): numbers present in the original but changed/dropped in the
    # revision (computed after the dash repair, so a repaired range is not flagged).
    altered_numbers = _altered_numbers(original_text, new_text)

    if not new_text.strip() and original_text and (
        _is_table_cell(model, para_id) or _holds_text_box(model, para_id)
    ):
        edit = DocumentEdit.delete(
            para_id, 0, len(original_text), author=author, track_change=track_changes
        )
        edits = [edit] if model.apply_edit(edit) else []
    else:
        edits = apply_revision_from_plain_text(
            model,
            [para_id],
            new_text,
            author=author,
            track_changes=track_changes,
        )
    degraded_citations = [
        {"placeholder": d["placeholder"], "display_text": d["display_text"]}
        for d in DocumentSerializer().probe_field_degrades(model, [para_id])
    ]
    result: dict[str, Any] = {
        "para_id": para_id,
        "applied": True,
        "edit_count": len(edits),
        "track_changes": track_changes,
        "author": author,
    }
    if removed_text_boxes:
        result["removed_text_boxes"] = removed_text_boxes
    if removed_citations:
        result["removed_citations"] = removed_citations
        serializer = DocumentSerializer()
        result["removed_citation_texts"] = [
            serializer._extract_field_display_text(paragraph.field_codes[ph])
            for ph in removed_citations
        ]
    if restored_ranges:
        result["restored_ranges"] = restored_ranges
    if altered_numbers:
        result["altered_numbers"] = altered_numbers
    if degraded_citations:
        result["degraded_citations"] = degraded_citations
    if not edits:
        result["unchanged"] = True
        result["note"] = _UNCHANGED_NOTE
    if addresses_thread_id is not None:
        result["addresses_thread_id"] = addresses_thread_id
        if edits:
            _edited_threads(model).add(addresses_thread_id)
    return result


_UNCHANGED_NOTE = "new_text is identical to the current text; nothing was changed."
_COMPLEX_CELL_MESSAGE = (
    "This table cell was kept from unsaved work made before Stet could edit "
    "complex cells, and Stet cannot edit it. Leave the change to the user in "
    "Word: describe it in your reply or summary."
)
_CELL_BREAK_MESSAGE = (
    "Paragraph breaks cannot be added inside a table cell; edit each paragraph separately."
)


def _is_table_cell(model: DocumentModel, para_id: str) -> bool:
    index = model.body.get_element_index(para_id)
    return index >= 0 and isinstance(model.body.elements[index], Table)


def _holds_text_box(model: DocumentModel, para_id: str) -> bool:
    """A text box without a ``[TEXT_BOX_n]`` marker (work saved before H17)."""
    paragraph = model.get_paragraph(para_id)
    if paragraph is not None and paragraph.text_box_markers():
        return False
    xml = model.source_paragraph_xml(para_id)
    return bool(xml) and "<w:txbxContent" in xml


def text_box_text(run_xml: str) -> str:
    """A text box's text (its first copy; one line per paragraph), read only (H17)."""
    start = run_xml.find("<w:txbxContent")
    if start == -1:
        return ""
    box = run_xml[start:element_end(run_xml, start, "txbxContent")]
    lines = []
    for p in re.finditer(r"<w:p\b[^>]*?(?:/>|>(.*?)</w:p>)", box, re.S):
        body = re.sub(r"<w:del\b.*?</w:del>", "", p.group(1) or "", flags=re.S)
        lines.append("".join(re.findall(r"<w:t(?:\s[^>]*)?>([^<]*)</w:t>", body)))
    return html.unescape("\n".join(lines))


def _check_text_box_markers(new_text: str, box_markers: list[str]) -> None:
    """Refuse ``[TEXT_BOX_n]`` markers the paragraph does not have, repeated, or in an added paragraph (H17)."""
    used = TEXT_BOX_MARKER_RE.findall(new_text)
    unknown = sorted({m for m in used if m not in box_markers})
    repeated = sorted({m for m in used if used.count(m) > 1})
    if unknown:
        raise ToolError(
            "invalid_argument",
            f"{', '.join(unknown)} is not a text box in this paragraph. Keep only the paragraph's own "
            "[TEXT_BOX_n] markers; text boxes cannot be added.",
        )
    if repeated:
        raise ToolError("invalid_argument", f"{', '.join(repeated)} appears more than once; a text box can only be in one place.")
    parts = [p for p in new_text.split("\n\n") if p.strip()]
    if any(TEXT_BOX_MARKER_RE.search(p) for p in parts[1:]):
        raise ToolError(
            "invalid_argument",
            "A [TEXT_BOX_n] marker can only stay in the first paragraph of new_text. To put the text box in "
            "a new paragraph, use split_paragraph.",
        )


_REPLY_ONLY_NOTE = (
    "No edit has been made for this comment yet. If your reply says you changed "
    "the text, make the edit first or reword the reply."
)


def _edited_threads(model: DocumentModel) -> set[str]:
    """Threads named by an applied edit's ``addresses_thread_id`` (kept in ``DocumentModel.to_dict``)."""
    threads = getattr(model, "_stet_edited_threads", None)
    if threads is None:
        threads = set()
        model._stet_edited_threads = threads
    return threads


def thread_has_edit(model: DocumentModel, thread, author: str) -> bool:
    """True when an applied edit was linked to ``thread`` or ``author`` has a
    pending tracked change in the thread's anchor paragraph (H4)."""
    if thread.thread_id in _edited_threads(model):
        return True
    anchor = thread.root.anchor
    if anchor is None:
        return False
    return any(
        r.author == author for r in model.revisions.get_revisions_in_paragraph(anchor.para_id)
    )


def add_comment_reply(
    model: DocumentModel,
    thread_id: str,
    text: str,
    author: str = DEFAULT_AUTHOR,
) -> dict[str, Any]:
    """Add a reply to an existing comment thread.

    ``thread_id`` is the root comment's id (flat threading); the reply attaches
    to the thread root.

    H4: ``thread_edited`` reports whether the thread has an actual edit
    (``thread_has_edit``); when false a ``note`` warns the model not to claim one.
    Visibility only: the reply is always posted.
    """
    thread = model.get_thread(thread_id)
    if thread is None:
        raise ToolError("not_found", f"Comment thread not found: {thread_id}")

    plain, segments = parse_comment_markup(text)
    reply = model.add_reply(
        parent_comment_id=thread.root.comment_id,
        text=plain,
        author=author,
    )
    if reply is None:
        raise ToolError("reply_failed", f"Could not add reply to thread {thread_id}.")
    reply.text_segments = segments

    result: dict[str, Any] = {
        "comment_id": reply.comment_id,
        "thread_id": thread_id,
        "text": plain,
        "author": author,
        "thread_edited": thread_has_edit(model, thread, author),
    }
    if not result["thread_edited"]:
        result["note"] = _REPLY_ONLY_NOTE
    return result


def add_comment(
    model: DocumentModel,
    para_id: str,
    start: int,
    end: int,
    text: str,
    author: str = DEFAULT_AUTHOR,
) -> dict[str, Any]:
    """Add a new root comment anchored to a [start, end) range in a paragraph.

    Creates a single-comment thread; ``thread_id`` equals the new comment's id.
    H17: ``start``/``end`` count in the paragraph text as the tools return it
    (with ``[CITATION_n]`` and ``[TEXT_BOX_n]``); they are converted to the
    visible text the comment is anchored in.
    """
    plain, segments = parse_comment_markup(text)
    paragraph = model.get_paragraph(para_id)
    visible_start, visible_end = (
        (paragraph.display_offset(start), paragraph.display_offset(end)) if paragraph is not None else (start, end)
    )
    try:
        comment = model.add_comment(
            para_id=para_id,
            start=visible_start,
            end=visible_end,
            text=plain,
            author=author,
        )
    except ValueError as exc:
        if paragraph is not None and (start, end) != (visible_start, visible_end):
            raise ToolError(
                "invalid_argument",
                f"Invalid comment range [{start}, {end}) for paragraph {para_id} "
                f"(text length {len(paragraph.plain_text)})",
            ) from exc
        raise ToolError("invalid_argument", str(exc)) from exc
    comment.text_segments = segments

    return {
        "comment_id": comment.comment_id,
        "thread_id": comment.comment_id,
        "text": plain,
        "para_id": para_id,
        "start": start,
        "end": end,
    }


def remove_comment(model: DocumentModel, comment_id: str) -> dict[str, Any]:
    """Remove a comment. A root removes its whole thread; a reply removes itself."""
    removed = model.remove_comment(comment_id)
    if not removed:
        raise ToolError("not_found", f"Comment not found: {comment_id}")
    return {"removed": True, "comment_id": comment_id}


# --------------------------------------------------------------------------- #
# Paragraph structure tools (Stage 2 M5)
# --------------------------------------------------------------------------- #

def _structure_paragraph(model: DocumentModel, para_id: str, allow_cells: bool = False):
    para = model.get_paragraph(para_id)
    if para is None:
        raise ToolError("not_found", f"Paragraph not found: {para_id}")
    if not is_valid_para_id(para_id):
        raise ToolError(
            "unsupported",
            "This paragraph has no Word paragraph id (the file was not last saved by Word), "
            "so the paragraph tools cannot change it.",
        )
    if _is_table_cell(model, para_id) and not allow_cells:
        raise ToolError("unsupported", "The paragraph tools do not work inside tables.")
    if para_id in model._complex_cell_para_ids:
        raise ToolError("unsupported", _COMPLEX_CELL_MESSAGE)
    return para


def _one_position(after_para_id: str | None, before_para_id: str | None) -> None:
    if bool(after_para_id) == bool(before_para_id):
        raise ToolError("invalid_argument", "Give exactly one of after_para_id or before_para_id.")


def _apply_structure(model: DocumentModel, state_dir, change, author: str, track_changes: bool):
    if state_dir is None:
        state_dir = Path(tempfile.gettempdir()) / "stet"
    try:
        return apply_structure_change(model, state_dir, change, author=author, track=track_changes)
    except StructureError as exc:
        raise ToolError(exc.code, exc.message) from None


def _next_paragraph(model: DocumentModel, para_id: str):
    index = model.body.get_element_index(para_id)
    if 0 <= index + 1 < len(model.body.elements):
        element = model.body.elements[index + 1]
        if not isinstance(element, Table):
            return element
    return None


def split_paragraph(
    model: DocumentModel,
    para_id: str,
    before_text: str,
    track_changes: bool = True,
    author: str = DEFAULT_AUTHOR,
    state_dir: Path | str | None = None,
) -> dict[str, Any]:
    """Split a paragraph in two before ``before_text`` (M5).

    Tracked, the first part's new paragraph mark is an inserted mark, as Word
    records pressing Enter. The second part keeps the paragraph's properties
    and gets a new paraId.
    """
    para = _structure_paragraph(model, para_id)
    text = para.plain_text
    if not before_text:
        raise ToolError("invalid_argument", "before_text must not be empty.")
    count = text.count(before_text)
    if count == 0:
        raise ToolError("not_found", "before_text does not occur in the paragraph; copy it exactly from read_paragraph.")
    if count > 1:
        raise ToolError("invalid_argument", f"before_text occurs {count} times; give a longer piece that occurs once.")
    cut = text.index(before_text)
    for placeholder in para.field_codes or {}:
        start = text.find(placeholder)
        if start != -1 and start < cut < start + len(placeholder):
            raise ToolError("invalid_argument", "The split point falls inside a citation; choose another point.")
    offset = len(para.get_display_text(text[:cut]))
    new_id = _apply_structure(
        model, state_dir, lambda doc: split_paragraph_xml(doc, para_id, offset, para), author, track_changes
    )
    return {
        "para_id": para_id,
        "new_para_id": new_id,
        "first_text": model.get_paragraph(para_id).plain_text,
        "second_text": model.get_paragraph(new_id).plain_text,
        "track_changes": track_changes,
        "author": author,
    }


def merge_paragraphs(
    model: DocumentModel,
    para_id: str,
    separator: str = " ",
    track_changes: bool = True,
    author: str = DEFAULT_AUTHOR,
    state_dir: Path | str | None = None,
) -> dict[str, Any]:
    """Join a paragraph with the next one (M5).

    Tracked, the first paragraph's mark is a deleted mark: Word shows the two
    joined, and accepting completes the join. Untracked, the second
    paragraph's content moves into the first, which keeps its id and properties.
    """
    para = _structure_paragraph(model, para_id)
    following = _next_paragraph(model, para_id)
    merged_id = _apply_structure(
        model, state_dir,
        lambda doc: merge_paragraphs_xml(doc, para_id, separator, para, following),
        author, track_changes,
    )
    first = model.get_paragraph(para_id)
    second = model.get_paragraph(merged_id) if track_changes else None
    return {
        "para_id": para_id,
        "merged_para_id": merged_id,
        "text": first.plain_text + (second.plain_text if second is not None else ""),
        "track_changes": track_changes,
        "author": author,
    }


def insert_paragraph(
    model: DocumentModel,
    text: str,
    after_para_id: str | None = None,
    before_para_id: str | None = None,
    style: str | None = None,
    track_changes: bool = True,
    author: str = DEFAULT_AUTHOR,
    state_dir: Path | str | None = None,
) -> dict[str, Any]:
    """Insert a new paragraph after or before an existing one (M5).

    Without ``style`` the new paragraph matches its neighbour: before a
    paragraph it copies that paragraph's properties; after one it takes the
    style Word would give the next paragraph (after a heading, body text).
    """
    _one_position(after_para_id, before_para_id)
    _structure_paragraph(model, after_para_id or before_para_id)
    if not text or not text.strip():
        raise ToolError("invalid_argument", "text must not be empty.")
    if "\n\n" in text:
        raise ToolError("invalid_argument", "Insert one paragraph per call (text contains a blank line).")
    if citation_placeholders(text):
        raise ToolError(
            "invalid_argument",
            "A new paragraph cannot carry [CITATION_n] citations; insert the text without them and "
            "tell the user which citations to add in Word.",
        )
    if TEXT_BOX_MARKER_RE.search(text):
        raise ToolError("invalid_argument", "A new paragraph cannot carry [TEXT_BOX_n] markers; insert the text without them.")
    new_id = _apply_structure(
        model, state_dir,
        lambda doc: insert_paragraph_xml(
            doc, text, after_para_id=after_para_id, before_para_id=before_para_id, style=style
        ),
        author, track_changes,
    )
    new_para = model.get_paragraph(new_id)
    return {
        "new_para_id": new_id,
        "text": new_para.plain_text,
        "style": style_name(model, new_para.style_id),
        "track_changes": track_changes,
        "author": author,
    }


def delete_paragraph(
    model: DocumentModel,
    para_id: str,
    track_changes: bool = True,
    author: str = DEFAULT_AUTHOR,
    state_dir: Path | str | None = None,
) -> dict[str, Any]:
    """Delete a whole paragraph, including its paragraph mark (M5).

    Tracked, the text and the mark are tracked deletions, so accepting in Word
    removes the paragraph completely. Untracked, comment markers inside move
    to the neighbouring paragraph so their threads survive.
    """
    para = _structure_paragraph(model, para_id)
    text = para.plain_text
    _apply_structure(
        model, state_dir, lambda doc: delete_paragraph_xml(doc, para_id, para), author, track_changes
    )
    return {"para_id": para_id, "deleted_text": text, "track_changes": track_changes, "author": author}


def move_paragraph(
    model: DocumentModel,
    para_id: str,
    after_para_id: str | None = None,
    before_para_id: str | None = None,
    track_changes: bool = True,
    author: str = DEFAULT_AUTHOR,
    state_dir: Path | str | None = None,
) -> dict[str, Any]:
    """Move a paragraph after or before another one (M5).

    Tracked, Word's move markup: the original stays as moved-from text and a
    copy with a new paraId (``new_para_id``) appears as moved-to text; comments
    go with the text. As in Word, a paragraph with a tracked deletion is instead
    recorded as deleted at the source and inserted at the destination
    (``recorded_as``). Untracked, the paragraph itself moves and keeps its id.
    """
    _one_position(after_para_id, before_para_id)
    para = _structure_paragraph(model, para_id)
    _structure_paragraph(model, after_para_id or before_para_id)
    new_id, recorded_as = _apply_structure(
        model, state_dir,
        lambda doc: move_paragraph_xml(
            doc, para_id, after_para_id=after_para_id, before_para_id=before_para_id, model_para=para
        ),
        author, track_changes,
    )
    return {
        "para_id": para_id,
        "new_para_id": new_id,
        "text": model.get_paragraph(new_id).plain_text,
        "recorded_as": recorded_as,
        "track_changes": track_changes,
        "author": author,
    }


def format_text(
    model: DocumentModel,
    para_id: str,
    text: str,
    bold: bool | None = None,
    italic: bool | None = None,
    underline: bool | None = None,
    superscript: bool | None = None,
    subscript: bool | None = None,
    highlight: str | None = None,
    all_occurrences: bool = False,
    track_changes: bool = True,
    author: str = DEFAULT_AUTHOR,
    state_dir: Path | str | None = None,
) -> dict[str, Any]:
    """Set or remove bold, italic, underline, superscript, subscript or highlight on text (Stage 3 M1).

    Tracked, as Word records it: the runs are split at the text's ends and
    ``w:rPrChange`` keeps the previous run properties, so the change can be
    rejected; returning text to its recorded formatting removes the change.
    """
    props = {
        "bold": bold, "italic": italic, "underline": underline,
        "superscript": superscript, "subscript": subscript, "highlight": highlight,
    }
    props = {key: value for key, value in props.items() if value is not None}
    if not props:
        raise ToolError("invalid_argument", "Give at least one property to set (true) or remove (false).")
    if superscript and subscript:
        raise ToolError("invalid_argument", "Text cannot be both superscript and subscript.")
    if highlight is not None and highlight != "none" and highlight not in HIGHLIGHT_COLORS:
        raise ToolError(
            "invalid_argument",
            f"Unknown highlight colour '{highlight}'. Use one of: {', '.join(HIGHLIGHT_COLORS)}, or \"none\".",
        )
    para = _structure_paragraph(model, para_id, allow_cells=True)
    plain = para.plain_text
    if not text:
        raise ToolError("invalid_argument", "text must not be empty.")
    starts = [m.start() for m in re.finditer(re.escape(text), plain)]
    if not starts:
        raise ToolError("not_found", "text does not occur in the paragraph; copy it exactly from read_paragraph.")
    if len(starts) > 1 and not all_occurrences:
        raise ToolError(
            "invalid_argument",
            f"text occurs {len(starts)} times; give a longer piece that occurs once, or set all_occurrences.",
        )
    for placeholder in para.field_codes or {}:
        at = plain.find(placeholder)
        if at != -1 and any(at < s + len(text) and s < at + len(placeholder) for s in starts):
            what = "a text box" if is_text_box_marker(placeholder) else "a citation"
            raise ToolError("invalid_argument", f"The text overlaps {what}; format the text around it.")
    ranges = [
        (len(para.get_display_text(plain[:s])), len(para.get_display_text(plain[:s + len(text)]))) for s in starts
    ]
    _apply_structure(
        model, state_dir, lambda doc: format_text_xml(doc, para_id, ranges, props, para), author, track_changes
    )
    return {
        "para_id": para_id,
        "text": text,
        "occurrences": len(starts),
        "properties": props,
        "track_changes": track_changes,
        "author": author,
    }


def set_paragraph_style(
    model: DocumentModel,
    para_id: str,
    style: str,
    track_changes: bool = True,
    author: str = DEFAULT_AUTHOR,
    state_dir: Path | str | None = None,
) -> dict[str, Any]:
    """Change a paragraph's style, e.g. to a heading (M5).

    Tracked, the previous paragraph properties are kept in ``pPrChange``, so
    Word shows a formatting change that can be rejected.
    """
    para = _structure_paragraph(model, para_id)
    old_id, new_id = _apply_structure(
        model, state_dir, lambda doc: set_paragraph_style_xml(doc, para_id, style, para), author, track_changes
    )
    return {
        "para_id": para_id,
        "old_style": style_name(model, old_id) if old_id else None,
        "new_style": style_name(model, new_id),
        "track_changes": track_changes,
        "author": author,
    }


def export_document(
    model: DocumentModel,
    path: Path | str,
    workspace_root: Path | str,
    include_track_changes: bool = True,
    overwrite: bool = False,
) -> dict[str, Any]:
    """Serialize the in-memory model to a docx (guarded).

    The target must lie inside ``workspace_root`` and must not exist unless
    ``overwrite=True``.
    """
    output_path = _guard_write_target(path, workspace_root, overwrite)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    serializer = DocumentSerializer()
    serializer.serialize(
        model=model,
        output_path=output_path,
        include_track_changes=include_track_changes,
    )
    result: dict[str, Any] = {"path": str(output_path), "include_track_changes": include_track_changes}
    if serializer.degraded_fields:
        result["degraded_citations"] = list(serializer.degraded_fields)
    return result
