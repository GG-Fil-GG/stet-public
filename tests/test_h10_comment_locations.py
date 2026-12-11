"""H10: comment locations for the agent (para ids, cross-cell text, table and point context)."""

import re
import zipfile

import pytest

from src.agent import tools
from src.document_model import parse_docx
from src.document_model.plain_text import PlainTextViewBuilder, TextScope
from src.workspace.render import _collect_comment_intervals
from tests.test_support import TEST_DOCX, require_synthetic_file
from tests.test_tabs_breaks import _save, _with_document_xml

ALPHA, DELTA, POINT, LONG = "CC000001", "CC000002", "CC000003", "CC000004"
HEAD, LABEL, C142, C277, N_LABEL = "CC000010", "CC000011", "CC000012", "CC000013", "CC000014"
LONG_TEXT = "x" * 400


def _p(para_id: str, inner: str) -> str:
    return f'<w:p w14:paraId="{para_id}" w14:textId="77777777">{inner}</w:p>'


def _r(text: str) -> str:
    return f'<w:r><w:t xml:space="preserve">{text}</w:t></w:r>'


def _start(cid: str) -> str:
    return f'<w:commentRangeStart w:id="{cid}"/>'


def _end(cid: str) -> str:
    return f'<w:commentRangeEnd w:id="{cid}"/><w:r><w:commentReference w:id="{cid}"/></w:r>'


def _tc(para: str) -> str:
    return '<w:tc><w:tcPr><w:tcW w:w="2000" w:type="dxa"/></w:tcPr>' + para + '</w:tc>'


BODY = (
    # Comment 1: "beta gamma." + "Delta" across two body paragraphs.
    _p(ALPHA, _r("Alpha ") + _start("1") + _r("beta gamma.")) + _p(DELTA, _r("Delta") + _end("1") + _r(" epsilon."))
    # Comment 0: from the "142" cell to the "277" cell.
    + '<w:tbl><w:tblPr><w:tblW w:w="0" w:type="auto"/></w:tblPr>'
    '<w:tblGrid><w:gridCol w:w="2000"/><w:gridCol w:w="2000"/><w:gridCol w:w="2000"/></w:tblGrid>'
    '<w:tr>' + _tc(_p(HEAD, _r("Characteristic"))) + _tc(_p("CC000020", _r("2013"))) + _tc(_p("CC000021", _r("2018"))) + '</w:tr>'
    '<w:tr>' + _tc(_p(N_LABEL, _r("n"))) + _tc(_p(C142, _start("0") + _r("142"))) + _tc(_p(C277, _r("277") + _end("0"))) + '</w:tr>'
    '</w:tbl>'
    # Comment 2: a point comment after "Point ".
    + _p(POINT, _r("Point ") + _start("2") + _end("2") + _r("here."))
    # Comment 3: a long range.
    + _p(LONG, _start("3") + _r(LONG_TEXT) + _end("3"))
)


@pytest.fixture
def located_docx(tmp_path):
    def transform(xml: str) -> str:
        for cid in ("0", "1", "2", "3"):
            for tag in ("commentRangeStart", "commentRangeEnd", "commentReference"):
                xml = xml.replace(f'<w:{tag} w:id="{cid}"/>', "")
        start = xml.index("<w:body>") + len("<w:body>")
        return xml[:start] + BODY + xml[start:]
    return _with_document_xml(require_synthetic_file(TEST_DOCX), tmp_path / "located.docx", transform)


def _thread(model, thread_id: str) -> dict:
    return next(t for t in tools.list_comments(model, "all")["threads"] if t["thread_id"] == thread_id)


class TestParserEndOffset:
    def test_cross_cell_range_keeps_end_offset(self, located_docx):
        anchor = parse_docx(located_docx).comments.get_comment("0").anchor
        assert (anchor.para_id, anchor.start_offset) == (C142, 0)
        assert (anchor.end_para_id, anchor.end_offset) == (C277, 3)

    def test_cross_paragraph_range_keeps_end_offset(self, located_docx):
        anchor = parse_docx(located_docx).comments.get_comment("1").anchor
        assert (anchor.para_id, anchor.start_offset, anchor.end_para_id, anchor.end_offset) == (ALPHA, 6, DELTA, 5)

    def test_single_paragraph_anchor_unchanged(self, located_docx):
        anchor = parse_docx(located_docx).comments.get_comment("3").anchor
        assert (anchor.para_id, anchor.start_offset, anchor.end_offset, anchor.end_para_id) == (LONG, 0, 400, None)


class TestListCommentsLocation:
    def test_single_paragraph_comment(self, located_docx):
        thread = _thread(parse_docx(located_docx), "4")
        assert thread["para_id"] and "end_para_id" not in thread and "context" not in thread
        assert thread["referenced_text"] == "75 (49.3)"

    def test_cross_cell_comment(self, located_docx):
        thread = _thread(parse_docx(located_docx), "0")
        assert (thread["para_id"], thread["end_para_id"]) == (C142, C277)
        assert thread["referenced_text"] == "142 | 277"
        assert thread["table_row"] == "n | 142 | 277"
        assert thread["table_header"] == "Characteristic | 2013 | 2018"

    def test_cross_paragraph_comment(self, located_docx):
        thread = _thread(parse_docx(located_docx), "1")
        assert (thread["para_id"], thread["end_para_id"]) == (ALPHA, DELTA)
        assert thread["referenced_text"] == "beta gamma.\nDelta"
        assert "table_row" not in thread

    def test_point_comment_has_context(self, located_docx):
        thread = _thread(parse_docx(located_docx), "2")
        assert thread["para_id"] == POINT and thread["referenced_text"] == ""
        assert thread["context"] == "Point ▮here."

    def test_long_range_capped(self, located_docx):
        text = _thread(parse_docx(located_docx), "3")["referenced_text"]
        assert text == "x" * 300 + "…"


class TestOtherReaders:
    def test_viewer_highlights_end_cell(self, located_docx):
        model = parse_docx(located_docx)
        order = {p.para_id: i for i, p in enumerate(model.body.iter_paragraphs())}
        intervals = _collect_comment_intervals(model, order)
        assert (0, 3, "0") in intervals[C277]
        assert (0, 5, "1") in intervals[DELTA]

    def test_plain_text_view_spans_both_paragraphs(self, located_docx):
        model = parse_docx(located_docx)
        view = PlainTextViewBuilder(model).build(TextScope.from_para_ids([ALPHA, DELTA]))
        assert view.comment_ranges["1"].text == "beta gamma.\n\nDelta"

    def test_save_keeps_cross_cell_markers(self, located_docx, tmp_path):
        model = parse_docx(located_docx)
        tools.edit_paragraph(model, DELTA, "Delta epsilon, revised.")
        xml = zipfile.ZipFile(_save(model, tmp_path / "out.docx")).read("word/document.xml").decode()

        cell = re.search(r'<w:p [^>]*w14:paraId="%s".*?</w:p>' % C277, xml, re.S).group(0)
        assert cell.index("277") < cell.index('<w:commentRangeEnd w:id="0"/>')
        assert '<w:commentRangeStart w:id="0"/>' in re.search(
            r'<w:p [^>]*w14:paraId="%s".*?</w:p>' % C142, xml, re.S).group(0)
