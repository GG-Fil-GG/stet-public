"""H8: tracked deletion of a citation, per-edit revision dates, visible snapshot restore."""

import re
import shutil
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import pytest

from src.agent import tools
from src.document_model import parse_docx
from src.document_model.serializer import DocumentSerializer
from src.document_model.serializer_field_codes import _deleted_field_xml
from src.workspace import open_workspace
from src.workspace import state as ws_state
from tests.docx_structure import structural_problems
from tests.test_support import CITATION_FIELD_DOCX, TEST_DOCX, require_synthetic_file
from tests.test_tabs_breaks import _para_xml, _save, _with_document_xml

PARA = "1A2B3C41"
ALICE_DEL = (
    '<w:del w:id="9101" w:author="Alice" w:date="2026-01-01T00:00:00Z">'
    '<w:r><w:delText xml:space="preserve">several </w:delText></w:r></w:del>'
)
FIELD = (
    '<w:r><w:fldChar w:fldCharType="begin"/></w:r>'
    '<w:r><w:instrText xml:space="preserve"> ADDIN EN.CITE </w:instrText></w:r>'
    '<w:r><w:fldChar w:fldCharType="separate"/></w:r>'
    '<w:r><w:t xml:space="preserve">[1]</w:t></w:r>'
    '<w:r><w:fldChar w:fldCharType="end"/></w:r>'
)


@pytest.fixture(autouse=True)
def clear_workspaces():
    ws_state._workspaces.clear()
    yield
    ws_state._workspaces.clear()


@pytest.fixture
def cited_docx(tmp_path):
    """citation_field.docx with Alice's deletion inside " and meta-analyses " (after two citations).

    "meta-" and "analyses " are separate runs, so a misplaced marker can fall
    between two runs of one Stet deletion (the 2026-11-22 re-pilot nesting).
    """
    def transform(xml: str) -> str:
        old = '<w:r><w:t xml:space="preserve"> and meta-analyses </w:t></w:r>'
        assert old in xml
        return xml.replace(old, (
            '<w:r><w:t xml:space="preserve"> and </w:t></w:r>' + ALICE_DEL +
            '<w:r><w:t xml:space="preserve">meta-</w:t></w:r>'
            '<w:r><w:t xml:space="preserve">analyses </w:t></w:r>'
        ), 1)
    return _with_document_xml(require_synthetic_file(CITATION_FIELD_DOCX), tmp_path / "cited.docx", transform)


def _edit_and_save(docx: Path, new_text: str, track: bool, out: Path) -> Path:
    model = parse_docx(docx)
    tools.edit_paragraph(model, PARA, new_text, track_changes=track)
    return _save(model, out)


def _drop_first_sentence_and_meta(text: str) -> str:
    text = text.replace("Earlier trials showed efficacy [CITATION_2]. ", "")
    return text.replace(" and meta-analyses [CITATION_4]", "")


class TestTrackedCitationDeletion:
    def test_deleted_citation_becomes_a_deleted_field(self, cited_docx, tmp_path):
        model = parse_docx(cited_docx)
        new_text = _drop_first_sentence_and_meta(model.get_paragraph(PARA).plain_text)
        out = _edit_and_save(cited_docx, new_text, True, tmp_path / "out.docx")
        para = _para_xml(out, PARA)

        assert structural_problems(zipfile.ZipFile(out).read("word/document.xml").decode()) == []
        assert para.count('fldCharType="begin"') == 3
        assert para.count("<w:delInstrText") == 2
        assert "[CITATION" not in para and "[CI<" not in para

    def test_existing_deletion_stays_a_sibling_in_place(self, cited_docx, tmp_path):
        model = parse_docx(cited_docx)
        new_text = _drop_first_sentence_and_meta(model.get_paragraph(PARA).plain_text)
        para = _para_xml(_edit_and_save(cited_docx, new_text, True, tmp_path / "out.docx"), PARA)

        alice = re.search(r'<w:del w:id="9101"[^>]*>.*?</w:del>', para, re.S)
        assert alice is not None
        before = re.sub(r"<[^>]+>", "", para[:alice.start()])
        assert before.endswith(" and ")

    def test_reject_restores_the_live_citation_and_accept_removes_it(self, cited_docx, tmp_path):
        model = parse_docx(cited_docx)
        new_text = _drop_first_sentence_and_meta(model.get_paragraph(PARA).plain_text)
        saved = _edit_and_save(cited_docx, new_text, True, tmp_path / "out.docx")

        rejected = parse_docx(saved)
        tools.resolve_tracked_changes(rejected, "reject", para_ids=["*"])
        rejected_para = _para_xml(_save(rejected, tmp_path / "rejected.docx"), PARA)
        assert "<w:delInstrText" not in rejected_para
        assert rejected_para.count("<w:instrText") == 3
        assert "[2]" in re.sub(r"<[^>]+>", "", rejected_para)

        accepted = parse_docx(saved)
        tools.resolve_tracked_changes(accepted, "accept", para_ids=["*"])
        accepted_para = _para_xml(_save(accepted, tmp_path / "accepted.docx"), PARA)
        assert accepted_para.count('fldCharType="begin"') == 1
        assert "several" not in accepted_para

    def test_untracked_deletion_still_removes_the_citation(self, cited_docx, tmp_path):
        model = parse_docx(cited_docx)
        new_text = _drop_first_sentence_and_meta(model.get_paragraph(PARA).plain_text)
        para = _para_xml(_edit_and_save(cited_docx, new_text, False, tmp_path / "out.docx"), PARA)
        assert para.count('fldCharType="begin"') == 1
        assert "<w:delInstrText" not in para


class TestReinsertedCitation:
    """[CITATION_2] loses the "." joined to it and [CITATION_3] is dropped.

    Before H16 the diff deleted and re-inserted [CITATION_2]; it now stays unchanged.
    """

    NEW_TEXT = ("Earlier work showed efficacy [CITATION_2] and meta-analyses [CITATION_4] "
                "confirmed it across 2013\u20132019 cohorts.")

    def _saved(self, tmp_path):
        return _edit_and_save(require_synthetic_file(CITATION_FIELD_DOCX), self.NEW_TEXT, True, tmp_path / "out.docx")

    def test_kept_citation_is_not_reinserted(self, tmp_path):
        para = _para_xml(self._saved(tmp_path), PARA)
        deleted = "".join(re.findall(r"<w:del\b.*?</w:del>", para, re.S))
        live_begins = para.count('fldCharType="begin"') - deleted.count('fldCharType="begin"')
        inserted = "".join(re.findall(r"<w:ins\b.*?</w:ins>", para, re.S))
        assert live_begins == 2
        assert deleted.count('fldCharType="begin"') == 1 and "[3]" in deleted
        assert 'fldCharType="begin"' not in inserted

    def test_reject_gives_each_citation_once(self, tmp_path):
        rejected = parse_docx(self._saved(tmp_path))
        tools.resolve_tracked_changes(rejected, "reject", para_ids=["*"])
        text = re.sub(r"<[^>]+>", "", _para_xml(_save(rejected, tmp_path / "rejected.docx"), PARA))
        assert text.count("[2]") == 1 and text.count("[3]") == 1 and text.count("[4]") == 1

    def test_accept_keeps_the_two_remaining_citations(self, tmp_path):
        accepted = parse_docx(self._saved(tmp_path))
        tools.resolve_tracked_changes(accepted, "accept", para_ids=["*"])
        para = _para_xml(_save(accepted, tmp_path / "accepted.docx"), PARA)
        assert para.count('fldCharType="begin"') == 2
        assert "[3]" not in re.sub(r"<[^>]+>", "", para)


class TestDeletedFieldXml:
    def test_converts_text_and_instructions(self):
        out = _deleted_field_xml(FIELD)
        assert "<w:delInstrText" in out and "</w:delInstrText>" in out
        assert '<w:delText xml:space="preserve">[1]</w:delText>' in out
        assert "<w:t " not in out and "<w:instrText" not in out

    def test_field_with_its_own_revisions_is_refused(self):
        assert _deleted_field_xml('<w:ins w:id="1" w:author="A">' + FIELD + "</w:ins>") is None

    def test_restore_degrades_such_a_field_to_deleted_display_text(self):
        serializer = DocumentSerializer()
        serializer.degraded_fields = []
        content = '<w:del w:id="5" w:author="Stet"><w:r><w:delText>[CITATION_1]</w:delText></w:r></w:del>'
        field = '<w:ins w:id="1" w:author="A">' + FIELD + "</w:ins>"
        out = serializer._restore_field_codes(content, {"[CITATION_1]": field}, para_id="P1")
        assert "<w:delText>[1]</w:delText>" in out
        assert serializer.degraded_fields == [{"para_id": "P1", "placeholder": "[CITATION_1]", "display_text": "[1]"}]


class TestRevisionDates:
    def test_each_paragraph_keeps_its_own_edit_date(self, tmp_path):
        model = parse_docx(require_synthetic_file(TEST_DOCX))
        first, second = [p.para_id for p in model.body.iter_paragraphs() if len(p.plain_text.split()) > 4][:2]
        tools.edit_paragraph(model, first, "First edit sentence.", track_changes=True)
        tools.edit_paragraph(model, second, "Second edit sentence.", track_changes=True)
        old = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)
        for revision in model.revisions.get_pending_revisions():
            if revision.para_id == first:
                revision.timestamp = old

        out = _save(model, tmp_path / "out.docx")

        first_dates = set(re.findall(r'<w:(?:ins|del) [^>]*w:date="([^"]+)"', _para_xml(out, first)))
        second_dates = set(re.findall(r'<w:(?:ins|del) [^>]*w:date="([^"]+)"', _para_xml(out, second)))
        assert first_dates == {"2026-01-02T03:04:05Z"}
        assert second_dates and "2026-01-02T03:04:05Z" not in second_dates


class TestSnapshotNotice:
    def _workspace_with_snapshot(self, temp_dir):
        shutil.copyfile(require_synthetic_file(TEST_DOCX), temp_dir / "doc.docx")
        session = open_workspace(temp_dir)
        session.open_document("doc.docx")
        para_id = next(p.para_id for p in session.document.body.iter_paragraphs() if p.plain_text.strip())
        tools.edit_paragraph(session.document, para_id, "EDITED.", track_changes=True)
        session.persist()
        session.persist_working_model()
        ws_state._workspaces.clear()

    def test_reopen_reports_the_snapshot_and_revert_clears_it(self, client, temp_dir):
        self._workspace_with_snapshot(temp_dir)
        ws_id = client.post("/api/workspace/open", json={"path": str(temp_dir)}).json()["workspace_id"]
        doc = client.post(f"/api/workspace/{ws_id}/document/open", json={"path": "doc.docx", "force": True}).json()
        assert doc["document"]["restored_from_snapshot"]["saved_at"]

        reverted = client.post(f"/api/workspace/{ws_id}/document/revert").json()
        assert reverted["document"]["restored_from_snapshot"] is None

    def test_no_snapshot_reports_none(self, client, temp_dir):
        shutil.copyfile(require_synthetic_file(TEST_DOCX), temp_dir / "doc.docx")
        ws_id = client.post("/api/workspace/open", json={"path": str(temp_dir)}).json()["workspace_id"]
        doc = client.post(f"/api/workspace/{ws_id}/document/open", json={"path": "doc.docx"}).json()
        assert doc["document"]["restored_from_snapshot"] is None

    def test_notice_markup_and_script(self):
        root = Path(__file__).resolve().parent.parent
        html = (root / "templates/workspace.html").read_text(encoding="utf-8")
        js = (root / "static/js/workspace.js").read_text(encoding="utf-8")
        assert 'id="ws-restored"' in html and 'id="ws-restored-discard"' in html
        assert "restored_from_snapshot" in js and "showRestoredNotice" in js
