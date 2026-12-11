"""Stage 2 M5: paragraph structure tools (split, merge, insert, delete, move, style).

Each change must be written as Word's own revision markup; the accept-all /
reject-all helper below applies Word's rules to the saved XML, so accepting
must give the intended structure and rejecting the original one.
"""

import hashlib
import json
import shutil
import zipfile
from pathlib import Path

import anyio
import pytest
from lxml import etree
from mcp import Client

from src.agent import tools
from src.agent.errors import ToolError
from src.agent.loop import AgentLoop
from src.agent.registry import get_tool
from src.checkpoints import CheckpointStore
from src.document_model import DocumentSerializer, parse_docx
from src.document_model.parser import parse_paragraph_styles
from src.document_model.structure import BASE_DIRNAME, prune_base_copies
from src.mcp_server import build_server
from src.workspace.state import open_workspace
from tests.test_support import SYNTHETIC_TEST_DATA_DIR, require_synthetic_file

STRUCTURE_DOCX = SYNTHETIC_TEST_DATA_DIR / "structure.docx"
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
W14 = "{http://schemas.microsoft.com/office/word/2010/wordml}"

HEADING, BODY, BODY_END, TRACKED, METHODS, TWO_SENTENCES, LAST = (
    "10000001", "10000002", "10000003", "10000004", "10000005", "10000006", "10000007",
)


@pytest.fixture
def doc(tmp_path):
    src = tmp_path / "structure.docx"
    shutil.copy(require_synthetic_file(STRUCTURE_DOCX), src)
    return parse_docx(src)


@pytest.fixture
def state(tmp_path):
    return tmp_path / "state"


def _save(model, tmp_path, name="out.docx") -> Path:
    out = tmp_path / name
    DocumentSerializer().serialize(model, out)
    return out


def _xml(path: Path) -> str:
    with zipfile.ZipFile(path) as z:
        return z.read("word/document.xml").decode("utf-8")


def _local(el) -> str:
    return etree.QName(el).localname


def _mark(p) -> str | None:
    rpr = p.find(f"{W}pPr/{W}rPr")
    if rpr is None:
        return None
    for tag in ("del", "moveFrom", "moveTo", "ins"):
        if rpr.find(f"{W}{tag}") is not None:
            return tag
    return None


def _resolved(path: Path, accept: bool) -> list[tuple[str | None, str]]:
    """Body paragraphs as ``(style, text)`` after Word's accept-all / reject-all."""
    root = etree.fromstring(_xml(path).encode("utf-8"))
    body = root.find(f"{W}body")
    out, carry = [], ""
    for p in body.findall(f"{W}p"):
        text = ""
        for el in p.iter(f"{W}t", f"{W}delText", f"{W}tab", f"{W}br"):
            ancestors = {_local(a) for a in el.iterancestors() if a is not p and a.getparent() is not None}
            removed = {"del", "moveFrom"} if accept else {"ins", "moveTo"}
            if ancestors & removed:
                continue
            text += {"tab": "\t", "br": "\n"}.get(_local(el), el.text or "")
        mark = _mark(p)
        joins = mark in (("del", "moveFrom") if accept else ("ins", "moveTo"))
        ppr = p.find(f"{W}pPr")
        if not accept and ppr is not None and ppr.find(f"{W}pPrChange/{W}pPr") is not None:
            ppr = ppr.find(f"{W}pPrChange/{W}pPr")
        style_el = ppr.find(f"{W}pStyle") if ppr is not None else None
        style = style_el.get(f"{W}val") if style_el is not None else None
        if joins:
            carry += text
            continue
        out.append((style, carry + text))
        carry = ""
    return out


def _texts(resolved):
    return [t for _, t in resolved]


def _para_ids(path: Path) -> list[str]:
    return [p.get(f"{W14}paraId") for p in etree.fromstring(_xml(path).encode()).iter(f"{W}p")]


def _original(tmp_path, accept=True):
    return _resolved(require_synthetic_file(STRUCTURE_DOCX), accept)


def _assert_valid(path: Path) -> None:
    xml = _xml(path)
    etree.fromstring(xml.encode("utf-8"))
    ids = _para_ids(path)
    assert len(ids) == len(set(ids))
    rev_ids = [
        el.get(f"{W}id")
        for el in etree.fromstring(xml.encode()).iter(
            f"{W}ins", f"{W}del", f"{W}moveFrom", f"{W}moveTo", f"{W}pPrChange"
        )
    ]
    assert len(rev_ids) == len(set(rev_ids))


# --------------------------------------------------------------------------- #
# split_paragraph
# --------------------------------------------------------------------------- #

class TestSplit:
    def test_tracked_split_is_an_inserted_paragraph_mark(self, doc, state, tmp_path):
        result = tools.split_paragraph(doc, BODY, "Treatment options", state_dir=state)
        assert result["first_text"].endswith("remain uncontrolled. ")
        assert result["second_text"] == "Treatment options are limited."
        out = _save(doc, tmp_path)
        _assert_valid(out)
        root = etree.fromstring(_xml(out).encode())
        first = next(p for p in root.iter(f"{W}p") if p.get(f"{W14}paraId") == BODY)
        second = first.getnext()
        assert second.get(f"{W14}paraId") == result["new_para_id"]
        assert _mark(first) == "ins" and _mark(second) is None
        original = _texts(_original(tmp_path))
        accepted = _texts(_resolved(out, accept=True))
        assert accepted[:1] + accepted[3:] == original[:1] + original[2:]
        assert accepted[1].endswith("remain uncontrolled. ") and accepted[2] == "Treatment options are limited."
        assert _resolved(out, accept=False) == _original(tmp_path, accept=False)

    def test_split_keeps_formatting_citation_and_comment(self, doc, state, tmp_path):
        result = tools.split_paragraph(doc, BODY, "Treatment options", state_dir=state)
        out = _save(doc, tmp_path)
        xml = _xml(out)
        assert xml.count('w:fldCharType="begin"') == 1 and "ADDIN EN.CITE" in xml
        assert "<w:b/>" in xml
        reopened = parse_docx(out)
        assert "[CITATION_1]" in reopened.get_paragraph(BODY).plain_text
        anchor = reopened.comments.comments["0"].anchor
        assert anchor.para_id == result["new_para_id"] and anchor.end_para_id == BODY_END

    def test_untracked_split(self, doc, state, tmp_path):
        tools.split_paragraph(doc, TWO_SENTENCES, "They were", track_changes=False, state_dir=state)
        out = _save(doc, tmp_path)
        rejected = _texts(_original(tmp_path, accept=False))
        assert _texts(_resolved(out, False)) == rejected[:5] + ["We enrolled patients. ", "They were randomised."] + rejected[6:]
        assert "<w:rPr><w:ins" not in _xml(out)

    def test_split_point_in_existing_insertion(self, doc, state, tmp_path):
        result = tools.split_paragraph(doc, TRACKED, "change here", state_dir=state)
        assert result["first_text"] == "Existing tracked "
        out = _save(doc, tmp_path)
        _assert_valid(out)
        assert "Existing tracked " in _texts(_resolved(out, True))

    def test_split_inside_an_insertion_wrapper(self, doc, state, tmp_path):
        result = tools.split_paragraph(doc, TRACKED, "cked change", state_dir=state)
        out = _save(doc, tmp_path)
        _assert_valid(out)
        assert _texts(_resolved(out, True))[3:5] == ["Existing tra", "cked change here."]
        assert result["second_text"] == "cked change here."

    @pytest.mark.parametrize("before_text, code", [
        ("Hypertension is", "invalid_argument"),
        ("ITATION_1] remain", "invalid_argument"),
        (". ", "invalid_argument"),
        ("not in the paragraph", "not_found"),
        ("", "invalid_argument"),
    ])
    def test_refusals(self, doc, state, before_text, code):
        with pytest.raises(ToolError) as exc:
            tools.split_paragraph(doc, BODY, before_text, state_dir=state)
        assert exc.value.code == code

    def test_split_leaves_model_untouched_on_refusal(self, doc, state):
        before = doc.to_dict()
        with pytest.raises(ToolError):
            tools.split_paragraph(doc, BODY, "Hypertension is", state_dir=state)
        assert doc.to_dict() == before


# --------------------------------------------------------------------------- #
# merge_paragraphs
# --------------------------------------------------------------------------- #

class TestMerge:
    def test_tracked_merge_is_a_deleted_paragraph_mark(self, doc, state, tmp_path):
        result = tools.merge_paragraphs(doc, TWO_SENTENCES, state_dir=state)
        assert result["merged_para_id"] == LAST
        assert result["text"] == "We enrolled patients. They were randomised. Final paragraph."
        out = _save(doc, tmp_path)
        _assert_valid(out)
        accepted = _texts(_resolved(out, True))
        assert accepted[-1] == "We enrolled patients. They were randomised. Final paragraph."
        assert len(accepted) == len(_original(tmp_path)) - 1
        assert _resolved(out, False) == _original(tmp_path, False)

    def test_untracked_merge_removes_second_paragraph(self, doc, state, tmp_path):
        tools.merge_paragraphs(doc, TWO_SENTENCES, track_changes=False, state_dir=state)
        assert doc.get_paragraph(LAST) is None
        out = _save(doc, tmp_path)
        assert LAST not in _para_ids(out)
        assert _texts(_resolved(out, True))[-1] == "We enrolled patients. They were randomised. Final paragraph."

    def test_merge_keeps_comment_spanning_both(self, doc, state, tmp_path):
        tools.merge_paragraphs(doc, BODY, track_changes=False, state_dir=state)
        reopened = parse_docx(_save(doc, tmp_path))
        anchor = reopened.comments.comments["0"].anchor
        assert anchor.para_id == BODY

    def test_no_separator_when_whitespace_present(self, doc, state):
        tools.split_paragraph(doc, TWO_SENTENCES, "They were", track_changes=False, state_dir=state)
        result = tools.merge_paragraphs(doc, TWO_SENTENCES, track_changes=False, state_dir=state)
        assert result["text"] == "We enrolled patients. They were randomised."

    def test_last_paragraph_refused(self, doc, state):
        with pytest.raises(ToolError) as exc:
            tools.merge_paragraphs(doc, LAST, state_dir=state)
        assert exc.value.code == "invalid_argument"


# --------------------------------------------------------------------------- #
# insert_paragraph
# --------------------------------------------------------------------------- #

class TestInsert:
    def test_insert_after_heading_takes_next_style(self, doc, state, tmp_path):
        result = tools.insert_paragraph(doc, "A new opening line.", after_para_id=HEADING, state_dir=state)
        assert result["style"] is None
        out = _save(doc, tmp_path)
        _assert_valid(out)
        accepted = _resolved(out, True)
        assert accepted[1] == (None, "A new opening line.")
        assert _resolved(out, False) == _original(tmp_path, False)
        new_p = next(p for p in etree.fromstring(_xml(out).encode()).iter(f"{W}p")
                     if p.get(f"{W14}paraId") == result["new_para_id"])
        assert _mark(new_p) == "ins"

    def test_insert_before_heading_copies_its_style(self, doc, state, tmp_path):
        result = tools.insert_paragraph(doc, "Background", before_para_id=METHODS, state_dir=state)
        assert result["style"] == "heading 1"

    def test_insert_with_style_and_soft_break(self, doc, state, tmp_path):
        result = tools.insert_paragraph(
            doc, "Results\nPart one", after_para_id=TWO_SENTENCES, style="Heading 2", state_dir=state
        )
        assert result["style"] == "heading 2"
        out = _save(doc, tmp_path)
        assert ("Heading2", "Results\nPart one") in _resolved(out, True)

    def test_untracked_insert(self, doc, state, tmp_path):
        tools.insert_paragraph(doc, "Plain.", before_para_id=LAST, track_changes=False, state_dir=state)
        out = _save(doc, tmp_path)
        rejected = _texts(_original(tmp_path, accept=False))
        assert _texts(_resolved(out, False)) == rejected[:-1] + ["Plain.", rejected[-1]]

    @pytest.mark.parametrize("kwargs", [
        {"text": "x", "after_para_id": HEADING, "before_para_id": LAST},
        {"text": "x"},
        {"text": "   ", "after_para_id": HEADING},
        {"text": "one\n\ntwo", "after_para_id": HEADING},
        {"text": "see [CITATION_1]", "after_para_id": HEADING},
        {"text": "x", "after_para_id": HEADING, "style": "No Such Style"},
    ])
    def test_refusals(self, doc, state, kwargs):
        with pytest.raises(ToolError) as exc:
            tools.insert_paragraph(doc, state_dir=state, **kwargs)
        assert exc.value.code == "invalid_argument"

    def test_unknown_style_lists_document_styles(self, doc, state):
        with pytest.raises(ToolError) as exc:
            tools.insert_paragraph(doc, "x", after_para_id=HEADING, style="Fancy", state_dir=state)
        assert "heading 2" in exc.value.message and "Normal" in exc.value.message


# --------------------------------------------------------------------------- #
# delete_paragraph
# --------------------------------------------------------------------------- #

class TestDelete:
    def test_tracked_delete_removes_whole_paragraph_on_accept(self, doc, state, tmp_path):
        result = tools.delete_paragraph(doc, TWO_SENTENCES, state_dir=state)
        assert result["deleted_text"] == "We enrolled patients. They were randomised."
        out = _save(doc, tmp_path)
        _assert_valid(out)
        original = _texts(_original(tmp_path))
        assert _texts(_resolved(out, True)) == [t for t in original if t != result["deleted_text"]]
        assert _resolved(out, False) == _original(tmp_path, False)

    def test_tracked_delete_of_paragraph_with_others_insertion(self, doc, state, tmp_path):
        tools.delete_paragraph(doc, TRACKED, state_dir=state)
        out = _save(doc, tmp_path)
        _assert_valid(out)
        assert not any("change here" in t for t in _texts(_resolved(out, True)))
        assert _resolved(out, False) == _original(tmp_path, False)

    def test_tracked_delete_keeps_comment_markers(self, doc, state, tmp_path):
        tools.delete_paragraph(doc, BODY_END, state_dir=state)
        xml = _xml(_save(doc, tmp_path))
        assert '<w:commentRangeEnd w:id="0"/>' in xml and '<w:commentReference w:id="0"/>' in xml

    def test_untracked_delete_moves_comment_markers(self, doc, state, tmp_path):
        tools.delete_paragraph(doc, BODY_END, track_changes=False, state_dir=state)
        out = _save(doc, tmp_path)
        assert BODY_END not in _para_ids(out)
        reopened = parse_docx(out)
        assert "0" in reopened.comments.comments
        assert reopened.comments.comments["0"].anchor is not None


# --------------------------------------------------------------------------- #
# move_paragraph
# --------------------------------------------------------------------------- #

class TestMove:
    def test_tracked_move_writes_named_move_ranges(self, doc, state, tmp_path):
        result = tools.move_paragraph(doc, LAST, after_para_id=HEADING, state_dir=state)
        assert result["new_para_id"] != LAST and result["text"] == "Final paragraph."
        out = _save(doc, tmp_path)
        _assert_valid(out)
        root = etree.fromstring(_xml(out).encode())
        from_names = [e.get(f"{W}name") for e in root.iter(f"{W}moveFromRangeStart")]
        to_names = [e.get(f"{W}name") for e in root.iter(f"{W}moveToRangeStart")]
        assert from_names == to_names and len(from_names) == 1
        accepted = _texts(_resolved(out, True))
        original = _texts(_original(tmp_path))
        assert accepted == [original[0], "Final paragraph."] + original[1:-1]
        assert _resolved(out, False) == _original(tmp_path, False)

    def test_comments_go_with_the_moved_text(self, doc, state, tmp_path):
        result = tools.move_paragraph(doc, BODY_END, after_para_id=LAST, state_dir=state)
        out = _save(doc, tmp_path)
        root = etree.fromstring(_xml(out).encode())
        dest = next(p for p in root.iter(f"{W}p") if p.get(f"{W14}paraId") == result["new_para_id"])
        source = next(p for p in root.iter(f"{W}p") if p.get(f"{W14}paraId") == BODY_END)
        assert dest.find(f"{W}commentRangeEnd") is not None
        assert source.find(f"{W}commentRangeEnd") is None

    def test_reading_moved_text(self, doc, state, tmp_path):
        result = tools.move_paragraph(doc, LAST, after_para_id=HEADING, state_dir=state)
        source, dest = doc.get_paragraph(LAST), doc.get_paragraph(result["new_para_id"])
        assert source.plain_text == "" and dest.plain_text == "Final paragraph."
        assert source.mark_revision == "moved_from" and dest.mark_revision == "moved_to"
        assert source.has_moved_text and dest.has_moved_text
        reopened = parse_docx(_save(doc, tmp_path))
        assert reopened.get_paragraph(result["new_para_id"]).plain_text == "Final paragraph."

    def test_edit_refused_on_moved_text(self, doc, state):
        result = tools.move_paragraph(doc, LAST, after_para_id=HEADING, state_dir=state)
        with pytest.raises(ToolError) as exc:
            tools.edit_paragraph(doc, result["new_para_id"], "Changed.")
        assert exc.value.code == "unsupported"

    def test_untracked_move_keeps_id(self, doc, state, tmp_path):
        result = tools.move_paragraph(doc, LAST, before_para_id=BODY, track_changes=False, state_dir=state)
        assert result["new_para_id"] == LAST
        out = _save(doc, tmp_path)
        ids = _para_ids(out)
        assert ids.index(LAST) == ids.index(BODY) - 1

    def test_move_range_ends_follow_the_paragraph(self, doc, state, tmp_path):
        result = tools.move_paragraph(doc, LAST, after_para_id=HEADING, state_dir=state)
        root = etree.fromstring(_xml(_save(doc, tmp_path)).encode())
        for kind, para_id in (("moveFrom", LAST), ("moveTo", result["new_para_id"])):
            end = root.find(f".//{W}{kind}RangeEnd")
            assert _local(end.getparent()) == "body"
            assert end.getprevious().get(f"{W14}paraId") == para_id

    def test_move_of_paragraph_with_insertion_is_a_move(self, doc, state, tmp_path):
        """As Word: the insertion stays inside the moved-from text; the copy is plain moved-to text."""
        result = tools.move_paragraph(doc, TRACKED, after_para_id=LAST, state_dir=state)
        assert result["recorded_as"] == "move" and result["text"] == "Existing tracked change here."
        out = _save(doc, tmp_path)
        _assert_valid(out)
        root = etree.fromstring(_xml(out).encode())
        source = next(p for p in root.iter(f"{W}p") if p.get(f"{W14}paraId") == TRACKED)
        dest = next(p for p in root.iter(f"{W}p") if p.get(f"{W14}paraId") == result["new_para_id"])
        assert source.find(f"{W}moveFrom/{W}ins") is not None
        assert source.find(f"{W}ins") is None and source.find(f"{W}r") is None
        assert dest.find(f".//{W}ins") is None and _mark(dest) == "moveTo"
        original = _texts(_original(tmp_path))
        assert _texts(_resolved(out, True)) == original[:3] + original[4:] + ["Existing tracked change here."]
        assert _resolved(out, False) == _original(tmp_path, False)

    def test_move_of_paragraph_with_deletion_is_delete_and_insert(self, doc, state, tmp_path):
        """As Word: a paragraph with a tracked deletion is deleted and re-inserted, not moved."""
        tools.edit_paragraph(doc, TWO_SENTENCES, "We enrolled 40 adults. They were randomised.")
        result = tools.move_paragraph(doc, TWO_SENTENCES, before_para_id=BODY, state_dir=state)
        assert result["recorded_as"] == "deletion_and_insertion"
        assert result["text"] == "We enrolled 40 adults. They were randomised."
        out = _save(doc, tmp_path)
        _assert_valid(out)
        xml = _xml(out)
        assert "moveFrom" not in xml and "moveTo" not in xml
        root = etree.fromstring(xml.encode())
        source = next(p for p in root.iter(f"{W}p") if p.get(f"{W14}paraId") == TWO_SENTENCES)
        dest = next(p for p in root.iter(f"{W}p") if p.get(f"{W14}paraId") == result["new_para_id"])
        assert _mark(source) == "del" and _mark(dest) == "ins"
        assert source.find(f"{W}r") is None
        original = _texts(_original(tmp_path))
        accepted = _texts(_resolved(out, True))
        assert accepted == [original[0], "We enrolled 40 adults. They were randomised."] + original[1:5] + original[6:]
        assert _resolved(out, False) == _original(tmp_path, False)
        reopened = parse_docx(out)
        assert reopened.get_paragraph(result["new_para_id"]).plain_text == result["text"]

    def test_move_with_deletion_keeps_comments(self, doc, state, tmp_path):
        tools.edit_paragraph(doc, BODY_END, "New drugs are needed.")
        result = tools.move_paragraph(doc, BODY_END, after_para_id=LAST, state_dir=state)
        assert result["recorded_as"] == "deletion_and_insertion"
        root = etree.fromstring(_xml(_save(doc, tmp_path)).encode())
        dest = next(p for p in root.iter(f"{W}p") if p.get(f"{W14}paraId") == result["new_para_id"])
        assert dest.find(f"{W}commentRangeEnd") is not None
        assert dest.find(f".//{W}commentReference") is not None

    def test_untracked_move_of_paragraph_with_tracked_changes(self, doc, state, tmp_path):
        result = tools.move_paragraph(doc, TRACKED, after_para_id=LAST, track_changes=False, state_dir=state)
        assert result["new_para_id"] == TRACKED and result["recorded_as"] == "move"
        assert _texts(_resolved(_save(doc, tmp_path), True))[-1] == "Existing tracked change here."

    @pytest.mark.parametrize("kwargs", [
        {"after_para_id": TWO_SENTENCES},
        {"before_para_id": LAST},
        {"after_para_id": LAST, "before_para_id": HEADING},
    ])
    def test_refusals(self, doc, state, kwargs):
        with pytest.raises(ToolError) as exc:
            tools.move_paragraph(doc, LAST, state_dir=state, **kwargs)
        assert exc.value.code == "invalid_argument"


# --------------------------------------------------------------------------- #
# edit_paragraph adding or removing paragraphs (H14)
# --------------------------------------------------------------------------- #

class TestEditParagraphBreaks:
    @pytest.mark.parametrize("para_id, index", [(TWO_SENTENCES, 5), (HEADING, 0)])
    @pytest.mark.parametrize("track", [True, False])
    @pytest.mark.parametrize("parts", [
        ["We enrolled patients.", "They were randomised."],
        ["One.", "Two.", "Three."],
    ])
    def test_blank_line_adds_paragraphs(self, doc, tmp_path, para_id, index, track, parts):
        tools.edit_paragraph(doc, para_id, "\n\n".join(parts), track_changes=track)
        out = _save(doc, tmp_path)
        _assert_valid(out)
        original = _original(tmp_path)
        style = original[index][0]
        accepted = _resolved(out, True)
        assert accepted == original[:index] + [(style, t) for t in parts] + original[index + 1:]
        if track:
            assert _resolved(out, False) == _original(tmp_path, False)

    @pytest.mark.parametrize("track", [True, False])
    def test_empty_text_removes_the_paragraph(self, doc, tmp_path, track):
        tools.edit_paragraph(doc, TWO_SENTENCES, "", track_changes=track)
        out = _save(doc, tmp_path)
        _assert_valid(out)
        original = _original(tmp_path)
        assert _resolved(out, True) == original[:5] + original[6:]
        if track:
            assert _resolved(out, False) == _original(tmp_path, False)
            root = etree.fromstring(_xml(out).encode())
            source = next(p for p in root.iter(f"{W}p") if p.get(f"{W14}paraId") == TWO_SENTENCES)
            assert _mark(source) == "del"

    def test_untracked_split_keeps_both_texts_without_markup(self, doc, tmp_path):
        tools.edit_paragraph(doc, TWO_SENTENCES, "We enrolled patients.\n\nThey were randomised.", track_changes=False)
        out = _save(doc, tmp_path)
        xml = _xml(out)
        assert "They were randomised." in xml and "<w:rPr><w:ins" not in xml
        reopened = parse_docx(out)
        assert [p.plain_text for p in reopened.body.iter_paragraphs()][5:7] == [
            "We enrolled patients.", "They were randomised.",
        ]

    def test_inserted_paragraph_ids_survive_to_dict(self, doc):
        tools.edit_paragraph(doc, TWO_SENTENCES, "A.\n\nB.", track_changes=False)
        restored = type(doc).from_dict(json.loads(json.dumps(doc.to_dict())))
        assert restored._inserted_para_ids == doc._inserted_para_ids
        assert list(restored._inserted_para_ids.values())[0][0] is False


# --------------------------------------------------------------------------- #
# set_paragraph_style
# --------------------------------------------------------------------------- #

class TestStyle:
    def test_tracked_style_change_records_previous_properties(self, doc, state, tmp_path):
        result = tools.set_paragraph_style(doc, TWO_SENTENCES, "Heading 2", state_dir=state)
        assert result == {
            "para_id": TWO_SENTENCES, "old_style": None, "new_style": "heading 2",
            "track_changes": True, "author": "Stet",
        }
        out = _save(doc, tmp_path)
        _assert_valid(out)
        assert ("Heading2", "We enrolled patients. They were randomised.") in _resolved(out, True)
        assert _resolved(out, False) == _original(tmp_path, False)
        assert tools.read_paragraph(doc, TWO_SENTENCES)["style"] == "heading 2"

    def test_heading_back_to_normal_by_id(self, doc, state, tmp_path):
        tools.set_paragraph_style(doc, METHODS, "normal", state_dir=state)
        out = _save(doc, tmp_path)
        assert ("Heading1", "Methods") in _resolved(out, False)
        assert ("Normal", "Methods") in _resolved(out, True)

    def test_untracked_style_change(self, doc, state, tmp_path):
        tools.set_paragraph_style(doc, LAST, "Heading2", track_changes=False, state_dir=state)
        out = _save(doc, tmp_path)
        assert "pPrChange" not in _xml(out)
        assert _resolved(out, False)[-1] == ("Heading2", "Final paragraph.")

    def test_same_style_and_unknown_style_refused(self, doc, state):
        for style in ("Heading 1", "Nope"):
            with pytest.raises(ToolError) as exc:
                tools.set_paragraph_style(doc, HEADING, style, state_dir=state)
            assert exc.value.code == "invalid_argument"


# --------------------------------------------------------------------------- #
# Reading, refusals across tools, composition, persistence
# --------------------------------------------------------------------------- #

class TestReading:
    def test_style_names_in_read_tools(self, doc):
        assert tools.read_paragraph(doc, HEADING)["style"] == "heading 1"
        assert tools.read_paragraph(doc, BODY)["style"] is None
        assert tools.find_in_document(doc, "Methods")["matches"][0]["style"] == "heading 1"

    def test_mark_revision_shown_and_blocks_other_structure_tools(self, doc, state):
        tools.split_paragraph(doc, TWO_SENTENCES, "They were", state_dir=state)
        info = tools.read_paragraph(doc, TWO_SENTENCES)
        assert info["mark_revision"] == "inserted" and "Word" in info["mark_revision_note"]
        assert "mark_revision" not in tools.read_paragraph(doc, LAST)
        with pytest.raises(ToolError) as exc:
            tools.merge_paragraphs(doc, TWO_SENTENCES, state_dir=state)
        assert exc.value.code == "unsupported"

    def test_parse_paragraph_styles(self):
        with zipfile.ZipFile(require_synthetic_file(STRUCTURE_DOCX)) as z:
            styles = parse_paragraph_styles(z.read("word/styles.xml"))
        assert styles["Heading1"] == {"name": "heading 1", "type": "paragraph"}
        assert "CommentReference" not in styles

    def test_paragraph_fields_round_trip(self, doc, state):
        tools.split_paragraph(doc, TWO_SENTENCES, "They were", state_dir=state)
        restored = type(doc).from_dict(json.loads(json.dumps(doc.to_dict())))
        assert restored.get_paragraph(TWO_SENTENCES).mark_revision == "inserted"


class TestTablesAndIds:
    def test_table_paragraph_refused(self, tmp_path, state):
        model = parse_docx(require_synthetic_file(SYNTHETIC_TEST_DATA_DIR / "test.docx"))
        from src.document_model import Table
        table = next(e for e in model.body.elements if isinstance(e, Table))
        cell = table.rows[0][0]
        with pytest.raises(ToolError) as exc:
            tools.delete_paragraph(model, cell.para_id, state_dir=state)
        assert exc.value.code == "unsupported"


class TestComposition:
    def test_edit_split_edit_merge_save(self, doc, state, tmp_path):
        original_hash = hashlib.sha256(doc.source_path.read_bytes()).hexdigest()
        original_path = doc.source_path
        tools.edit_paragraph(doc, TWO_SENTENCES, "We enrolled 40 patients. They were randomised.")
        split = tools.split_paragraph(doc, TWO_SENTENCES, "They were", state_dir=state)
        tools.edit_paragraph(doc, split["new_para_id"], "They were randomised 1:1.")
        tools.edit_paragraph(doc, BODY_END, "New agents are urgently needed.")
        tools.merge_paragraphs(doc, BODY_END, track_changes=False, state_dir=state)
        out = _save(doc, tmp_path)
        _assert_valid(out)
        accepted = _texts(_resolved(out, True))
        assert "We enrolled 40 patients. " in accepted
        assert "They were randomised 1:1." in accepted
        assert "New agents are urgently needed. Existing tracked change here." in accepted
        rejected = _texts(_resolved(out, False))
        assert "New agents are needed. Existing change here." in rejected
        assert "We enrolled patients. They were randomised." in rejected
        assert hashlib.sha256(original_path.read_bytes()).hexdigest() == original_hash
        assert doc.source_path.parent == state / BASE_DIRNAME
        assert doc.is_dirty

    def test_stet_edited_threads_survive_rebase(self, doc, state):
        tools.edit_paragraph(doc, BODY_END, "New agents are needed now.", addresses_thread_id="0")
        tools.split_paragraph(doc, TWO_SENTENCES, "They were", state_dir=state)
        assert "0" in doc._stet_edited_threads

    def test_checkpoint_restore_after_structure_change(self, doc, state, tmp_path):
        store = CheckpointStore(state / "checkpoints")
        cid = store.save(doc, "before split")
        tools.split_paragraph(doc, TWO_SENTENCES, "They were", state_dir=state)
        after = store.save(doc, "after split")
        restored = store.restore(cid)
        assert restored.get_paragraph(TWO_SENTENCES).plain_text == "We enrolled patients. They were randomised."
        again = store.restore(after)
        assert again.get_paragraph(TWO_SENTENCES).mark_revision == "inserted"
        out = _save(again, tmp_path)
        assert "They were randomised." in _texts(_resolved(out, True))

    def test_unsaved_work_survives_restart(self, tmp_path):
        root = tmp_path / "ws"
        root.mkdir()
        shutil.copy(require_synthetic_file(STRUCTURE_DOCX), root / "doc.docx")
        session = open_workspace(root)
        session.open_document("doc.docx")
        tools.split_paragraph(session.document, TWO_SENTENCES, "They were", state_dir=session.stet_dir)
        session.sync_working_model()
        fresh = open_workspace(root)
        assert fresh.document.get_paragraph(TWO_SENTENCES).mark_revision == "inserted"
        assert fresh.document.source_path.parent == root / ".stet" / BASE_DIRNAME


class TestBaseCopies:
    def test_prune_keeps_referenced_and_removes_others(self, doc, state):
        tools.split_paragraph(doc, TWO_SENTENCES, "They were", state_dir=state)
        base_dir = state / BASE_DIRNAME
        referenced = doc.source_path
        stray = base_dir / "0123456789abcdef.docx"
        stray.write_bytes(b"x")
        (base_dir / ".tmp-left.docx").write_bytes(b"x")
        CheckpointStore(state / "checkpoints").save(doc, "keep")
        assert prune_base_copies(state) == 1
        assert referenced.exists() and not stray.exists()
        assert not list(base_dir.glob(".tmp-*"))

    def test_prune_keep_argument(self, doc, state):
        tools.split_paragraph(doc, TWO_SENTENCES, "They were", state_dir=state)
        assert prune_base_copies(state, keep=[doc.source_path]) == 0
        assert prune_base_copies(state) == 1

    def test_prune_without_base_dir(self, tmp_path):
        assert prune_base_copies(tmp_path / "none") == 0

    def test_open_document_prunes(self, tmp_path):
        root = tmp_path / "ws"
        root.mkdir()
        shutil.copy(require_synthetic_file(STRUCTURE_DOCX), root / "doc.docx")
        session = open_workspace(root)
        session.open_document("doc.docx")
        tools.split_paragraph(session.document, TWO_SENTENCES, "They were", state_dir=session.stet_dir)
        session.revert_document()
        session.open_document("doc.docx")
        assert not list((root / ".stet" / BASE_DIRNAME).glob("*.docx"))


class TestWiring:
    def test_registry_flags(self):
        for name in ("split_paragraph", "merge_paragraphs", "insert_paragraph",
                     "delete_paragraph", "move_paragraph", "set_paragraph_style"):
            spec = get_tool(name)
            assert spec.requires_model and spec.requires_state_dir and spec.mutating

    def test_agent_loop_state_dir(self, tmp_path):
        assert AgentLoop(None, workspace_root=tmp_path).state_dir == tmp_path / ".stet"
        assert AgentLoop(None, workspace_root=tmp_path, state_dir=tmp_path / "x").state_dir == tmp_path / "x"

    def test_default_state_dir_is_temporary(self, doc, tmp_path, monkeypatch):
        monkeypatch.setattr(tools.tempfile, "gettempdir", lambda: str(tmp_path / "tmp"))
        tools.split_paragraph(doc, TWO_SENTENCES, "They were")
        assert doc.source_path.parent == tmp_path / "tmp" / "stet" / BASE_DIRNAME

    def test_mcp_split_uses_mcp_state_folder(self, tmp_path):
        root = tmp_path / "ws"
        root.mkdir()
        shutil.copy(require_synthetic_file(STRUCTURE_DOCX), root / "doc.docx")

        async def run():
            async with Client(build_server(root)) as client:
                return [
                    await client.call_tool("open_document", {"path": "doc.docx"}),
                    await client.call_tool("split_paragraph", {"para_id": TWO_SENTENCES, "before_text": "They were"}),
                    await client.call_tool("set_paragraph_style", {"para_id": LAST, "style": "Heading 2"}),
                    await client.call_tool("export_document", {"path": "doc_out.docx"}),
                ]

        results = anyio.run(run)
        assert not any(r.is_error for r in results), [r.content[0].text for r in results]
        split = json.loads(results[1].content[0].text)
        assert split["second_text"] == "They were randomised."
        assert list((root / ".stet" / "mcp" / BASE_DIRNAME).glob("*.docx"))
        assert not (root / ".stet" / BASE_DIRNAME).exists()
        accepted = _resolved(root / "doc_out.docx", True)
        assert ("Heading2", "Final paragraph.") in accepted
        assert (None, "They were randomised.") in accepted
