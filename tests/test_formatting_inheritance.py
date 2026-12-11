"""Hardening H1: text inserted by a plain-text edit inherits run formatting.

Word-like rule: a replacement takes the formatting of the first replaced
character; a pure insertion takes the run it lands in, or the preceding run at
a boundary (following run at the paragraph start). Field display runs and
superscript/subscript runs are never inherited from.
"""

import re
import zipfile
from xml.etree import ElementTree as ET

from src.agent import tools
from src.document_model import parse_docx
from src.document_model.serializer import DocumentSerializer
from tests.test_support import CITATION_FIELD_DOCX, require_synthetic_file

LABEL_PARA = "61E53057"    # bold "Introduction:" + plain body
SINGLE_FIELD_PARA = "1A2B3C40"  # "...clear benefit [CITATION_1] in this setting."

_SELECTIVE_RUN = '<w:r><w:t xml:space="preserve">, a novel selective aldosterone'
_STETOMAB_RUN = '<w:r><w:t>Stetomab</w:t></w:r>'
_CITATION_DISPLAY_RUN = '<w:r><w:rPr><w:noProof/></w:rPr><w:t xml:space="preserve">[1]</w:t></w:r>'


def _variant(tmp_path, *replacements):
    """Copy of the citation fixture with document.xml string replacements applied."""
    src = require_synthetic_file(CITATION_FIELD_DOCX)
    out = tmp_path / "variant.docx"
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "word/document.xml":
                xml = data.decode("utf-8")
                for old, new in replacements:
                    assert old in xml, old
                    xml = xml.replace(old, new, 1)
                data = xml.encode("utf-8")
            zout.writestr(item, data)
    return out


def _edit_and_export(tmp_path, docx_path, para_id, transform):
    model = parse_docx(docx_path)
    text = model.get_paragraph(para_id).plain_text
    tools.edit_paragraph(model, para_id, transform(text))
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    tools.export_document(model, "o.docx", workspace_root=out_dir,
                          include_track_changes=True, overwrite=True)
    xml = zipfile.ZipFile(out_dir / "o.docx").read("word/document.xml").decode("utf-8")
    ET.fromstring(xml)  # valid OOXML
    start = xml.find(f'w14:paraId="{para_id}"')
    return xml, xml[start:xml.find("</w:p>", start)]


def _inserted_runs(para_xml):
    """[(text, rPr)] for every run inside a <w:ins> in the paragraph."""
    runs = []
    for ins in re.findall(r"<w:ins\b[^>]*>(.*?)</w:ins>", para_xml, re.S):
        for run in re.findall(r"<w:r\b[^>]*>(.*?)</w:r>", ins, re.S):
            text = "".join(re.findall(r"<w:t[^>]*>([^<]*)</w:t>", run))
            rpr = re.search(r"<w:rPr>.*?</w:rPr>", run, re.S)
            runs.append((text, rpr.group(0) if rpr else ""))
    return runs


def _ins(para_xml, needle):
    matches = [rpr for text, rpr in _inserted_runs(para_xml) if needle in text]
    assert matches, f"no inserted run containing {needle!r}: {_inserted_runs(para_xml)}"
    return matches[0]


class TestFormattingInheritance:
    def test_renamed_bold_label_stays_bold(self, tmp_path):
        src = require_synthetic_file(CITATION_FIELD_DOCX)
        _, para = _edit_and_export(
            tmp_path, src, LABEL_PARA, lambda t: t.replace("Introduction:", "Background:", 1))
        assert "<w:b/>" in _ins(para, "Background:")
        deleted = re.search(r"<w:del\b[^>]*>(.*?)</w:del>", para, re.S).group(1)
        assert "<w:b/>" in deleted

    def test_replaced_word_in_italic_run_stays_italic(self, tmp_path):
        src = _variant(tmp_path, (_STETOMAB_RUN, '<w:r><w:rPr><w:i/></w:rPr><w:t>Stetomab</w:t></w:r>'))
        _, para = _edit_and_export(
            tmp_path, src, LABEL_PARA, lambda t: t.replace("Stetomab,", "Stetomab-X,", 1))
        assert "<w:i/>" in _ins(para, "Stetomab-X")

    def test_word_inserted_inside_italic_phrase_is_italic(self, tmp_path):
        src = _variant(tmp_path, (
            _SELECTIVE_RUN,
            '<w:r><w:rPr><w:i/></w:rPr><w:t xml:space="preserve">, a novel selective aldosterone',
        ))
        _, para = _edit_and_export(
            tmp_path, src, LABEL_PARA,
            lambda t: t.replace("novel selective", "novel highly selective", 1))
        assert "<w:i/>" in _ins(para, "highly")

    def test_plain_rewrite_does_not_leak_formatting(self, tmp_path):
        src = require_synthetic_file(CITATION_FIELD_DOCX)
        _, para = _edit_and_export(
            tmp_path, src, LABEL_PARA,
            lambda t: t.replace("remains a leading cause of", "is a major driver of", 1))
        for text, rpr in _inserted_runs(para):
            assert "<w:b/>" not in rpr and "<w:i/>" not in rpr, (text, rpr)

    def test_insert_at_paragraph_start_inherits_following_run(self, tmp_path):
        src = require_synthetic_file(CITATION_FIELD_DOCX)
        _, para = _edit_and_export(tmp_path, src, LABEL_PARA, lambda t: "Revised " + t)
        assert "<w:b/>" in _ins(para, "Revised")

    def test_text_after_superscript_citation_is_not_superscript(self, tmp_path):
        src = _variant(tmp_path, (
            _CITATION_DISPLAY_RUN,
            '<w:r><w:rPr><w:noProof/><w:vertAlign w:val="superscript"/></w:rPr>'
            '<w:t xml:space="preserve">[1]</w:t></w:r>',
        ))
        xml, para = _edit_and_export(
            tmp_path, src, SINGLE_FIELD_PARA,
            lambda t: t.replace("[CITATION_1] in this setting.", "[CITATION_1] in this specific setting.", 1))
        assert "vertAlign" not in _ins(para, "specific")
        assert xml.count("<w:fldChar") == 12  # all citation fields still live


class TestInheritedRprHelper:
    RUNS = [
        {"text": "Bold", "rPr": "<w:rPr><w:b/></w:rPr>", "formatting": {"bold"},
         "start_pos": 0, "end_pos": 4, "in_field": False},
        {"text": " plain ", "rPr": "", "formatting": set(),
         "start_pos": 4, "end_pos": 11, "in_field": False},
        {"text": "[1]", "rPr": '<w:rPr><w:vertAlign w:val="superscript"/></w:rPr>',
         "formatting": {"superscript"}, "start_pos": 11, "end_pos": 14, "in_field": True},
    ]

    def _helper(self):
        return DocumentSerializer.__new__(DocumentSerializer)._inherited_rpr_for_insert

    def test_boundary_prefers_preceding_run(self):
        assert self._helper()(self.RUNS, 4) == "<w:rPr><w:b/></w:rPr>"

    def test_replacement_uses_first_replaced_char(self):
        assert self._helper()(self.RUNS, 4, replaced_pos=0) == "<w:rPr><w:b/></w:rPr>"

    def test_field_and_superscript_runs_are_skipped(self):
        # After the citation: preceding run is the field → fall back to nothing usable after it.
        assert self._helper()(self.RUNS, 14) == ""
        # Replacing the citation itself falls back to the plain run before it.
        assert self._helper()(self.RUNS, 11, replaced_pos=11) == ""

    def test_strip_drops_rprchange_and_vertalign(self):
        strip = DocumentSerializer._strip_rpr_for_insert
        rpr = ('<w:rPr><w:i/><w:vertAlign w:val="subscript"/>'
               '<w:rPrChange w:id="1" w:author="a"><w:rPr/></w:rPrChange></w:rPr>')
        assert strip(rpr) == "<w:rPr><w:i/></w:rPr>"
        assert strip('<w:rPr><w:vertAlign w:val="superscript"/></w:rPr>') == ""
