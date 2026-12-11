"""H5 Part A: editing keeps the document's existing tracked changes intact.

Fixtures inject another author's ("Alice") tracked changes into the committed
synthetic documents; every test edits with Stet and checks the saved XML, the
in-memory model, or the workspace viewer.
"""

import re
import zipfile
from pathlib import Path

import pytest
from lxml import etree

from src.agent import ToolError, tools
from src.document_model import parse_docx
from src.document_model.edits import DocumentEdit, EditType
from src.document_model.paragraph import Paragraph, RevisionType, Run
from src.document_model.tracked_changes import (
    change_filter,
    changes_outside_paragraphs,
    list_tracked_changes,
    resolve_paragraph_xml,
    visible_text,
)
from src.document_model.serializer_common import (
    DEL_BLOCK_RE,
    element_end,
    first_element,
    normalize_run_breaks,
)
from src.workspace.render import render_document
from tests.docx_structure import structural_problems
from tests.test_support import CITATION_FIELD_DOCX, TEST_DOCX, require_synthetic_file
from tests.test_tabs_breaks import CITED, METHODS, RESULTS, _para_xml, _save, _with_document_xml

DATE = "2026-01-01T00:00:00Z"
ALICE_INS_OPEN = f'<w:ins w:id="9001" w:author="Alice" w:date="{DATE}">'
ALICE_INS = ALICE_INS_OPEN + '<w:r><w:t xml:space="preserve"> brand new</w:t></w:r></w:ins>'
ALICE_DEL = (
    f'<w:del w:id="9002" w:author="Alice" w:date="{DATE}">'
    '<w:r><w:delText xml:space="preserve"> OLDWORD</w:delText></w:r></w:del>'
)
METHODS_BODY = '<w:r><w:t xml:space="preserve"> This was'


def _inject(src: Path, dest: Path, before: str, xml: str) -> Path:
    def transform(doc: str) -> str:
        assert before in doc
        return doc.replace(before, xml + before, 1)

    return _with_document_xml(require_synthetic_file(src), dest, transform)


@pytest.fixture
def alice_docx(tmp_path):
    """test.docx with Alice's insertion + deletion right after the bold "Methods:" run."""
    return _inject(TEST_DOCX, tmp_path / "alice.docx", METHODS_BODY, ALICE_INS + ALICE_DEL)


def _edit(docx: Path, para_id: str, transform, track: bool, tmp_path: Path, name="out.docx"):
    model = parse_docx(docx)
    new_text = transform(model.get_paragraph(para_id).plain_text)
    tools.edit_paragraph(model, para_id, new_text, track_changes=track)
    saved = _save(model, tmp_path / name)
    assert structural_problems(_document_xml(saved)) == []
    return model, saved


def _document_xml(docx: Path) -> str:
    return zipfile.ZipFile(docx).read("word/document.xml").decode("utf-8")


def _assert_well_formed(docx: Path) -> None:
    etree.fromstring(_document_xml(docx).encode("utf-8"))


def _revision_ids(xml: str) -> list[str]:
    return re.findall(r'<w:(?:ins|del)\b[^>]*\bw:id="(\d+)"', xml)


def _visible(para_xml: str) -> str:
    kept = DEL_BLOCK_RE.sub("", para_xml)
    return "".join(re.findall(r"<w:t(?:\s[^>]*)?>([^<]*)</w:t>", kept))


# --------------------------------------------------------------------------- #
# Serializer: existing changes survive tracked and untracked edits
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize("track", [True, False])
def test_edit_elsewhere_keeps_existing_insertion_and_deletion(alice_docx, tmp_path, track):
    _model, out = _edit(alice_docx, METHODS, lambda t: t.replace("multicenter", "multi-centre"), track, tmp_path)
    _assert_well_formed(out)
    para = _para_xml(out, METHODS)
    assert ALICE_DEL in para
    assert para.count(ALICE_INS_OPEN) == 1
    ins_at = para.index(ALICE_INS_OPEN)
    assert "brand new" in para[ins_at:para.index("</w:ins>", ins_at)]
    assert para.index("Methods:") < ins_at < para.index(ALICE_DEL) < para.index("This was")
    assert "multi-centre" in _visible(para)
    assert ("Stet" in para) is track


def test_tracked_delete_inside_existing_insertion_nests_del_in_alice_ins(alice_docx, tmp_path):
    _model, out = _edit(alice_docx, METHODS, lambda t: t.replace(" brand new", ""), True, tmp_path)
    _assert_well_formed(out)
    para = _para_xml(out, METHODS)
    nested = re.search(
        r'<w:ins\b[^>]*w:author="Alice"[^>]*>\s*<w:del\b[^>]*w:author="Stet"[^>]*>(.*?)</w:del>\s*</w:ins>',
        para,
        re.S,
    )
    assert nested is not None
    assert "brand" in nested.group(1) and "<w:delText" in nested.group(1)
    assert ALICE_DEL in para


def test_untracked_delete_inside_existing_insertion_shrinks_it(alice_docx, tmp_path):
    _model, out = _edit(alice_docx, METHODS, lambda t: t.replace(" brand new", " new"), False, tmp_path)
    _assert_well_formed(out)
    para = _para_xml(out, METHODS)
    alice_ins = re.findall(r'<w:ins\b[^>]*w:author="Alice"[^>]*>(.*?)</w:ins>', para, re.S)
    alice_text = "".join(re.findall(r"<w:t(?:\s[^>]*)?>([^<]*)</w:t>", "".join(alice_ins)))
    assert alice_text.strip() == "new"
    assert "Stet" not in para
    assert ALICE_DEL in para


@pytest.mark.parametrize("track", [True, False])
def test_insert_inside_existing_insertion_splits_it_with_unique_ids(alice_docx, tmp_path, track):
    _model, out = _edit(alice_docx, METHODS, lambda t: t.replace("brand new", "brand very new"), track, tmp_path)
    _assert_well_formed(out)
    para = _para_xml(out, METHODS)
    alice = re.findall(r'<w:ins\b[^>]*w:author="Alice"[^>]*>(.*?)</w:ins>', para, re.S)
    assert len(alice) == 2
    assert "brand" in alice[0] and "new" in alice[1]
    assert "very" in _visible(para)
    ids = _revision_ids(_document_xml(out))
    assert len(ids) == len(set(ids))


@pytest.mark.parametrize("track", [True, False])
def test_edit_next_to_existing_deletion_keeps_it_in_place(alice_docx, tmp_path, track):
    _model, out = _edit(alice_docx, METHODS, lambda t: t.replace("This was", "That was"), track, tmp_path)
    _assert_well_formed(out)
    para = _para_xml(out, METHODS)
    assert para.count(ALICE_DEL) == 1
    assert para.index(ALICE_DEL) < para.index("That")
    assert _visible(para).startswith("Methods: brand new That was")


@pytest.mark.parametrize("track", [True, False])
@pytest.mark.parametrize("kind", ["rPrChange", "pPrChange"])
def test_property_change_records_survive_edits(tmp_path, track, kind):
    if kind == "rPrChange":
        old = "<w:rPr><w:b/><w:bCs/></w:rPr><w:t>Methods:</w:t>"
        new = (
            f'<w:rPr><w:b/><w:bCs/><w:rPrChange w:id="9010" w:author="Alice" w:date="{DATE}">'
            "<w:rPr/></w:rPrChange></w:rPr><w:t>Methods:</w:t>"
        )
    else:
        old = '<w:pPr><w:spacing w:before="240" w:line="276" w:lineRule="auto"/></w:pPr><w:r w:rsidRPr="00B466A7"><w:rPr><w:b/>'
        new = (
            f'<w:pPr><w:spacing w:before="240" w:line="276" w:lineRule="auto"/><w:pPrChange w:id="9010" w:author="Alice" w:date="{DATE}">'
            '<w:pPr/></w:pPrChange></w:pPr><w:r w:rsidRPr="00B466A7"><w:rPr><w:b/>'
        )
    src = _with_document_xml(
        require_synthetic_file(TEST_DOCX), tmp_path / "in.docx", lambda d: (d.replace(old, new, 1) if old in d else pytest.fail("fixture"))
    )
    assert kind in _para_xml(src, METHODS)
    _model, out = _edit(src, METHODS, lambda t: t.replace("multicenter", "multi-centre"), track, tmp_path)
    _assert_well_formed(out)
    para = _para_xml(out, METHODS)
    assert para.count(f"<w:{kind} ") == 1
    assert "multi-centre" in _visible(para)


def test_untracked_edit_on_clean_paragraph_has_no_duplication_and_keeps_comment_markers(tmp_path):
    src = require_synthetic_file(TEST_DOCX)
    model = parse_docx(src)
    original = model.get_paragraph(METHODS).plain_text
    tools.edit_paragraph(model, METHODS, original.replace("multicenter", "multi-centre"), track_changes=False)
    out = _save(model, tmp_path / "out.docx")
    _assert_well_formed(out)
    para = _para_xml(out, METHODS)
    visible = _visible(para)
    assert visible.count("This was a") == 1
    assert "multi-centre" in visible and "multicenter" not in visible
    assert "<w:ins " not in para and "<w:del " not in para
    assert "<w:commentReference " in para
    assert para.index("multi-centre") < para.index("<w:commentRangeEnd ")


def test_tracked_edit_keeps_citation_alongside_existing_insertion(tmp_path):
    before = '<w:r><w:t xml:space="preserve"> in this setting.</w:t></w:r>'
    src = _inject(CITATION_FIELD_DOCX, tmp_path / "cite.docx", before, ALICE_INS)
    _model, out = _edit(src, CITED, lambda t: t.replace("clear benefit", "modest benefit"), True, tmp_path)
    _assert_well_formed(out)
    para = _para_xml(out, CITED)
    assert "ADDIN EN.CITE" in para and para.count('w:fldCharType="begin"') == 1
    assert para.count(ALICE_INS_OPEN) == 1
    assert para.index('w:fldCharType="end"') < para.index(ALICE_INS_OPEN)


def test_tracked_edit_keeps_comment_anchors_and_existing_deletion(tmp_path):
    before = '<w:commentRangeStart w:id="2"/>'
    src = _inject(TEST_DOCX, tmp_path / "res.docx", before, ALICE_DEL)
    _model, out = _edit(src, RESULTS, lambda t: t.replace("primary endpoint", "main endpoint"), True, tmp_path)
    _assert_well_formed(out)
    para = _para_xml(out, RESULTS)
    assert para.count(ALICE_DEL) == 1
    for cid in ("2", "3"):
        assert para.count(f'<w:commentRangeStart w:id="{cid}"/>') == 1
        assert para.count(f'<w:commentRangeEnd w:id="{cid}"/>') == 1
        assert para.count(f'<w:commentReference w:id="{cid}"/>') == 1


def test_tracked_edit_keeps_tab_next_to_existing_changes(tmp_path):
    xml = ALICE_INS + '<w:r><w:tab/></w:r>' + ALICE_DEL
    src = _inject(TEST_DOCX, tmp_path / "tab.docx", METHODS_BODY, xml)
    _model, out = _edit(src, METHODS, lambda t: t.replace("multicenter", "multi-centre"), True, tmp_path)
    _assert_well_formed(out)
    para = _para_xml(out, METHODS)
    assert "<w:tab/>" in DEL_BLOCK_RE.sub("", para)
    assert ALICE_DEL in para


@pytest.mark.parametrize("track", [True, False])
def test_page_break_and_bookmark_survive_edit(tmp_path, track):
    xml = '<w:bookmarkStart w:id="77" w:name="anchor"/><w:bookmarkEnd w:id="77"/><w:r><w:br w:type="page"/></w:r>' + ALICE_DEL
    src = _inject(TEST_DOCX, tmp_path / "zw.docx", METHODS_BODY, xml)
    _model, out = _edit(src, METHODS, lambda t: t.replace("multicenter", "multi-centre"), track, tmp_path)
    _assert_well_formed(out)
    para = _para_xml(out, METHODS)
    assert para.count('<w:br w:type="page"/>') == 1
    assert para.count('<w:bookmarkStart w:id="77" w:name="anchor"/>') == 1
    assert para.count('<w:bookmarkEnd w:id="77"/>') == 1
    assert para.index("Methods:") < para.index("bookmarkStart") < para.index("This was")


def test_tracked_paragraph_deletion_does_not_double_wrap_existing_deletion(alice_docx, tmp_path):
    model = parse_docx(alice_docx)
    model.apply_edit(DocumentEdit(edit_type=EditType.DELETE_PARAGRAPH, para_id=METHODS))
    out = _save(model, tmp_path / "out.docx")
    root = etree.fromstring(_document_xml(out).encode("utf-8"))
    w = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    assert root.xpath("//w:del//w:del", namespaces={"w": w[1:-1]}) == []
    assert ALICE_DEL in _document_xml(out)


def test_unedited_save_is_byte_identical_with_existing_changes(alice_docx, tmp_path):
    model = parse_docx(alice_docx)
    out = _save(model, tmp_path / "out.docx")
    assert _document_xml(out) == _document_xml(alice_docx)


# --------------------------------------------------------------------------- #
# Model + viewer
# --------------------------------------------------------------------------- #

def _run_summary(para: Paragraph) -> list[tuple]:
    return [(r.text, r.revision_type, r.revision_id, r.revision_author) for r in para.runs if r.text]


def test_parser_records_revision_author_date_and_id(alice_docx):
    para = parse_docx(alice_docx).get_paragraph(METHODS)
    ins = next(r for r in para.runs if r.revision_type == RevisionType.INSERTION)
    dele = next(r for r in para.runs if r.revision_type == RevisionType.DELETION)
    assert (ins.text, ins.revision_id, ins.revision_author, ins.revision_date) == (" brand new", "9001", "Alice", DATE)
    assert (dele.text, dele.revision_id, dele.revision_author) == (" OLDWORD", "9002", "Alice")
    assert para.has_revision_runs()


@pytest.mark.parametrize("track", [True, False])
def test_model_edit_keeps_existing_runs_and_round_trips(alice_docx, track):
    model = parse_docx(alice_docx)
    para = model.get_paragraph(METHODS)
    tools.edit_paragraph(model, METHODS, para.plain_text.replace("multicenter", "multi-centre"), track_changes=track)
    runs = _run_summary(model.get_paragraph(METHODS))
    assert runs[1] == (" brand new", RevisionType.INSERTION, "9001", "Alice")
    assert runs[2] == (" OLDWORD", RevisionType.DELETION, "9002", "Alice")
    restored = Paragraph.from_dict(model.get_paragraph(METHODS).to_dict())
    assert _run_summary(restored) == runs
    assert restored.runs[1].revision_date == DATE


def test_replace_text_keeping_revisions_edits_only_changed_words():
    para = Paragraph(para_id="P", text_id="T", runs=[
        Run(text="Keep "),
        Run(text="alpha beta", revision_type=RevisionType.INSERTION, revision_id="5", revision_author="Al"),
        Run(text=" gone", revision_type=RevisionType.DELETION, revision_id="6", revision_author="Al"),
        Run(text=" end"),
    ])
    para.recalculate_run_offsets()
    start = para.plain_text.index("beta")
    replaced = para.replace_text_keeping_revisions(start, start + 4, "gamma")
    assert replaced == "beta"
    assert para.plain_text == "Keep alpha gamma end"
    summary = _run_summary(para)
    assert ("alpha ", RevisionType.INSERTION, "5", "Al") in summary
    assert (" gone", RevisionType.DELETION, "6", "Al") in summary
    gamma = next(r for r in para.runs if "gamma" in r.text)
    assert gamma.revision_type is None


def test_has_revision_runs_false_for_clean_paragraph():
    assert not Paragraph(para_id="P", text_id="T", runs=[Run(text="plain")]).has_revision_runs()


@pytest.mark.parametrize("track", [True, False])
def test_viewer_shows_existing_changes_with_author_and_stet_edit(alice_docx, track):
    model = parse_docx(alice_docx)
    para = model.get_paragraph(METHODS)
    tools.edit_paragraph(model, METHODS, para.plain_text.replace("multicenter", "multi-centre"), track_changes=track)
    html = next(b for b in render_document(model) if b.para_id == METHODS).html
    assert re.search(r'<del class="diff-delete" title="Deleted by Alice">[^<]*OLDWORD', html)
    assert re.search(r'<ins class="diff-insert" title="Inserted by Alice">[^<]*brand new', html)
    assert "multi-centre" in html
    if track:
        assert re.search(r'<ins class="diff-insert">[^<]*multi-centre', html)


# --------------------------------------------------------------------------- #
# XML helpers
# --------------------------------------------------------------------------- #

def test_element_end_handles_nesting_and_self_closing():
    xml = '<w:rPr><w:b/><w:rPrChange w:id="1"><w:rPr><w:i/></w:rPr></w:rPrChange></w:rPr><w:t>x</w:t>'
    assert xml[:element_end(xml, 0, "rPr")].endswith("</w:rPrChange></w:rPr>")
    assert element_end('<w:rPr/>tail', 0, "rPr") == len("<w:rPr/>")
    assert element_end("<w:rPr><w:b/>", 0, "rPr") == -1


def test_first_element_returns_whole_nested_element():
    run = '<w:r><w:rPr><w:b/><w:rPrChange w:id="1"><w:rPr/></w:rPrChange></w:rPr><w:t>x</w:t></w:r>'
    assert first_element(run, "rPr") == '<w:rPr><w:b/><w:rPrChange w:id="1"><w:rPr/></w:rPrChange></w:rPr>'
    assert first_element("<w:r><w:t>x</w:t></w:r>", "rPr") == ""


def test_paragraph_mark_deletion_is_not_treated_as_a_deletion_block():
    xml = (
        '<w:pPr><w:rPr><w:del w:id="1" w:author="A/B" w:date="d"/></w:rPr></w:pPr>'
        '<w:r><w:t>a</w:t><w:tab/><w:t>b</w:t></w:r>'
        '<w:del w:id="2" w:author="A"><w:r><w:delText>x</w:delText></w:r></w:del>'
    )
    assert [m.group(0) for m in DEL_BLOCK_RE.finditer(xml)] == [
        '<w:del w:id="2" w:author="A"><w:r><w:delText>x</w:delText></w:r></w:del>'
    ]
    normalized = normalize_run_breaks(xml)
    assert "a\tb" in "".join(re.findall(r"<w:t(?:\s[^>]*)?>([^<]*)</w:t>", normalized))


# --------------------------------------------------------------------------- #
# Part B: visibility + resolve_tracked_changes
# --------------------------------------------------------------------------- #

BOB_RPR_OLD = "<w:rPr><w:b/><w:bCs/></w:rPr><w:t>Methods:</w:t>"
BOB_RPR_NEW = (
    f'<w:rPr><w:b/><w:bCs/><w:rPrChange w:id="9010" w:author="Bob" w:date="{DATE}">'
    "<w:rPr/></w:rPrChange></w:rPr><w:t>Methods:</w:t>"
)
BOB_PPR_OLD = '<w:pPr><w:spacing w:before="240" w:line="276" w:lineRule="auto"/></w:pPr><w:r w:rsidRPr="00B466A7">'
BOB_PPR_NEW = (
    '<w:pPr><w:spacing w:before="240" w:line="276" w:lineRule="auto"/>'
    f'<w:pPrChange w:id="9011" w:author="Bob" w:date="{DATE}"><w:pPr><w:jc w:val="center"/></w:pPr></w:pPrChange>'
    '</w:pPr><w:r w:rsidRPr="00B466A7">'
)
PARA_MARK_DEL = f'<w:rPr><w:del w:id="9100" w:author="Alice" w:date="{DATE}"/></w:rPr></w:pPr><w:r w:rsidRPr="00B466A7">'


@pytest.fixture
def mixed_docx(tmp_path):
    """Methods paragraph with Alice's insertion + deletion and Bob's formatting + paragraph-property changes."""

    def transform(doc: str) -> str:
        for old, new in (
            (METHODS_BODY, ALICE_INS + ALICE_DEL + METHODS_BODY),
            (BOB_RPR_OLD, BOB_RPR_NEW),
            (BOB_PPR_OLD, BOB_PPR_NEW),
        ):
            assert old in doc
            doc = doc.replace(old, new, 1)
        return doc

    return _with_document_xml(require_synthetic_file(TEST_DOCX), tmp_path / "mixed.docx", transform)


def _kinds(changes):
    return [(c["kind"], c["author"], c["change_id"]) for c in changes]


def test_read_paragraph_lists_existing_tracked_changes(mixed_docx):
    model = parse_docx(mixed_docx)
    changes = tools.read_paragraph(model, METHODS)["tracked_changes"]
    assert sorted(_kinds(changes)) == sorted([
        ("insertion", "Alice", "9001"),
        ("deletion", "Alice", "9002"),
        ("formatting", "Bob", "9010"),
        ("paragraph_properties", "Bob", "9011"),
    ])
    by_kind = {c["kind"]: c for c in changes}
    assert by_kind["insertion"]["text"] == " brand new"
    assert by_kind["deletion"]["text"] == " OLDWORD"
    assert by_kind["insertion"]["date"] == DATE
    assert by_kind["formatting"]["text"] == ""
    assert tools.read_paragraph(model, RESULTS)["tracked_changes"] == []


def test_read_document_reports_tracked_change_counts(mixed_docx):
    summary = tools.read_document(mixed_docx)
    assert summary["tracked_change_count"] == 4
    assert summary["tracked_change_authors"] == ["Alice", "Bob"]
    assert tools.read_document(require_synthetic_file(TEST_DOCX))["tracked_change_count"] == 0


def _resolve_and_save(docx, tmp_path, **kwargs):
    model = parse_docx(docx)
    result = tools.resolve_tracked_changes(model, **kwargs)
    out = _save(model, tmp_path / "resolved.docx")
    _assert_well_formed(out)
    return model, result, _para_xml(out, METHODS), parse_docx(out).get_paragraph(METHODS)


@pytest.mark.parametrize("action,change_id,check", [
    ("accept", "9001", lambda x, t: ALICE_INS_OPEN not in x and "brand new" in t),
    ("reject", "9001", lambda x, t: ALICE_INS_OPEN not in x and "brand new" not in x),
    ("accept", "9002", lambda x, t: "OLDWORD" not in x),
    ("reject", "9002", lambda x, t: "<w:delText" not in x and "OLDWORD" in t),
    ("accept", "9010", lambda x, t: "rPrChange" not in x and "<w:b/>" in x),
    ("reject", "9010", lambda x, t: "rPrChange" not in x and "<w:b/>" not in x),
    ("accept", "9011", lambda x, t: "pPrChange" not in x and 'w:before="240"' in x and "w:jc" not in x),
    ("reject", "9011", lambda x, t: "pPrChange" not in x and 'w:before="240"' not in x and '<w:jc w:val="center"/>' in x),
])
def test_accept_and_reject_each_kind(mixed_docx, tmp_path, action, change_id, check):
    model, result, para_xml, reparsed = _resolve_and_save(mixed_docx, tmp_path, action=action, change_ids=[change_id])
    past = "accepted" if action == "accept" else "rejected"
    assert result[past] == 1 and result["para_ids"] == [METHODS]
    text = reparsed.plain_text
    assert check(para_xml, text)
    assert text == model.get_paragraph(METHODS).plain_text
    other_ids = {"9001", "9002", "9010", "9011"} - {change_id}
    assert {c["change_id"] for c in tools.read_paragraph(parse_docx(tmp_path / "resolved.docx"), METHODS)["tracked_changes"]} == other_ids


def test_accept_all_leaves_no_tracked_changes(mixed_docx, tmp_path):
    _model, result, para_xml, reparsed = _resolve_and_save(mixed_docx, tmp_path, action="accept", para_ids=["*"])
    assert result["accepted"] == 4
    assert result["by_kind"] == {"insertion": 1, "deletion": 1, "formatting": 1, "paragraph_properties": 1}
    assert not re.search(r"<w:(ins|del|rPrChange|pPrChange)\b", para_xml)
    assert reparsed.plain_text.startswith("Methods: brand new This was")


def test_filters_by_author_change_id_and_paragraph(mixed_docx):
    model = parse_docx(mixed_docx)
    result = tools.resolve_tracked_changes(model, action="accept", authors=["bob"])
    assert result["accepted"] == 2 and set(result["by_kind"]) == {"formatting", "paragraph_properties"}
    assert sorted(c["author"] for c in tools.read_paragraph(model, METHODS)["tracked_changes"]) == ["Alice", "Alice"]

    model = parse_docx(mixed_docx)
    result = tools.resolve_tracked_changes(model, action="reject", change_ids=["9002"])
    assert result["rejected"] == 1 and result["by_kind"] == {"deletion": 1}
    assert "OLDWORD" in model.get_paragraph(METHODS).plain_text

    model = parse_docx(mixed_docx)
    result = tools.resolve_tracked_changes(model, action="accept", para_ids=[RESULTS])
    assert result["accepted"] == 0 and result["para_ids"] == []
    assert len(tools.read_paragraph(model, METHODS)["tracked_changes"]) == 4


def test_refuses_without_filters_and_validates_arguments(mixed_docx):
    model = parse_docx(mixed_docx)
    with pytest.raises(ToolError) as exc:
        tools.resolve_tracked_changes(model, action="accept")
    assert exc.value.code == "invalid_argument"
    with pytest.raises(ToolError):
        tools.resolve_tracked_changes(model, action="keep", para_ids=["*"])
    with pytest.raises(ToolError) as exc:
        tools.resolve_tracked_changes(model, action="accept", para_ids=["NOPE"])
    assert exc.value.code == "not_found"
    assert len(tools.read_paragraph(model, METHODS)["tracked_changes"]) == 4


def test_paragraph_mark_revision_is_skipped(tmp_path):
    src = _with_document_xml(
        require_synthetic_file(TEST_DOCX), tmp_path / "mark.docx",
        lambda d: d.replace(BOB_PPR_OLD, BOB_PPR_OLD.replace("</w:pPr><w:r w:rsidRPr=\"00B466A7\">", PARA_MARK_DEL), 1),
    )
    assert "9100" in _para_xml(src, METHODS)
    model, result, para_xml, _ = _resolve_and_save(src, tmp_path, action="accept", authors=["Alice"])
    assert result["accepted"] == 0
    assert result["skipped"] == [{"change_id": "9100", "reason": result["skipped"][0]["reason"], "para_id": METHODS}]
    assert "merge" in result["skipped"][0]["reason"]
    assert 'w:id="9100"' in para_xml


@pytest.mark.parametrize("track", [True, False])
def test_resolve_then_edit_same_paragraph(alice_docx, tmp_path, track):
    model = parse_docx(alice_docx)
    tools.resolve_tracked_changes(model, action="reject", change_ids=["9001"])
    para = model.get_paragraph(METHODS)
    assert "brand new" not in para.plain_text
    tools.edit_paragraph(model, METHODS, para.plain_text.replace("multicenter", "multi-centre"), track_changes=track)
    out = _save(model, tmp_path / "out.docx")
    _assert_well_formed(out)
    para_xml = _para_xml(out, METHODS)
    assert "brand new" not in para_xml and ALICE_INS_OPEN not in para_xml
    assert ALICE_DEL in para_xml
    assert _visible(para_xml).startswith("Methods: This was a multi-centre")
    assert ("Stet" in para_xml) is track


def test_edit_then_resolve_same_paragraph(alice_docx, tmp_path):
    model = parse_docx(alice_docx)
    para = model.get_paragraph(METHODS)
    tools.edit_paragraph(model, METHODS, para.plain_text.replace("multicenter", "multi-centre"))
    tools.resolve_tracked_changes(model, action="reject", change_ids=["9001"])
    out = _save(model, tmp_path / "out.docx")
    para_xml = _para_xml(out, METHODS)
    assert "brand new" not in para_xml
    assert _visible(para_xml).startswith("Methods: This was a multi-centre")
    html = next(b for b in render_document(model) if b.para_id == METHODS).html
    assert "brand new" not in html
    assert re.search(r'<ins class="diff-insert">[^<]*multi-centre', html)


def test_resolution_shifts_comment_anchors(tmp_path):
    src = _inject(TEST_DOCX, tmp_path / "res.docx", '<w:commentRangeStart w:id="2"/>', ALICE_INS)
    model = parse_docx(src)
    before = {cid: (c.anchor.start_offset, c.anchor.end_offset) for cid, c in model.comments.comments.items()
              if c.anchor and c.anchor.para_id == RESULTS and cid in ("2", "3")}
    tools.resolve_tracked_changes(model, action="reject", para_ids=[RESULTS])
    shift = len(" brand new")
    for cid, (start, end) in before.items():
        anchor = model.comments.comments[cid].anchor
        assert (anchor.start_offset, anchor.end_offset) == (start - shift, end - shift)
    out = _save(model, tmp_path / "out.docx")
    para_xml = _para_xml(out, RESULTS)
    assert "brand new" not in para_xml
    assert para_xml.count('<w:commentRangeStart w:id="2"/>') == 1


def test_resolutions_survive_model_round_trip(alice_docx, tmp_path):
    from src.document_model.model import DocumentModel

    model = parse_docx(alice_docx)
    tools.resolve_tracked_changes(model, action="accept", change_ids=["9001", "9002"])
    restored = DocumentModel.from_dict(model.to_dict())
    para_xml = _para_xml(_save(restored, tmp_path / "out.docx"), METHODS)
    assert "<w:ins " not in para_xml and "OLDWORD" not in para_xml
    assert _visible(para_xml).startswith("Methods: brand new This was")


def test_viewer_after_accept_shows_plain_text(alice_docx):
    model = parse_docx(alice_docx)
    tools.resolve_tracked_changes(model, action="accept", para_ids=[METHODS])
    html = next(b for b in render_document(model) if b.para_id == METHODS).html
    assert "Alice" not in html and "OLDWORD" not in html and "brand new" in html


def test_resolve_tool_schema_registry_and_prompt():
    from src.agent import get_tool
    from src.agent.prompts import AGENT_SYSTEM_PROMPT as SYSTEM_PROMPT

    spec = get_tool("resolve_tracked_changes")
    assert spec.mutating and spec.requires_model
    props = spec.json_schema()["properties"]
    assert set(props) == {"action", "para_ids", "authors", "change_ids"}
    assert "resolve_tracked_changes" in SYSTEM_PROMPT
    assert "Existing tracked changes" in SYSTEM_PROMPT


def test_resolve_paragraph_xml_keeps_comment_markers_in_removed_content():
    xml = (
        '<w:p><w:ins w:id="1" w:author="A"><w:commentRangeStart w:id="5"/><w:r><w:t>x</w:t></w:r>'
        '<w:r><w:commentReference w:id="5"/></w:r></w:ins></w:p>'
    )
    result = resolve_paragraph_xml(xml, "reject", change_filter())
    assert result.xml == '<w:p><w:commentRangeStart w:id="5"/><w:r><w:commentReference w:id="5"/></w:r></w:p>'
    assert result.removed_ids == {"1"}
    assert list_tracked_changes(xml) == [
        {"change_id": "1", "kind": "insertion", "author": "A", "date": "", "text": "x"}
    ]


CELL = "60F85A1F"  # test.docx table cell "59.1 (9.8)"


@pytest.fixture
def cell_docx(tmp_path):
    ins = f'<w:ins w:id="9020" w:author="Alice" w:date="{DATE}"><w:r><w:t xml:space="preserve"> (9.8)</w:t></w:r></w:ins>'

    def transform(doc: str) -> str:
        cell = re.compile(r'(<w:p [^>]*w14:paraId="%s".*?<w:r\b[^>]*>)<w:t>59\.1 \(9\.8\)</w:t></w:r>' % CELL, re.S)
        assert cell.search(doc)
        return cell.sub(lambda m: m.group(1) + "<w:t>59.1</w:t></w:r>" + ins, doc, count=1)

    return _with_document_xml(require_synthetic_file(TEST_DOCX), tmp_path / "cell.docx", transform)


def test_table_cell_changes_are_listed_and_resolvable(cell_docx, tmp_path):
    model = parse_docx(cell_docx)
    assert _kinds(tools.read_paragraph(model, CELL)["tracked_changes"]) == [("insertion", "Alice", "9020")]
    tools.resolve_tracked_changes(model, action="reject", para_ids=[CELL])
    assert model.get_paragraph(CELL).plain_text.strip() == "59.1"
    assert tools.read_paragraph(model, CELL)["tracked_changes"] == []
    tools.edit_paragraph(model, CELL, "59.2")
    para_xml = _para_xml(_save(model, tmp_path / "out.docx"), CELL)
    assert "(9.8)" not in para_xml and "Alice" not in para_xml
    assert _visible(para_xml) == "59.2"


@pytest.mark.parametrize("track", [True, False])
def test_table_cell_edit_keeps_existing_insertion(cell_docx, tmp_path, track):
    _model, out = _edit(cell_docx, CELL, lambda t: t.replace("59.1", "59.2"), track, tmp_path)
    _assert_well_formed(out)
    para_xml = _para_xml(out, CELL)
    assert f'<w:ins w:id="9020" w:author="Alice" w:date="{DATE}">' in para_xml
    # Whitespace collapsed: the parser joins a cell's text pieces with spaces (pre-existing, see H5 report).
    assert " ".join(_visible(para_xml).split()) == "59.2 (9.8)"


def test_visible_text_skips_deletions():
    xml = '<w:p><w:r><w:t>a &amp; b</w:t></w:r><w:del w:id="1"><w:r><w:delText>x</w:delText></w:r></w:del></w:p>'
    assert visible_text(xml) == "a & b"


def test_whole_document_resolve_reports_changes_in_uneditable_paragraphs(tmp_path):
    # A paragraph in a table nested in a cell is not in the model (M4).
    extra = (
        '<w:tbl><w:tr><w:tc>'
        '<w:p w14:paraId="7EEE0001" w14:textId="7EEE0001"><w:r><w:t>second</w:t></w:r>'
        f'<w:del w:id="9030" w:author="Alice" w:date="{DATE}"><w:r><w:delText> gone</w:delText></w:r></w:del></w:p>'
        '</w:tc></w:tr></w:tbl><w:p/>'
    )

    def transform(doc: str) -> str:
        cell = re.compile(r'(<w:p [^>]*w14:paraId="%s".*?</w:p>)' % CELL, re.S)
        return cell.sub(lambda m: m.group(1) + extra, doc, count=1)

    src = _with_document_xml(require_synthetic_file(TEST_DOCX), tmp_path / "extra.docx", transform)
    model = parse_docx(src)
    assert model.get_paragraph("7EEE0001") is None
    result = tools.resolve_tracked_changes(model, action="accept", para_ids=["*"])
    assert [(s["change_id"], s["para_id"]) for s in result["skipped"]] == [("9030", "7EEE0001")]
    assert "Word" in result["skipped"][0]["reason"]
    assert tools.resolve_tracked_changes(parse_docx(src), action="accept", para_ids=[CELL])["skipped"] == []


def test_accepting_deletion_resolves_formatting_change_on_kept_comment_reference():
    xml = (
        '<w:p><w:del w:id="1" w:author="A"><w:r><w:delText>x</w:delText></w:r>'
        '<w:r><w:rPr><w:b/><w:rPrChange w:id="2" w:author="A"><w:rPr/></w:rPrChange></w:rPr>'
        '<w:commentReference w:id="5"/></w:r></w:del></w:p>'
    )
    result = resolve_paragraph_xml(xml, "accept", change_filter())
    assert result.xml == '<w:p><w:r><w:rPr><w:b/></w:rPr><w:commentReference w:id="5"/></w:r></w:p>'
    assert [c["change_id"] for c in result.resolved] == ["1", "2"]


def test_changes_outside_paragraphs_counts_own_content_only():
    doc = (
        '<w:p w14:paraId="A"><w:ins w:id="1" w:author="X"><w:r><w:t>a</w:t></w:r></w:ins></w:p>'
        '<w:p w14:paraId="B"><w:del w:id="2" w:author="Y"><w:r><w:delText>b</w:delText></w:r></w:del></w:p>'
    )
    assert [(c["change_id"], c["para_id"]) for c in changes_outside_paragraphs(doc, {"A"}, change_filter())] == [("2", "B")]
    assert changes_outside_paragraphs(doc, {"A"}, change_filter(authors={"X"})) == []
