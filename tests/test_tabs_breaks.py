"""H4: run-level tabs and soft line breaks round-trip through parse, edit and save."""

import re
import shutil
import zipfile
from pathlib import Path

from src.agent import tools
from src.document_model import parse_docx
from src.document_model.serializer import DocumentSerializer
from src.document_model.serializer_common import denormalize_run_breaks, find_paragraph, normalize_run_breaks
from src.workspace.render import render_document
from tests.test_support import CITATION_FIELD_DOCX, TEST_DOCX, require_synthetic_file

METHODS = "4685B513"      # test.docx: bold "Methods:" run + body run
RESULTS = "0ACFE22E"      # test.docx: carries comment threads
CITED = "1A2B3C40"        # citation_field.docx: text + one citation field


def _with_document_xml(src: Path, dest: Path, transform) -> Path:
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.namelist():
            data = zin.read(item)
            if item == "word/document.xml":
                data = transform(data.decode("utf-8")).encode("utf-8")
            zout.writestr(item, data)
    return dest


def _tabbed_test_docx(tmp_path: Path) -> Path:
    def transform(xml: str) -> str:
        xml = xml.replace(
            '<w:t>Methods:</w:t></w:r><w:r><w:t xml:space="preserve"> This was',
            '<w:t>Methods:</w:t><w:tab/></w:r><w:r><w:t>This was',
            1,
        )
        return xml.replace("Phase 3 trial conducted", 'Phase 3 trial</w:t><w:br/><w:t>conducted', 1)
    return _with_document_xml(require_synthetic_file(TEST_DOCX), tmp_path / "tabbed.docx", transform)


def _para_xml(docx: Path, para_id: str) -> str:
    xml = zipfile.ZipFile(docx).read("word/document.xml").decode("utf-8")
    return find_paragraph(xml, para_id).group(0)


def _save(model, path: Path) -> Path:
    DocumentSerializer().serialize(model=model, output_path=path, include_track_changes=True)
    return path


class TestNormalization:
    def test_tab_stops_and_page_breaks_untouched(self):
        xml = '<w:tabs><w:tab w:val="left" w:pos="720"/></w:tabs><w:r><w:br w:type="page"/></w:r>'
        assert normalize_run_breaks(xml) == xml

    def test_tab_merges_into_run_text_and_round_trips(self):
        xml = '<w:r><w:t>Methods</w:t><w:tab/><w:t>This</w:t></w:r>'
        norm = normalize_run_breaks(xml)
        assert norm == '<w:r><w:t xml:space="preserve">Methods\tThis</w:t></w:r>'
        assert denormalize_run_breaks(norm) == xml

    def test_tab_only_run_round_trips(self):
        xml = '<w:r><w:rPr><w:b/></w:rPr><w:tab/></w:r><w:r><w:t xml:space="preserve"> next</w:t></w:r>'
        assert denormalize_run_breaks(normalize_run_breaks(xml)) == xml

    def test_breaks_inside_deletions_become_deltext(self):
        xml = '<w:del w:id="1" w:author="A"><w:r><w:delText>gone</w:delText><w:tab/></w:r></w:del>'
        norm = normalize_run_breaks(xml)
        assert '<w:delText xml:space="preserve">\t</w:delText>' in norm and "<w:t " not in norm
        assert denormalize_run_breaks(norm) == xml

    def test_soft_break_variants(self):
        xml = '<w:r><w:t>a</w:t><w:br/><w:t>b</w:t><w:br w:type="textWrapping"/><w:t>c</w:t></w:r>'
        norm = normalize_run_breaks(xml)
        assert norm == '<w:r><w:t xml:space="preserve">a\nb\nc</w:t></w:r>'
        assert denormalize_run_breaks(norm) == '<w:r><w:t>a</w:t><w:br/><w:t>b</w:t><w:br/><w:t>c</w:t></w:r>'


class TestParseAndSave:
    def test_parse_exposes_tab_and_break(self, tmp_path):
        model = parse_docx(_tabbed_test_docx(tmp_path))
        text = model.get_paragraph(METHODS).plain_text
        assert text.startswith("Methods:\tThis was")
        assert "Phase 3 trial\nconducted" in text

    def test_read_paragraph_shows_tab(self, tmp_path):
        model = parse_docx(_tabbed_test_docx(tmp_path))
        assert "Methods:\tThis" in tools.read_paragraph(model, METHODS)["text"]

    def test_unedited_save_is_byte_identical(self, tmp_path):
        src = _tabbed_test_docx(tmp_path)
        out = _save(parse_docx(src), tmp_path / "out.docx")
        assert zipfile.ZipFile(out).read("word/document.xml") == zipfile.ZipFile(src).read("word/document.xml")

    def test_edit_elsewhere_keeps_tab_and_break(self, tmp_path):
        model = parse_docx(_tabbed_test_docx(tmp_path))
        text = model.get_paragraph(METHODS).plain_text
        tools.edit_paragraph(model, METHODS, text.replace("multicenter", "multi-centre"))
        out = _save(model, tmp_path / "out.docx")
        para = _para_xml(out, METHODS)
        assert para.count("<w:tab/>") == 1 and para.count("<w:br/>") == 1
        reparsed = parse_docx(out).get_paragraph(METHODS).plain_text
        assert reparsed.startswith("Methods:\tThis was") and "multi-centre" in reparsed

    def test_removing_tab_is_a_tracked_deletion(self, tmp_path):
        model = parse_docx(_tabbed_test_docx(tmp_path))
        text = model.get_paragraph(METHODS).plain_text
        tools.edit_paragraph(model, METHODS, text.replace("Methods:\t", "Methods: ", 1))
        para = _para_xml(_save(model, tmp_path / "out.docx"), METHODS)
        deletions = re.findall(r"<w:del\b.*?</w:del>", para, re.S)
        assert any("<w:tab/>" in d for d in deletions)

    def test_comment_anchor_offsets_follow_the_tab(self, tmp_path):
        plain = parse_docx(require_synthetic_file(TEST_DOCX))
        before = {t["thread_id"]: t["referenced_text"] for t in tools.list_comments(plain, "all")["threads"]}

        def transform(xml):
            para = re.search(r'<w:p [^>]*w14:paraId="%s".*?</w:p>' % RESULTS, xml, re.S).group(0)
            first_t = re.search(r"<w:t(?:\s[^>]*)?>", para)
            tabbed = para[: first_t.start()] + "<w:tab/>" + para[first_t.start():]
            return xml.replace(para, tabbed)

        tabbed = parse_docx(_with_document_xml(require_synthetic_file(TEST_DOCX), tmp_path / "t.docx", transform))
        assert tabbed.get_paragraph(RESULTS).plain_text.startswith("\t")
        after = {t["thread_id"]: t["referenced_text"] for t in tools.list_comments(tabbed, "all")["threads"]}
        assert after == before

    def test_tab_with_citation_field_survives_edit(self, tmp_path):
        src = _with_document_xml(
            require_synthetic_file(CITATION_FIELD_DOCX),
            tmp_path / "cited.docx",
            lambda xml: xml.replace(
                '<w:t xml:space="preserve">A prior randomized trial',
                '<w:t>Background</w:t><w:tab/><w:t xml:space="preserve">A prior randomized trial',
                1,
            ),
        )
        model = parse_docx(src)
        text = model.get_paragraph(CITED).plain_text
        assert text.startswith("Background\tA prior") and "[CITATION_1]" in text
        result = tools.edit_paragraph(model, CITED, text.replace("clear benefit", "definite benefit"))
        assert "degraded_citations" not in result
        para = _para_xml(_save(model, tmp_path / "out.docx"), CITED)
        assert para.count("<w:tab/>") == 1
        assert 'w:fldCharType="begin"' in para and "ADDIN EN.CITE" in para


class TestViewer:
    def test_tab_renders_as_gap_and_break_as_br(self, tmp_path):
        model = parse_docx(_tabbed_test_docx(tmp_path))
        block = next(b for b in render_document(model) if b.para_id == METHODS)
        assert '<span class="ws-tab"></span>' in block.html
        assert "<br>" in block.html
