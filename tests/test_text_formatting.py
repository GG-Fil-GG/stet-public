"""Stage 3 M1: text formatting (format_text) and comment markup.

Formatting changes must be written as Word records them (runs split at the
range ends, ``w:rPrChange`` holding the previous run properties). The helper
below applies Word's accept-all / reject-all rules to the saved XML: rejecting
must give the original formatting back, accepting the new one.
"""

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
from src.agent.registry import get_tool
from src.document_model import DocumentSerializer, parse_docx
from src.document_model.comments import Comment, parse_comment_markup
from src.mcp_server import build_server
from src.mcp_server.server import MCP_TOOL_NAMES
from tests.test_support import SYNTHETIC_TEST_DATA_DIR, require_synthetic_file

STRUCTURE_DOCX = SYNTHETIC_TEST_DATA_DIR / "structure.docx"
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
W14 = "{http://schemas.microsoft.com/office/word/2010/wordml}"

BODY, TRACKED, TWO_SENTENCES, LAST = "10000002", "10000004", "10000006", "10000007"


def _copy(tmp_path, replace: tuple[str, str] | None = None) -> Path:
    """A copy of structure.docx, optionally with one string replaced in document.xml."""
    src = require_synthetic_file(STRUCTURE_DOCX)
    out = tmp_path / "structure.docx"
    if replace is None:
        shutil.copy(src, out)
        return out
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zout:
        for info in zin.infolist():
            data = zin.read(info.filename)
            if info.filename == "word/document.xml":
                text = data.decode("utf-8")
                assert replace[0] in text
                data = text.replace(replace[0], replace[1]).encode("utf-8")
            zout.writestr(info, data)
    return out


@pytest.fixture
def doc(tmp_path):
    return parse_docx(_copy(tmp_path))


@pytest.fixture
def state(tmp_path):
    return tmp_path / "state"


def _save(model, tmp_path, name="out.docx") -> Path:
    out = tmp_path / name
    DocumentSerializer().serialize(model, out)
    return out


def _part(path: Path, name: str = "word/document.xml") -> str:
    with zipfile.ZipFile(path) as z:
        return z.read(name).decode("utf-8")


def _paragraph(path: Path, para_id: str):
    root = etree.fromstring(_part(path).encode("utf-8"))
    return next(p for p in root.iter(f"{W}p") if p.get(f"{W14}paraId") == para_id)


def _props(rpr) -> frozenset:
    if rpr is None:
        return frozenset()
    out = set()
    for el in rpr:
        name = etree.QName(el).localname
        val = el.get(f"{W}val")
        if name in ("b", "i") and val not in ("0", "false"):
            out.add(name)
        elif name == "u" and val != "none":
            out.add("u")
        elif name in ("vertAlign", "highlight"):
            out.add(f"{name}={val}")
    return frozenset(out)


def _styled(path: Path, para_id: str, accept: bool) -> list[tuple[str, frozenset]]:
    """The paragraph's visible text as (text, properties) pieces after accept-all / reject-all."""
    pieces: list[tuple[str, frozenset]] = []
    for run in _paragraph(path, para_id).iter(f"{W}r"):
        ancestors = {etree.QName(a).localname for a in run.iterancestors()}
        if ancestors & ({"del", "moveFrom"} if accept else {"ins", "moveTo"}):
            continue
        rpr = run.find(f"{W}rPr")
        if not accept and rpr is not None and rpr.find(f"{W}rPrChange/{W}rPr") is not None:
            rpr = rpr.find(f"{W}rPrChange/{W}rPr")
        text = "".join(t.text or "" for t in run.iter(f"{W}t", f"{W}delText"))
        if not text:
            continue
        props = _props(rpr)
        if pieces and pieces[-1][1] == props:
            pieces[-1] = (pieces[-1][0] + text, props)
        else:
            pieces.append((text, props))
    return pieces


def _props_of(pieces, text: str) -> frozenset:
    joined = "".join(t for t, _ in pieces)
    start = joined.index(text)
    found, pos = set(), 0
    for piece, props in pieces:
        if pos < start + len(text) and start < pos + len(piece):
            found.add(props)
        pos += len(piece)
    assert len(found) == 1, f"{text!r} has mixed formatting: {found}"
    return found.pop()


def _rpr_changes(path: Path) -> list:
    return list(etree.fromstring(_part(path).encode("utf-8")).iter(f"{W}rPrChange"))


# --------------------------------------------------------------------------- #
# format_text: each property
# --------------------------------------------------------------------------- #

class TestProperties:
    @pytest.mark.parametrize("prop, value, expected", [
        ("bold", True, "b"),
        ("italic", True, "i"),
        ("underline", True, "u"),
        ("superscript", True, "vertAlign=superscript"),
        ("subscript", True, "vertAlign=subscript"),
        ("highlight", "yellow", "highlight=yellow"),
        ("highlight", "green", "highlight=green"),
    ])
    def test_set_tracked(self, doc, state, tmp_path, prop, value, expected):
        result = tools.format_text(doc, TWO_SENTENCES, "patients", state_dir=state, **{prop: value})
        assert result["occurrences"] == 1 and result["properties"] == {prop: value}
        out = _save(doc, tmp_path)
        assert _props_of(_styled(out, TWO_SENTENCES, True), "patients") == {expected}
        assert _props_of(_styled(out, TWO_SENTENCES, True), "We enrolled ") == frozenset()
        assert _styled(out, TWO_SENTENCES, False) == [("We enrolled patients. They were randomised.", frozenset())]
        change = _rpr_changes(out)[0]
        assert change.get(f"{W}author") == "Stet" and change.get(f"{W}date")
        assert etree.QName(change.getparent()[-1]).localname == "rPrChange"

    @pytest.mark.parametrize("prop, value, before", [
        ("bold", False, "b"),
        ("italic", False, "i"),
        ("underline", False, "u"),
        ("superscript", False, "vertAlign=superscript"),
        ("subscript", False, "vertAlign=subscript"),
        ("highlight", "none", "highlight=yellow"),
    ])
    def test_remove_tracked(self, tmp_path, state, prop, value, before):
        rpr = {
            "b": "<w:b/>", "i": "<w:i/>", "u": '<w:u w:val="single"/>',
            "vertAlign=superscript": '<w:vertAlign w:val="superscript"/>',
            "vertAlign=subscript": '<w:vertAlign w:val="subscript"/>',
            "highlight=yellow": '<w:highlight w:val="yellow"/>',
        }[before]
        model = parse_docx(_copy(tmp_path, (
            '<w:r><w:t xml:space="preserve">Final paragraph.</w:t></w:r>',
            f'<w:r><w:rPr>{rpr}</w:rPr><w:t xml:space="preserve">Final paragraph.</w:t></w:r>',
        )))
        tools.format_text(model, LAST, "Final", state_dir=state, **{prop: value})
        out = _save(model, tmp_path, "removed.docx")
        assert _styled(out, LAST, True) == [("Final", frozenset()), (" paragraph.", {before})]
        assert _styled(out, LAST, False) == [("Final paragraph.", {before})]

    def test_superscript_replaces_subscript(self, doc, state, tmp_path):
        tools.format_text(doc, TWO_SENTENCES, "patients", subscript=True, state_dir=state)
        tools.format_text(doc, TWO_SENTENCES, "patients", superscript=True, state_dir=state)
        out = _save(doc, tmp_path)
        assert _props_of(_styled(out, TWO_SENTENCES, True), "patients") == {"vertAlign=superscript"}
        assert _styled(out, TWO_SENTENCES, False) == [("We enrolled patients. They were randomised.", frozenset())]

    def test_several_properties_one_change(self, doc, state, tmp_path):
        tools.format_text(doc, TWO_SENTENCES, "patients", bold=True, italic=True, highlight="cyan", state_dir=state)
        out = _save(doc, tmp_path)
        assert _props_of(_styled(out, TWO_SENTENCES, True), "patients") == {"b", "i", "highlight=cyan"}
        assert len(_rpr_changes(out)) == 1

    def test_read_paragraph_reports_highlight(self, doc, state):
        assert tools.read_paragraph(doc, TWO_SENTENCES)["formatting_summary"]["highlight"] is False
        tools.format_text(doc, TWO_SENTENCES, "patients", highlight="yellow", state_dir=state)
        assert tools.read_paragraph(doc, TWO_SENTENCES)["formatting_summary"]["highlight"] is True


# --------------------------------------------------------------------------- #
# format_text: where the text is
# --------------------------------------------------------------------------- #

class TestRanges:
    def test_across_runs_with_existing_formatting(self, doc, state, tmp_path):
        tools.format_text(doc, BODY, "is common. Many", italic=True, state_dir=state)
        out = _save(doc, tmp_path)
        accepted = _styled(out, BODY, True)
        assert _props_of(accepted, "is ") == {"i"}
        assert _props_of(accepted, "common") == {"b", "i"}
        assert _props_of(accepted, ". Many") == {"i"}
        assert _props_of(accepted, " patients") == frozenset()
        assert _styled(out, BODY, False) == _styled(require_synthetic_file(STRUCTURE_DOCX), BODY, False)
        assert doc.get_paragraph(BODY).plain_text.startswith("Hypertension is common. Many patients [CITATION_1]")

    def test_inside_existing_insertion(self, doc, state, tmp_path):
        tools.format_text(doc, TRACKED, "tracked change", bold=True, state_dir=state)
        out = _save(doc, tmp_path)
        p = _paragraph(out, TRACKED)
        ins = p.find(f"{W}ins")
        assert ins.get(f"{W}author") == "Reviewer"
        assert ins.find(f"{W}r/{W}rPr/{W}rPrChange") is not None
        assert _props_of(_styled(out, TRACKED, True), "tracked change") == {"b"}
        assert _styled(out, TRACKED, False) == [("Existing change here.", frozenset())]

    def test_inside_hyperlink(self, tmp_path, state):
        model = parse_docx(_copy(tmp_path, (
            '<w:r><w:t xml:space="preserve">Final paragraph.</w:t></w:r>',
            '<w:hyperlink w:anchor="top"><w:r><w:t xml:space="preserve">Final paragraph.</w:t></w:r></w:hyperlink>',
        )))
        tools.format_text(model, LAST, "paragraph", italic=True, state_dir=state)
        out = _save(model, tmp_path, "link.docx")
        link = _paragraph(out, LAST).find(f"{W}hyperlink")
        assert link is not None and len(link.findall(f"{W}r")) == 3
        assert _styled(out, LAST, True) == [("Final ", frozenset()), ("paragraph", {"i"}), (".", frozenset())]
        assert _styled(out, LAST, False) == [("Final paragraph.", frozenset())]

    def test_deleted_text_skipped(self, tmp_path, state):
        model = parse_docx(_copy(tmp_path, (
            '<w:r><w:t xml:space="preserve">Final paragraph.</w:t></w:r>',
            '<w:r><w:t xml:space="preserve">Final </w:t></w:r><w:del w:id="9" w:author="Reviewer" '
            'w:date="2026-01-01T00:00:00Z"><w:r><w:delText>old </w:delText></w:r></w:del>'
            '<w:r><w:t xml:space="preserve">paragraph.</w:t></w:r>',
        )))
        tools.format_text(model, LAST, "Final paragraph", bold=True, state_dir=state)
        out = _save(model, tmp_path, "del.docx")
        deleted = _paragraph(out, LAST).find(f"{W}del/{W}r")
        assert deleted.find(f"{W}rPr") is None
        assert _styled(out, LAST, True) == [("Final paragraph", {"b"}), (".", frozenset())]
        assert _styled(out, LAST, False) == [("Final old paragraph.", frozenset())]

    def test_all_occurrences(self, doc, state, tmp_path):
        with pytest.raises(ToolError) as exc:
            tools.format_text(doc, TWO_SENTENCES, "ed", italic=True, state_dir=state)
        assert exc.value.code == "invalid_argument" and "2 times" in exc.value.message
        result = tools.format_text(doc, TWO_SENTENCES, "ed", italic=True, all_occurrences=True, state_dir=state)
        assert result["occurrences"] == 2
        out = _save(doc, tmp_path)
        italic = [t for t, props in _styled(out, TWO_SENTENCES, True) if props == {"i"}]
        assert italic == ["ed", "ed"]
        assert len(_rpr_changes(out)) == 2


# --------------------------------------------------------------------------- #
# format_text: existing changes, untracked, refusals
# --------------------------------------------------------------------------- #

class TestRevisions:
    def test_set_then_unset_leaves_no_change(self, doc, state, tmp_path):
        tools.format_text(doc, TWO_SENTENCES, "patients", bold=True, state_dir=state)
        tools.format_text(doc, TWO_SENTENCES, "patients", bold=False, state_dir=state)
        out = _save(doc, tmp_path)
        assert _rpr_changes(out) == []
        assert _styled(out, TWO_SENTENCES, True) == [("We enrolled patients. They were randomised.", frozenset())]

    def test_existing_change_keeps_original(self, doc, state, tmp_path):
        tools.format_text(doc, BODY, "common", italic=True, state_dir=state)
        tools.format_text(doc, BODY, "common", bold=False, state_dir=state)
        out = _save(doc, tmp_path)
        changes = _rpr_changes(out)
        assert len(changes) == 1
        assert [etree.QName(el).localname for el in changes[0].find(f"{W}rPr")] == ["b"]
        assert _props_of(_styled(out, BODY, True), "common") == {"i"}
        assert _props_of(_styled(out, BODY, False), "common") == {"b"}

    def test_no_op_records_nothing(self, doc, state, tmp_path):
        tools.format_text(doc, BODY, "common", bold=True, state_dir=state)
        out = _save(doc, tmp_path)
        assert _rpr_changes(out) == []

    def test_untracked(self, doc, state, tmp_path):
        result = tools.format_text(doc, TWO_SENTENCES, "patients", bold=True, track_changes=False, state_dir=state)
        assert result["track_changes"] is False
        out = _save(doc, tmp_path)
        assert _rpr_changes(out) == []
        assert _props_of(_styled(out, TWO_SENTENCES, False), "patients") == {"b"}

    def test_revision_ids_unique(self, doc, state, tmp_path):
        tools.format_text(doc, TRACKED, "Existing tracked", bold=True, state_dir=state)
        tools.edit_paragraph(doc, LAST, "Final short paragraph.")
        tools.format_text(doc, BODY, "Hypertension", italic=True, state_dir=state)
        out = _save(doc, tmp_path)
        root = etree.fromstring(_part(out).encode("utf-8"))
        ids = [el.get(f"{W}id") for el in root.iter(f"{W}ins", f"{W}del", f"{W}rPrChange")]
        assert len(ids) == len(set(ids))
        assert "Final short paragraph." in "".join(t for t, _ in _styled(out, LAST, True))


class TestRefusals:
    @pytest.mark.parametrize("kwargs, code", [
        ({"text": "absent", "bold": True}, "not_found"),
        ({"text": "", "bold": True}, "invalid_argument"),
        ({"text": "Final"}, "invalid_argument"),
        ({"text": "Final", "superscript": True, "subscript": True}, "invalid_argument"),
        ({"text": "Final", "highlight": "pink"}, "invalid_argument"),
    ])
    def test_argument_errors(self, doc, state, kwargs, code):
        with pytest.raises(ToolError) as exc:
            tools.format_text(doc, LAST, state_dir=state, **kwargs)
        assert exc.value.code == code

    def test_unknown_paragraph(self, doc, state):
        with pytest.raises(ToolError) as exc:
            tools.format_text(doc, "7FFFFFFF", "x", bold=True, state_dir=state)
        assert exc.value.code == "not_found"

    @pytest.mark.parametrize("text", ["[CITATION_1]", "patients [CITATION_1] remain"])
    def test_citation_refused(self, doc, state, text):
        with pytest.raises(ToolError) as exc:
            tools.format_text(doc, BODY, text, bold=True, state_dir=state)
        assert exc.value.code == "invalid_argument"
        assert not state.exists() or not list(state.rglob("*.docx"))

    def test_field_refused_in_transform(self, doc, state):
        from src.document_model.structure import StructureError, format_text_xml

        class FakeDoc:
            track = True

            def paragraph(self, para_id, **kwargs):
                from lxml import etree as et
                xml = (
                    f'<w:p xmlns:w="{W[1:-1]}"><w:r><w:fldChar w:fldCharType="begin"/></w:r>'
                    '<w:r><w:t>[1]</w:t></w:r><w:r><w:fldChar w:fldCharType="end"/></w:r></w:p>'
                )
                return et.fromstring(xml)

        with pytest.raises(StructureError) as exc:
            format_text_xml(FakeDoc(), BODY, [(0, 3)], {"bold": True})
        assert exc.value.code == "invalid_argument"

    def test_table_cell_formatted(self, tmp_path, state):
        """Stage 3 M4: format_text works in table cells (refused before M4)."""
        table = (
            '<w:tbl><w:tblPr/><w:tblGrid><w:gridCol w:w="2000"/></w:tblGrid><w:tr><w:tc><w:tcPr/>'
            '<w:p w14:paraId="20000001" w14:textId="77000000"><w:r><w:t>Cell text</w:t></w:r></w:p>'
            '</w:tc></w:tr></w:tbl><w:sectPr>'
        )
        model = parse_docx(_copy(tmp_path, ("<w:sectPr>", table)))
        tools.format_text(model, "20000001", "Cell", bold=True, state_dir=state)
        assert model.get_paragraph("20000001").runs[0].formatting.bold
        assert model.get_paragraph("20000001").plain_text == "Cell text"

    def test_pending_mark_revision_refused(self, doc, state):
        tools.split_paragraph(doc, TWO_SENTENCES, "They were", state_dir=state)
        with pytest.raises(ToolError) as exc:
            tools.format_text(doc, TWO_SENTENCES, "patients", bold=True, state_dir=state)
        assert exc.value.code == "unsupported"


# --------------------------------------------------------------------------- #
# Comment markup
# --------------------------------------------------------------------------- #

def _seg(text, bold=False, italic=False, highlight=None):
    return {"text": text, "bold": bold, "italic": italic, "highlight": highlight}


class TestCommentMarkup:
    @pytest.mark.parametrize("text, plain, segments", [
        ("plain reply", "plain reply", None),
        ("**bold** rest", "bold rest", [_seg("bold", bold=True), _seg(" rest")]),
        ("an *italic* word", "an italic word", [_seg("an "), _seg("italic", italic=True), _seg(" word")]),
        ("==note==", "note", [_seg("note", highlight="yellow")]),
        ("**==MW response:==** Done.", "MW response: Done.",
         [_seg("MW response:", bold=True, highlight="yellow"), _seg(" Done.")]),
        ("*a **b** c*", "a b c",
         [_seg("a ", italic=True), _seg("b", bold=True, italic=True), _seg(" c", italic=True)]),
        ("***both***", "both", [_seg("both", bold=True, italic=True)]),
    ])
    def test_parse(self, text, plain, segments):
        assert parse_comment_markup(text) == (plain, segments)

    @pytest.mark.parametrize("text, plain", [
        ("**unclosed", "**unclosed"),
        ("2*3*4", "2*3*4"),
        ("p<0.05* only", "p<0.05* only"),
        ("a ** b ** c", "a ** b ** c"),
        (r"\*not italic\*", "*not italic*"),
        (r"\=\=not highlighted\=\=", "==not highlighted=="),
        ("x == y", "x == y"),
    ])
    def test_literal(self, text, plain):
        assert parse_comment_markup(text) == (plain, None)

    def test_reply_saved_with_runs(self, doc, tmp_path):
        thread_id = tools.list_comments(doc, "all")["threads"][0]["thread_id"]
        result = tools.add_comment_reply(doc, thread_id, "**==MW response:==** Expanded *as asked*.")
        assert result["text"] == "MW response: Expanded as asked."
        out = _save(doc, tmp_path)
        root = etree.fromstring(_part(out, "word/comments.xml").encode("utf-8"))
        comment = next(c for c in root.iter(f"{W}comment") if c.get(f"{W}id") == result["comment_id"])
        runs = [
            ("".join(t.text for t in r.iter(f"{W}t")), _props(r.find(f"{W}rPr")))
            for r in comment.iter(f"{W}r") if r.find(f"{W}t") is not None
        ]
        assert runs == [
            ("MW response:", {"b", "highlight=yellow"}), (" Expanded ", frozenset()),
            ("as asked", {"i"}), (".", frozenset()),
        ]
        reparsed = parse_docx(out)
        assert reparsed.comments.get_comment(result["comment_id"]).text == "MW response: Expanded as asked."

    def test_new_comment_saved_with_runs(self, doc, tmp_path):
        result = tools.add_comment(doc, LAST, 0, 5, "Please check ==this==.")
        assert result["text"] == "Please check this."
        out = _save(doc, tmp_path)
        assert '<w:rPr><w:highlight w:val="yellow"/></w:rPr><w:t>this</w:t>' in _part(out, "word/comments.xml")
        assert parse_docx(out).comments.get_comment(result["comment_id"]).text == "Please check this."

    def test_plain_comment_unchanged(self, doc, tmp_path):
        result = tools.add_comment(doc, LAST, 0, 5, "Plain text.")
        assert doc.comments.get_comment(result["comment_id"]).text_segments is None
        out = _save(doc, tmp_path)
        assert "<w:r><w:t>Plain text.</w:t></w:r>" in _part(out, "word/comments.xml")

    def test_model_api_keeps_markers(self, doc):
        comment = doc.add_comment(LAST, 0, 5, "**not parsed**", "Legacy")
        assert comment.text == "**not parsed**" and comment.text_segments is None

    def test_to_dict_round_trip(self, doc):
        result = tools.add_comment(doc, LAST, 0, 5, "**Bold** note")
        comment = doc.comments.get_comment(result["comment_id"])
        restored = Comment.from_dict(comment.to_dict())
        assert restored.text_segments == comment.text_segments == [_seg("Bold", bold=True), _seg(" note")]
        assert Comment.from_dict({**comment.to_dict(), "text_segments": None}).text_segments is None

    def test_formatting_survives_structure_change(self, doc, state, tmp_path):
        result = tools.add_comment(doc, LAST, 0, 5, "**Bold** note")
        tools.split_paragraph(doc, TWO_SENTENCES, "They were", state_dir=state)
        out = _save(doc, tmp_path)
        assert "<w:rPr><w:b/></w:rPr><w:t>Bold</w:t>" in _part(out, "word/comments.xml")
        assert doc.comments.get_comment(result["comment_id"]).text == "Bold note"


# --------------------------------------------------------------------------- #
# Wiring
# --------------------------------------------------------------------------- #

class TestWiring:
    def test_registry_flags(self):
        spec = get_tool("format_text")
        assert spec.requires_model and spec.requires_state_dir and spec.mutating

    def test_listed_over_mcp(self):
        assert "format_text" in MCP_TOOL_NAMES and len(MCP_TOOL_NAMES) == 24

    def test_manifest_lists_tool(self):
        manifest = json.loads(Path("packaging/mcpb/manifest.json").read_text(encoding="utf-8"))
        assert "format_text" in [t["name"] for t in manifest["tools"]]

    def test_mcp_format_and_save(self, tmp_path):
        root = tmp_path / "ws"
        root.mkdir()
        shutil.copy(require_synthetic_file(STRUCTURE_DOCX), root / "doc.docx")

        async def run():
            async with Client(build_server(root)) as client:
                return [
                    await client.call_tool("open_document", {"path": "doc.docx"}),
                    await client.call_tool(
                        "format_text", {"para_id": TWO_SENTENCES, "text": "randomised", "italic": True}
                    ),
                    await client.call_tool("add_comment", {
                        "para_id": LAST, "start": 0, "end": 5, "text": "**Note:** italicised.",
                    }),
                    await client.call_tool("export_document", {"path": "doc_out.docx"}),
                ]

        results = anyio.run(run)
        assert not any(r.is_error for r in results), [r.content[0].text for r in results]
        out = root / "doc_out.docx"
        assert _props_of(_styled(out, TWO_SENTENCES, True), "randomised") == {"i"}
        assert _styled(out, TWO_SENTENCES, False) == [("We enrolled patients. They were randomised.", frozenset())]
        assert "<w:rPr><w:b/></w:rPr><w:t>Note:</w:t>" in _part(out, "word/comments.xml")
