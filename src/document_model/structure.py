"""Paragraph structure changes written as Word's own revisions (Stage 2 M5).

A structure change (split, merge, insert, delete, move, style) is applied by
**rebase**: the open document's current state is saved to a *base copy* with the
normal serializer, the copy's ``document.xml`` is changed by one of the XML
transforms below (writing the markup Word writes: paragraph-mark ``ins``/``del``,
``moveFrom``/``moveTo``, ``pPrChange``), and the copy is parsed back into the
same ``DocumentModel`` object. Later edits and saves patch the base copy instead
of the original file, which is never written.

Base copies live in ``{state_dir}/base/``, named by content hash. Checkpoints and
unsaved-work snapshots refer to them through ``DocumentModel.source_path``;
``prune_base_copies`` removes the ones nothing refers to any more.

The transforms work on ``document.xml`` with run tabs and soft breaks as ``\\t``
/ ``\\n`` text (``normalize_run_breaks``), so text offsets match the parser's.
"""

from __future__ import annotations

import copy
import hashlib
import logging
import random
import re
import uuid
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Callable, Iterable, Optional

from lxml import etree

from .model import DocumentModel
from .parser import parse_docx
from .serializer import DocumentSerializer
from .serializer_common import _sanitize_for_xml, denormalize_run_breaks, normalize_run_breaks
from .utils import generate_text_id, generate_valid_para_id

logger = logging.getLogger(__name__)

BASE_DIRNAME = "base"

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
W14_NS = "http://schemas.microsoft.com/office/word/2010/wordml"
XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"
PARA_ID = f"{{{W14_NS}}}paraId"
TEXT_ID = f"{{{W14_NS}}}textId"


def _w(tag: str) -> str:
    return f"{{{W_NS}}}{tag}"


def _local(el) -> str:
    return etree.QName(el).localname if isinstance(el.tag, str) else ""


# Children of <w:pPr> in schema order (CT_PPr).
_PPR_ORDER = [
    "pStyle", "keepNext", "keepLines", "pageBreakBefore", "framePr", "widowControl", "numPr",
    "suppressLineNumbers", "pBdr", "shd", "tabs", "suppressAutoHyphens", "kinsoku", "wordWrap",
    "overflowPunct", "topLinePunct", "autoSpaceDE", "autoSpaceDN", "bidi", "adjustRightInd",
    "snapToGrid", "spacing", "ind", "contextualSpacing", "mirrorIndents", "suppressOverlap", "jc",
    "textDirection", "textAlignment", "textboxTightWrap", "outlineLvl", "divId", "cnfStyle",
    "rPr", "sectPr", "pPrChange",
]
# Revision records lead the paragraph mark's <w:rPr> in this order.
_MARK_ORDER = ["ins", "del", "moveFrom", "moveTo"]
# Zero-width elements at a split point that belong to the text after it.
_STARTS = {"commentRangeStart", "bookmarkStart", "permStart", "moveFromRangeStart", "moveToRangeStart"}
_MARKERS = {"commentRangeStart", "commentRangeEnd", "bookmarkStart", "bookmarkEnd"}
_CITATION_RE = re.compile(r"\[CITATION_\d+\]")


class StructureError(Exception):
    """A structure change was refused; ``code`` matches the agent's ToolError codes."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


# --------------------------------------------------------------------------- #
# Text measurement (mirrors the parser: runs, insertions, moved-to text and
# hyperlinks are visible; deletions and moved-from text are not)
# --------------------------------------------------------------------------- #

def _own(run, tag: str) -> list:
    """The run's ``w:{tag}`` elements, without those inside a text box (its text is not the paragraph's)."""
    found = []
    for el in run.iter(_w(tag)):
        ancestor = el.getparent()
        while ancestor is not None and ancestor is not run and ancestor.tag != _w("txbxContent"):
            ancestor = ancestor.getparent()
        if ancestor is None or ancestor is run:
            found.append(el)
    return found


def _run_len(run) -> int:
    return sum(len(t.text or "") for t in _own(run, "t"))


def _visible_len(el) -> int:
    tag = _local(el)
    if tag == "r":
        return _run_len(el)
    if tag in ("ins", "moveTo", "hyperlink"):
        return sum(_run_len(r) for r in el if _local(r) == "r")
    return 0


def _visible_text(p) -> str:
    parts = []
    for child in _content(p):
        tag = _local(child)
        runs = [child] if tag == "r" else [r for r in child if _local(r) == "r"] if tag in ("ins", "moveTo", "hyperlink") else []
        for run in runs:
            parts.extend(t.text or "" for t in _own(run, "t"))
    return "".join(parts)


def _content(p) -> list:
    """The paragraph's children other than ``pPr`` (elements only)."""
    return [c for c in p if isinstance(c.tag, str) and _local(c) != "pPr"]


def _is_comment_reference_run(el) -> bool:
    return _local(el) == "r" and el.find(_w("commentReference")) is not None


def _is_marker(el) -> bool:
    return _local(el) in _MARKERS or _is_comment_reference_run(el)


def _field_units(children: list) -> list[list]:
    """Group children so each complex field (begin … end) is one unit."""
    units: list[list] = []
    current: list | None = None
    depth = 0
    for child in children:
        chars = [fc.get(_w("fldCharType")) for fc in child.iter(_w("fldChar"))]
        if depth == 0 and not chars:
            units.append([child])
            continue
        current = current or []
        current.append(child)
        for kind in chars:
            if kind == "begin":
                depth += 1
            elif kind == "end":
                depth = max(0, depth - 1)
        if depth == 0:
            units.append(current)
            current = None
    if current:
        units.append(current)
    return units


# --------------------------------------------------------------------------- #
# The base copy's document.xml, with id allocation and styles
# --------------------------------------------------------------------------- #

class StructureDocument:
    """``document.xml`` of a base copy, prepared for one structure transform."""

    def __init__(self, parts: dict[str, bytes], author: str, track: bool) -> None:
        xml = normalize_run_breaks(parts["word/document.xml"].decode("utf-8"))
        self.root = etree.fromstring(xml.encode("utf-8"))
        self.body = self.root.find(_w("body"))
        self.author = author
        self.track = track
        # Local time with "Z", as Word and the serializer's edit revisions write it.
        self.timestamp = datetime.now().strftime("%Y-%m-%dT%H:%M:%SZ")
        texts = [data.decode("utf-8", "ignore") for name, data in parts.items() if name.endswith(".xml")]
        self._para_ids = {m.upper() for t in texts for m in re.findall(r'paraId="([0-9A-Fa-f]{8})"', t)}
        self._text_ids = {m.upper() for t in texts for m in re.findall(r'textId="([0-9A-Fa-f]{8})"', t)}
        ids = [int(m) for t in texts for m in re.findall(r'\bw:id="(\d+)"', t)]
        self._next_id = max(ids, default=0) + 1
        self._move_names = set(re.findall(r'\bw:name="([^"]*)"', xml))
        self._styles = etree.fromstring(parts["word/styles.xml"]) if "word/styles.xml" in parts else None

    def to_bytes(self) -> bytes:
        xml = etree.tostring(self.root, xml_declaration=True, encoding="UTF-8", standalone=True)
        return denormalize_run_breaks(xml.decode("utf-8")).encode("utf-8")

    # ids ------------------------------------------------------------------ #

    def new_para_id(self) -> str:
        para_id = generate_valid_para_id(self._para_ids)
        self._para_ids.add(para_id)
        return para_id

    def new_text_id(self) -> str:
        text_id = generate_text_id(self._text_ids)
        self._text_ids.add(text_id)
        return text_id

    def next_id(self) -> str:
        value = self._next_id
        self._next_id += 1
        return str(value)

    def revision_attrs(self) -> dict[str, str]:
        return {_w("id"): self.next_id(), _w("author"): self.author, _w("date"): self.timestamp}

    def new_move_name(self) -> str:
        while True:
            name = f"move{random.randint(100_000_000, 999_999_999)}"
            if name not in self._move_names:
                self._move_names.add(name)
                return name

    # paragraphs ----------------------------------------------------------- #

    def paragraph(self, para_id: str, in_cells: bool = False):
        """The body-level ``<w:p>`` with ``para_id``; with ``in_cells``, also one directly in a table cell (M4)."""
        for child in self.body:
            if _local(child) == "p" and child.get(PARA_ID) == para_id:
                return child
            if in_cells and _local(child) == "tbl":
                for p in child.iterfind(f"{_w('tr')}/{_w('tc')}/{_w('p')}"):
                    if p.get(PARA_ID) == para_id:
                        return p
        if any(p.get(PARA_ID) == para_id for p in self.root.iter(_w("p"))):
            raise StructureError(
                "unsupported",
                "The paragraph tools work on body paragraphs only, not in tables, text boxes or content controls.",
            )
        raise StructureError("not_found", f"Paragraph not found: {para_id}")

    def body_paragraphs(self) -> list:
        return [c for c in self.body if _local(c) == "p"]

    # styles --------------------------------------------------------------- #

    def _paragraph_styles(self) -> list:
        if self._styles is None:
            return []
        return [s for s in self._styles.findall(_w("style")) if s.get(_w("type")) == "paragraph"]

    @staticmethod
    def _style_name(style) -> str:
        name = style.find(_w("name"))
        return name.get(_w("val")) if name is not None else style.get(_w("styleId"))

    def resolve_style(self, requested: str) -> str:
        """The style id for a paragraph style given by name or id (case-insensitive)."""
        key = requested.strip().lower()
        styles = self._paragraph_styles()
        for style in styles:
            if key in ((style.get(_w("styleId")) or "").lower(), (self._style_name(style) or "").lower()):
                return style.get(_w("styleId"))
        names = ", ".join(sorted({self._style_name(s) for s in styles}, key=str.lower)) or "(none)"
        raise StructureError(
            "invalid_argument",
            f"Unknown paragraph style '{requested}'. This document's paragraph styles: {names}.",
        )

    def default_style(self) -> Optional[str]:
        for style in self._paragraph_styles():
            if style.get(_w("default")) in ("1", "true", "on"):
                return style.get(_w("styleId"))
        return None

    def next_style(self, style_id: Optional[str]) -> Optional[str]:
        """The style Word uses for a new paragraph after one in ``style_id`` (its ``w:next``)."""
        for style in self._paragraph_styles():
            if style.get(_w("styleId")) == style_id:
                nxt = style.find(_w("next"))
                return nxt.get(_w("val")) if nxt is not None else style_id
        return style_id


# --------------------------------------------------------------------------- #
# Element helpers
# --------------------------------------------------------------------------- #

def _insert_ordered(parent, child, order: list[str]) -> None:
    rank = order.index(_local(child)) if _local(child) in order else len(order)
    for i, existing in enumerate(parent):
        name = _local(existing)
        if name in order and order.index(name) > rank:
            parent.insert(i, child)
            return
    parent.append(child)


def _ppr(p, create: bool = True):
    ppr = p.find(_w("pPr"))
    if ppr is None and create:
        ppr = p.makeelement(_w("pPr"), {})
        p.insert(0, ppr)
    return ppr


def _style_of(p) -> Optional[str]:
    ppr = _ppr(p, create=False)
    style = ppr.find(_w("pStyle")) if ppr is not None else None
    return style.get(_w("val")) if style is not None else None


def _add_mark(p, kind: str, doc: StructureDocument) -> None:
    """Mark the paragraph mark as inserted/deleted/moved (``<w:pPr><w:rPr><w:{kind}/>``)."""
    ppr = _ppr(p)
    rpr = ppr.find(_w("rPr"))
    if rpr is None:
        rpr = ppr.makeelement(_w("rPr"), {})
        _insert_ordered(ppr, rpr, _PPR_ORDER)
    mark = rpr.makeelement(_w(kind), doc.revision_attrs())
    position = 0
    for child in rpr:
        name = _local(child)
        if name in _MARK_ORDER and _MARK_ORDER.index(name) < _MARK_ORDER.index(kind):
            position += 1
        else:
            break
    rpr.insert(position, mark)


def _clean_ppr_copy(ppr):
    """A copy of ``ppr`` without revision records or a section break."""
    clone = copy.deepcopy(ppr)
    for name in ("sectPr", "pPrChange"):
        for el in clone.findall(_w(name)):
            clone.remove(el)
    rpr = clone.find(_w("rPr"))
    if rpr is not None:
        for name in _MARK_ORDER + ["rPrChange"]:
            for el in rpr.findall(_w(name)):
                rpr.remove(el)
        if len(rpr) == 0:
            clone.remove(rpr)
    return clone


def _empty_copy(p, doc: StructureDocument):
    """A new ``<w:p>`` with ``p``'s attributes, fresh ids, and no children."""
    clone = copy.deepcopy(p)
    for child in list(clone):
        clone.remove(child)
    clone.set(PARA_ID, doc.new_para_id())
    clone.set(TEXT_ID, doc.new_text_id())
    return clone


def _text_run(parent, text: str):
    run = parent.makeelement(_w("r"), {})
    t = run.makeelement(_w("t"), {XML_SPACE: "preserve"})
    t.text = _sanitize_for_xml(text)
    run.append(t)
    return run


def _wrap_runs(container, wrapper_tag: str, doc: StructureDocument, *, attrs: Callable[[], dict],
               convert: Optional[Callable] = None, skip: Callable = _is_comment_reference_run,
               groupable: tuple[str, ...] = ("r",)) -> None:
    """Wrap each stretch of consecutive ``<w:r>`` (or other ``groupable``) children of ``container``."""
    group: list = []

    def flush() -> None:
        if not group:
            return
        wrapper = container.makeelement(_w(wrapper_tag), attrs())
        group[0].addprevious(wrapper)
        for run in group:
            if convert:
                convert(run)
            wrapper.append(run)
        group.clear()

    for child in list(container):
        if _local(child) in groupable and not skip(child):
            group.append(child)
        else:
            flush()
    flush()


def _to_deleted_text(run) -> None:
    for t in _own(run, "t"):
        t.tag = _w("delText")
    for t in _own(run, "instrText"):
        t.tag = _w("delInstrText")


def _check_paragraph(p, model_para=None, *, allow_section_break: bool = False) -> None:
    ppr = _ppr(p, create=False)
    if not allow_section_break and ppr is not None and ppr.find(_w("sectPr")) is not None:
        raise StructureError(
            "unsupported", "This paragraph ends a document section (it holds a section break); change it in Word."
        )
    if model_para is not None and model_para.mark_revision:
        raise StructureError(
            "unsupported",
            f"This paragraph has a pending tracked structure change ({model_para.mark_revision}); "
            "resolve it in Word first.",
        )
    if model_para is not None and model_para.has_moved_text:
        raise StructureError("unsupported", "This paragraph contains moved text (a pending tracked move); resolve it in Word first.")


def _check_text_matches(p, model_para, end: int) -> None:
    """Refuse if the base copy's text up to ``end`` differs from the text the position was computed on."""
    if model_para is None:
        return
    actual = _visible_text(p)[:end]
    expected = model_para.get_display_text(model_para.plain_text)[:end]
    if actual == expected:
        return
    first = next((i for i, (a, b) in enumerate(zip(actual, expected)) if a != b), min(len(actual), len(expected)))
    logger.warning(
        "Paragraph %s: base copy text differs from the model at position %d (lengths %d / %d up to %d)",
        p.get(PARA_ID), first, len(actual), len(expected), end,
    )
    raise StructureError(
        "text_mismatch",
        "Stet's working copy of this paragraph does not match the text you were shown, so the change was not "
        "made. Please report this.",
    )


# --------------------------------------------------------------------------- #
# Transforms
# --------------------------------------------------------------------------- #

def _split_run(run, offset: int):
    """Two copies of ``run``: text before ``offset`` and text from it."""
    left, right = copy.deepcopy(run), copy.deepcopy(run)
    for clone, keep_before in ((left, True), (right, False)):
        pos = 0
        for child in [c for c in clone if isinstance(c.tag, str) and _local(c) != "rPr"]:
            length = len(child.text or "") if _local(child) == "t" else _run_len(child)
            start, end = pos, pos + length
            pos = end
            if start < offset < end:
                if _local(child) != "t":
                    raise StructureError("invalid_argument", "The split point falls inside an object; choose another point.")
                text = child.text or ""
                child.text = text[: offset - start] if keep_before else text[offset - start:]
                child.set(XML_SPACE, "preserve")
            elif keep_before and start >= offset:
                clone.remove(child)
            elif not keep_before and (end <= offset and not (length == 0 and start == offset)):
                clone.remove(child)
    return left, right


def _split_container(el, offset: int, doc: StructureDocument):
    """Split an ``ins`` / ``hyperlink`` at a visible offset into two copies."""
    left, right = copy.deepcopy(el), copy.deepcopy(el)
    for clone in (left, right):
        for child in list(clone):
            clone.remove(child)
    if _local(el) == "ins":
        right.set(_w("id"), doc.next_id())
    pos, side = 0, "left"
    for sub in el:
        length = _run_len(sub) if _local(sub) == "r" else 0
        if side == "left" and (pos + length < offset or (pos + length == offset and length > 0) or (length == 0 and pos < offset)):
            left.append(copy.deepcopy(sub))
        elif side == "left" and pos < offset < pos + length:
            a, b = _split_run(sub, offset - pos)
            left.append(a)
            right.append(b)
            side = "right"
        else:
            side = "right"
            right.append(copy.deepcopy(sub))
        pos += length
    return left, right


def split_paragraph_xml(doc: StructureDocument, para_id: str, offset: int, model_para=None) -> str:
    """Cut the paragraph at visible ``offset``; returns the new (second) paragraph's id."""
    p = doc.paragraph(para_id)
    _check_paragraph(p, model_para)
    _check_text_matches(p, model_para, offset)
    children = _content(p)
    total = sum(_visible_len(c) for c in children)
    if offset <= 0 or offset >= total:
        raise StructureError("invalid_argument", "The split point must be inside the paragraph, not at its start or end.")

    left: list = []
    right: list = []
    pos = 0
    for unit in _field_units(children):
        length = sum(_visible_len(c) for c in unit)
        atomic = len(unit) > 1 or any(True for c in unit for _ in c.iter(_w("fldChar")))
        if right:
            right.extend(unit)
        elif pos + length < offset or (pos + length == offset and length > 0):
            left.extend(unit)
        elif length == 0 and pos < offset:
            left.extend(unit)
        elif length == 0 and pos == offset:
            if any(_local(c) in _STARTS for c in unit):
                right.extend(unit)
            else:
                left.extend(unit)
        elif pos >= offset:
            right.extend(unit)
        else:
            if atomic:
                raise StructureError(
                    "invalid_argument", "The split point falls inside a citation or other field; choose another point."
                )
            el = unit[0]
            if _local(el) == "r":
                a, b = _split_run(el, offset - pos)
            else:
                a, b = _split_container(el, offset - pos, doc)
            left.append(a)
            right.append(b)
        pos += length

    second = _empty_copy(p, doc)
    ppr = _ppr(p, create=False)
    if ppr is not None:
        second.append(copy.deepcopy(ppr))
    for child in children:
        p.remove(child)
    for el in left:
        p.append(el)
    for el in right:
        second.append(el)
    p.addnext(second)
    if doc.track:
        _add_mark(p, "ins", doc)
    return second.get(PARA_ID)


def _next_body_element(p):
    nxt = p.getnext()
    while nxt is not None and not isinstance(nxt.tag, str):
        nxt = nxt.getnext()
    return nxt


def merge_paragraphs_xml(doc: StructureDocument, para_id: str, separator: str, model_para=None, next_model_para=None) -> str:
    """Join the paragraph with the next one; returns the next paragraph's id."""
    p = doc.paragraph(para_id)
    _check_paragraph(p, model_para)
    nxt = _next_body_element(p)
    if nxt is None or _local(nxt) == "sectPr":
        raise StructureError("invalid_argument", "This is the last paragraph; there is no next paragraph to merge with.")
    if _local(nxt) != "p":
        raise StructureError("unsupported", "The next element is not a paragraph (for example a table); it cannot be merged.")
    _check_paragraph(nxt, next_model_para, allow_section_break=doc.track)

    left_text, right_text = _visible_text(p), _visible_text(nxt)
    if separator and left_text and right_text and not left_text[-1].isspace() and not right_text[0].isspace():
        run = _text_run(p, separator)
        if doc.track:
            wrapper = p.makeelement(_w("ins"), doc.revision_attrs())
            wrapper.append(run)
            p.append(wrapper)
        else:
            p.append(run)
    if doc.track:
        _add_mark(p, "del", doc)
    else:
        for child in _content(nxt):
            p.append(child)
        doc.body.remove(nxt)
    return nxt.get(PARA_ID)


def insert_paragraph_xml(doc: StructureDocument, text: str, *, after_para_id: Optional[str] = None,
                         before_para_id: Optional[str] = None, style: Optional[str] = None) -> str:
    """Insert a new paragraph next to an existing one; returns its id."""
    anchor = doc.paragraph(after_para_id or before_para_id)
    new_p = _empty_copy(anchor, doc)
    style_id = doc.resolve_style(style) if style else None
    anchor_ppr = _ppr(anchor, create=False)
    if style_id is None and after_para_id:
        current = _style_of(anchor) or doc.default_style()
        following = doc.next_style(current)
        if following != current:
            style_id = following or doc.default_style()
            anchor_ppr = None
    if style_id is not None:
        ppr = new_p.makeelement(_w("pPr"), {})
        if style_id != doc.default_style():
            ppr.append(ppr.makeelement(_w("pStyle"), {_w("val"): style_id}))
    elif anchor_ppr is not None:
        ppr = _clean_ppr_copy(anchor_ppr)
    else:
        ppr = new_p.makeelement(_w("pPr"), {})
    new_p.append(ppr)
    run = _text_run(new_p, text)
    if doc.track:
        wrapper = new_p.makeelement(_w("ins"), doc.revision_attrs())
        wrapper.append(run)
        new_p.append(wrapper)
        _add_mark(new_p, "ins", doc)
    else:
        new_p.append(run)
    if len(ppr) == 0:
        new_p.remove(ppr)
    if after_para_id:
        anchor.addnext(new_p)
    else:
        anchor.addprevious(new_p)
    return new_p.get(PARA_ID)


def _track_delete(p, doc: StructureDocument) -> None:
    """Mark the paragraph's text and its paragraph mark as deleted."""
    _wrap_runs(p, "del", doc, attrs=doc.revision_attrs, convert=_to_deleted_text)
    for child in _content(p):
        if _local(child) in ("ins", "hyperlink"):
            _wrap_runs(child, "del", doc, attrs=doc.revision_attrs, convert=_to_deleted_text)
    _add_mark(p, "del", doc)


def delete_paragraph_xml(doc: StructureDocument, para_id: str, model_para=None) -> None:
    p = doc.paragraph(para_id)
    _check_paragraph(p, model_para)
    paragraphs = doc.body_paragraphs()
    if len(paragraphs) <= 1:
        raise StructureError("invalid_argument", "The document's only paragraph cannot be deleted.")
    if doc.track:
        _track_delete(p, doc)
        return
    markers = [c for c in _content(p) if _is_marker(c)]
    index = paragraphs.index(p)
    if index + 1 < len(paragraphs):
        target = paragraphs[index + 1]
        position = 1 if _ppr(target, create=False) is not None else 0
        for offset, marker in enumerate(markers):
            target.insert(position + offset, marker)
    else:
        target = paragraphs[index - 1]
        for marker in markers:
            target.append(marker)
    doc.body.remove(p)


def _wrap_move(p, kind: str, name: str, doc: StructureDocument) -> None:
    """Wrap ``p``'s runs (and insertions) in ``moveFrom``/``moveTo`` inside a named move range.

    ``p`` must already be in the body: the range end goes right after it, as Word writes it.
    """
    _wrap_runs(p, kind, doc, attrs=doc.revision_attrs, groupable=("r", "ins"))
    for child in _content(p):
        if _local(child) == "hyperlink":
            _wrap_runs(child, kind, doc, attrs=doc.revision_attrs, groupable=("r", "ins"))
    range_id = doc.next_id()
    start = p.makeelement(_w(f"{kind}RangeStart"), {
        _w("id"): range_id, _w("author"): doc.author, _w("date"): doc.timestamp, _w("name"): name,
    })
    end = p.makeelement(_w(f"{kind}RangeEnd"), {_w("id"): range_id})
    ppr = _ppr(p, create=False)
    if ppr is not None:
        ppr.addnext(start)
    else:
        p.insert(0, start)
    p.addnext(end)


def _current_copy(p, doc: StructureDocument):
    """A new paragraph with ``p``'s text as it currently reads: deletions dropped, insertions unwrapped."""
    clone = _empty_copy(p, doc)
    ppr = _ppr(p, create=False)
    if ppr is not None:
        clone.append(_clean_ppr_copy(ppr))
    for child in _content(p):
        clone.append(copy.deepcopy(child))
    for el in list(clone.iter(_w("del"))):
        if el.getparent() is not None and el.getparent().tag != _w("rPr"):
            el.getparent().remove(el)
    for el in list(clone.iter(_w("ins"))):
        parent = el.getparent()
        if parent is None or parent.tag == _w("rPr"):
            continue
        for sub in list(el):
            el.addprevious(sub)
        parent.remove(el)
    return clone


def _has_deletion(p) -> bool:
    return any(el.getparent().tag != _w("rPr") for child in _content(p) for el in child.iter(_w("del")))


def move_paragraph_xml(doc: StructureDocument, para_id: str, *, after_para_id: Optional[str] = None,
                       before_para_id: Optional[str] = None, model_para=None) -> tuple[str, str]:
    """Move the paragraph; returns the destination paragraph's id and how the move was recorded.

    Tracked, this follows Word: a paragraph without deletions is recorded as a move
    (``"move"``); one with a tracked deletion as a deletion at the source and an
    insertion at the destination (``"deletion_and_insertion"``).
    """
    p = doc.paragraph(para_id)
    _check_paragraph(p, model_para)
    target_id = after_para_id or before_para_id
    if target_id == para_id:
        raise StructureError("invalid_argument", "A paragraph cannot be moved next to itself.")
    anchor = doc.paragraph(target_id)
    if (after_para_id and _previous_body_element(p) is anchor) or (before_para_id and _next_body_element(p) is anchor):
        raise StructureError("invalid_argument", "The paragraph is already at that position.")
    if not doc.track:
        doc.body.remove(p)
        anchor.addnext(p) if after_para_id else anchor.addprevious(p)
        return para_id, "move"
    destination = _current_copy(p, doc)
    for child in _content(p):
        if _is_marker(child):
            p.remove(child)
    anchor.addnext(destination) if after_para_id else anchor.addprevious(destination)
    if _has_deletion(p):
        _track_delete(p, doc)
        _wrap_runs(destination, "ins", doc, attrs=doc.revision_attrs)
        for child in _content(destination):
            if _local(child) == "hyperlink":
                _wrap_runs(child, "ins", doc, attrs=doc.revision_attrs)
        _add_mark(destination, "ins", doc)
        return destination.get(PARA_ID), "deletion_and_insertion"
    name = doc.new_move_name()
    _wrap_move(p, "moveFrom", name, doc)
    _add_mark(p, "moveFrom", doc)
    _wrap_move(destination, "moveTo", name, doc)
    _add_mark(destination, "moveTo", doc)
    return destination.get(PARA_ID), "move"


HIGHLIGHT_COLORS = (
    "yellow", "green", "cyan", "magenta", "blue", "red", "darkBlue", "darkCyan", "darkGreen",
    "darkMagenta", "darkRed", "darkYellow", "darkGray", "lightGray", "black",
)

_RPR_ORDER = [
    "rStyle", "rFonts", "b", "bCs", "i", "iCs", "caps", "smallCaps", "strike", "dstrike", "outline", "shadow",
    "emboss", "imprint", "noProof", "snapToGrid", "vanish", "webHidden", "color", "spacing", "w", "kern",
    "position", "sz", "szCs", "highlight", "u", "effect", "bdr", "shd", "fitText", "vertAlign", "rtl", "cs",
    "em", "lang", "eastAsianLayout", "specVanish", "oMath", "rPrChange",
]
_OFF_VALUES = ("0", "false", "off")


def _visible_runs(p) -> list:
    """The paragraph's runs whose text is visible, in order (inside insertions and hyperlinks too)."""
    runs = []
    for child in _content(p):
        tag = _local(child)
        if tag == "r":
            runs.append(child)
        elif tag in ("ins", "moveTo", "hyperlink"):
            runs.extend(r for r in child if _local(r) == "r")
    return runs


def _split_run_in_place(run, offset: int) -> None:
    left, right = _split_run(run, offset)
    run.addprevious(left)
    run.addprevious(right)
    run.getparent().remove(run)


def _rpr_key(rpr) -> list:
    if rpr is None:
        return []
    return sorted(
        (_local(c), sorted(c.attrib.items())) for c in rpr if isinstance(c.tag, str) and _local(c) != "rPrChange"
    )


def _set_toggle(rpr, name: str, on: bool) -> None:
    el = rpr.find(_w(name))
    if on:
        if el is None:
            _insert_ordered(rpr, rpr.makeelement(_w(name), {}), _RPR_ORDER)
        elif el.get(_w("val"), "").lower() in _OFF_VALUES:
            el.attrib.pop(_w("val"))
    elif el is not None:
        rpr.remove(el)


def _set_value(rpr, name: str, value: Optional[str], *, only_if: Optional[str] = None) -> None:
    """Set ``<w:{name} w:val=value/>``, or remove it (value None; only when its value is ``only_if``, if given)."""
    el = rpr.find(_w(name))
    if value is None:
        if el is not None and (only_if is None or el.get(_w("val")) == only_if):
            rpr.remove(el)
        return
    if el is None:
        el = rpr.makeelement(_w(name), {})
        _insert_ordered(rpr, el, _RPR_ORDER)
    el.set(_w("val"), value)


def _format_run(run, props: dict, doc: StructureDocument) -> bool:
    """Apply ``props`` to the run as Word does; returns whether its formatting changed."""
    rpr = run.find(_w("rPr"))
    if rpr is None:
        rpr = run.makeelement(_w("rPr"), {})
        run.insert(0, rpr)
    before = _rpr_key(rpr)
    existing = rpr.find(_w("rPrChange"))
    if existing is not None:
        original = existing.find(_w("rPr"))
    else:
        original = copy.deepcopy(rpr)
    for name, key in (("b", "bold"), ("i", "italic")):
        if props.get(key) is not None:
            _set_toggle(rpr, name, props[key])
    if props.get("underline") is True:
        if rpr.find(_w("u")) is None or rpr.find(_w("u")).get(_w("val")) == "none":
            _set_value(rpr, "u", "single")
    elif props.get("underline") is False:
        _set_value(rpr, "u", None)
    for key in ("superscript", "subscript"):
        if props.get(key) is True:
            _set_value(rpr, "vertAlign", key)
        elif props.get(key) is False:
            _set_value(rpr, "vertAlign", None, only_if=key)
    if props.get("highlight") is not None:
        _set_value(rpr, "highlight", None if props["highlight"] == "none" else props["highlight"])
    after = _rpr_key(rpr)
    changed = after != before
    if changed and doc.track:
        if _rpr_key(original) == after:
            if existing is not None:
                rpr.remove(existing)
        elif existing is None:
            change = rpr.makeelement(_w("rPrChange"), doc.revision_attrs())
            snapshot = original if original is not None else rpr.makeelement(_w("rPr"), {})
            for el in snapshot.findall(_w("rPrChange")):
                snapshot.remove(el)
            change.append(snapshot)
            rpr.append(change)
    if len(rpr) == 0:
        run.remove(rpr)
    return changed


def format_text_xml(doc: StructureDocument, para_id: str, ranges: list[tuple[int, int]], props: dict,
                    model_para=None) -> int:
    """Apply run formatting to visible ``ranges`` of the paragraph; returns how many runs changed."""
    p = doc.paragraph(para_id, in_cells=True)
    _check_paragraph(p, model_para, allow_section_break=True)
    _check_text_matches(p, model_para, max(end for _, end in ranges))
    for boundary in sorted({b for r in ranges for b in r}):
        pos = 0
        for run in _visible_runs(p):
            length = _run_len(run)
            if pos < boundary < pos + length:
                _split_run_in_place(run, boundary - pos)
                break
            pos += length
    selected, pos, depth = [], 0, 0
    for run in _visible_runs(p):
        length = _run_len(run)
        chars = [fc.get(_w("fldCharType")) for fc in run.iter(_w("fldChar"))]
        in_field = depth > 0 or bool(chars) or run.find(_w("instrText")) is not None
        for kind in chars:
            depth += 1 if kind == "begin" else -1 if kind == "end" else 0
        if length and any(start <= pos and pos + length <= end for start, end in ranges):
            if in_field:
                raise StructureError(
                    "invalid_argument", "The text overlaps a citation or other field; format the text around it."
                )
            selected.append(run)
        pos += length
    return sum(_format_run(run, props, doc) for run in selected)


def _previous_body_element(p):
    prev = p.getprevious()
    while prev is not None and not isinstance(prev.tag, str):
        prev = prev.getprevious()
    return prev


def set_paragraph_style_xml(doc: StructureDocument, para_id: str, style: str, model_para=None) -> tuple[Optional[str], str]:
    """Set the paragraph's style; returns ``(old style id, new style id)``."""
    p = doc.paragraph(para_id)
    _check_paragraph(p, model_para, allow_section_break=True)
    new_id = doc.resolve_style(style)
    old_id = _style_of(p)
    if (old_id or doc.default_style()) == new_id:
        raise StructureError("invalid_argument", f"The paragraph already has the style '{style}'.")
    ppr = _ppr(p)
    if doc.track and ppr.find(_w("pPrChange")) is None:
        snapshot = copy.deepcopy(ppr)
        for name in ("rPr", "sectPr"):
            for el in snapshot.findall(_w(name)):
                snapshot.remove(el)
        change = ppr.makeelement(_w("pPrChange"), doc.revision_attrs())
        change.append(snapshot)
        _insert_ordered(ppr, change, _PPR_ORDER)
    existing = ppr.find(_w("pStyle"))
    if existing is not None:
        existing.set(_w("val"), new_id)
    else:
        _insert_ordered(ppr, ppr.makeelement(_w("pStyle"), {_w("val"): new_id}), _PPR_ORDER)
    return old_id, new_id


# --------------------------------------------------------------------------- #
# Rebase
# --------------------------------------------------------------------------- #

def base_dir_for(state_dir: Path | str) -> Path:
    return Path(state_dir) / BASE_DIRNAME


def apply_structure_change(
    model: DocumentModel,
    state_dir: Path | str,
    change: Callable[[StructureDocument], object],
    *,
    author: str,
    track: bool,
):
    """Save ``model`` to a base copy, apply ``change`` to it, and re-read it into ``model``.

    Returns whatever ``change`` returns. A ``StructureError`` from ``change``
    leaves ``model`` untouched.
    """
    base_dir = base_dir_for(state_dir)
    base_dir.mkdir(parents=True, exist_ok=True)
    tmp = base_dir / f".tmp-{uuid.uuid4().hex}.docx"
    try:
        DocumentSerializer().serialize(model, tmp, include_track_changes=True)
        with zipfile.ZipFile(tmp) as zin:
            infos = zin.infolist()
            parts = {info.filename: zin.read(info.filename) for info in infos}
    finally:
        tmp.unlink(missing_ok=True)

    doc = StructureDocument(parts, author=author, track=track)
    result = change(doc)
    parts["word/document.xml"] = doc.to_bytes()

    final = _write_base_copy(base_dir, infos, parts)
    rebased = parse_docx(final)
    _adopt(model, rebased)
    logger.info("Structure change applied; document now based on %s", final.name)
    return result


def _write_base_copy(base_dir: Path, infos: Iterable[zipfile.ZipInfo], parts: dict[str, bytes]) -> Path:
    tmp = base_dir / f".tmp-{uuid.uuid4().hex}.docx"
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
        for info in infos:
            entry = zipfile.ZipInfo(info.filename, date_time=(1980, 1, 1, 0, 0, 0))
            entry.compress_type = zipfile.ZIP_DEFLATED
            zout.writestr(entry, parts[info.filename])
    digest = hashlib.sha256(tmp.read_bytes()).hexdigest()[:16]
    final = base_dir / f"{digest}.docx"
    if final.exists():
        tmp.unlink()
    else:
        tmp.replace(final)
    return final


def _adopt(model: DocumentModel, rebased: DocumentModel) -> None:
    """Make ``model`` (same object) hold ``rebased``'s state, keeping session-only facts."""
    edited_threads = set(getattr(model, "_stet_edited_threads", None) or ())
    created_at = model.created_at
    model.__dict__.clear()
    model.__dict__.update(rebased.__dict__)
    if edited_threads:
        model._stet_edited_threads = edited_threads
    model.created_at = created_at or model.created_at
    model.is_dirty = True


def prune_base_copies(state_dir: Path | str, keep: Iterable[Path | str] = ()) -> int:
    """Delete base copies no JSON file under ``state_dir`` (checkpoints, snapshots) refers to.

    ``keep`` adds paths still in use (e.g. the open document's source). Returns
    the number of files removed.
    """
    state_dir = Path(state_dir)
    base_dir = base_dir_for(state_dir)
    if not base_dir.is_dir():
        return 0
    referenced = {Path(k).name for k in keep}
    for json_file in state_dir.rglob("*.json"):
        try:
            referenced.update(re.findall(r"([0-9a-f]{16}\.docx)", json_file.read_text(encoding="utf-8")))
        except OSError:
            continue
    removed = 0
    for path in base_dir.glob("*.docx"):
        if not path.name.startswith(".") and path.name not in referenced:
            path.unlink(missing_ok=True)
            removed += 1
    for stale in base_dir.glob(".tmp-*.docx"):
        stale.unlink(missing_ok=True)
    return removed


def citation_placeholders(text: str) -> list[str]:
    """``[CITATION_n]`` tokens in ``text`` (new paragraph text cannot carry citations)."""
    return _CITATION_RE.findall(text)
