"""Table tools: the table grid (Stage 3 M5).

``read_table`` shows a table (or a slice of a long one) as the grid described in
``src/document_model/table_grid.py``; ``edit_table`` takes the edited grid back
and makes the changes: cell text through ``edit_paragraph``'s diff, rows as
Word's tracked row insertions and deletions. ``delete_table`` deletes a table.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Optional

from src.document_model import DocumentModel, Table
from src.document_model.table_grid import (
    GridError,
    TablePlan,
    cell_texts,
    parse_row_range,
    plan_table_edit,
    render_grid,
    table_slots,
    table_version,
    tables_of,
)
from src.document_model.table_structure import apply_row_changes, delete_table_xml, find_table

from . import tools
from .errors import ToolError

_DEFAULT_MAX_ROWS = 50
_SHORT = 120
_CAPTION_LOOKBACK = 3
_WARNING_KEYS = (
    "removed_citations", "removed_citation_texts", "removed_text_boxes", "altered_numbers", "restored_ranges",
    "degraded_citations",
)


def _shorten(text: str, limit: int = _SHORT) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:limit - 1] + "…"


def _resolve(model: DocumentModel, table: str) -> tuple[int, Table]:
    """``(position, Table)`` for a table id (``t2``) or a paragraph id in the table."""
    tables = tables_of(model)
    key = (table or "").strip()
    if key[:1].lower() == "t" and key[1:].isdigit():
        n = int(key[1:])
        if 1 <= n <= len(tables):
            return n - 1, tables[n - 1]
        raise ToolError("not_found", f"Table {key} not found; the document has {len(tables)} table(s) (list_tables).")
    for i, t in enumerate(tables):
        if t.locate(key) is not None:
            return i, t
    if model.get_paragraph(key) is not None:
        raise ToolError("invalid_argument", f"Paragraph {key} is not in a table.")
    raise ToolError("not_found", f"Table not found: {key}. Give a table id (t1, t2, …) or a paragraph id in the table.")


def _caption(model: DocumentModel, table: Table) -> str:
    for element in reversed(model.body.elements[max(0, table.index - _CAPTION_LOOKBACK):table.index]):
        if isinstance(element, Table):
            break
        text = getattr(element, "plain_text", "").strip()
        if text:
            return _shorten(text)
    return ""


def list_tables(model: DocumentModel) -> dict[str, Any]:
    """Every table: id, size, first row and the text just above it (usually its title)."""
    out = []
    for t, table in enumerate(tables_of(model), 1):
        first = " | ".join(" ".join(cell_texts(c)) for c in table.rows[0]) if table.rows else ""
        out.append({
            "table": f"t{t}",
            "rows": table.row_count,
            "columns": table.grid_width,
            "first_row": _shorten(first),
            "above": _caption(model, table),
        })
    return {"tables": out, "count": len(out)}


def read_table(
    model: DocumentModel, table: str, start_row: int = 1, max_rows: int = _DEFAULT_MAX_ROWS
) -> dict[str, Any]:
    """The table (or rows ``start_row``.. of it) as a grid, with its version and cell paragraph ids."""
    position, found = _resolve(model, table)
    if start_row < 1 or start_row > found.row_count:
        raise ToolError("invalid_argument", f"start_row must be between 1 and {found.row_count}.")
    if max_rows < 1:
        raise ToolError("invalid_argument", "max_rows must be >= 1.")
    start = start_row - 1
    end = min(found.row_count, start + max_rows) - 1
    table_id = f"t{position + 1}"
    version = table_version(found)
    slots = table_slots(found)
    para_ids = {
        f"r{r + 1}": [
            [p.para_id for p in slot.cell.paragraphs] if slot.kind == "cell" else [] for slot in slots[r]
        ]
        for r in range(start, end + 1)
    }
    result: dict[str, Any] = {
        "table": table_id,
        "version": version,
        "rows": f"r{start + 1}-r{end + 1}",
        "row_count": found.row_count,
        "columns": found.grid_width,
        "more_rows": end + 1 < found.row_count,
        "grid": render_grid(found, table_id, start, end, version),
        "para_ids": para_ids,
    }
    above = _caption(model, found)
    if above:
        result["above"] = above
    return result


def _commented_para_ids(model: DocumentModel) -> set[str]:
    ids = set()
    for comment in model.comments.comments.values():
        if comment.anchor:
            ids.add(comment.anchor.para_id)
            if comment.anchor.end_para_id:
                ids.add(comment.anchor.end_para_id)
    return ids


def _check_version(found: Table, table_id: str, version: str) -> None:
    if (version or "").strip().lower() != table_version(found):
        raise ToolError(
            "invalid_argument",
            f"Table {table_id} changed since you read it (or the version is wrong); call read_table again and "
            "edit the new grid.",
        )


def _check_cell_edit(model: DocumentModel, edit) -> None:
    para = model.get_paragraph(edit.para_id)
    if edit.para_id in model._complex_cell_para_ids:
        raise ToolError("unsupported", f"{edit.ref}: {tools._COMPLEX_CELL_MESSAGE}")
    if para.has_moved_text:
        raise ToolError("unsupported", f"{edit.ref} contains moved text (a pending tracked move); resolve it in Word first.")
    try:
        tools._check_text_box_markers(edit.new_text, para.text_box_markers())
    except ToolError as exc:
        raise ToolError(exc.code, f"{edit.ref}: {exc.message}") from None


def _predicted_warnings(model: DocumentModel, edit) -> dict[str, Any]:
    para = model.get_paragraph(edit.para_id)
    markers = para.text_box_markers()
    warnings: dict[str, Any] = {}
    removed = sorted(ph for ph in (para.field_codes or {}) if ph not in edit.new_text and ph not in markers)
    if removed:
        warnings["removed_citations"] = removed
    boxes = [ph for ph in markers if ph not in edit.new_text]
    if boxes:
        warnings["removed_text_boxes"] = boxes
    altered = tools._altered_numbers(edit.old_text, edit.new_text)
    if altered:
        warnings["altered_numbers"] = altered
    return warnings


def _describe(plan: TablePlan, track: bool) -> list[str]:
    changes = [f"deleted r{r + 1}" + (" (tracked)" if track else "") for r in plan.deleted_rows]
    for new in plan.new_rows:
        changes.append(f"inserted a row {new.where}" + (" (tracked)" if track else ""))
    seen = []
    for edit in plan.cell_edits:
        if edit.ref not in seen:
            seen.append(edit.ref)
    changes.extend(f"changed {ref}" for ref in seen)
    return changes


def _restore(model: DocumentModel, snapshot: dict) -> None:
    restored = DocumentModel.from_dict(snapshot)
    edited = getattr(model, "_stet_edited_threads", None)
    model.__dict__.clear()
    model.__dict__.update(restored.__dict__)
    if edited and not getattr(model, "_stet_edited_threads", None):
        model._stet_edited_threads = edited


def edit_table(
    model: DocumentModel,
    table: str,
    version: str,
    grid: str,
    rows: Optional[str] = None,
    track_changes: bool = True,
    dry_run: bool = False,
    author: str = tools.DEFAULT_AUTHOR,
    state_dir: Path | str | None = None,
) -> dict[str, Any]:
    """Apply an edited grid: cell text, deleted rows (lines left out) and new rows (id ``new``).

    The whole edit is checked first and refused, naming the row and column, if
    anything in it cannot be made; nothing is partly applied.
    """
    position, found = _resolve(model, table)
    table_id = f"t{position + 1}"
    _check_version(found, table_id, version)
    try:
        start, end = parse_row_range(rows, found.row_count)
        plan = plan_table_edit(
            found, grid, start, end, track=track_changes, commented_para_ids=_commented_para_ids(model)
        )
    except GridError as exc:
        raise ToolError(exc.code, exc.message) from None
    for edit in plan.cell_edits:
        _check_cell_edit(model, edit)

    result: dict[str, Any] = {
        "table": table_id,
        "changes": _describe(plan, track_changes),
        "track_changes": track_changes,
        "author": author,
    }
    if plan.empty:
        result["unchanged"] = True
        result["note"] = "The grid matches the table; nothing was changed."
        result["version"] = table_version(found)
        return result
    if dry_run:
        warnings = {e.ref: w for e in plan.cell_edits if (w := _predicted_warnings(model, e))}
        result["dry_run"] = True
        if warnings:
            result["cell_warnings"] = warnings
        return result

    para_ids = [p.para_id for p in found.iter_paragraphs()]
    snapshot = model.to_dict()
    cell_warnings: dict[str, dict[str, Any]] = {}
    moved: list = []
    try:
        if plan.changes_rows:
            moved = tools._apply_structure(
                model, state_dir,
                lambda doc: apply_row_changes(
                    doc, find_table(doc, position, para_ids), plan.deleted_rows, plan.new_rows
                ),
                author, track_changes,
            )
        for edit in plan.cell_edits:
            outcome = tools.edit_paragraph(model, edit.para_id, edit.new_text, track_changes, author)
            warnings = {k: outcome[k] for k in _WARNING_KEYS if k in outcome}
            if warnings:
                cell_warnings.setdefault(edit.ref, {}).update(warnings)
    except Exception:
        _restore(model, snapshot)
        raise

    if moved:
        result["kept_merged_text"] = [
            f"r{r + 1} c{g + 1}: the merged cell's text moved to the row below" for r, g in moved
        ]
    if cell_warnings:
        result["cell_warnings"] = cell_warnings
    result["version"] = table_version(tables_of(model)[position])
    if plan.changes_rows:
        result["note"] = "Row ids have changed; call read_table again before another edit of this table."
    return result


def delete_table(
    model: DocumentModel,
    table: str,
    version: str,
    track_changes: bool = True,
    author: str = tools.DEFAULT_AUTHOR,
    state_dir: Path | str | None = None,
) -> dict[str, Any]:
    """Delete a whole table: tracked, every row is a tracked row deletion, as Word records it."""
    position, found = _resolve(model, table)
    table_id = f"t{position + 1}"
    _check_version(found, table_id, version)
    pending = [r for r, change in enumerate(found.row_changes) if change]
    if pending:
        raise ToolError(
            "unsupported",
            f"Row r{pending[0] + 1} of {table_id} has a pending tracked change; resolve it first (only if the user "
            "asks) or leave the table to the user.",
        )
    para_ids = [p.para_id for p in found.iter_paragraphs()]
    if not track_changes and set(para_ids) & _commented_para_ids(model):
        raise ToolError(
            "unsupported",
            f"{table_id} holds the start or end of a comment. Delete it tracked, or remove the comment first.",
        )
    rows = found.row_count
    tools._apply_structure(
        model, state_dir, lambda doc: delete_table_xml(doc, find_table(doc, position, para_ids)), author, track_changes
    )
    return {"table": table_id, "deleted": True, "rows": rows, "track_changes": track_changes, "author": author}
