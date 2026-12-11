"""M9f Track A: deterministic dash / control-character robustness floor.

The M9e manual QA showed the model emitting a dash as a C0 control character
(figure dash U+2012 -> U+0012), which the old XML sanitizer stripped, fusing the
digits. This track guarantees, deterministically:

- the dash family (U+2010/2012/2013/2014/2015/2212, + nb-hyphen) is protected at
  the LLM boundary so the raw char never reaches the model;
- a residual control char the model emits is mapped back to its dash (or a space)
  at the boundary (``restore``) and again at serialize (``_sanitize_for_xml``);
- stripping an illegal char substitutes a space, so text/numbers never fuse.

See docs/specs/stage1_M9f_spec.md.
"""

import zipfile
from xml.etree import ElementTree as ET

import pytest

from src.document_model import parse_docx
from src.document_model.serializer_common import (
    _sanitize_for_xml,
    scrub_control_chars,
    CONTROL_TO_DASH,
)
from src.agent import tools
from src.agent import unicode_protection as up
from tests.test_support import DASH_FAMILY_DOCX, require_synthetic_file

FIGDASH_PARA = "7E000001"   # "...2013‒2017..." (U+2012) + [CITATION_1]
ENDASH_PARA = "7E000002"    # "...2018–2024..." (U+2013)


# --------------------------------------------------------------------------- #
# scrub_control_chars / _sanitize_for_xml
# --------------------------------------------------------------------------- #

class TestScrubControlChars:
    @pytest.mark.parametrize("code,dash", list(CONTROL_TO_DASH.items()))
    def test_dash_low_byte_mapped_back(self, code, dash):
        assert scrub_control_chars(f"2013{chr(code)}2017") == f"2013{dash}2017"

    def test_other_control_becomes_space_never_empty(self):
        # A stray control char must not fuse neighbours.
        assert scrub_control_chars("word\x07word") == "word word"
        assert scrub_control_chars("12\x0734") == "12 34"

    def test_keeps_tab_newline_cr(self):
        assert scrub_control_chars("a\tb\nc\rd") == "a\tb\nc\rd"

    def test_surrogate_becomes_space(self):
        assert scrub_control_chars("a" + chr(0xD800) + "b") == "a b"

    def test_normal_unicode_preserved(self):
        assert scrub_control_chars("x \u2265 y \u2013 z") == "x \u2265 y \u2013 z"

    def test_empty_safe(self):
        assert scrub_control_chars("") == ""


class TestSanitizeForXml:
    def test_control_dash_recovered_not_fused(self):
        # The exact M9e failure mode: figure dash corrupted to U+0012.
        assert _sanitize_for_xml("2013\x122017") == "2013\u20122017"

    def test_illegal_control_spaced_not_dropped(self):
        assert _sanitize_for_xml("a\x00b") == "a b"

    def test_valid_text_unchanged(self):
        assert _sanitize_for_xml("normal \u2265 text\twith\nlines") == "normal \u2265 text\twith\nlines"


# --------------------------------------------------------------------------- #
# Protection map (A1) + boundary guard (A3)
# --------------------------------------------------------------------------- #

class TestProtectionMap:
    @pytest.mark.parametrize("ch", sorted(up.M9F_AGENT_ADDITIONS))
    def test_dash_family_round_trips(self, ch):
        s = f"range 2013{ch}2017 here"
        protected = up.protect(s)
        assert ch not in protected and "__UNICODE_" in protected
        assert up.restore(protected) == s

    def test_m9f_chars_present_in_map(self):
        for ch in ("\u2010", "\u2012", "\u2015", "\u2212"):
            assert ch in up.UNICODE_PROTECTION_MAP

    def test_agent_additions_union(self):
        assert up.AGENT_ONLY_ADDITIONS == up.M9D_AGENT_ADDITIONS | up.M9F_AGENT_ADDITIONS


class TestBoundaryGuard:
    def test_restore_maps_control_char_to_dash(self):
        # A residual control char in model output is recovered.
        assert up.restore("period 2013\x132017 end") == "period 2013\u20132017 end"

    def test_restore_spaces_other_control(self):
        assert up.restore("bad\x07char") == "bad char"

    def test_restore_still_restores_tokens(self):
        assert up.restore("a __UNICODE_FIGDASH__ b") == "a \u2012 b"

    def test_restore_arguments_scrubs_nested(self):
        out = up.restore_arguments({"new_text": "y 2013\x132017", "para_id": "ABC"})
        assert out["new_text"] == "y 2013\u20132017"
        assert out["para_id"] == "ABC"


# --------------------------------------------------------------------------- #
# End-to-end on the dash-family fixture
# --------------------------------------------------------------------------- #

def _export_reparse(model, tmp_path):
    tools.export_document(model, "out.docx", workspace_root=tmp_path,
                          include_track_changes=True, overwrite=True)
    out = tmp_path / "out.docx"
    ET.fromstring(zipfile.ZipFile(out).read("word/document.xml"))  # valid OOXML
    return parse_docx(out)


class TestFixtureRoundTrip:
    def test_native_dashes_survive_plain_roundtrip(self, tmp_path):
        model = parse_docx(require_synthetic_file(DASH_FAMILY_DOCX))
        rp = _export_reparse(model, tmp_path)
        assert "\u2012" in rp.get_paragraph(FIGDASH_PARA).plain_text
        assert "\u2013" in rp.get_paragraph(ENDASH_PARA).plain_text

    def test_control_char_in_prose_spaced_not_fused(self, tmp_path):
        # A control char outside a numeric range (so the repair ignores it) must
        # be serialized as a space, never fusing words, and never reach the file.
        model = parse_docx(require_synthetic_file(DASH_FAMILY_DOCX))
        tools.edit_paragraph(model, ENDASH_PARA, "Follow-up\x07spanned 2018\u20132024 in all arms.")
        rp = _export_reparse(model, tmp_path)
        text = rp.get_paragraph(ENDASH_PARA).plain_text
        assert "\x07" not in text and "Follow-up spanned" in text
        assert "\u2013" in text  # the real en dash is untouched

    def test_control_char_figure_dash_recovered_on_export(self, tmp_path):
        # Figure-dash range dropped as U+0012; the numeric repair targets en
        # dashes only, so the serializer's remap is what recovers U+2012 here.
        model = parse_docx(require_synthetic_file(DASH_FAMILY_DOCX))
        tools.edit_paragraph(model, FIGDASH_PARA,
                             "Across the 2013\x122017 period [CITATION_1] enrolment held.")
        rp = _export_reparse(model, tmp_path)
        text = rp.get_paragraph(FIGDASH_PARA).plain_text
        assert "\x12" not in text
        assert "2013\u20122017" in text  # figure dash recovered, digits not fused
