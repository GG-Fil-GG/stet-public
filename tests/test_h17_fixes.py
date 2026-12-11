"""Hardening H17: text boxes as [TEXT_BOX_n] markers; comment positions in the agent's text."""

import re
from pathlib import Path

import pytest

from src.agent import tools
from src.agent.errors import ToolError
from src.document_model import parse_docx
from src.document_model.model import DocumentModel
from src.document_model.paragraph import Paragraph, Run
from src.document_model.plain_text_edits import apply_revision_from_plain_text
from src.document_model.serializer import DocumentSerializer
from src.document_model.serializer_common import is_text_box_marker, top_level_text_box_runs
from src.session_utils import convert_placeholders_to_display
from src.workspace.render import render_document
from tests.docx_structure import structural_problems
from tests.test_h9_fixes import _p, _r, _tc, _text_box
from tests.test_h16_fixes import AUTHOR, _doc_xml, _docx, _field
from tests.test_tabs_breaks import _para_xml, _save

BOX = "[TEXT_BOX_1]"
MID, FIRST, LAST, CELL, INNER = "1F000001", "1F000002", "1F000003", "1F000004", "1F000010"

BODIES = {
    MID: _p(MID, _r("Figure 2 shows ") + _text_box(INNER, "Stage III") + _r(" the staging.")),
    FIRST: _p(FIRST, _text_box(INNER, "Stage III") + _r(" Figure 2 shows the staging.")),
    LAST: _p(LAST, _r("Figure 2 shows the staging. ") + _text_box(INNER, "Stage III")),
    CELL: ('<w:tbl><w:tblPr/><w:tblGrid><w:gridCol w:w="2000"/></w:tblGrid><w:tr>'
           + _tc(_p(CELL, _r("Figure 2 shows ") + _text_box(INNER, "Stage III") + _r(" the staging.")))
           + '</w:tr></w:tbl>'),
}

# (paragraph, text the agent writes): the §2.1 table with the marker, plus a box before the first word and after the last.
PLACEMENTS = [
    (MID, f"Figure 2 illustrates {BOX} the staging."),
    (MID, f"Figure 2 illustrates {BOX}the staging."),
    (MID, f"Figure 2 shows{BOX} the staging."),
    (MID, f"Figure 2 shows {BOX} our staging."),
    (MID, f"Figure 2 illustrates {BOX} our full staging."),
    (FIRST, f"{BOX} Chart 2 shows the staging."),
    (FIRST, f"{BOX}Figure 2 shows the staging."),
    (LAST, f"Figure 2 shows the final staging. {BOX}"),
    (LAST, f"Figure 2 shows the staging.{BOX}"),
    (CELL, f"Figure 2 illustrates {BOX} the staging."),
]


def _boxed(tmp_path: Path, para_id: str) -> Path:
    return _docx(tmp_path, BODIES[para_id])


def _resolved(model, para_id: str, action: str, tmp_path: Path):
    tools.resolve_tracked_changes(model, action, para_ids=[para_id])
    return parse_docx(_save(model, tmp_path / f"{action}.docx"))


class TestMarker:
    @pytest.mark.parametrize("para_id", [MID, CELL])
    def test_read_with_the_marker(self, tmp_path, para_id):
        model = parse_docx(_boxed(tmp_path, para_id))
        para = model.get_paragraph(para_id)
        assert para.plain_text == f"Figure 2 shows {BOX} the staging."
        assert para.raw_text == "Figure 2 shows  the staging."
        assert para.text_box_markers() == [BOX]
        assert model.get_paragraph(INNER) is None
        result = tools.read_paragraph(model, para_id)
        assert result["text"] == para.plain_text and result["display_text"] == para.raw_text
        assert result["text_boxes"] == [{"marker": BOX, "text": "Stage III"}]

    def test_paragraph_without_box_has_no_text_boxes(self, tmp_path):
        model = parse_docx(_boxed(tmp_path, MID))
        assert "text_boxes" not in tools.read_paragraph(model, "1D000003")

    def test_markers_are_numbered_through_the_document(self, tmp_path):
        body = BODIES[MID] + _p(FIRST, _r("Second ") + _text_box("1F000011", "Other"))
        model = parse_docx(_docx(tmp_path, body))
        assert model.get_paragraph(MID).text_box_markers() == ["[TEXT_BOX_1]"]
        assert model.get_paragraph(FIRST).plain_text == "Second [TEXT_BOX_2]"

    def test_display_paths_drop_the_marker(self, tmp_path):
        model = parse_docx(_boxed(tmp_path, MID))
        html = next(b.html for b in render_document(model) if b.para_id == MID)
        assert "TEXT_BOX" not in html and "Figure 2 shows" in html
        shown = convert_placeholders_to_display(f"Figure 2 shows {BOX} the staging.", {"model": model}, MID)
        assert shown == "Figure 2 shows  the staging."
        assert model.get_paragraph(MID).get_display_text(f"Figure 2 shows {BOX} the staging.") == (
            "Figure 2 shows  the staging."
        )


class TestPlacement:
    @pytest.mark.parametrize("track", [True, False])
    @pytest.mark.parametrize("para_id,new_text", PLACEMENTS)
    def test_box_stays_between_the_same_words(self, tmp_path, para_id, new_text, track):
        model = parse_docx(_boxed(tmp_path, para_id))
        original = model.get_paragraph(para_id).plain_text
        result = tools.edit_paragraph(model, para_id, new_text, track_changes=track)
        assert "removed_text_boxes" not in result
        assert model.get_paragraph(para_id).plain_text == new_text

        out = _save(model, tmp_path / "out.docx")
        xml = _doc_xml(out)
        assert structural_problems(xml) == []
        assert xml.count("<w:txbxContent") == 2
        assert parse_docx(out).get_paragraph(para_id).plain_text == new_text
        if track:
            assert _resolved(parse_docx(out), para_id, "accept", tmp_path).get_paragraph(para_id).plain_text == new_text
            assert _resolved(parse_docx(out), para_id, "reject", tmp_path).get_paragraph(para_id).plain_text == original

    def test_card_ui_path_keeps_the_box(self, tmp_path):
        model = parse_docx(_boxed(tmp_path, MID))
        new_text = f"Figure 2 illustrates {BOX} the staging."
        apply_revision_from_plain_text(model, [MID], new_text, author="Stet", track_changes=True)
        out = _save(model, tmp_path / "out.docx")
        assert _doc_xml(out).count("<w:txbxContent") == 2
        assert _resolved(parse_docx(out), MID, "accept", tmp_path).get_paragraph(MID).plain_text == new_text


class TestRemoveAndMove:
    @pytest.mark.parametrize("track", [True, False])
    def test_removing_the_marker_deletes_the_box(self, tmp_path, track):
        model = parse_docx(_boxed(tmp_path, MID))
        result = tools.edit_paragraph(model, MID, "Figure 2 shows the staging.", track_changes=track)
        assert result["removed_text_boxes"] == [BOX]
        out = _save(model, tmp_path / "out.docx")
        xml = _doc_xml(out)
        assert structural_problems(xml) == []
        if track:
            para = _para_xml(out, MID)
            assert re.search(r"<w:del\b[^>]*>(?:(?!</w:del>).)*<w:txbxContent", para, re.S)
            accepted = _resolved(parse_docx(out), MID, "accept", tmp_path)
            assert accepted.get_paragraph(MID).plain_text == "Figure 2 shows the staging."
            assert accepted.get_paragraph(MID).text_box_markers() == []
            rejected = _resolved(parse_docx(out), MID, "reject", tmp_path)
            assert rejected.get_paragraph(MID).plain_text == f"Figure 2 shows {BOX} the staging."
        else:
            assert "<w:txbxContent" not in xml
            assert parse_docx(out).get_paragraph(MID).plain_text == "Figure 2 shows the staging."

    @pytest.mark.parametrize("track", [True, False])
    def test_moving_the_marker_moves_the_box(self, tmp_path, track):
        model = parse_docx(_boxed(tmp_path, MID))
        new_text = f"Figure 2 shows the staging. {BOX}"
        result = tools.edit_paragraph(model, MID, new_text, track_changes=track)
        assert "removed_text_boxes" not in result
        out = _save(model, tmp_path / "out.docx")
        xml = _doc_xml(out)
        assert structural_problems(xml) == []
        if track:
            assert xml.count("<w:txbxContent") == 4  # the deleted box and the inserted one
            assert _resolved(parse_docx(out), MID, "accept", tmp_path).get_paragraph(MID).plain_text == new_text
            assert _resolved(parse_docx(out), MID, "reject", tmp_path).get_paragraph(MID).plain_text == (
                f"Figure 2 shows {BOX} the staging."
            )
        else:
            assert xml.count("<w:txbxContent") == 2
            assert parse_docx(out).get_paragraph(MID).plain_text == new_text

    @pytest.mark.parametrize("new_text,message", [
        (f"Figure 2 shows [TEXT_BOX_2] the staging.", "not a text box in this paragraph"),
        (f"Figure 2 shows {BOX} the {BOX} staging.", "more than once"),
        (f"Figure 2 shows the staging.\n\n{BOX} New paragraph.", "split_paragraph"),
    ])
    def test_refused_markers(self, tmp_path, new_text, message):
        model = parse_docx(_boxed(tmp_path, MID))
        with pytest.raises(ToolError, match=message) as err:
            tools.edit_paragraph(model, MID, new_text)
        assert err.value.code == "invalid_argument"
        assert model.get_paragraph(MID).plain_text == f"Figure 2 shows {BOX} the staging."

    def test_new_paragraph_with_a_marker_refused(self, tmp_path):
        model = parse_docx(_boxed(tmp_path, MID))
        with pytest.raises(ToolError) as err:
            tools.insert_paragraph(model, f"New {BOX} text.", after_para_id=MID, state_dir=tmp_path / "state")
        assert err.value.code == "invalid_argument"


class TestAroundTheBox:
    def test_box_and_citation(self, tmp_path):
        body = _p(MID, _r("Shown ") + _field(AUTHOR) + _r(" before ") + _text_box(INNER, "Stage III") + _r(" end."))
        model = parse_docx(_docx(tmp_path, body))
        plain = model.get_paragraph(MID).plain_text
        assert re.fullmatch(r"Shown \[CITATION_\d+\] before \[TEXT_BOX_1\] end\.", plain)
        new_text = plain.replace("before", "after").replace("end.", "finish.")
        result = tools.edit_paragraph(model, MID, new_text)
        assert "removed_citations" not in result and "removed_text_boxes" not in result
        out = _save(model, tmp_path / "out.docx")
        assert structural_problems(_doc_xml(out)) == []
        para = _resolved(parse_docx(out), MID, "accept", tmp_path).get_paragraph(MID)
        assert para.raw_text == f"Shown {AUTHOR} after  finish."
        assert re.fullmatch(r"Shown \[CITATION_\d+\] after \[TEXT_BOX_1\] finish\.", para.plain_text)

    def test_format_text_beside_the_box(self, tmp_path):
        model = parse_docx(_boxed(tmp_path, MID))
        tools.format_text(model, MID, "the staging", bold=True, state_dir=tmp_path / "state")
        out = _save(model, tmp_path / "out.docx")
        assert structural_problems(_doc_xml(out)) == [] and _doc_xml(out).count("<w:txbxContent") == 2
        para = parse_docx(out).get_paragraph(MID)
        assert para.plain_text == f"Figure 2 shows {BOX} the staging."
        assert "".join(r.text for r in para.runs if r.formatting.bold) == "the staging"

    def test_format_text_over_the_box_refused(self, tmp_path):
        model = parse_docx(_boxed(tmp_path, MID))
        with pytest.raises(ToolError, match="overlaps a text box"):
            tools.format_text(model, MID, f"shows {BOX} the", bold=True, state_dir=tmp_path / "state")

    @pytest.mark.parametrize("before_text,first,second", [
        ("the staging", f"Figure 2 shows {BOX} ", "the staging."),
        (f"{BOX} the staging", f"Figure 2 shows {BOX}", " the staging."),
    ])
    def test_split_keeps_the_box_in_one_half(self, tmp_path, before_text, first, second):
        model = parse_docx(_boxed(tmp_path, MID))
        tools.split_paragraph(model, MID, before_text, state_dir=tmp_path / "state")
        out = _save(model, tmp_path / "out.docx")
        xml = _doc_xml(out)
        assert structural_problems(xml) == [] and xml.count("<w:txbxContent") == 2
        texts = [p.plain_text for p in parse_docx(out).body.iter_paragraphs()]
        assert texts[:2] == [first, second]


class TestDeletedBox:
    def test_tracked_paragraph_deletion_as_word_writes_it(self, tmp_path):
        model = parse_docx(_boxed(tmp_path, MID))
        tools.delete_paragraph(model, MID, state_dir=tmp_path / "state")
        out = _save(model, tmp_path / "out.docx")
        assert structural_problems(_doc_xml(out)) == []
        para = _para_xml(out, MID)
        assert re.search(r"<w:pPr>.*<w:rPr>.*<w:del\b", para[:para.index("<w:r>")], re.S)
        deletions = re.findall(r"<w:del\b[^>/]*>(?:(?!<w:del\b[^>/]*>).)*?</w:del>", para[para.index("</w:pPr>"):], re.S)
        assert len(deletions) == 1 and deletions[0].count("<w:txbxContent") == 2
        box = para[para.index("<w:txbxContent"):para.index("</w:txbxContent>")]
        assert re.search(r"<w:t\b[^>]*>Stage III</w:t>", box) and "<w:del " not in box and "<w:delText" not in box

    def test_removed_box_keeps_its_own_text_as_w_t(self, tmp_path):
        model = parse_docx(_boxed(tmp_path, MID))
        tools.edit_paragraph(model, MID, "Figure 2 shows the staging.")
        para = _para_xml(_save(model, tmp_path / "out.docx"), MID)
        box = para[para.index("<w:txbxContent"):para.index("</w:txbxContent>")]
        assert re.search(r"<w:t\b[^>]*>Stage III</w:t>", box) and "<w:delText" not in box


def _without_markers(data):
    """A model dict as snapshots before H17 held it: no marker run, no marker field code."""
    if isinstance(data, dict):
        if "field_codes" in data and "runs" in data:
            markers = [ph for ph in data["field_codes"] if is_text_box_marker(ph)]
            for ph in markers:
                del data["field_codes"][ph]
            data["runs"] = [r for r in data["runs"] if r["text"] not in markers]
            offset = 0
            for run in data["runs"]:
                run["start_offset"], run["end_offset"] = offset, offset + len(run["text"])
                offset += len(run["text"])
        for value in data.values():
            _without_markers(value)
    elif isinstance(data, list):
        for value in data:
            _without_markers(value)
    return data


class TestSnapshots:
    def test_snapshot_round_trip_keeps_the_marker(self, tmp_path):
        model = DocumentModel.from_dict(parse_docx(_boxed(tmp_path, MID)).to_dict())
        assert model.get_paragraph(MID).plain_text == f"Figure 2 shows {BOX} the staging."
        tools.edit_paragraph(model, MID, f"Figure 2 illustrates {BOX} the staging.")
        assert _doc_xml(_save(model, tmp_path / "out.docx")).count("<w:txbxContent") == 2

    @pytest.mark.parametrize("track", [True, False])
    def test_snapshot_from_before_h17_keeps_the_box(self, tmp_path, track):
        model = DocumentModel.from_dict(_without_markers(parse_docx(_boxed(tmp_path, MID)).to_dict()))
        assert model.get_paragraph(MID).plain_text == "Figure 2 shows  the staging."
        tools.edit_paragraph(model, MID, "Figure 2 shows  the full staging.", track_changes=track)
        out = _save(model, tmp_path / "out.docx")
        xml = _doc_xml(out)
        assert structural_problems(xml) == [] and xml.count("<w:txbxContent") == 2
        reread = parse_docx(out)
        if track:
            reread = _resolved(reread, MID, "accept", tmp_path)
        assert reread.get_paragraph(MID).plain_text == f"Figure 2 shows {BOX} the full staging."

    def test_snapshot_from_before_h17_clearing_keeps_the_box(self, tmp_path):
        model = DocumentModel.from_dict(_without_markers(parse_docx(_boxed(tmp_path, MID)).to_dict()))
        tools.edit_paragraph(model, MID, "", track_changes=False)
        assert _doc_xml(_save(model, tmp_path / "out.docx")).count("<w:txbxContent") == 2


def _threads(path: Path, para_id: str) -> list:
    return [t for t in tools.list_comments(parse_docx(path), "all")["threads"] if t["para_id"] == para_id]


class TestCommentPositions:
    @pytest.mark.parametrize("inner", [
        _r("Shown ") + _field("[3]") + _r(" before the target word."),
        _r("Shown ") + _field(AUTHOR) + _r(" before the target word."),
        _r("Shown ") + _text_box(INNER, "Stage III") + _r(" before the target word."),
    ], ids=["numbered citation", "author-year citation", "text box"])
    def test_comment_after_a_marker_lands_on_the_words(self, tmp_path, inner):
        model = parse_docx(_docx(tmp_path, _p(MID, inner)))
        plain = model.get_paragraph(MID).plain_text
        start = plain.index("target")
        tools.add_comment(model, MID, start, start + len("target"), "Which target?")
        out = _save(model, tmp_path / "out.docx")
        assert structural_problems(_doc_xml(out)) == []
        assert [t["referenced_text"] for t in _threads(out, MID)] == ["target"]

    def test_position_inside_a_marker_moves_to_its_nearer_edge(self, tmp_path):
        model = parse_docx(_boxed(tmp_path, MID))
        plain = model.get_paragraph(MID).plain_text
        start = plain.index(BOX) + 2
        tools.add_comment(model, MID, start, plain.index(" staging"), "Here")
        out = _save(model, tmp_path / "out.docx")
        assert [t["referenced_text"] for t in _threads(out, MID)] == [" the"]

    def test_position_past_the_text_refused(self, tmp_path):
        model = parse_docx(_boxed(tmp_path, MID))
        end = len(model.get_paragraph(MID).plain_text) + 1
        with pytest.raises(ToolError) as err:
            tools.add_comment(model, MID, 0, end, "Too far")
        assert err.value.code == "invalid_argument"

    @pytest.mark.parametrize("inner", [
        _r("Shown ") + _field("[3]") + _r(" before the target word."),
        _r("Shown ") + _field(AUTHOR) + _r(" before the target word."),
        _r("Shown ") + _text_box(INNER, "Stage III") + _r(" before the target word."),
    ], ids=["numbered citation", "author-year citation", "text box"])
    @pytest.mark.parametrize("track", [True, False])
    def test_existing_comment_after_a_marker_survives_an_edit(self, tmp_path, inner, track):
        model = parse_docx(_docx(tmp_path, _p(MID, inner)))
        plain = model.get_paragraph(MID).plain_text
        tools.add_comment(model, MID, plain.index("target"), plain.index("target") + len("target"), "Which?")
        model = parse_docx(_save(model, tmp_path / "commented.docx"))
        plain = model.get_paragraph(MID).plain_text
        tools.edit_paragraph(model, MID, plain.replace("Shown", "Seen"), track_changes=track)
        out = _save(model, tmp_path / "out.docx")
        assert structural_problems(_doc_xml(out)) == []
        assert [t["referenced_text"] for t in _threads(out, MID)] == ["target"]


class TestHelpers:
    @staticmethod
    def _para() -> Paragraph:
        return Paragraph(
            para_id="1F000020", text_id="77777777",
            runs=[Run(text="Shown "), Run(text="[3]"), Run(text=" by "), Run(text=BOX), Run(text=" end.")],
            field_codes={
                "[CITATION_1]": '<w:r><w:fldChar w:fldCharType="begin"/></w:r><w:r><w:t>[3]</w:t></w:r>',
                BOX: _text_box(INNER, "Stage III"),
            },
        )

    def test_paragraph_texts(self):
        para = self._para()
        assert para.plain_text == f"Shown [CITATION_1] by {BOX} end."
        assert para.raw_text == "Shown [3] by  end."
        assert para.text_box_markers() == [BOX]
        assert para.is_text_box_run(para.runs[3]) and not para.is_text_box_run(para.runs[1])
        assert para.to_run_text(f"A [CITATION_1] {BOX} b") == f"A [3] {BOX} b"
        assert para.get_display_text(f"A [CITATION_1] {BOX} b") == "A [3]  b"

    def test_display_offset(self):
        para = self._para()
        plain = para.plain_text
        assert para.display_offset(0) == 0
        assert para.display_offset(plain.index(" by")) == len("Shown [3]")
        assert para.display_offset(plain.index(" end")) == len("Shown [3] by ")
        assert para.display_offset(plain.index("[CITATION_1]") + 1) == len("Shown ")
        assert para.display_offset(plain.index(BOX) + len(BOX) - 1) == len("Shown [3] by ")
        assert para.display_offset(len(plain)) == len(para.raw_text)
        assert para.display_offset(len(plain) + 2) == len(para.raw_text) + 2
        assert Paragraph(para_id="1F000021", text_id="77777777", runs=[Run(text="abc")]).display_offset(2) == 2

    def test_is_text_box_marker(self):
        assert is_text_box_marker(BOX) and is_text_box_marker("[TEXT_BOX_12]")
        assert not is_text_box_marker("[CITATION_1]") and not is_text_box_marker(f"{BOX} ")

    def test_top_level_text_box_runs(self):
        box = _text_box(INNER, "Stage III")
        content = _r("A ") + box + _r(" b") + f'<w:ins w:id="1">{_text_box("1F000011", "In")}</w:ins>'
        spans = top_level_text_box_runs(content)
        assert [content[s:e] for s, e in spans] == [box]
        assert top_level_text_box_runs(_r("No box")) == []

    def test_text_box_text(self):
        run = _text_box(INNER, "Stage III")
        assert tools.text_box_text(run) == "Stage III"
        two = run.replace(_p(INNER, _r("Stage III")), _p(INNER, _r("A &amp; B")) + _p("1F000012", _r("Line 2")), 1)
        assert tools.text_box_text(two) == "A & B\nLine 2"
        deleted = run.replace(_r("Stage III"), _r("Kept") + '<w:del w:id="9"><w:r><w:delText>Gone</w:delText></w:r></w:del>', 1)
        assert tools.text_box_text(deleted) == "Kept"
        assert tools.text_box_text(_r("No box")) == ""

    def test_visible_text_with_box_markers(self):
        serializer = DocumentSerializer.__new__(DocumentSerializer)
        box = _text_box(INNER, "Stage III")
        content = _r("A ") + box + _r(" b")
        assert serializer._visible_text_with_box_markers(content, {BOX: box}) == f"A {BOX} b"
        assert serializer._visible_text_with_box_markers(content, {}) == "A  b"
        assert serializer._visible_text_with_box_markers(content, {BOX: box, "[TEXT_BOX_2]": box}) == "A  b"
