"""Stage 3 M4: every paragraph of a table cell in the model, readable and editable."""

import json
import re
import shutil
import zipfile
from pathlib import Path

import anyio
import pytest
from mcp import Client

from src.agent import tools
from src.agent.errors import ToolError
from src.checkpoints import CheckpointStore
from src.document_model import DocumentModel, Table, TableCell, parse_docx
from src.document_model.paragraph import Paragraph, Run
from src.mcp_server import build_server
from src.session_utils import build_paragraph_cache_from_model, legacy_cell_paragraph
from src.workspace.render import render_document
from tests.docx_structure import structural_problems
from tests.test_h9_fixes import FIELD, _p, _r, _tc, _text_box
from tests.test_support import TEST_DOCX, require_synthetic_file
from tests.test_tabs_breaks import _para_xml, _save, _with_document_xml

DATE = "2026-01-05T10:00:00Z"

HEAD_1, HEAD_2, HEAD_3 = "1C000001", "1C000002", "1C000003"
NAME, MULTI_1, MULTI_2, MULTI_3 = "1C000011", "1C000012", "1C000013", "1C000014"
CITED, TRACKED, BOXED, BOX_PARA = "1C000021", "1C000022", "1C000023", "1C000024"
OUTER_1, INNER, OUTER_2 = "1C000031", "1C000032", "1C000033"
AFTER = "1C000041"


def _bold(text: str) -> str:
    return f'<w:r><w:rPr><w:b/></w:rPr><w:t xml:space="preserve">{text}</w:t></w:r>'


def _ins(change_id: str, text: str) -> str:
    return f'<w:ins w:id="{change_id}" w:author="Reviewer" w:date="{DATE}">{_r(text)}</w:ins>'


NESTED = (
    '<w:tbl><w:tblPr/><w:tblGrid><w:gridCol w:w="1000"/></w:tblGrid><w:tr>'
    + _tc(_p(INNER, _r("Inner text"))) + '</w:tr></w:tbl>'
)

TABLE = (
    '<w:tbl><w:tblPr><w:tblW w:w="0" w:type="auto"/></w:tblPr>'
    '<w:tblGrid><w:gridCol w:w="2000"/><w:gridCol w:w="2000"/><w:gridCol w:w="2000"/></w:tblGrid>'
    '<w:tr>'
    + _tc(_p(HEAD_1, _bold("Characteristic"))) + _tc(_p(HEAD_2, _bold("Placebo")))
    + _tc(_p(HEAD_3, _bold("Treated")))
    + '</w:tr><w:tr>'
    + _tc(_p(NAME, _r("Age, years")))
    + _tc(_p(MULTI_1, _r("Overall")), _p(MULTI_2, _r("(N = 2,076)")), _p(MULTI_3, _r("mean (SD)")))
    + _tc(_p(CITED, _r("Ref ") + FIELD), _p(TRACKED, _r("Base") + _ins("9101", " added")))
    + '</w:tr><w:tr>'
    + _tc(_p(BOXED, _r("Age") + _text_box(BOX_PARA, "Note")))
    + _tc(_p(OUTER_1, _r("Outer")), NESTED, _p(OUTER_2, _r("after")))
    + _tc('<w:p><w:r><w:t>No id one</w:t></w:r></w:p>', '<w:p><w:r><w:t>No id two</w:t></w:r></w:p>')
    + '</w:tr></w:tbl>'
)
BODY = TABLE + _p(AFTER, _r("Paragraph after the table."))


@pytest.fixture
def cells_docx(tmp_path):
    def transform(xml: str) -> str:
        start = xml.index('<w:body>') + len('<w:body>')
        return xml[:start] + BODY + xml[start:]
    return _with_document_xml(require_synthetic_file(TEST_DOCX), tmp_path / "cells.docx", transform)


@pytest.fixture
def model(cells_docx):
    return parse_docx(cells_docx)


@pytest.fixture
def state(tmp_path):
    return tmp_path / "state"


def _doc_xml(docx: Path) -> str:
    return zipfile.ZipFile(docx).read("word/document.xml").decode("utf-8")


def _visible(para_xml: str) -> str:
    return "".join(re.findall(r"<w:t[^>]*>([^<]*)</w:t>", para_xml))


def _table(model: DocumentModel) -> Table:
    return next(e for e in model.body.elements if isinstance(e, Table))


class TestModel:
    def test_cell_text_and_id(self):
        cell = TableCell([
            Paragraph(para_id="A", text_id="", runs=[Run(text="One")]),
            Paragraph(para_id="B", text_id="", runs=[]),
            Paragraph(para_id="C", text_id="", runs=[Run(text="Two")]),
        ])
        assert cell.text == "One Two"
        assert cell.para_id == "A"
        assert TableCell().text == "" and TableCell().para_id == ""

    def test_locate(self, model):
        table = _table(model)
        assert table.locate(MULTI_3) == (1, 1, 2)
        assert table.locate("FFFFFFFF") is None

    def test_new_shape_round_trips(self, model):
        restored = DocumentModel.from_dict(model.to_dict())
        assert [p.para_id for p in restored.body.iter_paragraphs()] == [
            p.para_id for p in model.body.iter_paragraphs()
        ]
        assert _table(restored).rows[1][1].text == "Overall (N = 2,076) mean (SD)"

    @staticmethod
    def _old_shape(model):
        data = model.to_dict()
        for element in data["body"]["elements"]:
            if element.get("type") == "table":
                element["rows"] = [[cell["paragraphs"][0] for cell in row] for row in element["rows"]]
        data["complex_cell_para_ids"] = [MULTI_1]
        return data

    def test_old_shape_snapshot_loads_and_keeps_refusal(self, model):
        restored = DocumentModel.from_dict(self._old_shape(model))

        assert restored.get_paragraph(MULTI_1) is not None and restored.get_paragraph(MULTI_2) is None
        with pytest.raises(ToolError) as exc:
            tools.edit_paragraph(restored, MULTI_1, "Changed")
        assert exc.value.code == "unsupported"

    def test_old_shape_checkpoint_restores(self, model, tmp_path):
        store = CheckpointStore(tmp_path / "checkpoints")
        checkpoint_id = store.save(model, "before")
        path = tmp_path / "checkpoints" / f"{checkpoint_id}.json"
        payload = json.loads(path.read_text(encoding="utf-8"))
        payload["model"] = self._old_shape(model)
        path.write_text(json.dumps(payload), encoding="utf-8")

        restored = store.restore(checkpoint_id)
        assert _table(restored).rows[1][1].text == "Overall"
        with pytest.raises(ToolError):
            tools.edit_paragraph(restored, MULTI_1, "Changed")


class TestParser:
    def test_every_cell_paragraph_in_model(self, model):
        for para_id, text in [
            (MULTI_1, "Overall"), (MULTI_2, "(N = 2,076)"), (MULTI_3, "mean (SD)"),
            (OUTER_1, "Outer"), (OUTER_2, "after"), (BOXED, "Age"),
        ]:
            assert model.get_paragraph(para_id).raw_text == text
        assert [p.para_id for p in _table(model).rows[1][1].paragraphs] == [MULTI_1, MULTI_2, MULTI_3]

    def test_formatting_read(self, model):
        assert model.get_paragraph(HEAD_1).runs[0].formatting.bold

    def test_citation_is_placeholder(self, model):
        para = model.get_paragraph(CITED)
        assert re.fullmatch(r"Ref \[CITATION_\d+\]", para.plain_text)
        assert para.raw_text == "Ref [3]"

    def test_existing_tracked_change_read(self, model):
        changes = tools.read_paragraph(model, TRACKED)["tracked_changes"]
        assert [(c["change_id"], c["kind"], c["author"]) for c in changes] == [("9101", "insertion", "Reviewer")]
        assert model.get_paragraph(TRACKED).plain_text == "Base added"

    def test_nested_table_not_modelled(self, model):
        assert model.get_paragraph(INNER) is None
        assert "Inner" not in _table(model).rows[2][1].text

    def test_text_box_paragraph_reads_its_own_text(self, model):
        assert model.get_paragraph(BOX_PARA) is None
        assert model.get_paragraph(BOXED).raw_text == "Age"
        assert re.fullmatch(r"Age\[TEXT_BOX_\d+\]", model.get_paragraph(BOXED).plain_text)  # H17
        assert model._complex_cell_para_ids == set()

    def test_paragraphs_without_id_get_distinct_ids(self, model):
        ids = [p.para_id for p in _table(model).rows[2][2].paragraphs]
        assert len(set(ids)) == 2 and all(i.startswith("NOID") for i in ids)

    def test_save_without_changes_leaves_table_unchanged(self, cells_docx, model, tmp_path):
        before = _doc_xml(cells_docx)
        after = _doc_xml(_save(model, tmp_path / "out.docx"))
        table = re.compile(r"<w:tbl>.*?</w:tbl>\s*(?=<w:p )", re.S)
        assert table.search(after).group(0) == table.search(before).group(0)


class TestEdit:
    @pytest.mark.parametrize("track", [True, False])
    def test_later_paragraph_edit_saves_in_that_paragraph(self, model, tmp_path, track):
        tools.edit_paragraph(model, MULTI_2, "(N = 2,100)", track_changes=track)
        out = _save(model, tmp_path / "out.docx")
        xml = _doc_xml(out)

        assert structural_problems(xml) == []
        assert "2,100" in _visible(_para_xml(out, MULTI_2))
        assert ("<w:del " in _para_xml(out, MULTI_2)) is track
        for other in (MULTI_1, MULTI_3, OUTER_2):
            assert "<w:ins " not in _para_xml(out, other) and "<w:del " not in _para_xml(out, other)
        reread = parse_docx(out)
        assert reread.get_paragraph(MULTI_2).plain_text == "(N = 2,100)"
        assert reread.get_paragraph(MULTI_1).plain_text == "Overall"

    def test_edit_next_to_citation_keeps_field(self, model, tmp_path):
        placeholder = re.search(r"\[CITATION_\d+\]", model.get_paragraph(CITED).plain_text).group(0)
        result = tools.edit_paragraph(model, CITED, f"Reference {placeholder}")
        assert "removed_citations" not in result or result["removed_citations"] == []
        out = _save(model, tmp_path / "out.docx")
        para = _para_xml(out, CITED)

        assert structural_problems(_doc_xml(out)) == []
        assert "EN.CITE" in para and "<w:ins " in para
        assert parse_docx(out).get_paragraph(CITED).raw_text == "Reference [3]"

    def test_empty_text_deletes_paragraph_text_keeps_paragraph(self, model, tmp_path):
        tools.edit_paragraph(model, MULTI_3, "")
        out = _save(model, tmp_path / "out.docx")
        para = _para_xml(out, MULTI_3)

        assert structural_problems(_doc_xml(out)) == []
        assert "<w:delText" in para and _visible(para) == ""
        assert parse_docx(out).get_paragraph(MULTI_3) is not None

    def test_blank_line_refused(self, model):
        with pytest.raises(ToolError) as exc:
            tools.edit_paragraph(model, MULTI_2, "(N = 2,076)\n\nNew paragraph")
        assert exc.value.code == "invalid_argument"
        assert "table cell" in exc.value.message
        assert model.revisions.pending_count == 0

    def test_blank_line_in_body_still_splits(self, model):
        tools.edit_paragraph(model, AFTER, "Paragraph after.\n\nAnother one.")
        assert model.revisions.pending_count > 0

    def test_paragraph_tools_still_refuse_cells(self, model, state):
        with pytest.raises(ToolError) as exc:
            tools.split_paragraph(model, MULTI_2, "2,076", state_dir=state)
        assert exc.value.code == "unsupported" and "tables" in exc.value.message

    def test_format_text_in_header_cell(self, model, state, tmp_path):
        tools.format_text(model, HEAD_2, "Placebo", italic=True, state_dir=state)
        out = _save(model, tmp_path / "out.docx")
        para = _para_xml(out, HEAD_2)

        assert structural_problems(_doc_xml(out)) == []
        assert "<w:rPrChange" in para and "<w:i/>" in para
        assert "<w:rPrChange" not in _para_xml(out, HEAD_3)

    def test_format_text_in_text_box_cell_keeps_the_box(self, model, state, tmp_path):
        tools.format_text(model, BOXED, "Age", bold=True, state_dir=state)
        out = _save(model, tmp_path / "out.docx")
        para = _para_xml(out, BOXED)
        assert structural_problems(_doc_xml(out)) == []
        assert "<w:rPrChange" in para and para.count("<w:txbxContent") == 2


class TestRead:
    def test_read_paragraph_table_cell(self, model):
        assert tools.read_paragraph(model, MULTI_2)["table_cell"] == {
            "row": 2, "column": 2, "paragraph": 2, "paragraphs": 3,
            "table": "t1", "row_id": "r2", "grid_column": 2,
        }
        assert "table_cell" not in tools.read_paragraph(model, AFTER)

    def test_find_matches_cell_paragraphs_one_by_one(self, model):
        matches = tools.find_in_document(model, "2,076")["matches"]
        assert [m["para_id"] for m in matches] == [MULTI_2]

    def test_comment_in_later_paragraph(self, model, tmp_path):
        tools.add_comment(model, MULTI_3, 0, 4, "Is this the mean?")
        reread = parse_docx(_save(model, tmp_path / "out.docx"))
        thread = next(t for t in tools.list_comments(reread, "all")["threads"] if t["para_id"] == MULTI_3)

        assert thread["referenced_text"] == "mean"
        assert thread["table_row"] == "Age, years | Overall (N = 2,076) mean (SD) | Ref [3] Base added"
        assert thread["table_header"] == "Characteristic | Placebo | Treated"

    def test_comment_across_cell_paragraphs_joins_with_newline(self, model, tmp_path):
        comment = model.add_comment(para_id=MULTI_1, start=0, end=7, text="Range", author="Reviewer")
        comment.anchor.end_para_id = MULTI_2
        comment.anchor.end_offset = 4
        thread = next(t for t in tools.list_comments(model, "all")["threads"] if t["para_id"] == MULTI_1)
        assert thread["referenced_text"] == "Overall\n(N ="


class TestResolve:
    def test_accept_change_in_cell_paragraph(self, model, tmp_path):
        result = tools.resolve_tracked_changes(model, action="accept", para_ids=[TRACKED])
        assert result["accepted"] == 1
        para = _para_xml(_save(model, tmp_path / "out.docx"), TRACKED)
        assert "<w:ins " not in para and _visible(para) == "Base added"

    def test_text_box_cell_change_accepted(self, tmp_path):
        boxed = _p("1C000051", _r("Box") + _ins("9201", " plus") + _text_box("1C000052", "Note"))
        table = '<w:tbl><w:tblPr/><w:tblGrid><w:gridCol w:w="2000"/></w:tblGrid><w:tr>' + _tc(boxed) + '</w:tr></w:tbl>'

        def transform(xml: str) -> str:
            start = xml.index('<w:body>') + len('<w:body>')
            return xml[:start] + table + _p("1C000053", _r("After")) + xml[start:]
        model = parse_docx(_with_document_xml(require_synthetic_file(TEST_DOCX), tmp_path / "box.docx", transform))

        result = tools.resolve_tracked_changes(model, action="accept", para_ids=["1C000051"])
        assert result["accepted"] == 1 and result["skipped"] == []
        out = _save(model, tmp_path / "out.docx")
        para = _para_xml(out, "1C000051")
        assert structural_problems(_doc_xml(out)) == []
        assert "<w:ins " not in para and para.count("<w:txbxContent") == 2
        assert parse_docx(out).get_paragraph("1C000051").raw_text == "Box plus"


class TestDisplay:
    def test_fallback_view_shows_cell_paragraphs_on_lines(self, model):
        rows = [b for b in render_document(model) if b.kind == "table_row"]
        assert "Overall<br>(N = 2,076)<br>mean (SD)" in rows[1].html
        assert rows[1].text.startswith("Age, years | Overall (N = 2,076) mean (SD) | ")

    def test_legacy_cell_view_unchanged(self, model):
        cell = _table(model).rows[1][1]
        legacy = legacy_cell_paragraph(cell)
        assert legacy.para_id == MULTI_1 and legacy.plain_text == "Overall (N = 2,076) mean (SD)"
        assert legacy_cell_paragraph(TableCell()).plain_text == ""

    def test_legacy_cache_one_entry_per_cell(self, model):
        row = next(e for e in build_paragraph_cache_from_model(model) if e["type"] == "table_row" and e["row_number"] == 2)
        assert [c["para_id"] for c in row["cells"]] == [NAME, MULTI_1, CITED]
        assert row["text"] == "Age, years | Overall (N = 2,076) mean (SD) | Ref [3] Base added"


class TestMcp:
    def test_edit_and_format_in_cells_over_mcp(self, cells_docx, tmp_path):
        root = tmp_path / "ws"
        root.mkdir()
        shutil.copy(cells_docx, root / "doc.docx")

        async def run():
            async with Client(build_server(root)) as client:
                return [
                    await client.call_tool("open_document", {"path": "doc.docx"}),
                    await client.call_tool("edit_paragraph", {"para_id": MULTI_2, "new_text": "(N = 2,100)"}),
                    await client.call_tool("format_text", {"para_id": HEAD_3, "text": "Treated", "bold": False}),
                    await client.call_tool("export_document", {"path": "out.docx"}),
                ]

        results = anyio.run(run)
        assert not any(r.is_error for r in results), [r.content[0].text for r in results if r.is_error]
        out = root / "out.docx"
        assert structural_problems(_doc_xml(out)) == []
        assert "2,100" in _para_xml(out, MULTI_2) and "<w:rPrChange" in _para_xml(out, HEAD_3)
