"""Table row changes written as Word writes them (Stage 3 M5).

Used through ``apply_structure_change``, like the paragraph transforms in
``structure.py``. As Word records them (owner Word step, M5 spec §5):

- a deleted row: ``w:del`` in the row's ``w:trPr``, every cell's text in
  ``w:del`` and every paragraph mark deleted;
- an inserted row: ``w:ins`` in ``w:trPr``, its text and paragraph marks
  inserted; it copies the formatting of the row it is inserted next to;
- a deleted table: every row deleted.

Word cannot track deleting a row through a vertical merge; untracked, the
merge ends a row earlier or starts a row later, and (unlike Word, which loses
it) the text of a merged cell whose first row goes is kept in the row below.
"""

from __future__ import annotations

import copy
from typing import Optional

from .structure import (
    PARA_ID,
    TEXT_ID,
    StructureDocument,
    StructureError,
    _add_mark,
    _clean_ppr_copy,
    _empty_copy,
    _insert_ordered,
    _local,
    _ppr,
    _text_run,
    _track_delete,
    _visible_text,
    _w,
)
from .table_grid import NewRow
from .table_layout import grid_widths, kept_rows, row_layout

_TBLPR_EX_FIRST = ("tblPrEx",)
# Children of <w:trPr> in schema order (CT_TrPr).
_TRPR_ORDER = [
    "cnfStyle", "divId", "gridBefore", "gridAfter", "wBefore", "wAfter", "cantSplit", "trHeight",
    "tblHeader", "tblCellSpacing", "jc", "hidden", "ins", "del", "trPrChange",
]
# Children of <w:tcPr> in schema order (CT_TcPr).
_TCPR_ORDER = [
    "cnfStyle", "tcW", "gridSpan", "hMerge", "vMerge", "tcBorders", "shd", "noWrap", "tcMar", "textDirection",
    "tcFitText", "vAlign", "hideMark", "headers", "cellIns", "cellDel", "cellMerge", "tcPrChange",
]


def find_table(doc: StructureDocument, position: int, para_ids: list[str]):
    """The body-level ``<w:tbl>`` holding ``para_ids`` (the model table's paragraphs), else the ``position``-th."""
    tables = [c for c in doc.body if _local(c) == "tbl" and kept_rows(c)]
    wanted = set(para_ids)
    for tbl in tables:
        if any(p.get(PARA_ID) in wanted for p in tbl.iter(_w("p"))):
            return tbl
    if 0 <= position < len(tables):
        return tables[position]
    raise StructureError("not_found", "The table was not found in the document.")


def _tr_pr(tr, create: bool = True):
    tr_pr = tr.find(_w("trPr"))
    if tr_pr is None and create:
        tr_pr = tr.makeelement(_w("trPr"), {})
        ex = tr.find(_w("tblPrEx"))
        if ex is not None:
            ex.addnext(tr_pr)
        else:
            tr.insert(0, tr_pr)
    return tr_pr


def _drop_if_empty(el) -> None:
    if el is not None and len(el) == 0 and el.getparent() is not None:
        el.getparent().remove(el)


def _cell_paragraphs(tc) -> list:
    return tc.findall(_w("p"))


def _vmerge(tc):
    tc_pr = tc.find(_w("tcPr"))
    return tc_pr.find(_w("vMerge")) if tc_pr is not None else None


def _cell_at(tr, grid_col: int):
    for cell in row_layout(tr):
        if cell.grid_col == grid_col:
            return cell
    return None


def _neighbour_rows(tbl, tr) -> tuple[Optional[object], Optional[object]]:
    rows = kept_rows(tbl)
    i = rows.index(tr)
    return (rows[i - 1] if i > 0 else None), (rows[i + 1] if i + 1 < len(rows) else None)


# --------------------------------------------------------------------------- #
# Deleting rows
# --------------------------------------------------------------------------- #

def track_delete_row(tr, doc: StructureDocument) -> None:
    """Mark the row, its text and its paragraph marks as deleted."""
    _insert_ordered(_tr_pr(tr), tr.makeelement(_w("del"), doc.revision_attrs()), _TRPR_ORDER)
    for tc in tr.findall(_w("tc")):
        for p in _cell_paragraphs(tc):
            _track_delete(p, doc)


def _has_text(paragraphs: list) -> bool:
    return any(_visible_text(p).strip() for p in paragraphs)


def remove_row(tbl, tr) -> list[int]:
    """Remove the row; returns the grid columns whose merged-cell text moved to the row below.

    Removing a table's last row removes the table, as Word does when such deletions are accepted.
    """
    above, below = _neighbour_rows(tbl, tr)
    moved = []
    for cell in row_layout(tr):
        if cell.v_merge is None:
            continue
        nxt = _cell_at(below, cell.grid_col) if below is not None else None
        continues_below = nxt is not None and nxt.v_merge == "continue"
        if cell.v_merge == "restart" and continues_below:
            _vmerge(nxt.tc).set(_w("val"), "restart")
            paragraphs = _cell_paragraphs(cell.tc)
            if _has_text(paragraphs):
                target = _cell_paragraphs(nxt.tc)
                if not _has_text(target):
                    for p in target:
                        nxt.tc.remove(p)
                    anchor = nxt.tc.find(_w("tcPr"))
                    for p in paragraphs:
                        if anchor is not None:
                            anchor.addnext(p)
                        else:
                            nxt.tc.insert(0, p)
                        anchor = p
                else:
                    for p in reversed(paragraphs):
                        target[0].addprevious(p)
                moved.append(cell.grid_col)
            after = _neighbour_rows(tbl, below)[1]
            after_cell = _cell_at(after, cell.grid_col) if after is not None else None
            if after_cell is None or after_cell.v_merge != "continue":
                _remove_vmerge(nxt.tc)
        elif cell.v_merge == "continue" and not continues_below and above is not None:
            prev = _cell_at(above, cell.grid_col)
            if prev is not None and prev.v_merge == "restart":
                _remove_vmerge(prev.tc)
    tbl.remove(tr)
    if tbl.find(_w("tr")) is None and tbl.getparent() is not None:
        tbl.getparent().remove(tbl)
    return moved


def _remove_vmerge(tc) -> None:
    vm = _vmerge(tc)
    if vm is not None:
        tc_pr = vm.getparent()
        tc_pr.remove(vm)
        _drop_if_empty(tc_pr)


# --------------------------------------------------------------------------- #
# Inserting rows
# --------------------------------------------------------------------------- #

def _new_paragraph(ref_p, text: str, doc: StructureDocument):
    p = _empty_copy(ref_p, doc)
    ref_ppr = _ppr(ref_p, create=False)
    ppr = _clean_ppr_copy(ref_ppr) if ref_ppr is not None else p.makeelement(_w("pPr"), {})
    p.append(ppr)
    if text:
        run = _text_run(p, text)
        mark_rpr = ppr.find(_w("rPr"))
        if mark_rpr is not None:
            rpr = copy.deepcopy(mark_rpr)
            rpr.tag = _w("rPr")
            run.insert(0, rpr)
        if doc.track:
            wrapper = p.makeelement(_w("ins"), doc.revision_attrs())
            wrapper.append(run)
            p.append(wrapper)
        else:
            p.append(run)
    if doc.track:
        _add_mark(p, "ins", doc)
    if len(ppr) == 0:
        p.remove(ppr)
    return p


def _new_tc_pr(ref_tc, grid_col: int, span: int, continue_merge: bool, widths: list[int]):
    ref_pr = ref_tc.find(_w("tcPr")) if ref_tc is not None else None
    tc_pr = copy.deepcopy(ref_pr) if ref_pr is not None else None
    if tc_pr is None:
        from lxml import etree

        tc_pr = etree.Element(_w("tcPr"))
    for name in ("gridSpan", "hMerge", "vMerge", "cellIns", "cellDel", "cellMerge", "tcPrChange"):
        for el in tc_pr.findall(_w(name)):
            tc_pr.remove(el)
    tc_w = tc_pr.find(_w("tcW"))
    if tc_w is not None and tc_w.get(_w("type"), "dxa") == "dxa" and len(widths) >= grid_col + span:
        tc_w.set(_w("w"), str(sum(widths[grid_col:grid_col + span])))
    if span > 1:
        _insert_ordered(tc_pr, tc_pr.makeelement(_w("gridSpan"), {_w("val"): str(span)}), _TCPR_ORDER)
    if continue_merge:
        _insert_ordered(tc_pr, tc_pr.makeelement(_w("vMerge"), {}), _TCPR_ORDER)
    return tc_pr


def build_row(doc: StructureDocument, tbl, ref_tr, new_row: NewRow):
    """A new ``<w:tr>`` copying ``ref_tr``'s row, cell and paragraph formatting."""
    tr = ref_tr.makeelement(_w("tr"), dict(ref_tr.attrib))
    if tr.get(PARA_ID) is not None:
        tr.set(PARA_ID, doc.new_para_id())
    if tr.get(TEXT_ID) is not None:
        tr.set(TEXT_ID, doc.new_text_id())
    ex = ref_tr.find(_w("tblPrEx"))
    if ex is not None:
        tr.append(copy.deepcopy(ex))
    ref_pr = ref_tr.find(_w("trPr"))
    tr_pr = copy.deepcopy(ref_pr) if ref_pr is not None else tr.makeelement(_w("trPr"), {})
    for name in ("ins", "del", "trPrChange", "gridBefore", "gridAfter", "wBefore", "wAfter", "tblHeader"):
        for el in tr_pr.findall(_w(name)):
            tr_pr.remove(el)
    if new_row.header:
        _insert_ordered(tr_pr, tr_pr.makeelement(_w("tblHeader"), {}), _TRPR_ORDER)
    if doc.track:
        _insert_ordered(tr_pr, tr_pr.makeelement(_w("ins"), doc.revision_attrs()), _TRPR_ORDER)
    if len(tr_pr):
        tr.append(tr_pr)
    widths = grid_widths(tbl)
    ref_cells = row_layout(ref_tr)
    for new in new_row.cells:
        ref = next(
            (c for c in ref_cells if c.grid_col <= new.grid_col < c.grid_col + c.span),
            ref_cells[-1] if ref_cells else None,
        )
        tc = tr.makeelement(_w("tc"), {})
        tc.append(_new_tc_pr(ref.tc if ref else None, new.grid_col, new.span, new.continue_merge, widths))
        ref_p = _cell_paragraphs(ref.tc)[0] if ref is not None else tr.makeelement(_w("p"), {})
        for text in new.paragraphs or [""]:
            tc.append(_new_paragraph(ref_p, text, doc))
        tr.append(tc)
    return tr


# --------------------------------------------------------------------------- #
# Applying an edit, deleting a table, resolving row changes
# --------------------------------------------------------------------------- #

def apply_row_changes(doc: StructureDocument, tbl, deleted_rows: list[int], new_rows: list[NewRow]) -> list[tuple[int, int]]:
    """Insert ``new_rows`` and delete ``deleted_rows`` (0-based rows of the table as read).

    Returns ``(row, grid_col)`` of merged cells whose text moved to the row below.
    """
    rows = kept_rows(tbl)
    last_after: dict[int, object] = {}
    for new in new_rows:
        anchor = rows[new.anchor]
        tr = build_row(doc, tbl, anchor, new)
        if new.before:
            anchor.addprevious(tr)
        else:
            last_after.get(new.anchor, anchor).addnext(tr)
            last_after[new.anchor] = tr
    moved = []
    for r in sorted(deleted_rows, reverse=True):
        if doc.track:
            track_delete_row(rows[r], doc)
        else:
            moved.extend((r, g) for g in remove_row(tbl, rows[r]))
    return moved


def delete_table_xml(doc: StructureDocument, tbl) -> None:
    if doc.track:
        for tr in kept_rows(tbl):
            track_delete_row(tr, doc)
    else:
        doc.body.remove(tbl)


def _unwrap(el) -> None:
    parent = el.getparent()
    for child in list(el):
        el.addprevious(child)
    parent.remove(el)


def _row_text_changes(tr, tag: str, author: str) -> list:
    """The row's ``w:{tag}`` text revisions by ``author`` (not paragraph-mark records)."""
    found = []
    for tc in tr.findall(_w("tc")):
        for p in _cell_paragraphs(tc):
            for el in p.iter(_w(tag)):
                if el.getparent().tag != _w("rPr") and el.get(_w("author"), "") == author:
                    found.append(el)
    return found


def _drop_marks(tr, tag: str) -> None:
    for tc in tr.findall(_w("tc")):
        for p in _cell_paragraphs(tc):
            ppr = _ppr(p, create=False)
            rpr = ppr.find(_w("rPr")) if ppr is not None else None
            if rpr is None:
                continue
            for el in rpr.findall(_w(tag)):
                rpr.remove(el)
            _drop_if_empty(rpr)
            _drop_if_empty(ppr)


def resolve_row_xml(tbl, tr, action: str) -> None:
    """Accept or reject the row's tracked insertion or deletion, with its text and paragraph marks."""
    tr_pr = _tr_pr(tr, create=False)
    record = next((el for el in (tr_pr if tr_pr is not None else []) if _local(el) in ("ins", "del")), None)
    if record is None:
        return
    kind, author = _local(record), record.get(_w("author"), "")
    if (kind, action) in (("del", "accept"), ("ins", "reject")):
        remove_row(tbl, tr)
        return
    tr_pr.remove(record)
    _drop_if_empty(tr_pr)
    _drop_marks(tr, kind)
    for el in _row_text_changes(tr, kind, author):
        if el.getparent() is None:
            continue
        if kind == "del":
            for t in el.iter(_w("delText")):
                t.tag = _w("t")
            for t in el.iter(_w("delInstrText")):
                t.tag = _w("instrText")
        _unwrap(el)
