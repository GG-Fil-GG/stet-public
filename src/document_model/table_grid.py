"""The table grid: a table as text the agent reads and edits (Stage 3 M5).

Every row lists every grid column. ``<`` marks a position merged with the cell
to its left (``w:gridSpan``), ``^`` one merged with the cell above (``w:vMerge``
continuation) and ``·`` a position with no cell. A cell's paragraphs are
separated by ``<br>``. Rows are ``r1``, ``r2``… and grid columns ``c1``, ``c2``…;
a ``version`` (a hash of the table) guards these positional ids.

``plan_table_edit`` compares an edited grid with the table by these ids and
returns the changes, or raises ``GridError`` naming the row and column.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Optional

from .serializer_common import TEXT_BOX_MARKER_RE

if TYPE_CHECKING:
    from .model import DocumentModel, Table, TableCell

LEFT, UP, GAP = "<", "^", "·"
_MARKERS = (LEFT, UP, GAP)
_BR_RE = re.compile(r"<br\s*/?>", re.IGNORECASE)
_ROW_ID_RE = re.compile(r"^(?:r(\d+)|(new))\b", re.IGNORECASE)
_SEPARATOR_RE = re.compile(r"^:?-+:?$")
_RANGE_RE = re.compile(r"^\s*r?(\d+)\s*(?:-|–|to)\s*r?(\d+)\s*$", re.IGNORECASE)
_CITATION_RE = re.compile(r"\[CITATION_\d+\]")
_UNESCAPE = {"\\": "\\", "|": "|", "n": "\n", "<": "<", "^": "^", "·": "·"}
_CHANGE_NOUN = {"deleted": "deletion", "inserted": "insertion"}


class GridError(Exception):
    """An edited grid was refused; ``code`` matches the agent's ToolError codes."""

    def __init__(self, message: str, code: str = "invalid_argument") -> None:
        super().__init__(message)
        self.code = code
        self.message = message


# --------------------------------------------------------------------------- #
# Ids and layout
# --------------------------------------------------------------------------- #

def tables_of(model: "DocumentModel") -> list:
    from .model import Table

    return [e for e in model.body.elements if isinstance(e, Table)]


def table_cell_ref(model: "DocumentModel", para_id: str) -> Optional[dict]:
    """``{"table": "t2", "row": "r3", "column": "c2"}`` for a table cell paragraph, else None."""
    for t, table in enumerate(tables_of(model), 1):
        located = table.locate(para_id)
        if located is not None:
            r, c, _ = located
            return {"table": f"t{t}", "row": f"r{r + 1}", "column": f"c{table.rows[r][c].grid_col + 1}"}
    return None


@dataclass
class Slot:
    """One grid position: the start of a cell, or covered by a merge, or empty."""

    kind: str  # "cell", "left", "up" or "gap"
    cell: Optional["TableCell"] = None


def table_slots(table: "Table") -> list[list[Slot]]:
    width = table.grid_width
    out = []
    for row in table.rows:
        slots = [Slot("gap") for _ in range(width)]
        for cell in row:
            for g in range(cell.grid_col, min(width, cell.grid_col + cell.span)):
                if cell.v_merge == "continue":
                    slots[g] = Slot("up", cell)
                else:
                    slots[g] = Slot("cell" if g == cell.grid_col else "left", cell)
        out.append(slots)
    return out


def cell_texts(cell: "TableCell") -> list[str]:
    return [p.plain_text for p in cell.paragraphs]


def table_version(table: "Table") -> str:
    digest = hashlib.sha1(repr(table.grid_width).encode("utf-8"))
    for r, row in enumerate(table.rows):
        change = table.row_changes[r]
        digest.update(repr((
            change["kind"] if change else None,
            r in table.header_rows,
            [(c.grid_col, c.span, c.v_merge, [(p.para_id, p.plain_text) for p in c.paragraphs]) for c in row],
        )).encode("utf-8"))
    return digest.hexdigest()[:8]


def row_label(table: "Table", r: int) -> str:
    label = f"r{r + 1}"
    if r in table.header_rows:
        label += " (header)"
    change = table.row_changes[r]
    if change:
        label += f" ({change['kind']})"
    return label


# --------------------------------------------------------------------------- #
# Rendering
# --------------------------------------------------------------------------- #

def escape_text(text: str) -> str:
    out = text.replace("\\", "\\\\").replace("|", "\\|").replace("\n", "\\n")
    return _BR_RE.sub(lambda m: "\\" + m.group(0), out)


def render_cell(texts: list[str]) -> str:
    joined = "<br>".join(escape_text(t) for t in texts)
    return "\\" + joined if joined in _MARKERS else joined


def render_grid(table: "Table", table_id: str, start: int, end: int, version: str) -> str:
    """The grid for rows ``start``..``end`` (0-based, inclusive)."""
    width = table.grid_width
    lines = [
        f"Table {table_id} · {width} columns · rows r{start + 1}-r{end + 1} of {table.row_count} · version {version}",
        "| id | " + " | ".join(f"c{g + 1}" for g in range(width)) + " |",
        "|" + "---|" * (width + 1),
    ]
    slots = table_slots(table)
    for r in range(start, end + 1):
        cells = []
        for slot in slots[r]:
            if slot.kind == "cell":
                cells.append(render_cell(cell_texts(slot.cell)))
            else:
                cells.append({"left": LEFT, "up": UP, "gap": GAP}[slot.kind])
        lines.append(f"| {row_label(table, r)} | " + " | ".join(cells) + " |")
    return "\n".join(lines)


# --------------------------------------------------------------------------- #
# Parsing
# --------------------------------------------------------------------------- #

@dataclass
class GridCell:
    kind: str  # "text", "left", "up" or "gap"
    paragraphs: list[str] = field(default_factory=list)


@dataclass
class GridRow:
    row: Optional[int]  # 0-based existing row, None for a new row
    cells: list[GridCell]
    label: str


def _split_cells(line: str) -> list[str]:
    cells, current, i = [], [], 0
    while i < len(line):
        ch = line[i]
        if ch == "\\" and i + 1 < len(line):
            current.append(line[i:i + 2])
            i += 2
            continue
        if ch == "|":
            cells.append("".join(current))
            current = []
        else:
            current.append(ch)
        i += 1
    cells.append("".join(current))
    if cells and not cells[0].strip():
        cells = cells[1:]
    if cells and not cells[-1].strip():
        cells = cells[:-1]
    return cells


def parse_cell(raw: str) -> GridCell:
    text = raw.strip()
    if text == LEFT:
        return GridCell("left")
    if text == UP:
        return GridCell("up")
    if text == GAP:
        return GridCell("gap")
    paragraphs, current, i = [], [], 0
    while i < len(text):
        ch = text[i]
        if ch == "\\" and i + 1 < len(text):
            nxt = text[i + 1]
            current.append(_UNESCAPE.get(nxt, ch + nxt))
            i += 2
            continue
        br = _BR_RE.match(text, i)
        if br:
            paragraphs.append("".join(current).strip())
            current = []
            i = br.end()
            continue
        current.append(ch)
        i += 1
    paragraphs.append("".join(current).strip())
    return GridCell("text", paragraphs)


def parse_grid(text: str) -> tuple[list[str], list[GridRow]]:
    """The column ids of the header line and the rows of an edited grid."""
    columns: Optional[list[str]] = None
    rows: list[GridRow] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or not stripped.startswith("|"):
            continue
        cells = _split_cells(stripped)
        if not cells:
            continue
        first = cells[0].strip()
        if columns is None:
            if first.lower() != "id":
                raise GridError(
                    "The grid needs its header line first: | id | c1 | c2 | … (copy it from read_table)."
                )
            columns = [c.strip().lower() for c in cells[1:]]
            continue
        if all(_SEPARATOR_RE.match(c.strip()) for c in cells):
            continue
        match = _ROW_ID_RE.match(first)
        if not match:
            raise GridError(f"Row '{first}': each row starts with its id (r1, r2, …) or new.")
        row = int(match.group(1)) - 1 if match.group(1) else None
        rows.append(GridRow(row, [parse_cell(c) for c in cells[1:]], first.split()[0].lower()))
    if columns is None:
        raise GridError("The grid has no header line (| id | c1 | c2 | …); copy the grid from read_table.")
    return columns, rows


def parse_row_range(rows: Optional[str], row_count: int) -> tuple[int, int]:
    """0-based inclusive slice for ``rows`` ("r10-r59"); the whole table when None."""
    if rows is None or not str(rows).strip():
        return 0, row_count - 1
    match = _RANGE_RE.match(str(rows))
    if not match:
        raise GridError(f"rows must look like 'r10-r59' (got '{rows}').")
    start, end = int(match.group(1)) - 1, int(match.group(2)) - 1
    if not 0 <= start <= end < row_count:
        raise GridError(f"rows {rows} is outside the table (rows r1-r{row_count}).")
    return start, end


# --------------------------------------------------------------------------- #
# Planning an edit
# --------------------------------------------------------------------------- #

@dataclass
class CellEdit:
    row: int
    grid_col: int
    para_id: str
    old_text: str
    new_text: str

    @property
    def ref(self) -> str:
        return f"r{self.row + 1} c{self.grid_col + 1}"


@dataclass
class NewCell:
    grid_col: int
    span: int
    continue_merge: bool
    paragraphs: list[str]


@dataclass
class NewRow:
    anchor: int  # 0-based existing row the new row goes next to
    before: bool
    cells: list[NewCell]
    header: bool = False

    @property
    def where(self) -> str:
        return f"{'before' if self.before else 'after'} r{self.anchor + 1}"


@dataclass
class TablePlan:
    cell_edits: list[CellEdit] = field(default_factory=list)
    deleted_rows: list[int] = field(default_factory=list)
    new_rows: list[NewRow] = field(default_factory=list)

    @property
    def changes_rows(self) -> bool:
        return bool(self.deleted_rows or self.new_rows)

    @property
    def empty(self) -> bool:
        return not (self.cell_edits or self.changes_rows)


def _merge_extent(table: "Table", r: int, cell: "TableCell") -> bool:
    """Whether ``cell`` (row ``r``) is part of a vertical merge reaching another row."""
    if cell.v_merge == "continue":
        return True
    if cell.v_merge == "restart" and r + 1 < table.row_count:
        below = table.cell_at(r + 1, cell.grid_col)
        return below is not None and below.v_merge == "continue" and below.grid_col == cell.grid_col
    return False


def _row_paragraph_ids(table: "Table", r: int) -> set[str]:
    return {p.para_id for cell in table.rows[r] for p in cell.paragraphs}


def _check_existing_row(table: "Table", slots: list[list[Slot]], grid_row: GridRow, plan: TablePlan) -> None:
    r = grid_row.row
    ref = f"r{r + 1}"
    width = table.grid_width
    if len(grid_row.cells) != width:
        raise GridError(
            f"Row {ref} has {len(grid_row.cells)} cells; the table has {width} columns. Every row lists every "
            "column, with < and ^ where cells are merged."
        )
    pending = table.row_changes[r]
    edits = []
    for g, (slot, new) in enumerate(zip(slots[r], grid_row.cells)):
        at = f"{ref} c{g + 1}"
        if slot.kind == "cell" and new.kind in ("left", "up"):
            raise GridError(
                f"{at}: merging cells is not supported yet. Keep the cell (its text, or empty) and leave the "
                "merge to the user in Word."
            )
        if slot.kind in ("left", "up") and new.kind != slot.kind:
            marker = LEFT if slot.kind == "left" else UP
            raise GridError(
                f"{at} is part of a merged cell (shown as {marker}). Splitting cells is not supported yet; keep "
                f"the {marker}."
            )
        if slot.kind == "gap" and new.kind != "gap":
            raise GridError(f"{at} has no cell in this row (shown as ·); keep the ·.")
        if slot.kind != "cell":
            continue
        old = cell_texts(slot.cell)
        if len(new.paragraphs) != len(old):
            raise GridError(
                f"{at} has {len(old)} paragraph(s) (separated by <br>); the edited cell has "
                f"{len(new.paragraphs)}. Adding or removing paragraphs in a cell is not supported; keep the same "
                "number of <br>."
            )
        for para, old_text, new_text in zip(slot.cell.paragraphs, old, new.paragraphs):
            if new_text != old_text.strip():
                edits.append(CellEdit(r, g, para.para_id, old_text, new_text))
    if pending and edits:
        raise GridError(
            f"{ref} has a pending tracked {_CHANGE_NOUN[pending['kind']]} and cannot be changed; keep its line as it is "
            "(resolve it first only if the user asks)."
        )
    plan.cell_edits.extend(edits)


def _new_row(table: "Table", grid_row: GridRow, anchor: int, before: bool) -> NewRow:
    width = table.grid_width
    where = f"New row {'before' if before else 'after'} r{anchor + 1}"
    if len(grid_row.cells) != width:
        raise GridError(f"{where} has {len(grid_row.cells)} cells; the table has {width} columns.")
    above = anchor - 1 if before else anchor
    below = anchor if before else anchor + 1
    inside: dict[int, "TableCell"] = {}
    if 0 <= above and below < table.row_count:
        for cell in table.rows[above]:
            if cell.v_merge not in ("restart", "continue"):
                continue
            nxt = table.cell_at(below, cell.grid_col)
            if nxt is not None and nxt.v_merge == "continue" and nxt.grid_col == cell.grid_col:
                for g in range(cell.grid_col, min(width, cell.grid_col + cell.span)):
                    inside[g] = cell
    cells: list[NewCell] = []
    for g, new in enumerate(grid_row.cells):
        at = f"{where}, c{g + 1}"
        if g in inside:
            if new.kind != "up":
                raise GridError(
                    f"{at} is inside a cell merged down the rows; as in Word, the new row's cell joins the merge: "
                    "write ^ there."
                )
            merged = inside[g]
            if g == merged.grid_col:
                cells.append(NewCell(g, merged.span, True, [""]))
            continue
        if new.kind == "up":
            raise GridError(f"{at}: ^ is only for a new row inserted inside a cell merged down the rows.")
        if new.kind == "gap":
            raise GridError(f"{at}: a new row has a cell in every column (no ·).")
        if new.kind == "left":
            if not cells or cells[-1].continue_merge or cells[-1].grid_col + cells[-1].span != g:
                raise GridError(f"{at}: < must follow a cell with text (or an empty cell) to its left.")
            cells[-1].span += 1
            continue
        for text in new.paragraphs:
            if _CITATION_RE.search(text) or TEXT_BOX_MARKER_RE.search(text):
                raise GridError(
                    f"{at}: a new row cannot carry [CITATION_n] or [TEXT_BOX_n] markers; insert the text without "
                    "them and tell the user which citations to add in Word."
                )
        cells.append(NewCell(g, 1, False, new.paragraphs))
    header = below < table.row_count and below in table.header_rows
    return NewRow(anchor, before, cells, header)


def plan_table_edit(
    table: "Table",
    grid_text: str,
    start: int,
    end: int,
    *,
    track: bool,
    commented_para_ids: set[str],
) -> TablePlan:
    """The changes ``grid_text`` makes to rows ``start``..``end`` (0-based) of ``table``."""
    columns, grid_rows = parse_grid(grid_text)
    expected = [f"c{g + 1}" for g in range(table.grid_width)]
    if columns != expected:
        raise GridError(
            f"The header line must list the table's columns as read ({' | '.join(expected)}). Adding, removing or "
            "reordering columns is not supported yet."
        )
    slots = table_slots(table)
    plan = TablePlan()
    listed: list[int] = []
    for grid_row in grid_rows:
        if grid_row.row is None:
            continue
        r = grid_row.row
        if not start <= r <= end:
            raise GridError(
                f"Row r{r + 1} is outside the rows this edit covers (r{start + 1}-r{end + 1}); give rows= as "
                "read_table returned it."
            )
        if r in listed:
            raise GridError(f"Row r{r + 1} appears more than once.")
        if listed and r < listed[-1]:
            raise GridError(f"Row r{r + 1} is out of order. Moving rows is not supported; keep the rows in order.")
        listed.append(r)
        _check_existing_row(table, slots, grid_row, plan)

    plan.deleted_rows = [r for r in range(start, end + 1) if r not in listed]
    for r in plan.deleted_rows:
        ref = f"r{r + 1}"
        if table.row_changes[r]:
            raise GridError(
                f"{ref} has a pending tracked change; keep its line (resolve it first only if the user asks)."
            )
        merged = next((c for c in table.rows[r] if _merge_extent(table, r, c)), None)
        if merged is not None and track:
            raise GridError(
                f"{ref} holds part of a cell merged down the rows (c{merged.grid_col + 1}). Word cannot track "
                "deleting such a row, so it is refused with tracking on: make it with track_changes=false, or leave "
                "it to the user in Word.",
                code="unsupported",
            )
        if not track and _row_paragraph_ids(table, r) & commented_para_ids:
            raise GridError(
                f"{ref} holds the start or end of a comment. Delete it tracked, or remove the comment first.",
                code="unsupported",
            )
    if not track and len(plan.deleted_rows) == table.row_count:
        raise GridError("Every row would be removed; use delete_table to delete the table.")

    previous: Optional[int] = None
    pending_new: list[GridRow] = []
    for grid_row in grid_rows:
        if grid_row.row is None:
            pending_new.append(grid_row)
            continue
        for new in pending_new:
            if previous is None:
                plan.new_rows.append(_new_row(table, new, grid_row.row, before=True))
            else:
                plan.new_rows.append(_new_row(table, new, previous, before=False))
        pending_new = []
        previous = grid_row.row
    for new in pending_new:
        if previous is not None:
            plan.new_rows.append(_new_row(table, new, previous, before=False))
        else:
            plan.new_rows.append(_new_row(table, new, start, before=True))
    return plan
