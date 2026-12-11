"""Stage 3 M3: workspace preview copy, comment formatting, LibreOffice page view."""

import io
import json
import re
import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest
from lxml import etree

from src.agent import tools
from src.document_model import DocumentSerializer, parse_docx
from src.routes.workspace import _comment_segments
from src.workspace import page_view, preview
from src.workspace import state as ws_state
from tests.test_support import TEST_DOCX

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
W14 = "http://schemas.microsoft.com/office/word/2010/wordml"
NS = {"w": W}

RESULTS = "0ACFE22E"
METHODS = "4685B513"
AFFILIATIONS = "4F89E693"
AUTHORS = "0D599636"


@pytest.fixture(autouse=True)
def clear_workspaces():
    ws_state._workspaces.clear()
    yield
    ws_state._workspaces.clear()


@pytest.fixture
def sampler_model(tmp_path):
    """test.docx after tracked edits, formatting changes, a move and formatted replies."""
    src = tmp_path / "src.docx"
    shutil.copyfile(TEST_DOCX, src)
    model = parse_docx(src)
    state = tmp_path / "state"
    text = model.get_paragraph(RESULTS).plain_text
    tools.edit_paragraph(model, RESULTS, text.replace("including age, sex,", "including sex,"))
    tools.format_text(model, METHODS, "Methods:", highlight="yellow", state_dir=state)
    tools.move_paragraph(model, AFFILIATIONS, before_para_id=AUTHORS, state_dir=state)
    thread = tools.list_comments(model, "all")["threads"][0]
    tools.add_comment_reply(model, thread["thread_id"], "**==MW response:==** Done, see the *tracked* change.")
    return model


def _document_xml(data: bytes) -> etree._Element:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return etree.fromstring(z.read("word/document.xml"))


def _bookmarks(root) -> list[str]:
    return root.xpath("//w:bookmarkStart/@w:name", namespaces=NS)


# --------------------------------------------------------------------------- #
# Preview copy
# --------------------------------------------------------------------------- #

class TestPreviewCopy:
    def test_moves_become_deletion_plus_insertion(self, sampler_model):
        data, _ = preview.build_preview(sampler_model)
        root = _document_xml(data)
        assert not root.xpath("//w:moveFrom | //w:moveTo", namespaces=NS)
        assert not root.xpath(
            "//w:moveFromRangeStart | //w:moveFromRangeEnd | //w:moveToRangeStart | //w:moveToRangeEnd",
            namespaces=NS,
        )
        deleted = "".join(root.xpath("//w:del//w:delText/text() | //w:del//w:t/text()", namespaces=NS))
        inserted = "".join(root.xpath("//w:ins//w:t/text()", namespaces=NS))
        assert "Affiliations" in deleted and "Affiliations" in inserted

    def test_one_marker_per_paragraph(self, sampler_model):
        data, _ = preview.build_preview(sampler_model)
        root = _document_xml(data)
        para_ids = root.xpath("//w:p/@w14:paraId", namespaces={"w": W, "w14": W14})
        names = [n for n in _bookmarks(root) if n.startswith(preview.PARA_PREFIX)]
        assert sorted(names) == sorted(preview.PARA_PREFIX + p for p in para_ids)
        # Table cells included.
        cell_ids = root.xpath("//w:tc//w:p/@w14:paraId", namespaces={"w": W, "w14": W14})
        assert cell_ids and all(preview.PARA_PREFIX + c in names for c in cell_ids)

    def test_comment_markers_for_every_anchored_thread(self, sampler_model):
        data, _ = preview.build_preview(sampler_model)
        names = set(_bookmarks(_document_xml(data)))
        anchored = [t for t in sampler_model.comments.threads.values() if t.root.anchor]
        assert anchored
        for thread in anchored:
            assert f"{preview.COMMENT_PREFIX}{thread.thread_id}_s" in names
            assert f"{preview.COMMENT_PREFIX}{thread.thread_id}_e" in names

    def test_change_list_matches_markers(self, sampler_model):
        data, changes = preview.build_preview(sampler_model)
        names = _bookmarks(_document_xml(data))
        starts = [n for n in names if n.startswith(preview.CHANGE_PREFIX) and n.endswith("_s")]
        ends = [n for n in names if n.startswith(preview.CHANGE_PREFIX) and n.endswith("_e")]
        assert len(starts) == len(ends) == len(changes) > 0
        authors = preview.change_authors(changes)
        for change in changes:
            stem = f"{preview.CHANGE_PREFIX}{change['index']}_{change['kind'][0]}_{authors.index(change['author'])}"
            assert stem + "_s" in starts and stem + "_e" in ends
        assert {c["kind"] for c in changes} == {"inserted", "deleted", "formatted"}
        assert authors == ["Stet"]

    def test_change_markers_sit_next_to_the_change(self, sampler_model):
        data, changes = preview.build_preview(sampler_model)
        root = _document_xml(data)
        for change in changes:
            start = root.xpath(
                f"//w:bookmarkStart[starts-with(@w:name, '{preview.CHANGE_PREFIX}{change['index']}_')]"
                "[substring(@w:name, string-length(@w:name)) = 's']",
                namespaces=NS,
            )[0]
            # The zero-length marker is a start/end pair, then the marked element.
            marked = start.getnext().getnext()
            expected = {"inserted": "ins", "deleted": "del", "formatted": "r"}[change["kind"]]
            assert etree.QName(marked).localname == expected

    def test_copy_is_a_valid_docx(self, sampler_model, tmp_path):
        data, _ = preview.build_preview(sampler_model)
        path = tmp_path / "preview.docx"
        path.write_bytes(data)
        reparsed = parse_docx(path)
        assert reparsed.paragraph_count >= sampler_model.paragraph_count - 1

    def test_model_unchanged(self, sampler_model):
        def state(model):
            return (
                model.is_dirty,
                model.paragraph_count,
                model.revision_count,
                [(c.comment_id, c.text) for c in model.comments.comments.values()],
                [p.raw_text for p in model.body.iter_paragraphs()],
            )

        before = state(sampler_model)
        preview.build_preview(sampler_model)
        assert state(sampler_model) == before

    def test_marker_is_start_then_end(self, sampler_model):
        data, _ = preview.build_preview(sampler_model)
        root = _document_xml(data)
        for start in root.iter(f"{{{W}}}bookmarkStart"):
            if start.get(f"{{{W}}}name", "").startswith("_stet_"):
                end = start.getnext()
                assert etree.QName(end).localname == "bookmarkEnd"
                assert end.get(f"{{{W}}}id") == start.get(f"{{{W}}}id")

    def test_failing_rewrite_still_returns_a_copy(self, sampler_model, monkeypatch):
        def boom(*_a, **_k):
            raise ValueError("rewrite failed")

        monkeypatch.setattr(preview, "rewrite_for_preview", boom)
        data, changes = preview.build_preview(sampler_model)
        assert changes == []
        root = _document_xml(data)
        assert root.xpath("//w:moveFrom", namespaces=NS)  # untouched serialized copy
        assert not [n for n in _bookmarks(root) if n.startswith("_stet_")]

    def test_bookmark_ids_do_not_clash(self, sampler_model):
        data, _ = preview.build_preview(sampler_model)
        ids = _document_xml(data).xpath("//w:bookmarkStart/@w:id", namespaces=NS)
        assert len(ids) == len(set(ids))

    def test_serialize_to_bytes_leaves_no_temp_file(self, sampler_model, tmp_path, monkeypatch):
        monkeypatch.setattr(preview.tempfile, "tempdir", str(tmp_path))
        data = preview.serialize_to_bytes(sampler_model)
        assert data[:2] == b"PK"
        assert not list(tmp_path.glob("stet-preview-*"))


# --------------------------------------------------------------------------- #
# Routes
# --------------------------------------------------------------------------- #

@pytest.fixture
def workspace_dir(tmp_path):
    folder = tmp_path / "ws"
    folder.mkdir()
    shutil.copyfile(TEST_DOCX, folder / "doc.docx")
    return folder


def _open(client, folder, with_doc=True):
    ws_id = client.post("/api/workspace/open", json={"path": str(folder)}).json()["workspace_id"]
    if with_doc:
        assert client.post(f"/api/workspace/{ws_id}/document/open", json={"path": "doc.docx"}).status_code == 200
    return ws_id


def _folder_state(folder: Path) -> dict:
    return {
        str(p.relative_to(folder)): p.stat().st_mtime_ns
        for p in folder.rglob("*")
        if p.is_file() and ".stet" not in p.parts
    }


class TestPreviewRoute:
    def test_returns_docx_and_authors(self, client, workspace_dir):
        ws_id = _open(client, workspace_dir)
        before = _folder_state(workspace_dir)
        res = client.get(f"/api/workspace/{ws_id}/document/preview")
        assert res.status_code == 200
        assert res.headers["content-type"] == preview_media_type()
        assert isinstance(json.loads(res.headers["x-stet-change-authors"]), list)
        assert res.content[:2] == b"PK"
        assert _folder_state(workspace_dir) == before
        doc = client.get(f"/api/workspace/{ws_id}/document").json()
        assert doc["document"]["unsaved_changes"] is False

    def test_without_document(self, client, workspace_dir):
        ws_id = _open(client, workspace_dir, with_doc=False)
        assert client.get(f"/api/workspace/{ws_id}/document/preview").status_code == 400

    def test_workspace_page_loads_vendored_preview(self, client):
        html = client.get("/workspace").text
        assert "/static/vendor/docx-preview/docx-preview.min.js" in html
        assert "/static/vendor/docx-preview/jszip.min.js" in html
        assert "https://" not in html.split("docx-preview")[0].rsplit("<script", 1)[-1]
        assert client.get("/static/vendor/docx-preview/docx-preview.min.js").status_code == 200
        assert client.get("/static/vendor/docx-preview/LICENSE-docx-preview").status_code == 200


def preview_media_type() -> str:
    return "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


# --------------------------------------------------------------------------- #
# Comment formatting in the comment list
# --------------------------------------------------------------------------- #

class TestCommentSegments:
    def test_formatted_reply_read_back_from_file(self, sampler_model, tmp_path):
        path = tmp_path / "saved.docx"
        DocumentSerializer().serialize(sampler_model, path)
        reparsed = parse_docx(path)
        reply = next(c for c in reparsed.comments.comments.values() if c.text.startswith("MW response:"))
        assert reply.text_segments is None
        segments = _comment_segments(reply)
        assert segments[0] == {"text": "MW response:", "bold": True, "italic": False, "highlight": True}
        assert {"text": "tracked", "bold": False, "italic": True, "highlight": False} in segments
        assert "".join(s["text"] for s in segments) == reply.text

    def test_plain_comment_has_no_segments(self):
        model = parse_docx(TEST_DOCX)
        plain = [c for c in model.comments.comments.values() if c.display_segments is None]
        assert plain and all(_comment_segments(c) is None for c in plain)

    def test_stet_written_reply_uses_text_segments(self, sampler_model):
        reply = next(c for c in sampler_model.comments.comments.values() if c.text_segments)
        assert _comment_segments(reply)[0]["bold"] is True

    def test_stale_segments_ignored(self, sampler_model, tmp_path):
        path = tmp_path / "saved.docx"
        DocumentSerializer().serialize(sampler_model, path)
        reply = next(c for c in parse_docx(path).comments.comments.values() if c.display_segments)
        reply.text = "Something else"
        assert _comment_segments(reply) is None

    def test_file_comments_written_back_unchanged(self, sampler_model, tmp_path):
        first = tmp_path / "first.docx"
        DocumentSerializer().serialize(sampler_model, first)
        reparsed = parse_docx(first)
        assert any(c.display_segments for c in reparsed.comments.comments.values())
        second = tmp_path / "second.docx"
        DocumentSerializer().serialize(reparsed, second)

        def comments(path):
            with zipfile.ZipFile(path) as z:
                root = etree.fromstring(z.read("word/comments.xml"))
            return {
                c.get(f"{{{W}}}id"): etree.tostring(c, method="c14n")
                for c in root.findall(f"{{{W}}}comment")
            }

        assert comments(first) == comments(second)

    def test_document_route_returns_segments(self, client, workspace_dir, sampler_model):
        DocumentSerializer().serialize(sampler_model, workspace_dir / "doc.docx")
        ws_id = _open(client, workspace_dir)
        threads = client.get(f"/api/workspace/{ws_id}/document").json()["comments"]
        entries = [c for t in threads for c in t["comments"]]
        formatted = [c for c in entries if c["segments"]]
        assert formatted and formatted[0]["segments"][0]["bold"] is True
        assert any(c["segments"] is None for c in entries)

    def test_display_segments_round_trip_dict(self, sampler_model, tmp_path):
        from src.document_model.comments import Comment

        path = tmp_path / "saved.docx"
        DocumentSerializer().serialize(sampler_model, path)
        reply = next(c for c in parse_docx(path).comments.comments.values() if c.display_segments)
        assert Comment.from_dict(reply.to_dict()).display_segments == reply.display_segments


# --------------------------------------------------------------------------- #
# Page view
# --------------------------------------------------------------------------- #

@pytest.fixture
def pv_dir(tmp_path, monkeypatch):
    out = tmp_path / "stet-page-view"
    monkeypatch.setattr(page_view, "output_dir", lambda: out)
    return out


def _fake_run(pages: bool = True):
    def run(cmd, **kwargs):
        outdir = Path(cmd[cmd.index("--outdir") + 1])
        src = Path(cmd[-1])
        if pages:
            (outdir / f"{src.stem}.pdf").write_bytes(b"%PDF-1.7 fake")
        return subprocess.CompletedProcess(cmd, 0, b"", b"")

    return run


class TestFindSoffice:
    def test_found_in_candidates(self, tmp_path, monkeypatch):
        fake = tmp_path / "soffice"
        fake.write_text("")
        monkeypatch.setattr(page_view.shutil, "which", lambda _name: None)
        assert page_view.find_soffice((str(tmp_path / "missing"), str(fake))) == str(fake)

    def test_falls_back_to_path(self, tmp_path, monkeypatch):
        monkeypatch.setattr(page_view.shutil, "which", lambda name: f"/usr/bin/{name}")
        assert page_view.find_soffice((str(tmp_path / "missing"),)) == "/usr/bin/soffice"

    def test_not_installed(self, tmp_path, monkeypatch):
        monkeypatch.setattr(page_view.shutil, "which", lambda _name: None)
        assert page_view.find_soffice((str(tmp_path / "missing"),)) is None

    def test_soffice_path_looked_up_once(self, monkeypatch):
        calls = []
        monkeypatch.setattr(page_view, "_found", [])
        monkeypatch.setattr(page_view, "find_soffice", lambda: calls.append(1) or "/x/soffice")
        assert page_view.soffice_path() == "/x/soffice"
        assert page_view.soffice_path() == "/x/soffice"
        assert calls == [1]


class TestMakePdf:
    def test_success(self, pv_dir, monkeypatch):
        seen = {}

        def run(cmd, **kwargs):
            seen["cmd"], seen["kwargs"] = cmd, kwargs
            return _fake_run()(cmd, **kwargs)

        monkeypatch.setattr(page_view.subprocess, "run", run)
        pdf = page_view.make_pdf(b"PK fake docx", soffice="/x/soffice")
        assert pdf.parent == pv_dir and pdf.read_bytes().startswith(b"%PDF")
        assert re.fullmatch(r"page-view-[0-9a-f]{12}\.pdf", pdf.name)
        assert "--headless" in seen["cmd"]
        assert any(a.startswith("-env:UserInstallation=") and "stet-libreoffice-profile" in a for a in seen["cmd"])
        assert "ExportNotesInMargin" in " ".join(seen["cmd"])
        assert seen["kwargs"]["timeout"] == page_view.TIMEOUT_SECONDS

    def test_not_installed(self, pv_dir, monkeypatch):
        monkeypatch.setattr(page_view, "soffice_path", lambda: None)
        with pytest.raises(page_view.PageViewError) as e:
            page_view.make_pdf(b"x")
        assert e.value.status == 404 and "libreoffice.org" in e.value.message

    def test_busy(self, pv_dir):
        assert page_view._lock.acquire(blocking=False)
        try:
            with pytest.raises(page_view.PageViewError) as e:
                page_view.make_pdf(b"x", soffice="/x/soffice")
            assert e.value.status == 409
        finally:
            page_view._lock.release()

    def test_timeout(self, pv_dir, monkeypatch):
        def run(cmd, **kwargs):
            raise subprocess.TimeoutExpired(cmd, kwargs["timeout"])

        monkeypatch.setattr(page_view.subprocess, "run", run)
        with pytest.raises(page_view.PageViewError) as e:
            page_view.make_pdf(b"x", soffice="/x/soffice")
        assert e.value.status == 504
        assert page_view._lock.acquire(blocking=False)  # released after failure
        page_view._lock.release()

    def test_no_output(self, pv_dir, monkeypatch):
        monkeypatch.setattr(page_view.subprocess, "run", _fake_run(pages=False))
        with pytest.raises(page_view.PageViewError) as e:
            page_view.make_pdf(b"x", soffice="/x/soffice")
        assert e.value.status == 500

    def test_old_pdfs_pruned(self, pv_dir, monkeypatch):
        monkeypatch.setattr(page_view.subprocess, "run", _fake_run())
        made = [page_view.make_pdf(b"x", soffice="/x/soffice") for _ in range(page_view.KEEP_PDFS + 2)]
        assert len(list(pv_dir.glob("page-view-*.pdf"))) == page_view.KEEP_PDFS
        assert made[-1].exists()


class TestOpenInViewer:
    def test_refuses_files_outside_the_page_view_folder(self, pv_dir, tmp_path, monkeypatch):
        opened = []
        monkeypatch.setattr(page_view.subprocess, "Popen", lambda cmd: opened.append(cmd))
        other = tmp_path / "other.pdf"
        other.write_bytes(b"%PDF")
        assert page_view.open_in_default_viewer(other) is False
        assert opened == []

    def test_opens_page_view_pdf(self, pv_dir, monkeypatch):
        opened = []
        monkeypatch.setattr(page_view.subprocess, "Popen", lambda cmd: opened.append(cmd))
        monkeypatch.setattr(page_view.sys, "platform", "darwin")
        pv_dir.mkdir()
        pdf = pv_dir / "page-view-0123456789ab.pdf"
        pdf.write_bytes(b"%PDF")
        assert page_view.is_page_view_pdf(pdf)
        assert page_view.open_in_default_viewer(pdf) is True
        assert opened == [["open", str(pdf)]]

    def test_desktop_api_delegates(self, monkeypatch):
        import desktop_app

        seen = []
        monkeypatch.setattr(page_view, "open_in_default_viewer", lambda p: seen.append(p) or True)
        assert desktop_app.Api().open_page_view("/tmp/x.pdf") is True
        assert seen == ["/tmp/x.pdf"]


class TestPageViewRoutes:
    def test_available(self, client, monkeypatch):
        monkeypatch.setattr(page_view, "soffice_path", lambda: "/x/soffice")
        assert client.get("/api/workspace/page-view/available").json() == {"available": True}
        monkeypatch.setattr(page_view, "soffice_path", lambda: None)
        assert client.get("/api/workspace/page-view/available").json() == {"available": False}

    def test_make_and_fetch(self, client, workspace_dir, pv_dir, monkeypatch):
        monkeypatch.setattr(page_view, "soffice_path", lambda: "/x/soffice")
        monkeypatch.setattr(page_view.subprocess, "run", _fake_run())
        ws_id = _open(client, workspace_dir)
        before = _folder_state(workspace_dir)
        res = client.post(f"/api/workspace/{ws_id}/document/page-view")
        assert res.status_code == 200
        data = res.json()
        assert Path(data["path"]).parent == pv_dir
        pdf = client.get(data["url"])
        assert pdf.status_code == 200 and pdf.headers["content-type"] == "application/pdf"
        assert _folder_state(workspace_dir) == before
        doc = client.get(f"/api/workspace/{ws_id}/document").json()
        assert doc["document"]["unsaved_changes"] is False

    def test_errors_reported(self, client, workspace_dir, pv_dir, monkeypatch):
        monkeypatch.setattr(page_view, "soffice_path", lambda: None)
        ws_id = _open(client, workspace_dir)
        res = client.post(f"/api/workspace/{ws_id}/document/page-view")
        assert res.status_code == 404 and "LibreOffice" in res.json()["detail"]

    def test_fetch_rejects_other_names(self, client, pv_dir):
        pv_dir.mkdir()
        (pv_dir / "secret.pdf").write_bytes(b"%PDF")
        assert client.get("/api/workspace/page-view/secret.pdf").status_code == 404
        assert client.get("/api/workspace/page-view/page-view-0123456789ab.pdf").status_code == 404

    def test_without_document(self, client, workspace_dir):
        ws_id = _open(client, workspace_dir, with_doc=False)
        assert client.post(f"/api/workspace/{ws_id}/document/page-view").status_code == 400
