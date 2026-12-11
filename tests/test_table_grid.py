"""Stage 3 M5a: the table grid — reading tables, editing cell text and rows, deleting tables."""

import re
import zipfile
from pathlib import Path

import pytest
from lxml import etree

from src.agent import table_tools, tools
from src.agent.errors import ToolError
from src.agent.registry import TOOLS
from src.document_model import DocumentModel, Table, TableCell, parse_docx
from src.document_model.paragraph import Paragraph, Run
from src.document_model.table_grid import (
    GridError,
    escape_text,
    parse_cell,
    parse_grid,
    parse_row_range,
    render_cell,
    table_cell_ref,
    table_version,
)
from src.document_model.table_layout import grid_widths, is_header_row, kept_rows, row_change, row_layout
from tests.docx_structure import structural_problems
from tests.test_h16_fixes import AUTHOR, _field
from tests.test_h9_fixes import _r
from tests.test_support import TEST_DOCX, require_synthetic_file
from tests.test_tabs_breaks import _save, _with_document_xml

DATE = "2026-01-05T10:00:00Z"
W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_ids = iter(range(0x2A000001, 0x2A000FFF))


def _pid() -> str:
    return f"{next(_ids):08X}"


def _p(text: str = "", inner: str | None = None, pid: str | None = None) -> str:
    body = inner if inner is not None else (_r(text) if text else "")
    return f'<w:p w14:paraId="{pid or _pid()}" w14:textId="77777777">{body}</w:p>'


def _tc(*paras: str, span: int = 1, vmerge: str | None = None) -> str:
    props = f'<w:tcW w:w="{2000 * span}" w:type="dxa"/>'
    if span > 1:
        props += f'<w:gridSpan w:val="{span}"/>'
    if vmerge == "restart":
        props += '<w:vMerge w:val="restart"/>'
    elif vmerge == "continue":
        props += "<w:vMerge/>"
    return f"<w:tc><w:tcPr>{props}</w:tcPr>{''.join(paras) or _p()}</w:tc>"


def _tr(*cells: str, tr_pr: str = "") -> str:
    return f"<w:tr>{f'<w:trPr>{tr_pr}</w:trPr>' if tr_pr else ''}{''.join(cells)}</w:tr>"


def _tbl(cols: int, *rows: str) -> str:
    grid = "".join('<w:gridCol w:w="2000"/>' for _ in range(cols))
    return f'<w:tbl><w:tblPr><w:tblW w:w="0" w:type="auto"/></w:tblPr><w:tblGrid>{grid}</w:tblGrid>{"".join(rows)}</w:tbl>'


def _deleted_p(text: str, n: int) -> str:
    return _p(inner=(
        f'<w:pPr><w:rPr><w:del w:id="{n}" w:author="Reviewer" w:date="{DATE}"/></w:rPr></w:pPr>'
        f'<w:del w:id="{n + 1}" w:author="Reviewer" w:date="{DATE}"><w:r><w:delText>{text}</w:delText></w:r></w:del>'
    ))


def _inserted_p(text: str, n: int) -> str:
    return _p(inner=(
        f'<w:pPr><w:rPr><w:ins w:id="{n}" w:author="Reviewer" w:date="{DATE}"/></w:rPr></w:pPr>'
        f'<w:ins w:id="{n + 1}" w:author="Reviewer" w:date="{DATE}">{_r(text)}</w:ins>'
    ))


CAPTION = "Table 1. Baseline characteristics"
AGE_PLACEBO, CITED = "2A100001", "2A100002"
MULTI_1, MULTI_2 = "2A100003", "2A100004"
AFTER = "2A100009"

SIMPLE = _tbl(
    3,
    _tr(_tc(_p("Characteristic")), _tc(_p("Placebo")), _tc(_p("Treated")), tr_pr="<w:tblHeader/>"),
    _tr(_tc(_p("Age, years")), _tc(_p("52 (8)", pid=AGE_PLACEBO)), _tc(_p(inner=_r("49 (9) ") + _field(AUTHOR), pid=CITED))),
    _tr(_tc(_p("Female, n (%)")), _tc(_p("610 (58)")), _tc(_p("590 (57)"))),
    _tr(_tc(_p("Weight, kg")), _tc(_p("70")), _tc(_p("72"))),
)
MERGED = _tbl(
    3,
    _tr(_tc(_p("Head"), span=2), _tc(_p("P"))),
    _tr(_tc(_p("Merged A"), vmerge="restart"), _tc(_p("B2")), _tc(_p("C2"))),
    _tr(_tc(vmerge="continue"), _tc(_p("B3")), _tc(_p("C3"))),
    _tr(_tc(vmerge="continue"), _tc(_p("B4")), _tc(_p("C4"))),
    _tr(_tc(_p("A5")), _tc(_p("B5")), _tc(_p("C5"))),
)
UNEVEN = _tbl(
    3,
    _tr(_tc(_p("X")), _tc(_p("Y")), tr_pr='<w:gridBefore w:val="1"/>'),
    _tr(_tc(_p("a | b")), _tc(_p("&lt;")), _tc(_p("c1", pid=MULTI_1), _p("c2", pid=MULTI_2))),
)
TRACKED = _tbl(
    2,
    _tr(_tc(_p("k1")), _tc(_p("k2"))),
    _tr(_tc(_deleted_p("d1", 101)), _tc(_deleted_p("d2", 103)),
        tr_pr=f'<w:del w:id="100" w:author="Reviewer" w:date="{DATE}"/>'),
    _tr(_tc(_inserted_p("i1", 201)), _tc(_inserted_p("i2", 203)),
        tr_pr=f'<w:ins w:id="200" w:author="Reviewer" w:date="{DATE}"/>'),
    _tr(_tc(_p("k3")), _tc(_p("k4"))),
)
BODY = (
    _p(CAPTION) + SIMPLE + _p("Merged table") + MERGED + _p("Uneven table") + UNEVEN + _p("Tracked table")
    + TRACKED + _p("Paragraph after the tables.", pid=AFTER)
)


@pytest.fixture
def grid_docx(tmp_path):
    def transform(xml: str) -> str:
        start = xml.index("<w:body>") + len("<w:body>")
        return xml[:start] + BODY + xml[start:]
    return _with_document_xml(require_synthetic_file(TEST_DOCX), tmp_path / "grid.docx", transform)


@pytest.fixture
def model(grid_docx):
    return parse_docx(grid_docx)


@pytest.fixture
def state(tmp_path):
    return tmp_path / "state"


def _doc_xml(docx: Path) -> str:
    return zipfile.ZipFile(docx).read("word/document.xml").decode("utf-8")


def _saved_tables(model, tmp_path, name="out.docx"):
    out = _save(model, tmp_path / name)
    xml = _doc_xml(out)
    assert structural_problems(xml) == []
    root = etree.fromstring(xml.encode("utf-8"))
    return out, root.find(f"{{{W}}}body").findall(f"{{{W}}}tbl")


def _grid(model, table):
    read = table_tools.read_table(model, table)
    return read["grid"], read["version"]


def _without(grid: str, *row_ids: str) -> str:
    return "\n".join(line for line in grid.splitlines() if not any(line.startswith(f"| {r} ") for r in row_ids))


def _insert_after(grid: str, row_id: str, line: str) -> str:
    out = []
    for existing in grid.splitlines():
        out.append(existing)
        if existing.startswith(f"| {row_id} "):
            out.append(line)
    return "\n".join(out)


def _q(tag: str) -> str:
    return f"{{{W}}}{tag}"


def _texts(tr) -> list[str]:
    return ["".join(t.text or "" for t in tc.iter(_q("t"))) for tc in tr.findall(_q("tc"))]


def _deleted_texts(tr) -> list[str]:
    return ["".join(t.text or "" for t in tc.iter(_q("delText"))) for tc in tr.findall(_q("tc"))]


def _row_mark(tr):
    tr_pr = tr.find(_q("trPr"))
    if tr_pr is None:
        return None
    for tag in ("ins", "del"):
        if tr_pr.find(_q(tag)) is not None:
            return tag
    return None


def _para_marks(tr) -> set:
    marks = set()
    for p in tr.iter(_q("p")):
        rpr = p.find(f"{_q('pPr')}/{_q('rPr')}")
        for tag in ("ins", "del"):
            if rpr is not None and rpr.find(_q(tag)) is not None:
                marks.add(tag)
    return marks


# --------------------------------------------------------------------------- #
# Grid text
# --------------------------------------------------------------------------- #

class TestGridText:
    @pytest.mark.parametrize("texts", [
        ["plain"], ["a | b"], ["back\\slash"], ["line\nbreak"], ["literal <br> tag"], ["<"], ["^"], ["·"],
        ["<0.001"], ["one", "two", ""], ["tab\there"], [""],
    ])
    def test_cell_round_trips(self, texts):
        cell = parse_cell(render_cell(texts))
        assert cell.kind == "text"
        assert cell.paragraphs == [t.strip() for t in texts]

    def test_markers_and_escapes(self):
        assert parse_cell(" < ").kind == "left"
        assert parse_cell("^").kind == "up"
        assert parse_cell("·").kind == "gap"
        assert render_cell(["<"]) == "\\<"
        assert render_cell(["<0.001"]) == "<0.001"
        assert escape_text("a|b\\c\nd<br>") == "a\\|b\\\\c\\nd\\<br>"
        assert parse_cell("a<br/>b<BR >c").paragraphs == ["a", "b", "c"]
        assert parse_cell("keep \\d as is").paragraphs == ["keep \\d as is"]

    def test_parse_grid(self):
        columns, rows = parse_grid(
            "Table t1 · 2 columns\n| id | c1 | c2 |\n|---|:---:|\n| r1 (header) | A | B |\n\n| new | x | \\| |\n"
        )
        assert columns == ["c1", "c2"]
        assert [(r.row, r.label) for r in rows] == [(0, "r1"), (None, "new")]
        assert rows[1].cells[1].paragraphs == ["|"]

    @pytest.mark.parametrize("text, message", [
        ("| r1 | A |", "header line first"),
        ("no table here", "no header line"),
        ("| id | c1 |\n| row1 | A |", "starts with its id"),
    ])
    def test_parse_grid_errors(self, text, message):
        with pytest.raises(GridError, match=message):
            parse_grid(text)

    def test_row_range(self):
        assert parse_row_range(None, 5) == (0, 4)
        assert parse_row_range("r2-r3", 5) == (1, 2)
        assert parse_row_range("2–4", 5) == (1, 3)
        with pytest.raises(GridError, match="outside"):
            parse_row_range("r4-r9", 5)
        with pytest.raises(GridError, match="look like"):
            parse_row_range("rows two", 5)


# --------------------------------------------------------------------------- #
# Model, parser and layout
# --------------------------------------------------------------------------- #

class TestModel:
    def test_parser_records_layout(self, model):
        simple, merged, uneven, tracked = table_tools.tables_of(model)[:4]
        assert simple.header_rows == [0] and simple.grid_width == 3
        assert [(c.grid_col, c.span, c.v_merge) for c in merged.rows[0]] == [(0, 2, None), (2, 1, None)]
        assert [c.v_merge for c in (merged.rows[1][0], merged.rows[2][0], merged.rows[4][0])] == [
            "restart", "continue", None,
        ]
        assert [c.grid_col for c in uneven.rows[0]] == [1, 2]
        assert [ch and ch["kind"] for ch in tracked.row_changes] == [None, "deleted", "inserted", None]
        assert tracked.row_changes[1]["author"] == "Reviewer"

    def test_cell_at(self, model):
        merged = table_tools.tables_of(model)[1]
        assert merged.cell_at(0, 1) is merged.rows[0][0]
        assert table_tools.tables_of(model)[2].cell_at(0, 0) is None

    def test_round_trip_keeps_layout(self, model):
        restored = DocumentModel.from_dict(model.to_dict())
        assert [table_version(t) for t in table_tools.tables_of(restored)] == [
            table_version(t) for t in table_tools.tables_of(model)
        ]

    def test_pre_m5_shape_loads_with_one_cell_per_column(self):
        data = {"rows": [[{"paragraphs": [Paragraph(para_id="A", text_id="", runs=[Run(text="x")]).to_dict()]},
                          {"paragraphs": []}]]}
        table = Table.from_dict(data)
        assert [(c.grid_col, c.span, c.v_merge) for c in table.rows[0]] == [(0, 1, None), (1, 1, None)]
        assert table.row_changes == [None] and table.header_rows == [] and table.grid_width == 2

    def test_layout_helpers(self):
        tbl = etree.fromstring(
            f'<w:tbl xmlns:w="{W}"><w:tblGrid><w:gridCol w:w="100"/><w:gridCol/></w:tblGrid>'
            '<w:tr><w:trPr><w:gridBefore w:val="1"/><w:tblHeader w:val="0"/></w:trPr><w:tc><w:p/></w:tc></w:tr>'
            '<w:tr><w:trPr><w:tblHeader/><w:ins w:id="5" w:author="A" w:date="d"/></w:trPr>'
            '<w:tc><w:tcPr><w:gridSpan w:val="2"/><w:vMerge w:val="restart"/></w:tcPr><w:p/></w:tc></w:tr>'
            '<w:tr><w:tc/></w:tr></w:tbl>'
        )
        rows = kept_rows(tbl)
        assert len(rows) == 2
        assert [(c.grid_col, c.span, c.v_merge) for c in row_layout(rows[0])] == [(1, 1, None)]
        assert [(c.grid_col, c.span, c.v_merge) for c in row_layout(rows[1])] == [(0, 2, "restart")]
        assert [is_header_row(r) for r in rows] == [False, True]
        assert row_change(rows[0]) is None
        assert row_change(rows[1]) == {"kind": "inserted", "id": "5", "author": "A", "date": "d"}
        assert grid_widths(tbl) == [100, 0]


# --------------------------------------------------------------------------- #
# Reading
# --------------------------------------------------------------------------- #

class TestRead:
    def test_list_tables(self, model):
        listed = table_tools.list_tables(model)
        assert listed["count"] == 5  # the four above and the base document's own table
        first = listed["tables"][0]
        assert first == {
            "table": "t1", "rows": 4, "columns": 3, "first_row": "Characteristic | Placebo | Treated",
            "above": CAPTION,
        }

    def test_read_simple(self, model):
        read = table_tools.read_table(model, "t1")
        lines = read["grid"].splitlines()
        assert lines[0] == f"Table t1 · 3 columns · rows r1-r4 of 4 · version {read['version']}"
        assert lines[1] == "| id | c1 | c2 | c3 |"
        assert lines[3] == "| r1 (header) | Characteristic | Placebo | Treated |"
        assert lines[4].startswith("| r2 | Age, years | 52 (8) | 49 (9) [CITATION_")
        assert read["para_ids"]["r2"][1] == [AGE_PLACEBO]
        assert read["above"] == CAPTION and read["more_rows"] is False and read["row_count"] == 4

    def test_read_merged_uneven_and_tracked(self, model):
        merged = table_tools.read_table(model, "t2")["grid"].splitlines()
        assert merged[3] == "| r1 | Head | < | P |"
        assert merged[5] == "| r3 | ^ | B3 | C3 |"
        uneven = table_tools.read_table(model, "t3")["grid"].splitlines()
        assert uneven[3] == "| r1 | · | X | Y |"
        assert uneven[4] == "| r2 | a \\| b | \\< | c1<br>c2 |"
        tracked = table_tools.read_table(model, "t4")["grid"].splitlines()
        assert tracked[4] == "| r2 (deleted) |  |  |"
        assert tracked[5] == "| r3 (inserted) | i1 | i2 |"

    def test_paging_and_lookup_by_paragraph(self, model):
        read = table_tools.read_table(model, AGE_PLACEBO, start_row=2, max_rows=2)
        assert read["table"] == "t1" and read["rows"] == "r2-r3" and read["more_rows"] is True
        assert [line.split(" |")[0] for line in read["grid"].splitlines()[3:]] == ["| r2", "| r3"]

    @pytest.mark.parametrize("table, code", [("t9", "not_found"), ("FFFFFFFF", "not_found"), (AFTER, "invalid_argument")])
    def test_lookup_errors(self, model, table, code):
        with pytest.raises(ToolError) as err:
            table_tools.read_table(model, table)
        assert err.value.code == code

    def test_version_changes_with_text(self, model, state):
        before = table_version(table_tools.tables_of(model)[0])
        tools.edit_paragraph(model, AGE_PLACEBO, "53 (8)")
        assert table_version(table_tools.tables_of(model)[0]) != before

    def test_unchanged_round_trip_every_table(self, model, state):
        for t in ("t1", "t2", "t3", "t4", "t5"):
            grid, version = _grid(model, t)
            result = table_tools.edit_table(model, t, version, grid, state_dir=state)
            assert result["unchanged"] is True and result["version"] == version
        assert not state.exists()


class TestHints:
    def test_find_in_document(self, model):
        found = tools.find_in_document(model, "610 (58)")
        assert found["matches"][0]["table_cell"] == {"table": "t1", "row": "r3", "column": "c2"}
        assert "read_table" in found["note"]
        assert "note" not in tools.find_in_document(model, "Paragraph after")

    def test_read_paragraph(self, model):
        cell = tools.read_paragraph(model, MULTI_2)["table_cell"]
        assert cell["table"] == "t3" and cell["row_id"] == "r2" and cell["grid_column"] == 3
        assert cell["paragraph"] == 2
        y = tools.find_in_document(model, "Y")["matches"]
        y_cell = next(m for m in y if m["text"] == "Y")
        assert y_cell["table_cell"]["column"] == "c3"
        assert tools.read_paragraph(model, y_cell["para_id"])["table_cell"]["column"] == 2

    def test_list_comments(self, model):
        added = tools.add_comment(model, AGE_PLACEBO, 0, 2, "Check")
        thread = next(t for t in tools.list_comments(model)["threads"] if t["thread_id"] == added["thread_id"])
        assert thread["table"] == "t1" and "52 (8)" in thread["table_row"]

    def test_table_cell_ref(self, model):
        assert table_cell_ref(model, AFTER) is None


# --------------------------------------------------------------------------- #
# Editing cell text
# --------------------------------------------------------------------------- #

class TestCellText:
    def test_tracked_cell_edit(self, model, state, tmp_path):
        grid, version = _grid(model, "t1")
        result = table_tools.edit_table(model, "t1", version, grid.replace("52 (8)", "53 (8)"), state_dir=state)
        assert result["changes"] == ["changed r2 c2"]
        assert result["cell_warnings"] == {"r2 c2": {"altered_numbers": ["52"]}}
        assert "note" not in result
        assert model.get_paragraph(AGE_PLACEBO).plain_text == "53 (8)"
        out, _ = _saved_tables(model, tmp_path)
        para = re.search(rf'<w:p [^>]*w14:paraId="{AGE_PLACEBO}".*?</w:p>', _doc_xml(out)).group(0)
        assert re.search(r"<w:delText[^>]*>52", para) and re.search(r"<w:ins\b.*>53", para)

    def test_citation_kept_or_reported(self, model, state, tmp_path):
        grid, version = _grid(model, "t1")
        placeholder = re.search(r"\[CITATION_\d+\]", grid).group(0)
        edited = grid.replace(f"49 (9) {placeholder}", f"49 (10) {placeholder}")
        table_tools.edit_table(model, "t1", version, edited, state_dir=state)
        out, _ = _saved_tables(model, tmp_path)
        assert "ADDIN EN.CITE" in _doc_xml(out)
        grid, version = _grid(model, "t1")
        result = table_tools.edit_table(model, "t1", version, grid.replace(f" {placeholder}", ""), state_dir=state)
        assert result["cell_warnings"]["r2 c3"]["removed_citations"] == [placeholder]

    def test_untracked_and_multi_paragraph_cell(self, model, state):
        grid, version = _grid(model, "t3")
        result = table_tools.edit_table(
            model, "t3", version, grid.replace("c1<br>c2", "c1<br>second"), track_changes=False, state_dir=state
        )
        assert result["changes"] == ["changed r2 c3"]
        assert model.get_paragraph(MULTI_2).plain_text == "second"
        assert not model.revisions.get_revisions_in_paragraph(MULTI_2)

    def test_dry_run_changes_nothing(self, model, state):
        grid, version = _grid(model, "t1")
        result = table_tools.edit_table(
            model, "t1", version, _without(grid.replace("52 (8)", "53 (8)"), "r4"), dry_run=True, state_dir=state
        )
        assert result["dry_run"] is True
        assert result["changes"] == ["deleted r4 (tracked)", "changed r2 c2"]
        assert result["cell_warnings"] == {"r2 c2": {"altered_numbers": ["52"]}}
        assert table_version(table_tools.tables_of(model)[0]) == version
        assert not state.exists()


# --------------------------------------------------------------------------- #
# Rows
# --------------------------------------------------------------------------- #

class TestRows:
    def test_tracked_row_deletion_as_word_writes_it(self, model, state, tmp_path):
        grid, version = _grid(model, "t1")
        result = table_tools.edit_table(model, "t1", version, _without(grid, "r4"), state_dir=state)
        assert result["changes"] == ["deleted r4 (tracked)"] and "Row ids" in result["note"]
        assert table_tools.read_table(model, "t1")["grid"].splitlines()[-1] == "| r4 (deleted) |  |  |  |"
        _, tables = _saved_tables(model, tmp_path)
        row = kept_rows(tables[0])[3]
        assert _row_mark(row) == "del" and _para_marks(row) == {"del"}
        assert _deleted_texts(row) == ["Weight, kg", "70", "72"] and _texts(row) == ["", "", ""]

    def test_tracked_row_insertion_as_word_writes_it(self, model, state, tmp_path):
        grid, version = _grid(model, "t1")
        edited = _insert_after(grid, "r2", "| new | Height, cm | 170 | 171 |")
        result = table_tools.edit_table(model, "t1", version, edited, state_dir=state)
        assert result["changes"] == ["inserted a row after r2 (tracked)"]
        _, tables = _saved_tables(model, tmp_path)
        row = kept_rows(tables[0])[2]
        assert _row_mark(row) == "ins" and _para_marks(row) == {"ins"}
        assert _texts(row) == ["Height, cm", "170", "171"]
        assert all(t.getparent().getparent().tag == _q("ins") for t in row.iter(_q("t")))
        assert not is_header_row(row)
        assert [c.get(_q("w")) for c in row.iter(_q("tcW"))] == ["2000", "2000", "2000"]

    def test_new_rows_keep_order_and_header(self, model, state, tmp_path):
        grid, version = _grid(model, "t1")
        lines = grid.splitlines()
        lines.insert(3, "| new | Top | x | y |")
        edited = _insert_after("\n".join(lines), "r4", "| new | One | 1 | < |")
        edited = _insert_after(edited, "r4", "| new | Two | 2 | 2 |")
        table_tools.edit_table(model, "t1", version, edited, track_changes=False, state_dir=state)
        _, tables = _saved_tables(model, tmp_path)
        rows = kept_rows(tables[0])
        assert [_texts(r)[0] for r in rows] == ["Top", "Characteristic", "Age, years", "Female, n (%)", "Weight, kg", "Two", "One"]
        assert is_header_row(rows[0]) and _row_mark(rows[0]) is None and _para_marks(rows[0]) == set()
        assert [(c.grid_col, c.span) for c in row_layout(rows[6])] == [(0, 1), (1, 2)]
        assert rows[6].findall(_q("tc"))[1].find(f"{_q('tcPr')}/{_q('tcW')}").get(_q("w")) == "4000"

    def test_slice(self, model, state):
        read = table_tools.read_table(model, "t1", start_row=2, max_rows=2)
        edited = _without(read["grid"], "r3")
        result = table_tools.edit_table(
            model, "t1", read["version"], edited, rows=read["rows"], track_changes=False, state_dir=state
        )
        assert result["changes"] == ["deleted r3"]
        assert [t.rows[-1][0].paragraphs[0].plain_text for t in table_tools.tables_of(model)[:1]] == ["Weight, kg"]
        assert table_tools.tables_of(model)[0].row_count == 3

    def test_insertion_inside_vertical_merge_joins_it(self, model, state, tmp_path):
        grid, version = _grid(model, "t2")
        edited = _insert_after(grid, "r2", "| new | ^ | Bn | Cn |")
        table_tools.edit_table(model, "t2", version, edited, state_dir=state)
        assert table_tools.read_table(model, "t2")["grid"].splitlines()[5] == "| r3 (inserted) | ^ | Bn | Cn |"
        _, tables = _saved_tables(model, tmp_path)
        row = kept_rows(tables[1])[2]
        assert [c.v_merge for c in row_layout(row)] == ["continue", None, None] and _row_mark(row) == "ins"

    def test_untracked_deletion_keeps_merged_text(self, model, state):
        grid, version = _grid(model, "t2")
        result = table_tools.edit_table(model, "t2", version, _without(grid, "r2"), track_changes=False, state_dir=state)
        assert result["kept_merged_text"] == ["r2 c1: the merged cell's text moved to the row below"]
        lines = table_tools.read_table(model, "t2")["grid"].splitlines()
        assert lines[4:7] == ["| r2 | Merged A | B3 | C3 |", "| r3 | ^ | B4 | C4 |", "| r4 | A5 | B5 | C5 |"]

    def test_untracked_deletion_shortens_or_ends_merge(self, model, state):
        grid, version = _grid(model, "t2")
        table_tools.edit_table(model, "t2", version, _without(grid, "r3", "r4"), track_changes=False, state_dir=state)
        merged = table_tools.tables_of(model)[1]
        assert merged.rows[1][0].v_merge is None
        assert table_tools.read_table(model, "t2")["grid"].splitlines()[4] == "| r2 | Merged A | B2 | C2 |"


class TestRefusals:
    def _refused(self, model, state, table, edit, code="invalid_argument", **kwargs):
        grid, version = _grid(model, table)
        before = model.to_dict()
        with pytest.raises(ToolError) as err:
            table_tools.edit_table(model, table, kwargs.pop("version", version), edit(grid), state_dir=state, **kwargs)
        assert err.value.code == code
        assert model.to_dict()["body"] == before["body"]
        return err.value.message

    def test_version_mismatch(self, model, state):
        assert "read_table again" in self._refused(model, state, "t1", lambda g: g, version="00000000")

    def test_wrong_cell_count(self, model, state):
        assert "has 2 cells" in self._refused(model, state, "t1", lambda g: g.replace("| 70 | 72 |", "| 70 |"))

    def test_order_duplicates_and_slice(self, model, state):
        swap = lambda g: g.replace("| r3 |", "| rX |").replace("| r2 |", "| r3 |").replace("| rX |", "| r2 |")
        assert "out of order" in self._refused(model, state, "t1", swap)
        assert "more than once" in self._refused(model, state, "t1", lambda g: g.replace("| r3 |", "| r2 |"))
        assert "outside the rows" in self._refused(model, state, "t1", lambda g: g, rows="r1-r2")

    def test_columns_cannot_change(self, model, state):
        assert "columns" in self._refused(model, state, "t1", lambda g: g.replace("| c3 |", "| c4 |"))

    def test_merge_split_and_gap(self, model, state):
        assert "merging cells" in self._refused(model, state, "t1", lambda g: g.replace("| 70 |", "| < |"))
        assert "Splitting cells" in self._refused(model, state, "t2", lambda g: g.replace("| ^ | B3", "| x | B3"))
        assert "keep the ·" in self._refused(model, state, "t3", lambda g: g.replace("| · |", "| z |"))

    def test_paragraph_count(self, model, state):
        assert "number of <br>" in self._refused(model, state, "t3", lambda g: g.replace("c1<br>c2", "c1 c2"))

    def test_pending_rows(self, model, state):
        assert "pending tracked insertion" in self._refused(model, state, "t4", lambda g: g.replace("| i1 |", "| i9 |"))
        assert "pending tracked change" in self._refused(model, state, "t4", lambda g: _without(g, "r2 (deleted)"))

    def test_tracked_deletion_through_vertical_merge(self, model, state):
        message = self._refused(model, state, "t2", lambda g: _without(g, "r3"), code="unsupported")
        assert "Word cannot track" in message and "track_changes=false" in message

    def test_new_row_merge_rules(self, model, state):
        inside = lambda g: _insert_after(g, "r2", "| new | x | Bn | Cn |")
        assert "write ^ there" in self._refused(model, state, "t2", inside)
        outside = lambda g: _insert_after(g, "r4", "| new | ^ | Bn | Cn |")
        assert "only for a new row" in self._refused(model, state, "t2", outside)
        assert "no ·" in self._refused(model, state, "t1", lambda g: _insert_after(g, "r2", "| new | · | 1 | 2 |"))
        assert "< must follow" in self._refused(model, state, "t1", lambda g: _insert_after(g, "r2", "| new | < | 1 | 2 |"))

    def test_new_row_markers(self, model, state):
        line = "| new | x [CITATION_1] | 1 | 2 |"
        assert "[CITATION_n]" in self._refused(model, state, "t1", lambda g: _insert_after(g, "r2", line))

    def test_untracked_deletion_of_every_row_and_commented_row(self, model, state):
        everything = lambda g: _without(g, "r1 (header)", "r2", "r3", "r4")
        assert "delete_table" in self._refused(model, state, "t1", everything, track_changes=False)
        tools.add_comment(model, AGE_PLACEBO, 0, 2, "Check")
        message = self._refused(model, state, "t1", lambda g: _without(g, "r2"), code="unsupported", track_changes=False)
        assert "comment" in message

    def test_failure_after_row_change_restores_model(self, model, state, monkeypatch):
        grid, version = _grid(model, "t1")

        def boom(*args, **kwargs):
            raise ToolError("invalid_argument", "boom")

        monkeypatch.setattr(tools, "edit_paragraph", boom)
        with pytest.raises(ToolError, match="boom"):
            table_tools.edit_table(model, "t1", version, _without(grid.replace("52 (8)", "53"), "r4"), state_dir=state)
        assert table_version(table_tools.tables_of(model)[0]) == version


# --------------------------------------------------------------------------- #
# Deleting tables, resolving row changes
# --------------------------------------------------------------------------- #

class TestDeleteTable:
    def test_tracked(self, model, state, tmp_path):
        version = table_tools.read_table(model, "t1")["version"]
        result = table_tools.delete_table(model, "t1", version, state_dir=state)
        assert result == {"table": "t1", "deleted": True, "rows": 4, "track_changes": True, "author": "Stet"}
        _, tables = _saved_tables(model, tmp_path)
        assert all(_row_mark(r) == "del" for r in kept_rows(tables[0]))

    def test_untracked(self, model, state, tmp_path):
        version = table_tools.read_table(model, "t2")["version"]
        table_tools.delete_table(model, "t2", version, track_changes=False, state_dir=state)
        assert len(table_tools.tables_of(model)) == 4
        assert table_tools.read_table(model, "t2")["grid"].splitlines()[3] == "| r1 | · | X | Y |"
        _, tables = _saved_tables(model, tmp_path)
        assert len(tables) == 4

    def test_refusals(self, model, state):
        version = table_tools.read_table(model, "t4")["version"]
        with pytest.raises(ToolError, match="pending tracked change"):
            table_tools.delete_table(model, "t4", version, state_dir=state)
        tools.add_comment(model, AGE_PLACEBO, 0, 2, "Check")
        version = table_tools.read_table(model, "t1")["version"]
        with pytest.raises(ToolError, match="comment"):
            table_tools.delete_table(model, "t1", version, track_changes=False, state_dir=state)
        with pytest.raises(ToolError, match="read_table again"):
            table_tools.delete_table(model, "t1", "bad", state_dir=state)


class TestResolveRows:
    def _row_para(self, model, table, r):
        return table_tools.tables_of(model)[table].rows[r][0].paragraphs[0].para_id

    def test_accept_word_deleted_row(self, model, state, tmp_path):
        result = tools.resolve_tracked_changes(model, "accept", para_ids=[self._row_para(model, 3, 1)], state_dir=state)
        assert result["rows"] == ["t4 r2"] and result["by_kind"]["row_deletion"] == 1
        assert not any(s["reason"].startswith("paragraph mark") for s in result["skipped"])
        _, tables = _saved_tables(model, tmp_path)
        assert [_texts(r) for r in kept_rows(tables[3])] == [["k1", "k2"], ["i1", "i2"], ["k3", "k4"]]

    def test_reject_word_deleted_row(self, model, state, tmp_path):
        tools.resolve_tracked_changes(model, "reject", para_ids=[self._row_para(model, 3, 1)], state_dir=state)
        _, tables = _saved_tables(model, tmp_path)
        row = kept_rows(tables[3])[1]
        assert _row_mark(row) is None and _para_marks(row) == set() and _texts(row) == ["d1", "d2"]
        assert "| r2 | d1 | d2 |" in table_tools.read_table(model, "t4")["grid"]

    def test_accept_and_reject_inserted_row(self, model, state, tmp_path):
        tools.resolve_tracked_changes(model, "accept", change_ids=["200"], state_dir=state)
        _, tables = _saved_tables(model, tmp_path)
        row = kept_rows(tables[3])[2]
        assert _row_mark(row) is None and _para_marks(row) == set() and _texts(row) == ["i1", "i2"]
        assert not list(row.iter(_q("ins")))

    def test_reject_inserted_row_and_author_filter(self, model, state, tmp_path):
        result = tools.resolve_tracked_changes(model, "reject", authors=["Someone else"], state_dir=state)
        assert "rows" not in result
        tools.resolve_tracked_changes(model, "reject", para_ids=["*"], state_dir=state)
        _, tables = _saved_tables(model, tmp_path)
        assert [_texts(r) for r in kept_rows(tables[3])] == [["k1", "k2"], ["d1", "d2"], ["k3", "k4"]]

    def test_rows_stet_marked(self, model, state, tmp_path):
        grid, version = _grid(model, "t1")
        edited = _insert_after(_without(grid, "r4"), "r2", "| new | Height | 1 | 2 |")
        table_tools.edit_table(model, "t1", version, edited, state_dir=state)
        _, tables = _saved_tables(model, tmp_path, "marked.docx")
        reread = parse_docx(tmp_path / "marked.docx")
        result = tools.resolve_tracked_changes(reread, "accept", para_ids=["*"], state_dir=state)
        assert sorted(result["rows"]) == ["t1 r3", "t1 r5", "t4 r2", "t4 r3"]
        _, tables = _saved_tables(reread, tmp_path, "accepted.docx")
        assert [_texts(r)[0] for r in kept_rows(tables[0])] == ["Characteristic", "Age, years", "Height", "Female, n (%)"]


    def test_accepting_every_deleted_row_removes_the_table(self, model, state, tmp_path):
        version = table_tools.read_table(model, "t1")["version"]
        table_tools.delete_table(model, "t1", version, state_dir=state)
        ids = [p.para_id for p in table_tools.tables_of(model)[0].iter_paragraphs()]
        result = tools.resolve_tracked_changes(model, "accept", para_ids=ids, state_dir=state)
        assert sorted(result["rows"]) == ["t1 r1", "t1 r2", "t1 r3", "t1 r4"]
        _, tables = _saved_tables(model, tmp_path)
        assert len(tables) == 4 and all(t.find(_q("tr")) is not None for t in tables)
        assert table_tools.read_table(model, "t1")["grid"].splitlines()[3] == "| r1 | Head | < | P |"


class TestWiring:
    def test_registry(self):
        for name in ("list_tables", "read_table", "edit_table", "delete_table"):
            assert name in TOOLS
        assert TOOLS["edit_table"].mutating and TOOLS["edit_table"].requires_state_dir
        assert TOOLS["delete_table"].mutating and TOOLS["resolve_tracked_changes"].requires_state_dir
        assert not TOOLS["read_table"].mutating
        schema = TOOLS["edit_table"].json_schema()
        assert {"table", "version", "grid"} <= set(schema["required"])
