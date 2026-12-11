"""Hardening H18: comment durableIds and paragraph textIds in Word's range; repair on save."""

import re
import zipfile
from pathlib import Path

import pytest

from src.agent import tools
from src.document_model import parse_docx
from src.document_model.plain_text_edits import apply_revision_from_plain_text
from src.document_model.utils import (
    generate_durable_id,
    generate_text_id,
    is_valid_durable_id,
)
from tests.docx_structure import out_of_range_ids
from tests.test_support import TEST_DOCX, require_synthetic_file
from tests.test_tabs_breaks import _save

BAD, BAD2 = "8708EA53", "FFFFFFFF"


def _part(docx: Path, name: str) -> str:
    return zipfile.ZipFile(docx).read(name).decode("utf-8")


def _ids(docx: Path) -> dict:
    """paraId → durableId (commentsIds.xml) and durableId → dateUtc (commentsExtensible.xml)."""
    ids = dict(re.findall(r'w16cid:paraId="([^"]+)"\s+w16cid:durableId="([^"]+)"', _part(docx, "word/commentsIds.xml")))
    dates = dict(re.findall(r'w16cex:durableId="\{?([^"}]+)\}?"\s+w16cex:dateUtc="([^"]*)"',
                            _part(docx, "word/commentsExtensible.xml")))
    return {"ids": ids, "dates": dates}


def _with_durable_ids(tmp_path: Path, replacements: dict, braces: bool = False, author: str = "Stet") -> Path:
    """TEST_DOCX with some durableIds replaced (in both parts), their comments by ``author``.

    With author "Stet", as Stet wrote them before H18.
    """
    src = require_synthetic_file(TEST_DOCX)
    out = tmp_path / "bad_ids.docx"
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zout:
        para_of = {v: k for k, v in re.findall(r'w16cid:paraId="([^"]+)"\s+w16cid:durableId="([^"]+)"',
                                                zin.read("word/commentsIds.xml").decode("utf-8"))}
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "word/comments.xml":
                xml = data.decode("utf-8")
                for old in replacements:
                    block = re.search(r'<w:comment\b[^>]*>(?:(?!</w:comment>).)*w14:paraId="' + para_of[old] + '"', xml, re.S)
                    head = re.match(r"<w:comment\b[^>]*>", block.group(0)).group(0)
                    xml = xml.replace(head, re.sub(r'w:author="[^"]*"', f'w:author="{author}"', head), 1)
                data = xml.encode("utf-8")
            if item.filename in ("word/commentsIds.xml", "word/commentsExtensible.xml"):
                xml = data.decode("utf-8")
                for old, new in replacements.items():
                    form = "{" + new + "}" if braces and "Extensible" in item.filename else new
                    xml = xml.replace(f'durableId="{old}"', f'durableId="{form}"')
                data = xml.encode("utf-8")
            zout.writestr(item, data)
    return out


def _threads(model) -> list:
    return [
        (t["thread_id"], t["referenced_text"], [(c["author"], c["text"]) for c in t["comments"]])
        for t in tools.list_comments(model, "all")["threads"]
    ]


class TestGenerators:
    def test_durable_ids_in_range(self):
        taken = set()
        for _ in range(3000):
            value = generate_durable_id(taken)
            assert re.fullmatch(r"[0-9A-F]{8}", value)
            assert 0 < int(value, 16) < 0x7FFFFFFF and value not in taken
            taken.add(value)

    def test_text_ids_in_range(self):
        taken = set()
        for _ in range(3000):
            value = generate_text_id(taken)
            assert re.fullmatch(r"[0-9A-F]{8}", value)
            assert 0 < int(value, 16) < 0x80000000 and value not in taken
            taken.add(value)

    @pytest.mark.parametrize("generate", [generate_durable_id, generate_text_id])
    def test_unique_against_existing_ids_in_any_case(self, monkeypatch, generate):
        draws = iter([0x0ABCDEF0, 0x0ABCDEF0, 0x01234567])
        monkeypatch.setattr("src.document_model.utils.random.randint", lambda a, b: next(draws))
        assert generate({"0abcdef0"}) == "01234567"

    @pytest.mark.parametrize("generate", [generate_durable_id, generate_text_id])
    def test_gives_up_when_every_draw_is_taken(self, monkeypatch, generate):
        monkeypatch.setattr("src.document_model.utils.random.randint", lambda a, b: 5)
        with pytest.raises(RuntimeError):
            generate({"00000005"}, max_attempts=3)

    @pytest.mark.parametrize("value,valid", [
        ("00000001", True), ("7FFFFFFE", True), ("0708EA53", True), ("{0708EA53}", True), ("0708ea53", True),
        ("00000000", False), ("7FFFFFFF", False), ("8708EA53", False), ("FFFFFFFF", False), ("zz", False),
        ("{8708EA53}", False),
    ])
    def test_is_valid_durable_id(self, value, valid):
        assert is_valid_durable_id(value) is valid


class TestNewIds:
    def test_new_comments_and_replies_in_range(self, tmp_path):
        model = parse_docx(require_synthetic_file(TEST_DOCX))
        para = next(p for p in model.body.iter_paragraphs() if len(p.plain_text) > 20)
        thread_ids = [
            tools.add_comment(model, para.para_id, 0, 5, f"Comment {i}")["thread_id"] for i in range(16)
        ]
        for thread_id in thread_ids:
            tools.add_comment_reply(model, thread_id, "Reply")
        out = _save(model, tmp_path / "out.docx")
        assert out_of_range_ids(out, TEST_DOCX) == []
        new = [c for c in model.comments.comments.values() if c.author == "Stet"]
        assert len(new) == 32
        assert all(is_valid_durable_id(c.durable_id) and 0 < int(c.text_id, 16) < 0x80000000 for c in new)
        ids = _ids(out)
        assert all(ids["ids"][c.para_id] == c.durable_id and c.durable_id in ids["dates"] for c in new)

    def test_structure_tool_paragraphs_in_range(self, tmp_path):
        model = parse_docx(require_synthetic_file(TEST_DOCX))
        para_ids = [p.para_id for p in model.body.iter_paragraphs() if len(p.plain_text.split()) > 4][:8]
        for i, para_id in enumerate(para_ids):
            text = model.get_paragraph(para_id).plain_text
            tools.split_paragraph(model, para_id, text[text.index(" ", 10) + 1:], state_dir=tmp_path / "state")
            tools.insert_paragraph(model, f"New paragraph {i}.", after_para_id=para_id, state_dir=tmp_path / "state")
        assert out_of_range_ids(_save(model, tmp_path / "out.docx"), TEST_DOCX) == []

    def test_model_insert_and_split_paragraphs_in_range(self, tmp_path):
        model = parse_docx(require_synthetic_file(TEST_DOCX))
        paras = [p for p in model.body.iter_paragraphs() if len(p.plain_text.split()) > 4][:8]
        new_ids = []
        for para in paras:
            text = para.plain_text
            apply_revision_from_plain_text(model, [para.para_id], text + "\n\nAn added paragraph.", author="Stet")
            new_ids.append(model.split_paragraph(para.para_id, len(text) // 2, author="Stet"))
        new_paras = [model.get_paragraph(pid) for pid in new_ids if pid]
        assert new_paras and all(0 < int(p.text_id, 16) < 0x80000000 for p in new_paras)
        assert out_of_range_ids(_save(model, tmp_path / "out.docx"), TEST_DOCX) == []


class TestRepairOnSave:
    @pytest.mark.parametrize("braces", [False, True])
    def test_out_of_range_durable_ids_replaced(self, tmp_path, braces):
        src = _with_durable_ids(tmp_path, {"6B6DD635": BAD, "5894ADC5": BAD2}, braces=braces)
        before = _ids(src)
        model = parse_docx(src)
        threads = _threads(model)
        out = _save(model, tmp_path / "out.docx")

        after = _ids(out)
        assert out_of_range_ids(out) == []
        assert BAD not in str(after) and BAD2 not in str(after)
        for para_id, durable in before["ids"].items():
            new = after["ids"][para_id]
            if durable in (BAD, BAD2):
                assert new != durable and is_valid_durable_id(new)
            else:
                assert new == durable
            assert after["dates"][new] == before["dates"][durable]
        if braces:
            assert re.search(r'w16cex:durableId="\{[0-9A-F]{8}\}"', _part(out, "word/commentsExtensible.xml"))
        assert _threads(parse_docx(out)) == threads

    def test_comments_by_others_never_changed(self, tmp_path):
        src = _with_durable_ids(tmp_path, {"6B6DD635": BAD}, author="Dr. Reviewer")
        out = _save(parse_docx(src), tmp_path / "out.docx")
        assert _part(out, "word/commentsIds.xml") == _part(src, "word/commentsIds.xml")
        assert _part(out, "word/commentsExtensible.xml") == _part(src, "word/commentsExtensible.xml")

    def test_only_stet_comments_repaired(self, tmp_path):
        src = _with_durable_ids(tmp_path, {"6B6DD635": BAD})
        src2 = tmp_path / "mixed.docx"
        with zipfile.ZipFile(src) as zin, zipfile.ZipFile(src2, "w", zipfile.ZIP_DEFLATED) as zout:
            for item in zin.infolist():
                data = zin.read(item.filename)
                if item.filename in ("word/commentsIds.xml", "word/commentsExtensible.xml"):
                    data = data.replace(b'durableId="5894ADC5"', f'durableId="{BAD2}"'.encode())
                zout.writestr(item, data)
        after = _ids(_save(parse_docx(src2), tmp_path / "out.docx"))
        assert BAD not in after["ids"].values() and BAD2 in after["ids"].values()
        assert set(after["ids"].values()) == set(after["dates"])

    def test_ranges_kept(self, tmp_path):
        src = _with_durable_ids(tmp_path, {"6B6DD635": BAD})
        out = _save(parse_docx(src), tmp_path / "out.docx")
        marks = lambda p: re.findall(r"<w:comment(?:RangeStart|RangeEnd|Reference) [^>]*>", _part(p, "word/document.xml"))  # noqa: E731
        assert marks(out) == marks(src)

    def test_in_range_ids_unchanged(self, tmp_path):
        src = require_synthetic_file(TEST_DOCX)
        out = _save(parse_docx(src), tmp_path / "out.docx")
        assert _part(out, "word/commentsIds.xml") == _part(src, "word/commentsIds.xml")
        assert _part(out, "word/commentsExtensible.xml") == _part(src, "word/commentsExtensible.xml")

    def test_repair_with_edits_and_new_comments(self, tmp_path):
        model = parse_docx(_with_durable_ids(tmp_path, {"6B6DD635": BAD}))
        para = next(p for p in model.body.iter_paragraphs() if len(p.plain_text) > 20)
        tools.edit_paragraph(model, para.para_id, para.plain_text + " Added.")
        root = tools.add_comment(model, para.para_id, 0, 5, "New")["thread_id"]
        tools.add_comment_reply(model, root, "Reply")
        out = _save(model, tmp_path / "out.docx")
        after = _ids(out)
        assert out_of_range_ids(out, TEST_DOCX) == []
        assert set(after["ids"].values()) == set(after["dates"])
        assert len(_threads(parse_docx(out))) == len(_threads(model))

    def test_removed_comment_with_bad_id(self, tmp_path):
        model = parse_docx(_with_durable_ids(tmp_path, {"6B6DD635": BAD}))
        bad = next(c for c in model.comments.comments.values() if c.durable_id == BAD)
        tools.remove_comment(model, bad.comment_id)
        out = _save(model, tmp_path / "out.docx")
        assert out_of_range_ids(out) == []
        assert set(_ids(out)["ids"].values()) == set(_ids(out)["dates"])

    def test_structure_tools_repair_the_base_copy(self, tmp_path):
        model = parse_docx(_with_durable_ids(tmp_path, {"6B6DD635": BAD}))
        para = next(p for p in model.body.iter_paragraphs() if len(p.plain_text.split()) > 4)
        text = para.plain_text
        tools.split_paragraph(model, para.para_id, text[text.index(" ", 10) + 1:], state_dir=tmp_path / "state")
        assert all(is_valid_durable_id(c.durable_id) for c in model.comments.comments.values() if c.durable_id)
