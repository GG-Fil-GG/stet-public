"""H7: untracked edits and Stet-edited threads survive to_dict / from_dict.

Checkpoint restore and the M9d working snapshot both round-trip the model
through a dict; before H7 an untracked edit survived on screen but was
missing from the saved file.
"""

import shutil
import zipfile

import pytest

from src.agent import tools
from src.checkpoints import CheckpointStore
from src.document_model.model import DocumentModel
from src.document_model.parser import parse_docx
from src.workspace import open_workspace
from src.workspace import state as ws_state
from tests.test_support import TEST_DOCX

MARKER = "UNTRACKED MARKER sentence."


@pytest.fixture(autouse=True)
def clear_workspaces():
    ws_state._workspaces.clear()
    yield
    ws_state._workspaces.clear()


def _first_long_para(model):
    return next(p.para_id for p in model.body.iter_paragraphs() if len(p.plain_text.split()) > 4)


def _saved_xml(model, temp_dir, name="out.docx"):
    tools.export_document(model, name, workspace_root=temp_dir, include_track_changes=True)
    return zipfile.ZipFile(temp_dir / name).read("word/document.xml").decode()


class TestModelRoundTrip:
    def test_untracked_edit_reaches_saved_file_after_round_trip(self, temp_dir):
        model = parse_docx(TEST_DOCX)
        para_id = _first_long_para(model)
        tools.edit_paragraph(model, para_id, MARKER, track_changes=False)

        restored = DocumentModel.from_dict(model.to_dict())

        assert restored._plain_edited_para_ids == {para_id}
        assert MARKER in _saved_xml(restored, temp_dir)

    def test_checkpoint_restore_keeps_untracked_edit(self, temp_dir):
        model = parse_docx(TEST_DOCX)
        tools.edit_paragraph(model, _first_long_para(model), MARKER, track_changes=False)
        store = CheckpointStore(temp_dir / "checkpoints")
        checkpoint_id = store.save(model, label="after edit")

        assert MARKER in _saved_xml(store.restore(checkpoint_id), temp_dir)

    def test_stet_edited_threads_round_trip(self):
        model = parse_docx(TEST_DOCX)
        tools.edit_paragraph(model, _first_long_para(model), MARKER, track_changes=False,
                             addresses_thread_id="1")

        restored = DocumentModel.from_dict(model.to_dict())

        assert restored._stet_edited_threads == {"1"}
        reply = tools.add_comment_reply(restored, "1", "Toned down as requested.", author="Stet")
        assert reply["thread_edited"] is True

    def test_pre_h7_dict_loads_with_empty_records(self):
        data = parse_docx(TEST_DOCX).to_dict()
        data.pop("plain_edited_para_ids")
        data.pop("stet_edited_threads")

        restored = DocumentModel.from_dict(data)

        assert restored._plain_edited_para_ids == set()
        assert getattr(restored, "_stet_edited_threads", set()) == set()


class TestWorkingSnapshot:
    def test_untracked_edit_survives_session_reload(self, temp_dir):
        shutil.copyfile(TEST_DOCX, temp_dir / "doc.docx")
        session = open_workspace(temp_dir)
        session.open_document("doc.docx")
        tools.edit_paragraph(session.document, _first_long_para(session.document), MARKER,
                             track_changes=False)
        session.persist()
        session.persist_working_model()

        ws_state._workspaces.clear()
        reopened = open_workspace(temp_dir)

        assert MARKER in _saved_xml(reopened.document, temp_dir, name="copy.docx")
