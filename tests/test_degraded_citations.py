"""H3: safety-net visibility, altered_numbers placeholder fix, tool argument validation.

A real degrade has no current repro, so these tests force the M9e safety net to
fire by corrupting one citation's stored field XML in the in-memory model (an
extra ``</w:r>``): restoring it would unbalance the paragraph, so the serializer
keeps the citation as static text — exactly the path H3 makes visible.
"""

import shutil
import zipfile
from dataclasses import replace
from xml.etree import ElementTree as ET

import pytest

from src.agent import AgentLoop, LLMToolResponse, ToolCall, ToolErrorPolicy, tools
from src.agent.registry import TOOLS
from src.document_model import parse_docx
from src.document_model.serializer import DocumentSerializer
from src.workspace import state as ws_state
from tests.test_support import CITATION_FIELD_DOCX, require_synthetic_file

SINGLE_FIELD_PARA = "1A2B3C40"   # "...clear benefit [CITATION_1] in this setting."
MULTI_FIELD_PARA = "1A2B3C41"    # [CITATION_2..4] + "2013–2019"
KEEP_SINGLE = "An earlier randomized trial clearly showed benefit [CITATION_1] here."


def _fixture():
    return parse_docx(require_synthetic_file(CITATION_FIELD_DOCX))


def _break_field(model, para_id=SINGLE_FIELD_PARA, placeholder="[CITATION_1]") -> str:
    """Make ``placeholder``'s restore unbalance the paragraph; return its display text."""
    para = model.get_paragraph(para_id)
    display = DocumentSerializer()._extract_field_display_text(para.field_codes[placeholder])
    para.field_codes[placeholder] += "</w:r>"
    return display


def _no_citation_para_id(model) -> str:
    for para in model.body.iter_paragraphs():
        if para.plain_text.strip() and not para.field_codes:
            return para.para_id
    raise AssertionError("fixture has no citation-free paragraph")


# --------------------------------------------------------------------------- #
# Probe
# --------------------------------------------------------------------------- #

class TestProbe:
    def test_probe_reports_degrade_for_edited_paragraph(self):
        model = _fixture()
        display = _break_field(model)
        tools.edit_paragraph(model, SINGLE_FIELD_PARA, KEEP_SINGLE)
        found = DocumentSerializer().probe_field_degrades(model, [SINGLE_FIELD_PARA])
        assert found == [
            {"para_id": SINGLE_FIELD_PARA, "placeholder": "[CITATION_1]", "display_text": display}
        ]

    def test_probe_filters_to_requested_paragraphs(self):
        model = _fixture()
        _break_field(model)
        tools.edit_paragraph(model, SINGLE_FIELD_PARA, KEEP_SINGLE)
        assert DocumentSerializer().probe_field_degrades(model, [MULTI_FIELD_PARA]) == []

    def test_probe_leaves_model_and_disk_untouched(self, tmp_path):
        src = tmp_path / "doc.docx"
        shutil.copyfile(require_synthetic_file(CITATION_FIELD_DOCX), src)
        model = parse_docx(src)
        _break_field(model)
        tools.edit_paragraph(model, SINGLE_FIELD_PARA, KEEP_SINGLE)
        texts = [p.plain_text for p in model.body.iter_paragraphs()]
        pending, dirty = model.revisions.pending_count, model.is_dirty
        files = sorted(tmp_path.iterdir())

        DocumentSerializer().probe_field_degrades(model, [SINGLE_FIELD_PARA])

        assert [p.plain_text for p in model.body.iter_paragraphs()] == texts
        assert (model.revisions.pending_count, model.is_dirty) == (pending, dirty)
        assert sorted(tmp_path.iterdir()) == files

    def test_probe_without_source_returns_empty(self):
        model = _fixture()
        model.source_path = None
        assert DocumentSerializer().probe_field_degrades(model, [SINGLE_FIELD_PARA]) == []


# --------------------------------------------------------------------------- #
# edit_paragraph
# --------------------------------------------------------------------------- #

class TestEditParagraphResult:
    def test_degraded_citations_reported_and_edit_applied(self):
        model = _fixture()
        display = _break_field(model)
        result = tools.edit_paragraph(model, SINGLE_FIELD_PARA, KEEP_SINGLE)
        assert result["applied"] is True
        assert result["degraded_citations"] == [
            {"placeholder": "[CITATION_1]", "display_text": display}
        ]
        assert "clearly showed" in model.get_paragraph(SINGLE_FIELD_PARA).plain_text

    def test_safe_citation_edit_has_no_degrades(self):
        model = _fixture()
        result = tools.edit_paragraph(model, SINGLE_FIELD_PARA, KEEP_SINGLE)
        assert "degraded_citations" not in result

    def test_no_citation_paragraph_has_no_degrades(self):
        model = _fixture()
        para_id = _no_citation_para_id(model)
        result = tools.edit_paragraph(model, para_id, "A completely rewritten sentence.")
        assert "degraded_citations" not in result

    def test_removed_citation_texts_align_with_removed_citations(self):
        model = _fixture()
        display = DocumentSerializer()._extract_field_display_text(
            model.get_paragraph(MULTI_FIELD_PARA).field_codes["[CITATION_3]"]
        )
        result = tools.edit_paragraph(
            model, MULTI_FIELD_PARA,
            "Earlier work showed efficacy [CITATION_2] and meta-analyses [CITATION_4] "
            "confirmed it across 2013\u20132019 cohorts.",
        )
        assert result["removed_citations"] == ["[CITATION_3]"]
        assert result["removed_citation_texts"] == [display]


# --------------------------------------------------------------------------- #
# Export / save
# --------------------------------------------------------------------------- #

def _document_xml(path) -> str:
    return zipfile.ZipFile(path).read("word/document.xml").decode("utf-8")


class TestExportAndSave:
    def test_export_reports_degrade_and_file_stays_valid(self, tmp_path):
        model = _fixture()
        display = _break_field(model)
        tools.edit_paragraph(model, SINGLE_FIELD_PARA, KEEP_SINGLE)
        result = tools.export_document(model, "out.docx", workspace_root=tmp_path)
        assert result["degraded_citations"] == [
            {"para_id": SINGLE_FIELD_PARA, "placeholder": "[CITATION_1]", "display_text": display}
        ]
        ET.fromstring(_document_xml(tmp_path / "out.docx"))

    def test_export_without_degrade_omits_key(self, tmp_path):
        model = _fixture()
        tools.edit_paragraph(model, SINGLE_FIELD_PARA, KEEP_SINGLE)
        result = tools.export_document(model, "out.docx", workspace_root=tmp_path)
        assert "degraded_citations" not in result

    def test_workspace_save_route_returns_degrades(self, client, temp_dir):
        ws_state._workspaces.clear()
        try:
            shutil.copyfile(require_synthetic_file(CITATION_FIELD_DOCX), temp_dir / "doc.docx")
            ws_id = client.post("/api/workspace/open", json={"path": str(temp_dir)}).json()["workspace_id"]
            assert client.post(
                f"/api/workspace/{ws_id}/document/open", json={"path": "doc.docx"}
            ).status_code == 200
            session = ws_state._workspaces[ws_id]
            _break_field(session.document)
            tools.edit_paragraph(session.document, SINGLE_FIELD_PARA, KEEP_SINGLE)

            res = client.post(
                f"/api/workspace/{ws_id}/save", json={"path": "copy.docx", "overwrite": False}
            )
            assert res.status_code == 200
            degraded = res.json()["degraded_citations"]
            assert [d["para_id"] for d in degraded] == [SINGLE_FIELD_PARA]
            ET.fromstring(_document_xml(temp_dir / "copy.docx"))
        finally:
            ws_state._workspaces.clear()


# --------------------------------------------------------------------------- #
# altered_numbers
# --------------------------------------------------------------------------- #

class TestAlteredNumbersPlaceholders:
    def test_removed_placeholder_digits_not_flagged(self):
        assert tools._altered_numbers("Benefit was shown [CITATION_24].", "Benefit was shown.") == []

    def test_real_number_next_to_placeholder_still_flagged(self):
        assert tools._altered_numbers(
            "In 24 patients [CITATION_2] it worked.", "In 25 patients [CITATION_2] it worked."
        ) == ["24"]

    def test_edit_result_has_no_placeholder_digits(self):
        model = _fixture()
        result = tools.edit_paragraph(
            model, MULTI_FIELD_PARA,
            "Earlier work showed efficacy [CITATION_2] and meta-analyses [CITATION_4] "
            "confirmed it across 2013\u20132019 cohorts.",
        )
        assert "3" not in result.get("altered_numbers", [])


# --------------------------------------------------------------------------- #
# Tool argument validation
# --------------------------------------------------------------------------- #

class _Client:
    def __init__(self, responses):
        self._responses = list(responses)

    def complete(self, messages, tools):
        return self._responses.pop(0) if self._responses else LLMToolResponse(text="Done.")


def _resp(*calls, text=""):
    return LLMToolResponse(text=text, tool_calls=list(calls))


class TestArgumentValidation:
    def test_missing_argument_is_a_tool_error_and_run_continues(self, tmp_path):
        client = _Client([_resp(ToolCall(id="c1", name="read_document", arguments={}))])
        loop = AgentLoop(client, model=_fixture(), workspace_root=tmp_path)
        result = loop.run("read it")
        assert result.status == "completed"
        assert result.steps[0].error["error"] == "invalid_arguments"
        assert "path" in result.steps[0].error["message"]
        tool_msg = next(m for m in result.messages if m.role == "tool")
        assert "invalid_arguments" in tool_msg.content

    def test_unknown_argument_is_a_tool_error(self):
        client = _Client([
            _resp(ToolCall(id="c1", name="list_comments", arguments={"comment_filter": "open", "bogus": 1}))
        ])
        loop = AgentLoop(client, model=_fixture())
        result = loop.run("list")
        assert result.steps[0].error["error"] == "invalid_arguments"
        assert "bogus" in result.steps[0].error["message"]

    def test_stop_and_ask_stops_on_invalid_arguments(self, tmp_path):
        client = _Client([_resp(ToolCall(id="c1", name="read_document", arguments={}))])
        loop = AgentLoop(
            client, model=_fixture(), workspace_root=tmp_path,
            error_policy=ToolErrorPolicy.STOP_AND_ASK,
        )
        result = loop.run("read it")
        assert result.status == "stopped"
        assert result.steps[-1].error["error"] == "invalid_arguments"

    def test_type_error_inside_handler_still_propagates(self, monkeypatch):
        def broken(model, comment_filter="all"):
            raise TypeError("bug inside the handler")

        monkeypatch.setitem(TOOLS, "list_comments", replace(TOOLS["list_comments"], handler=broken))
        client = _Client([_resp(ToolCall(id="c1", name="list_comments", arguments={}))])
        loop = AgentLoop(client, model=_fixture())
        with pytest.raises(TypeError, match="bug inside the handler"):
            loop.run("list")
