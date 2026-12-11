"""Preview copy of the open document for the workspace pane (Stage 3 M3).

The workspace renders the document with docx-preview in the browser. This
module builds the ``.docx`` it renders: the model serialized as Save would
write it, then rewritten for display only:

- moves become a deletion plus an insertion (docx-preview drops moved text);
- hidden bookmarks mark each paragraph, each comment range and each tracked
  change, because docx-preview turns a bookmark into ``<span id="name">`` and
  keeps nothing else the workspace could link to. It renders nothing for a
  bookmark's end, so each marker is a zero-length bookmark and a range is a
  ``_s`` / ``_e`` pair of them.

The copy lives in a temporary file and is never written to the workspace.
"""
from __future__ import annotations

import io
import logging
import os
import tempfile
import zipfile
from pathlib import Path

from lxml import etree

from src.document_model.model import DocumentModel
from src.document_model.serializer import DocumentSerializer

logger = logging.getLogger(__name__)

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
W14 = "http://schemas.microsoft.com/office/word/2010/wordml"
_W = f"{{{W}}}"

PARA_PREFIX = "_stet_p_"
COMMENT_PREFIX = "_stet_c_"
CHANGE_PREFIX = "_stet_r_"

_MOVE_RANGE_TAGS = {
    f"{_W}moveFromRangeStart",
    f"{_W}moveFromRangeEnd",
    f"{_W}moveToRangeStart",
    f"{_W}moveToRangeEnd",
}
_CHANGE_KINDS = {f"{_W}ins": "inserted", f"{_W}del": "deleted"}


def serialize_to_bytes(model: DocumentModel) -> bytes:
    """Serialize ``model`` with tracked changes, as Save would, and return the bytes."""
    fd, tmp = tempfile.mkstemp(suffix=".docx", prefix="stet-preview-")
    os.close(fd)
    try:
        DocumentSerializer().serialize(model, Path(tmp), include_track_changes=True)
        return Path(tmp).read_bytes()
    finally:
        Path(tmp).unlink(missing_ok=True)


def build_preview(model: DocumentModel) -> tuple[bytes, list[dict]]:
    """Return the preview copy and its change list.

    The change list has one entry per change marker, in document order:
    ``{"index", "kind", "author"}`` with kind ``inserted``, ``deleted`` or
    ``formatted``. Each marker is named ``_stet_r_{index}_{i|d|f}_{author
    number}_s`` / ``_e``, the author number indexing :func:`change_authors`.
    If the display rewrite fails, the plain serialized copy is
    returned with an empty change list so the preview still shows the document.
    """
    data = serialize_to_bytes(model)
    thread_of = {
        c.comment_id: thread.thread_id
        for thread in model.comments.threads.values()
        for c in thread.all_comments
    }
    try:
        return rewrite_for_preview(data, thread_of)
    except Exception:
        logger.exception("Preview rewrite failed; returning the copy without markers")
        return data, []


def rewrite_for_preview(data: bytes, thread_of: dict[str, str] | None = None) -> tuple[bytes, list[dict]]:
    """Apply the display rewrites to ``word/document.xml`` of a ``.docx``."""
    with zipfile.ZipFile(io.BytesIO(data)) as zin:
        infos = zin.infolist()
        parts = {info.filename: zin.read(info.filename) for info in infos}

    root = etree.fromstring(parts["word/document.xml"])
    _rewrite_moves(root)
    changes = _add_markers(root, thread_of or {})
    parts["word/document.xml"] = etree.tostring(
        root, xml_declaration=True, encoding="UTF-8", standalone=True
    )

    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zout:
        for info in infos:
            zout.writestr(info, parts[info.filename])
    return out.getvalue(), changes


def _rewrite_moves(root: etree._Element) -> None:
    for el in list(root.iter(*_MOVE_RANGE_TAGS)):
        el.getparent().remove(el)
    for el in root.iter(f"{_W}moveFrom"):
        el.tag = f"{_W}del"
    for el in root.iter(f"{_W}moveTo"):
        el.tag = f"{_W}ins"


class _Bookmarks:
    def __init__(self, root: etree._Element):
        ids = [int(v) for v in root.xpath("//w:bookmarkStart/@w:id", namespaces={"w": W}) if v.isdigit()]
        self._next = max(ids, default=0) + 1
        self.names: set[str] = set()

    def pair(self, name: str) -> tuple[etree._Element, etree._Element]:
        bid = str(self._next)
        self._next += 1
        self.names.add(name)
        start = etree.Element(f"{_W}bookmarkStart", {f"{_W}id": bid, f"{_W}name": name})
        end = etree.Element(f"{_W}bookmarkEnd", {f"{_W}id": bid})
        return start, end

    def point(self, name: str) -> list[etree._Element]:
        start, end = self.pair(name)
        return [start, end]


def _add_markers(root: etree._Element, thread_of: dict[str, str]) -> list[dict]:
    marks = _Bookmarks(root)

    for p in list(root.iter(f"{_W}p")):
        para_id = p.get(f"{{{W14}}}paraId")
        if not para_id:
            continue
        ppr = p.find(f"{_W}pPr")
        at = 0 if ppr is None else p.index(ppr) + 1
        for offset, el in enumerate(marks.point(PARA_PREFIX + para_id)):
            p.insert(at + offset, el)

    for tag, suffix in ((f"{_W}commentRangeStart", "s"), (f"{_W}commentRangeEnd", "e")):
        for el in list(root.iter(tag)):
            thread = thread_of.get(el.get(f"{_W}id", ""))
            if thread is None:
                continue
            name = f"{COMMENT_PREFIX}{thread}_{suffix}"
            if name in marks.names:
                continue
            for new in marks.point(name):
                el.addprevious(new)

    changes: list[dict] = []
    targets: list[tuple[etree._Element, str, str]] = []
    for el in root.iter(f"{_W}ins", f"{_W}del", f"{_W}rPrChange"):
        if el.tag == f"{_W}rPrChange":
            rpr = el.getparent()
            run = rpr.getparent() if rpr is not None else None
            if run is None or run.tag != f"{_W}r" or rpr.getparent() is not run:
                continue
            targets.append((run, "formatted", el.get(f"{_W}author", "")))
        elif el.getparent() is not None and el.getparent().tag != f"{_W}rPr":
            targets.append((el, _CHANGE_KINDS[el.tag], el.get(f"{_W}author", "")))

    authors: list[str] = []
    for index, (el, kind, author) in enumerate(targets):
        if author not in authors:
            authors.append(author)
        stem = f"{CHANGE_PREFIX}{index}_{kind[0]}_{authors.index(author)}"
        for new in marks.point(f"{stem}_s"):
            el.addprevious(new)
        for new in reversed(marks.point(f"{stem}_e")):
            el.addnext(new)
        changes.append({"index": index, "kind": kind, "author": author})
    return changes


def change_authors(changes: list[dict]) -> list[str]:
    """Authors in order of first appearance; a change marker's author number indexes this list."""
    authors: list[str] = []
    for change in changes:
        if change["author"] not in authors:
            authors.append(change["author"])
    return authors
