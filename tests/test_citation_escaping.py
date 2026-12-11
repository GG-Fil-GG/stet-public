"""Hardening H15: characters next to a citation are saved once-escaped; position guard.

``test.docx`` is the pilot document: its Discussion paragraph holds an EndNote
citation ([CITATION_1]). Text the agent writes next to it must reach Word as
written, and the position-based paragraph tools must act where the agent asked.
"""

import re
import shutil
import zipfile

import pytest
from lxml import etree

from src.agent import tools
from src.agent.errors import ToolError
from src.document_model import DocumentSerializer, parse_docx
from src.document_model import structure
from tests.docx_structure import structural_problems
from tests.test_support import SYNTHETIC_TEST_DATA_DIR, require_synthetic_file

TEST_DOCX = SYNTHETIC_TEST_DATA_DIR / "test.docx"
DISCUSSION = "47BAD27B"
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
W14 = "{http://schemas.microsoft.com/office/word/2010/wordml}"

EDITED = (
    "Discussion: Doses <10 mg & >5 mg were studied, and safety was as in earlier studies [CITATION_1] "
    "(p<0.001; A&B >2), with no unexpected adverse events reported."
)


def _numbered(text: str) -> str:
    return re.sub(r"\[CITATION_\d+\]", "[CITATION_n]", text)


@pytest.fixture
def doc(tmp_path):
    src = tmp_path / "test.docx"
    shutil.copy(require_synthetic_file(TEST_DOCX), src)
    return parse_docx(src)


@pytest.fixture
def state(tmp_path):
    return tmp_path / "state"


def _save(model, tmp_path, name="out.docx"):
    out = tmp_path / name
    DocumentSerializer().serialize(model, out)
    with zipfile.ZipFile(out) as z:
        return out, z.read("word/document.xml").decode("utf-8")


def _paragraph(xml: str, para_id: str):
    root = etree.fromstring(xml.encode("utf-8"))
    return next(p for p in root.iter(f"{W}p") if p.get(f"{W14}paraId") == para_id)


def _current_text(p) -> str:
    return "".join(
        t.text or "" for t in p.iter(f"{W}t")
        if not any(etree.QName(a).localname == "del" for a in t.iterancestors())
    )


class TestEscaping:
    @pytest.mark.parametrize("track", [True, False])
    def test_characters_around_citation_saved_as_written(self, doc, tmp_path, track):
        tools.edit_paragraph(doc, DISCUSSION, EDITED, track_changes=track)
        out, xml = _save(doc, tmp_path)
        assert not re.search(r"&amp;(lt|gt|amp);", xml.replace("&amp;amp;", ""))
        p = _paragraph(xml, DISCUSSION)
        text = _current_text(p)
        assert "Doses <10 mg & >5 mg" in text and "(p<0.001; A&B >2)" in text
        assert len(p.findall(f".//{W}fldChar")) >= 3
        assert structural_problems(xml) == []
        assert _numbered(parse_docx(out).get_paragraph(DISCUSSION).plain_text) == _numbered(EDITED)

    def test_field_data_unchanged(self, doc, tmp_path):
        with zipfile.ZipFile(require_synthetic_file(TEST_DOCX)) as z:
            original = z.read("word/document.xml").decode("utf-8")
        tools.edit_paragraph(doc, DISCUSSION, EDITED, track_changes=False)
        _, xml = _save(doc, tmp_path)
        assert xml.count("&amp;amp;") == original.count("&amp;amp;")


class TestPositionsAfterEdit:
    @pytest.mark.parametrize("track", [True, False])
    def test_edit_then_split(self, doc, state, tmp_path, track):
        tools.edit_paragraph(doc, DISCUSSION, EDITED, track_changes=track)
        result = tools.split_paragraph(doc, DISCUSSION, "with no unexpected", state_dir=state)
        assert result["second_text"] == "with no unexpected adverse events reported."
        assert result["first_text"].endswith("(p<0.001; A&B >2), ")
        _, xml = _save(doc, tmp_path)
        assert _current_text(_paragraph(xml, result["new_para_id"])) == "with no unexpected adverse events reported."

    @pytest.mark.parametrize("track", [True, False])
    def test_edit_then_format(self, doc, state, tmp_path, track):
        tools.edit_paragraph(doc, DISCUSSION, EDITED, track_changes=track)
        tools.format_text(doc, DISCUSSION, "unexpected", bold=True, state_dir=state)
        _, xml = _save(doc, tmp_path)
        bold = [
            "".join(t.text or "" for t in r.iter(f"{W}t"))
            for r in _paragraph(xml, DISCUSSION).iter(f"{W}r")
            if r.find(f"{W}rPr/{W}b") is not None and r.find(f"{W}rPr/{W}rPrChange") is not None
        ]
        assert bold == ["unexpected"]


class TestGuard:
    @pytest.fixture
    def altered(self, monkeypatch):
        """Base copies whose Discussion paragraph gains ``extra`` at ``where`` ('start' or 'end')."""
        def install(where: str, extra: str = "XYZ"):
            original = structure.StructureDocument.paragraph

            def paragraph(self, para_id, **kwargs):
                p = original(self, para_id, **kwargs)
                if para_id == DISCUSSION:
                    texts = list(p.iter(f"{W}t"))
                    t = texts[0] if where == "start" else texts[-1]
                    t.text = extra + (t.text or "") if where == "start" else (t.text or "") + extra
                return p

            monkeypatch.setattr(structure.StructureDocument, "paragraph", paragraph)
        return install

    @pytest.mark.parametrize("call", [
        lambda doc, state: tools.split_paragraph(doc, DISCUSSION, "The safety profile", state_dir=state),
        lambda doc, state: tools.format_text(doc, DISCUSSION, "safety", italic=True, state_dir=state),
    ])
    def test_mismatch_refused(self, doc, state, altered, call):
        altered("start")
        before = doc.get_paragraph(DISCUSSION).plain_text
        source = doc.source_path
        with pytest.raises(ToolError) as exc:
            call(doc, state)
        assert exc.value.code == "text_mismatch"
        assert doc.get_paragraph(DISCUSSION).plain_text == before
        assert doc.source_path == source

    def test_mismatch_after_position_allowed(self, doc, state, altered):
        altered("end")
        result = tools.split_paragraph(doc, DISCUSSION, "The safety profile", state_dir=state)
        assert result["second_text"].startswith("The safety profile")
