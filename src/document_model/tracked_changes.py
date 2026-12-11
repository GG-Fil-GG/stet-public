"""Existing tracked changes in a paragraph's source XML (H5 part B).

``list_tracked_changes`` describes the insertions, deletions, formatting and
paragraph-property changes in a ``<w:p>``; ``resolve_paragraph_xml`` accepts or
rejects a chosen subset of them, untracked, as Word does. Paragraph-mark
revisions (a self-closing ``<w:ins/>`` / ``<w:del/>`` in the paragraph mark's
properties) are never resolved: doing so merges paragraphs.
"""

from __future__ import annotations

import html
import logging
import re
from dataclasses import dataclass, field
from typing import Callable, Optional

from .serializer_common import DEL_BLOCK_RE, _TAG_ATTRS, element_end, first_element

logger = logging.getLogger(__name__)

KIND_BY_TAG = {
    "ins": "insertion",
    "del": "deletion",
    "rPrChange": "formatting",
    "pPrChange": "paragraph_properties",
}
PARAGRAPH_MARK_REASON = "paragraph mark revision: accepting or rejecting it would merge paragraphs"
NOT_EDITABLE_REASON = (
    "in a paragraph Stet cannot edit (a table cell's later paragraphs or a text box); resolve it in Word"
)

_CHANGE_RE = re.compile(r"<w:(ins|del|rPrChange|pPrChange)\b" + _TAG_ATTRS + r"(/?)>")
_CHANGE_ID_RE = re.compile(r"<w:(?:ins|del|rPrChange|pPrChange)\b[^>]*?\bw:id=\"([^\"]*)\"")
_KEEP_ON_REMOVE_RE = re.compile(
    r"<w:(?:commentRangeStart|commentRangeEnd|bookmarkStart|bookmarkEnd)\b[^>]*/>"
    r"|<w:r\b(?:(?!</w:r>).)*?<w:commentReference\b.*?</w:r>",
    re.DOTALL,
)


@dataclass
class ResolveResult:
    """Outcome of ``resolve_paragraph_xml``.

    ``resolved`` lists the changes accepted/rejected (as ``list_tracked_changes``
    entries); ``removed_ids`` the ids whose text left the paragraph (including
    changes nested in removed content); ``unwrapped_ids`` the ids whose text is
    now plain.
    """

    xml: str
    resolved: list[dict] = field(default_factory=list)
    skipped: list[dict] = field(default_factory=list)
    removed_ids: set[str] = field(default_factory=set)
    unwrapped_ids: set[str] = field(default_factory=set)


def _attr(tag_xml: str, name: str) -> str:
    m = re.search(r'\bw:%s="([^"]*)"' % name, tag_xml)
    return html.unescape(m.group(1)) if m else ""


def _text_of(xml: str, tag: str) -> str:
    return html.unescape("".join(re.findall(r"<w:%s(?:\s[^>]*)?>([^<]*)</w:%s>" % (tag, tag), xml)))


def _describe(xml: str, m: re.Match, end: int) -> dict:
    tag = m.group(1)
    inner = xml[m.end():end]
    if tag == "ins":
        text = _text_of(DEL_BLOCK_RE.sub("", inner), "t")
    elif tag == "del":
        text = _text_of(inner, "delText")
    else:
        text = ""
    return {
        "change_id": _attr(m.group(0), "id"),
        "kind": KIND_BY_TAG[tag],
        "author": _attr(m.group(0), "author"),
        "date": _attr(m.group(0), "date"),
        "text": text,
    }


def list_tracked_changes(para_xml: str) -> list[dict]:
    """Existing changes in ``para_xml``, in document order.

    Each is ``{change_id, kind, author, date, text}`` with ``kind`` one of
    ``insertion``, ``deletion``, ``formatting``, ``paragraph_properties``
    (``text`` empty for the last two). Paragraph-mark revisions are not listed.
    """
    changes = []
    for m in _CHANGE_RE.finditer(para_xml):
        if m.group(2):
            continue
        end = element_end(para_xml, m.start(), m.group(1))
        if end == -1:
            continue
        changes.append(_describe(para_xml, m, end - len(f"</w:{m.group(1)}>")))
    return changes


def visible_text(para_xml: str) -> str:
    """The paragraph's current text: ``<w:t>`` content outside deletions."""
    return _text_of(DEL_BLOCK_RE.sub("", para_xml), "t")


def changes_outside_paragraphs(doc_xml: str, para_ids: set[str], wanted: Callable[[dict], bool]) -> list[dict]:
    """Wanted changes in ``<w:p>`` elements whose paraId is not in ``para_ids``.

    Each paragraph's own content counts, up to its first nested paragraph.
    Returns ``list_tracked_changes`` entries with an added ``para_id``.
    """
    found = []
    for m in re.finditer(r"<w:p\b" + _TAG_ATTRS + r">", doc_xml):
        pid = re.search(r'w14:paraId="([^"]*)"', m.group(0))
        para_id = pid.group(1) if pid else ""
        if para_id in para_ids:
            continue
        stop = re.compile(r"<w:p[\s>/]|</w:p>").search(doc_xml, m.end())
        segment = doc_xml[m.end():stop.start() if stop else len(doc_xml)]
        found.extend({**c, "para_id": para_id} for c in list_tracked_changes(segment) if wanted(c))
    return found


def change_filter(
    change_ids: Optional[set[str]] = None, authors: Optional[set[str]] = None
) -> Callable[[dict], bool]:
    """Predicate selecting changes by id and/or author (author match ignores case)."""
    folded = {a.casefold() for a in authors} if authors is not None else None

    def wanted(change: dict) -> bool:
        if change_ids is not None and change["change_id"] not in change_ids:
            return False
        if folded is not None and change["author"].casefold() not in folded:
            return False
        return True

    return wanted


def resolve_paragraph_xml(para_xml: str, action: str, wanted: Callable[[dict], bool]) -> ResolveResult:
    """Accept or reject (``action``) every change in ``para_xml`` that ``wanted`` selects.

    Accept: insertions are unwrapped, deleted text removed, formatting and
    paragraph-property records dropped. Reject: inserted text removed,
    deletions unwrapped back to text, previous properties restored. Comment
    markers, comment-reference runs and bookmarks inside removed content are
    kept in place.
    """
    if action not in ("accept", "reject"):
        raise ValueError(f"action must be 'accept' or 'reject', not {action!r}")
    result = ResolveResult(xml=para_xml)
    xml = para_xml
    pos = 0
    while True:
        m = _CHANGE_RE.search(xml, pos)
        if not m:
            break
        tag = m.group(1)
        if m.group(2):
            change = {"change_id": _attr(m.group(0), "id"), "author": _attr(m.group(0), "author")}
            if wanted(change):
                result.skipped.append({"change_id": change["change_id"], "reason": PARAGRAPH_MARK_REASON})
            pos = m.end()
            continue
        end = element_end(xml, m.start(), tag)
        if end == -1:
            logger.warning("Unclosed <w:%s> in paragraph; leaving the rest unresolved", tag)
            break
        close_len = len(f"</w:{tag}>")
        change = _describe(xml, m, end - close_len)
        if not wanted(change):
            pos = m.end()
            continue
        result.resolved.append(change)
        inner = xml[m.end():end - close_len]
        removes_text = (tag == "ins" and action == "reject") or (tag == "del" and action == "accept")
        if tag in ("ins", "del") and removes_text:
            result.removed_ids.add(change["change_id"])
            result.removed_ids.update(_CHANGE_ID_RE.findall(inner))
            kept = "".join(_KEEP_ON_REMOVE_RE.findall(inner))
            xml = xml[:m.start()] + kept + xml[end:]
            pos = m.start()
        elif tag in ("ins", "del"):
            result.unwrapped_ids.add(change["change_id"])
            if tag == "del":
                inner = re.sub(r"<(/?)w:delText\b", r"<\1w:t", inner)
                inner = re.sub(r"<(/?)w:delInstrText\b", r"<\1w:instrText", inner)
            xml = xml[:m.start()] + inner + xml[end:]
            pos = m.start()
        elif action == "accept":
            xml = xml[:m.start()] + xml[end:]
            pos = m.start()
        else:
            xml, pos = _restore_previous_properties(xml, m, end, tag)
    result.xml = xml
    return result


def _restore_previous_properties(xml: str, m: re.Match, end: int, tag: str) -> tuple[str, int]:
    """Reject a ``rPrChange`` / ``pPrChange``: its recorded properties replace the current ones."""
    outer = "rPr" if tag == "rPrChange" else "pPr"
    opens = list(re.finditer(r"<w:%s\b%s>" % (outer, _TAG_ATTRS), xml[:m.start()]))
    if not opens:
        logger.warning("<w:%s> outside a <w:%s>; dropping the record", tag, outer)
        return xml[:m.start()] + xml[end:], m.start()
    outer_start = opens[-1].start()
    outer_end = element_end(xml, outer_start, outer)
    previous = first_element(xml[m.end():end], outer)
    previous_inner = ""
    if previous and not previous.endswith("/>"):
        previous_inner = previous[previous.index(">") + 1:-len(f"</w:{outer}>")]
    if outer == "pPr":
        current = xml[outer_start:m.start()] + xml[end:outer_end]
        current_body = current[current.index(">") + 1:]
        previous_inner += first_element(current_body, "rPr") + first_element(current_body, "sectPr")
    replacement = f"<w:{outer}>{previous_inner}</w:{outer}>" if previous_inner else ""
    return xml[:outer_start] + replacement + xml[outer_end:], outer_start + len(replacement)
