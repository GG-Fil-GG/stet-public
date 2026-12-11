"""H9: explicit paragraph deletions, faithful table-cell text, clearing cells, PDF form fields."""

import re
import zipfile
from pathlib import Path

import pytest

from src.agent import tools
from src.agent.errors import ToolError
from src.document_model import DocumentModel, parse_docx
from src.file_parsers.pdf_parser import PDFParser, PDFParseResult, extract_form_fields
from tests.docx_structure import structural_problems
from tests.test_support import TEST_DOCX, require_synthetic_file
from tests.test_tabs_breaks import _para_xml, _save, _with_document_xml


def _p(para_id: str, inner: str) -> str:
    return f'<w:p w14:paraId="{para_id}" w14:textId="77777777">{inner}</w:p>'


def _r(text: str) -> str:
    return f'<w:r><w:t xml:space="preserve">{text}</w:t></w:r>'


def _text_box(para_id: str, text: str) -> str:
    """A text box in Word's two copies (mc:Choice and mc:Fallback share the paraId)."""
    box = f'<w:pict><v:shape><v:textbox><w:txbxContent>{_p(para_id, _r(text))}</w:txbxContent></v:textbox></v:shape></w:pict>'
    return (
        '<w:r><mc:AlternateContent><mc:Choice Requires="wps">' + box +
        '</mc:Choice><mc:Fallback>' + box + '</mc:Fallback></mc:AlternateContent></w:r>'
    )


def _tc(*paras: str) -> str:
    return '<w:tc><w:tcPr><w:tcW w:w="2000" w:type="dxa"/></w:tcPr>' + ''.join(paras) + '</w:tc>'


FIELD = (
    '<w:r><w:fldChar w:fldCharType="begin"/></w:r>'
    '<w:r><w:instrText xml:space="preserve"> ADDIN EN.CITE </w:instrText></w:r>'
    '<w:r><w:fldChar w:fldCharType="separate"/></w:r>'
    + _r("[3]") +
    '<w:r><w:fldChar w:fldCharType="end"/></w:r>'
)

SIMPLE, MULTI, MULTI_2, BOXED, BOX_PARA, FIELDED, LABEL = (
    "AA000001", "AA000002", "AA000003", "AA000004", "AA000005", "AA000006", "AA000007",
)
BODY_1, BODY_2, FIGURE, FIGURE_BOX = "BB000001", "BB000002", "BB000003", "BB000004"

TABLE = (
    '<w:tbl><w:tblPr><w:tblW w:w="0" w:type="auto"/></w:tblPr>'
    '<w:tblGrid><w:gridCol w:w="2000"/><w:gridCol w:w="2000"/><w:gridCol w:w="2000"/></w:tblGrid>'
    '<w:tr>'
    + _tc(_p(LABEL, _r("Stage II, n"))) + _tc(_p(SIMPLE, _r("14") + _r("2")))
    + _tc(_p(MULTI, _r("Overall")), _p(MULTI_2, _r("(N = 2,076)")))
    + '</w:tr><w:tr>'
    + _tc(_p(BOXED, _r("Age") + _text_box(BOX_PARA, "Note"))) + _tc(_p(FIELDED, _r("Ref ") + FIELD))
    + _tc(_p("AA000008", _r("")))
    + '</w:tr></w:tbl>'
)
BODY = (
    _p(BODY_1, _r("First body paragraph."))
    + _p(BODY_2, _r("Second body paragraph."))
    + _p(FIGURE, _text_box(FIGURE_BOX, "Stage III"))
    + TABLE
)


@pytest.fixture
def table_docx(tmp_path):
    def transform(xml: str) -> str:
        start = xml.index('<w:body>') + len('<w:body>')
        return xml[:start] + BODY + xml[start:]
    return _with_document_xml(require_synthetic_file(TEST_DOCX), tmp_path / "table.docx", transform)


def _doc_xml(docx: Path) -> str:
    return zipfile.ZipFile(docx).read("word/document.xml").decode("utf-8")


def _visible(para_xml: str) -> str:
    return "".join(re.findall(r"<w:t[^>]*>([^<]*)</w:t>", para_xml))


class TestExplicitDeletions:
    def test_tracked_edit_leaves_unmodelled_paragraphs_alone(self, table_docx, tmp_path):
        model = parse_docx(table_docx)
        tools.edit_paragraph(model, BODY_1, "First body paragraph, revised.")
        xml = _doc_xml(_save(model, tmp_path / "out.docx"))

        assert structural_problems(xml) == []
        for para_id in (MULTI_2, BOX_PARA, FIGURE_BOX):
            for para in re.findall(r'<w:p [^>]*w14:paraId="%s".*?</w:p>' % para_id, xml, re.S):
                assert "<w:del " not in para and "<w:delText" not in para

    def test_tracked_paragraph_deletion_still_marked(self, table_docx, tmp_path):
        model = parse_docx(table_docx)
        tools.edit_paragraph(model, BODY_2, "")
        assert model._deleted_para_ids == {BODY_2: True}
        para = _para_xml(_save(model, tmp_path / "out.docx"), BODY_2)

        assert "<w:delText" in para and "Second body paragraph." in para

    def test_untracked_paragraph_deletion_removes_it(self, table_docx, tmp_path):
        model = parse_docx(table_docx)
        tools.edit_paragraph(model, BODY_2, "", track_changes=False)
        assert model._deleted_para_ids == {BODY_2: False}
        xml = _doc_xml(_save(model, tmp_path / "out.docx"))

        assert 'w14:paraId="%s"' % BODY_2 not in xml
        assert "First body paragraph." in xml and structural_problems(xml) == []

    def test_record_survives_round_trip(self, table_docx):
        model = parse_docx(table_docx)
        tools.edit_paragraph(model, BODY_2, "", track_changes=False)
        restored = DocumentModel.from_dict(model.to_dict())

        assert restored._deleted_para_ids == {BODY_2: False}
        assert restored._complex_cell_para_ids == model._complex_cell_para_ids

    def test_pre_h9_model_keeps_tracked_deletion(self, table_docx, tmp_path):
        model = parse_docx(table_docx)
        tools.edit_paragraph(model, BODY_2, "")
        data = model.to_dict()
        data.pop("deleted_para_ids")
        para = _para_xml(_save(DocumentModel.from_dict(data), tmp_path / "out.docx"), BODY_2)

        assert "<w:delText" in para


class TestCellText:
    def test_runs_join_without_spaces(self, table_docx):
        assert parse_docx(table_docx).get_paragraph(SIMPLE).plain_text == "142"

    def test_text_box_text_excluded(self, table_docx):
        para = parse_docx(table_docx).get_paragraph(BOXED)
        assert para.raw_text == "Age"
        assert re.fullmatch(r"Age\[TEXT_BOX_\d+\]", para.plain_text)  # H17: the box is a marker

    def test_later_paragraphs_are_their_own_paragraphs(self, table_docx):
        """Stage 3 M4: each cell paragraph is in the model (H9 joined them into the first)."""
        model = parse_docx(table_docx)
        assert model.get_paragraph(MULTI).plain_text == "Overall"
        assert model.get_paragraph(MULTI_2).plain_text == "(N = 2,076)"

    def test_no_cells_recorded_as_complex(self, table_docx):
        assert parse_docx(table_docx)._complex_cell_para_ids == set()

    def test_text_box_cell_edit_keeps_the_box(self, table_docx, tmp_path):
        model = parse_docx(table_docx)
        marker = model.get_paragraph(BOXED).text_box_markers()[0]
        tools.edit_paragraph(model, BOXED, "Changed" + marker)
        out = _save(model, tmp_path / "out.docx")
        xml = zipfile.ZipFile(out).read("word/document.xml").decode("utf-8")
        assert structural_problems(xml) == []
        assert _para_xml(out, BOXED).count("<w:txbxContent") == 2
        assert parse_docx(out).get_paragraph(BOXED).raw_text == "Changed"

    @pytest.mark.parametrize("track", [True, False])
    def test_simple_cell_edit_saves(self, table_docx, tmp_path, track):
        model = parse_docx(table_docx)
        result = tools.edit_paragraph(model, SIMPLE, "192", track_changes=track)
        assert "unchanged" not in result
        out = _save(model, tmp_path / "out.docx")

        assert structural_problems(_doc_xml(out)) == []
        assert _visible(_para_xml(out, SIMPLE)) == "192"
        assert parse_docx(out).get_paragraph(SIMPLE).plain_text == "192"


class TestClearCell:
    @pytest.mark.parametrize("track", [True, False])
    def test_empty_text_clears_simple_cell(self, table_docx, tmp_path, track):
        model = parse_docx(table_docx)
        result = tools.edit_paragraph(model, SIMPLE, "", track_changes=track)
        assert result["edit_count"] == 1 and "unchanged" not in result
        out = _save(model, tmp_path / "out.docx")
        para = _para_xml(out, SIMPLE)

        assert structural_problems(_doc_xml(out)) == []
        assert _visible(para) == ""
        assert ("<w:delText" in para) is track
        assert parse_docx(out).get_paragraph(SIMPLE) is not None

    def test_empty_cell_cleared_again_is_unchanged(self, table_docx):
        result = tools.edit_paragraph(parse_docx(table_docx), "AA000008", "")
        assert result.get("unchanged") is True

    def test_body_paragraph_empty_text_still_deletes(self, table_docx):
        model = parse_docx(table_docx)
        tools.edit_paragraph(model, BODY_1, "")
        assert model.get_paragraph(BODY_1) is None


def _minimal_form_pdf(fields: list[str], top_level: int) -> bytes:
    """A one-page PDF whose AcroForm holds the given field dictionaries (as PDF source,
    objects 4 onward); the first ``top_level`` are listed in /Fields."""
    objects = [
        "<< /Type /Catalog /Pages 2 0 R /AcroForm << /Fields [%s] >> >>"
        % " ".join(f"{4 + i} 0 R" for i in range(top_level)),
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] >>",
        *fields,
    ]
    out, offsets = b"%PDF-1.4\n", []
    for i, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n{body}\nendobj\n".encode("latin-1")
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{o:010d} 00000 n \n".encode() for o in offsets)
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return out


FORM_FIELDS = [
    "<< /T (Print name) /V (Jane Doe) >>",
    "<< /T (Employment) /V <FEFF0045006D0070006C006F007900650065> >>",
    "<< /T (Box1) /V /#FE#FF#30#6F#30#44 >>",
    "<< /T (Box2) /V /Off >>",
    "<< /T (Blank) /V () >>",
    "<< /T (Signature) /V << /Type /Sig /Contents <00> >> >>",
    "<< /T (Group) /Kids [11 0 R] >>",
    "<< /T (Inner) /V (yes) /Parent 10 0 R >>",
]


@pytest.fixture
def form_pdf(tmp_path):
    path = tmp_path / "form.pdf"
    path.write_bytes(_minimal_form_pdf(FORM_FIELDS, top_level=len(FORM_FIELDS) - 1))
    return path


class TestPdfFormFields:
    def test_filled_fields_extracted(self, form_pdf):
        import pdfplumber
        with pdfplumber.open(form_pdf) as pdf:
            fields = extract_form_fields(pdf)

        assert fields == [
            ("Print name", "Jane Doe"),
            ("Employment", "Employee"),
            ("Box1", "はい"),
            ("Group.Inner", "yes"),
        ]

    def test_markdown_lists_fields(self, form_pdf):
        result = PDFParser().parse(str(form_pdf))
        markdown = result.to_markdown()

        assert result.error is None
        assert "=== Form fields ===\nPrint name: Jane Doe" in markdown
        assert PDFParser().parse_selected_pages(str(form_pdf), "1").form_fields == result.form_fields

    def test_no_section_without_fields(self):
        assert "Form fields" not in PDFParseResult("a.pdf", 0, []).to_markdown()

    def test_read_file_shows_fields(self, form_pdf):
        assert "Employment: Employee" in tools.read_file(str(form_pdf))["content"]
