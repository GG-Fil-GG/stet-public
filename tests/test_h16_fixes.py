"""Hardening H16: edits next to author-year citations; paragraphs holding a text box."""

import re
import zipfile
from pathlib import Path

import pytest

from src.agent import tools
from src.diff_core import _diff_tokens, compute_diff
from src.diff_utils import DiffOperation
from src.document_model import parse_docx
from src.document_model.paragraph import Paragraph, Run
from src.document_model.plain_text_edits import apply_revision_from_plain_text
from src.document_model.serializer_common import find_paragraph, strip_text_boxes
from tests.docx_structure import structural_problems
from tests.test_h9_fixes import _p, _r, _tc, _text_box
from tests.test_support import TEST_DOCX, require_synthetic_file
from tests.test_tabs_breaks import _para_xml, _save, _with_document_xml

PARA, CELL, AFTER, BOXED, BOX_INNER = "1D000001", "1D000002", "1D000003", "1E000001", "1E000002"


def _field(display: str) -> str:
    return (
        '<w:r><w:fldChar w:fldCharType="begin"/></w:r>'
        '<w:r><w:instrText xml:space="preserve"> ADDIN EN.CITE </w:instrText></w:r>'
        '<w:r><w:fldChar w:fldCharType="separate"/></w:r>' + _r(display)
        + '<w:r><w:fldChar w:fldCharType="end"/></w:r>'
    )


AUTHOR, OTHER = "(Author 2019)", "(Other et al. 2020)"


def _docx(tmp_path: Path, body: str) -> Path:
    def transform(xml: str) -> str:
        start = xml.index('<w:body>') + len('<w:body>')
        return xml[:start] + body + _p(AFTER, _r("After.")) + xml[start:]
    return _with_document_xml(require_synthetic_file(TEST_DOCX), tmp_path / "in.docx", transform)


def _doc_xml(docx: Path) -> str:
    return zipfile.ZipFile(docx).read("word/document.xml").decode("utf-8")


def _placeholders(model, para_id: str) -> list:
    return re.findall(r"\[CITATION_\d+\]", model.get_paragraph(para_id).plain_text)


# (inner XML, change to the placeholder text, expected visible text after saving)
CASES = {
    "append after a final citation": (
        _r("Shown before ") + _field(AUTHOR), lambda t, c: t + " added", f"Shown before {AUTHOR} added",
    ),
    "append after a joined citation": (
        _r("Shown before.") + _field(AUTHOR), lambda t, c: t + " added", f"Shown before.{AUTHOR} added",
    ),
    "edit before the citation": (
        _r("Shown here ") + _field(AUTHOR) + _r(" end."), lambda t, c: t.replace("here", "there"),
        f"Shown there {AUTHOR} end.",
    ),
    "edit after the citation": (
        _r("Shown ") + _field(AUTHOR) + _r(" and the end."), lambda t, c: t.replace("end.", "finish."),
        f"Shown {AUTHOR} and the finish.",
    ),
    "edit the word joined to the citation": (
        _r("Shown before.") + _field(AUTHOR) + _r(" Tail."), lambda t, c: t.replace("before.", "after."),
        f"Shown after.{AUTHOR} Tail.",
    ),
    "change punctuation joined after the citation": (
        _r("Shown ") + _field(AUTHOR) + _r(". Tail."), lambda t, c: t.replace(f"{c[0]}.", f"{c[0]};"),
        f"Shown {AUTHOR}; Tail.",
    ),
    "delete the citation": (
        _r("Shown ") + _field(AUTHOR) + _r(" end."), lambda t, c: t.replace(f" {c[0]}", ""), "Shown end.",
    ),
    "two citations, edit at the end": (
        _r("A ") + _field(AUTHOR) + _r(" b ") + _field(OTHER) + _r(" c end."),
        lambda t, c: t.replace("end.", "finish."), f"A {AUTHOR} b {OTHER} c finish.",
    ),
    "numbered citation (unchanged behaviour)": (
        _r("Shown before ") + _field("[3]") + _r(" end."), lambda t, c: t.replace("end.", "finish."),
        "Shown before [3] finish.",
    ),
}


class TestCitationEdits:
    @pytest.mark.parametrize("track", [True, False])
    @pytest.mark.parametrize("case", list(CASES))
    def test_saved_text_is_the_agents_text(self, tmp_path, case, track):
        inner, change, expected = CASES[case]
        model = parse_docx(_docx(tmp_path, _p(PARA, inner)))
        new_text = change(model.get_paragraph(PARA).plain_text, _placeholders(model, PARA))
        tools.edit_paragraph(model, PARA, new_text, track_changes=track)
        assert model.get_paragraph(PARA).plain_text == new_text

        out = _save(model, tmp_path / "out.docx")
        assert structural_problems(_doc_xml(out)) == []
        reread = parse_docx(out)
        if track:
            tools.resolve_tracked_changes(reread, "accept", para_ids=[PARA])
            reread = parse_docx(_save(reread, tmp_path / "accepted.docx"))
        para = reread.get_paragraph(PARA)
        assert para.raw_text == expected
        assert len(para.field_codes) == expected.count("(") + expected.count("[")

    @pytest.mark.parametrize("case", ["append after a final citation", "append after a joined citation",
                                      "edit the word joined to the citation",
                                      "change punctuation joined after the citation"])
    def test_kept_citation_is_not_deleted_and_reinserted(self, tmp_path, case):
        inner, change, _ = CASES[case]
        model = parse_docx(_docx(tmp_path, _p(PARA, inner)))
        tools.edit_paragraph(model, PARA, change(model.get_paragraph(PARA).plain_text, _placeholders(model, PARA)))
        para = _para_xml(_save(model, tmp_path / "out.docx"), PARA)
        assert "<w:delInstrText" not in para
        assert 'fldCharType="begin"' not in "".join(re.findall(r"<w:ins\b.*?</w:ins>", para, re.S))

    def test_append_is_one_insertion_after_the_citation(self, tmp_path):
        model = parse_docx(_docx(tmp_path, _p(PARA, _r("Shown before ") + _field(AUTHOR))))
        tools.edit_paragraph(model, PARA, model.get_paragraph(PARA).plain_text + " added")
        para = _para_xml(_save(model, tmp_path / "out.docx"), PARA)
        assert "<w:del " not in para
        assert re.findall(r"<w:ins\b.*?</w:ins>", para, re.S) and para.index("<w:ins ") > para.index('fldCharType="end"')

    def test_card_ui_path_gives_the_same_text(self, tmp_path):
        inner, change, _ = CASES["two citations, edit at the end"]
        model = parse_docx(_docx(tmp_path, _p(PARA, inner)))
        new_text = change(model.get_paragraph(PARA).plain_text, _placeholders(model, PARA))
        apply_revision_from_plain_text(model, [PARA], new_text, author="Stet", track_changes=True)
        assert model.get_paragraph(PARA).plain_text == new_text

    def test_cell_with_citation(self, tmp_path):
        table = ('<w:tbl><w:tblPr/><w:tblGrid><w:gridCol w:w="2000"/></w:tblGrid><w:tr>'
                 + _tc(_p(CELL, _r("Value.") + _field(AUTHOR))) + '</w:tr></w:tbl>')
        model = parse_docx(_docx(tmp_path, table))
        tools.edit_paragraph(model, CELL, model.get_paragraph(CELL).plain_text + " added")
        reread = parse_docx(_save(model, tmp_path / "out.docx"))
        assert reread.get_paragraph(CELL).raw_text == f"Value.{AUTHOR} added"

    def test_clearing_a_cell_with_citation(self, tmp_path):
        table = ('<w:tbl><w:tblPr/><w:tblGrid><w:gridCol w:w="2000"/></w:tblGrid><w:tr>'
                 + _tc(_p(CELL, _r("Value ") + _field(AUTHOR) + _r(" end"))) + '</w:tr></w:tbl>')
        model = parse_docx(_docx(tmp_path, table))
        tools.edit_paragraph(model, CELL, "")
        assert model.get_paragraph(CELL).plain_text == ""


class TestRunOffsets:
    def _para(self) -> Paragraph:
        field_xml = _field(AUTHOR)
        return Paragraph(
            para_id="1D000009", text_id="", runs=[Run(text="Ab "), Run(text=AUTHOR), Run(text=" cd")],
            field_codes={"[CITATION_1]": field_xml},
        )

    def test_offsets_map_through_the_placeholder(self):
        para = self._para()
        assert para.plain_text == "Ab [CITATION_1] cd"
        assert para._run_offset(3) == 3
        assert para._run_offset(len("Ab [CITATION_1] ")) == len(f"Ab {AUTHOR} ")
        assert para._run_offset(4) == 3 and para._run_offset(14) == 3 + len(AUTHOR)

    def test_delete_and_insert_after_the_citation(self):
        para = self._para()
        start = para.plain_text.index("cd")
        para.delete_text(start, start + 2)
        para.insert_text(start, "ef")
        assert para.plain_text == "Ab [CITATION_1] ef"
        assert para.raw_text == f"Ab {AUTHOR} ef"

    def test_no_citations_unchanged(self):
        para = Paragraph(para_id="1D00000A", text_id="", runs=[Run(text="Plain")])
        assert para._run_offset(3) == 3


class TestWordDiff:
    @staticmethod
    def _ops(a: str, b: str) -> list:
        return [(o.op, o.text) for o in compute_diff(a, b).operations]

    def test_append_after_last_word_is_one_insertion(self):
        assert self._ops("The end.", "The end. More") == [
            (DiffOperation.EQUAL, "The end."), (DiffOperation.INSERT, " More"),
        ]

    def test_whitespace_only_change(self):
        assert self._ops("a  b", "a b") == [
            (DiffOperation.EQUAL, "a "), (DiffOperation.DELETE, " "), (DiffOperation.EQUAL, "b"),
        ]

    def test_joined_citation_stays_equal(self):
        assert self._ops("Shown before.[CITATION_1] end", "Shown after.[CITATION_1] end") == [
            (DiffOperation.EQUAL, "Shown "), (DiffOperation.DELETE, "before."), (DiffOperation.INSERT, "after."),
            (DiffOperation.EQUAL, "[CITATION_1] end"),
        ]

    def test_word_change_unchanged(self):
        assert self._ops("The quick fox", "The fast fox") == [
            (DiffOperation.EQUAL, "The "), (DiffOperation.DELETE, "quick "), (DiffOperation.INSERT, "fast "),
            (DiffOperation.EQUAL, "fox"),
        ]

    def test_placeholder_tokens(self):
        assert _diff_tokens("a.[CITATION_1]. b") == ["a.", "[CITATION_1]", ". ", "b"]
        assert _diff_tokens("a [CITATION_12] b") == ["a ", "[CITATION_12] ", "b"]


BOX_BODY = _p(BOXED, _r("Figure 2 shows ") + _text_box(BOX_INNER, "Stage III") + _r(" the staging."))


class TestTextBoxParagraph:
    @pytest.fixture
    def boxed(self, tmp_path):
        return _docx(tmp_path, BOX_BODY)

    @staticmethod
    def _check_box(out: Path) -> str:
        xml = _doc_xml(out)
        assert structural_problems(xml) == []
        para = _para_xml(out, BOXED)
        assert para.count("<w:txbxContent") == 2 and para.count("Stage III") == 2
        return para

    def test_reads_its_own_text_once(self, boxed):
        model = parse_docx(boxed)
        assert model.get_paragraph(BOXED).raw_text == "Figure 2 shows  the staging."
        assert model.get_paragraph(BOXED).plain_text == "Figure 2 shows [TEXT_BOX_1] the staging."  # H17
        assert model.get_paragraph(BOX_INNER) is None

    @pytest.mark.parametrize("track", [True, False])
    def test_edit_before_and_after_the_box(self, boxed, tmp_path, track):
        model = parse_docx(boxed)
        tools.edit_paragraph(model, BOXED, "Figure 2 illustrates [TEXT_BOX_1] the full staging.", track_changes=track)
        out = _save(model, tmp_path / "out.docx")
        para = self._check_box(out)
        assert para.rindex("illustrates") < para.index("<w:txbxContent") < para.rindex("full")
        reread = parse_docx(out)
        if track:
            tools.resolve_tracked_changes(reread, "accept", para_ids=[BOXED])
        assert reread.get_paragraph(BOXED).raw_text == "Figure 2 illustrates  the full staging."

    def test_deleting_all_text_keeps_the_box(self, boxed, tmp_path):
        model = parse_docx(boxed)
        tools.edit_paragraph(model, BOXED, "[TEXT_BOX_1]", track_changes=False)
        out = _save(model, tmp_path / "out.docx")
        self._check_box(out)
        assert parse_docx(out).get_paragraph(BOXED).raw_text == ""

    def test_comment_and_format(self, boxed, tmp_path):
        model = parse_docx(boxed)
        start = model.get_paragraph(BOXED).plain_text.index("staging")
        tools.add_comment(model, BOXED, start, start + len("staging"), "Which staging?")
        tools.format_text(model, BOXED, "staging", italic=True, state_dir=tmp_path / "state")
        out = _save(model, tmp_path / "out.docx")
        self._check_box(out)
        thread = next(t for t in tools.list_comments(parse_docx(out), "all")["threads"] if t["para_id"] == BOXED)
        assert thread["referenced_text"] == "staging"

    def test_paragraph_tools_keep_the_box(self, boxed, tmp_path):
        model = parse_docx(boxed)
        tools.split_paragraph(model, BOXED, "the staging", state_dir=tmp_path / "state")
        out = _save(model, tmp_path / "out.docx")
        xml = _doc_xml(out)
        assert structural_problems(xml) == [] and xml.count("<w:txbxContent") == 2

        model = parse_docx(boxed)
        tools.merge_paragraphs(model, BOXED, state_dir=tmp_path / "state2")
        xml = _doc_xml(_save(model, tmp_path / "out2.docx"))
        assert structural_problems(xml) == [] and xml.count("<w:txbxContent") == 2

        # A tracked paragraph deletion keeps the box inside the deleted run; its own text stays w:t,
        # as Word writes it (H17).
        model = parse_docx(boxed)
        tools.delete_paragraph(model, BOXED, state_dir=tmp_path / "state3")
        xml = _doc_xml(_save(model, tmp_path / "out3.docx"))
        assert structural_problems(xml) == [] and xml.count("<w:txbxContent") == 2
        assert re.search(r"<w:del\b[^>]*>(?:(?!</w:del>).)*<w:txbxContent", xml, re.S)


class TestHelpers:
    def test_find_paragraph_ends_at_its_own_close(self):
        xml = "<w:body>" + BOX_BODY + _p(AFTER, _r("After.")) + "</w:body>"
        found = find_paragraph(xml, BOXED)
        assert found.group(0) == BOX_BODY
        assert found.content == BOX_BODY[BOX_BODY.index(">") + 1:-len("</w:p>")]
        assert find_paragraph(xml, BOX_INNER).group(0).count("Stage III") == 1
        assert find_paragraph(xml, "1F000000") is None

    def test_find_paragraph_self_closing(self):
        xml = '<w:body><w:p w14:paraId="1D00000B"/></w:body>'
        found = find_paragraph(xml, "1D00000B")
        assert found.group(0) == '<w:p w14:paraId="1D00000B"/>' and found.content == ""

    def test_strip_text_boxes(self):
        stripped = strip_text_boxes(BOX_BODY)
        assert "Stage III" not in stripped and "Figure 2 shows " in stripped and "the staging." in stripped
