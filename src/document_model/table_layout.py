"""A table's rows and grid layout as Word writes them (Stage 3 M5).

Shared by the parser and the table transforms, so both count the same rows and
place each cell in the same grid columns: ``w:gridBefore`` cells, ``w:gridSpan``
across columns and ``w:vMerge`` down rows.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_OFF = ("0", "false", "off")


def _w(tag: str) -> str:
    return f"{{{W_NS}}}{tag}"


@dataclass
class CellLayout:
    """One ``<w:tc>``: its first grid column (0-based), span and vertical merge."""

    tc: object
    grid_col: int
    span: int
    v_merge: Optional[str]  # None, "restart" or "continue"


def _int_val(parent, tag: str, default: int) -> int:
    el = parent.find(_w(tag)) if parent is not None else None
    if el is None:
        return default
    try:
        return max(0, int(el.get(_w("val"), default)))
    except ValueError:
        return default


def has_paragraph(tc) -> bool:
    return tc.find(_w("p")) is not None


def kept_rows(tbl) -> list:
    """The table's rows the model holds: rows with at least one cell holding a paragraph."""
    return [tr for tr in tbl.findall(_w("tr")) if any(has_paragraph(tc) for tc in tr.findall(_w("tc")))]


def row_layout(tr) -> list[CellLayout]:
    """The row's cells with paragraphs, placed in the grid."""
    col = _int_val(tr.find(_w("trPr")), "gridBefore", 0)
    cells = []
    for tc in tr.findall(_w("tc")):
        tc_pr = tc.find(_w("tcPr"))
        span = max(1, _int_val(tc_pr, "gridSpan", 1))
        v_merge = None
        vm = tc_pr.find(_w("vMerge")) if tc_pr is not None else None
        if vm is not None:
            v_merge = "restart" if vm.get(_w("val")) == "restart" else "continue"
        if has_paragraph(tc):
            cells.append(CellLayout(tc, col, span, v_merge))
        col += span
    return cells


def row_change(tr) -> Optional[dict]:
    """The row's pending tracked insertion or deletion (``w:trPr/w:ins|w:del``)."""
    tr_pr = tr.find(_w("trPr"))
    if tr_pr is None:
        return None
    for tag, kind in (("del", "deleted"), ("ins", "inserted")):
        el = tr_pr.find(_w(tag))
        if el is not None:
            return {
                "kind": kind,
                "id": el.get(_w("id"), ""),
                "author": el.get(_w("author"), ""),
                "date": el.get(_w("date"), ""),
            }
    return None


def is_header_row(tr) -> bool:
    tr_pr = tr.find(_w("trPr"))
    el = tr_pr.find(_w("tblHeader")) if tr_pr is not None else None
    return el is not None and el.get(_w("val"), "1").lower() not in _OFF


def grid_widths(tbl) -> list[int]:
    """The ``w:tblGrid`` column widths (twentieths of a point; 0 when not given)."""
    grid = tbl.find(_w("tblGrid"))
    if grid is None:
        return []
    widths = []
    for col in grid.findall(_w("gridCol")):
        try:
            widths.append(int(col.get(_w("w"), "0")))
        except ValueError:
            widths.append(0)
    return widths
