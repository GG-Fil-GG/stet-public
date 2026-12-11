"""Shared utilities for document serialization."""

import html
import re
from typing import Optional

# Models sometimes corrupt a high dash character into the C0 control character
# whose value equals the dash codepoint's low byte (e.g. en dash U+2013 arrives
# as U+0013). Map those back to the intended dash. 0x12 collides between figure
# dash U+2012 and minus sign U+2212; the dash wins (ranges are the common case).
# M9f — see docs/specs/stage1_M9f_spec.md.
CONTROL_TO_DASH: dict[int, str] = {
    0x10: "\u2010",  # hyphen
    0x11: "\u2011",  # non-breaking hyphen
    0x12: "\u2012",  # figure dash
    0x13: "\u2013",  # en dash
    0x14: "\u2014",  # em dash
    0x15: "\u2015",  # horizontal bar
}


def scrub_control_chars(text: str) -> str:
    """Make ``text`` XML-safe without ever fusing neighbouring characters.

    Keeps tab/newline/carriage-return. Maps a dash-low-byte control char back to
    its intended dash (``CONTROL_TO_DASH``). Replaces any other control character
    or lone surrogate with a **space** — never an empty string, so stripping a
    stray control char can never merge two tokens/numbers (M9f).
    """
    if not text:
        return text
    result = []
    for c in text:
        code = ord(c)
        if code in (0x09, 0x0A, 0x0D):
            result.append(c)
        elif code < 0x20:
            result.append(CONTROL_TO_DASH.get(code, " "))
        elif 0xD800 <= code <= 0xDFFF:
            result.append(" ")  # surrogate halves invalid in XML
        else:
            result.append(c)
    return ''.join(result)


# --------------------------------------------------------------------------- #
# Nesting-aware element matching (H5)
#
# A tracked formatting change nests the old properties inside the current ones
# (<w:rPr>…<w:rPrChange><w:rPr>…</w:rPr></w:rPrChange></w:rPr>; the same for
# w:pPr / w:pPrChange), so a lazy "<w:rPr>.*?</w:rPr>" stops at the inner close
# tag and cuts the element in half. A paragraph-mark revision is a self-closing
# <w:ins …/> / <w:del …/>, which "<w:del[^>]*>.*?</w:del>" mistakes for a block.
# --------------------------------------------------------------------------- #

# Attributes of an open tag; quoted values may contain "/" or ">".
_TAG_ATTRS = r'(?:[^>"/]|"[^"]*")*'
# A non-self-closing <w:del …> block (deletions never nest).
DEL_BLOCK_RE = re.compile(r'<w:del\b' + _TAG_ATTRS + r'>.*?</w:del>', re.DOTALL)
# Move revisions: the parser keeps neither side's text, so neither counts as visible.
MOVE_BLOCK_RE = re.compile(r'<w:(moveFrom|moveTo)\b' + _TAG_ATTRS + r'>.*?</w:\1>', re.DOTALL)


def element_end(xml: str, start: int, tag: str) -> int:
    """Index just past the ``<w:{tag}>`` element whose open tag starts at ``start``.

    Counts nested elements of the same tag and handles a self-closing element.
    Returns -1 if the element is not closed.
    """
    pattern = re.compile(r'<(/?)w:' + tag + r'\b' + _TAG_ATTRS + r'(/?)>')
    depth = 0
    for m in pattern.finditer(xml, start):
        if m.group(1):
            depth -= 1
        elif not m.group(2):
            depth += 1
        if depth <= 0:
            return m.end()
    return -1


class ParagraphMatch:
    """A paragraph found by :func:`find_paragraph`, with the ``re.Match`` methods its callers use."""

    def __init__(self, xml: str, start: int, content_start: int, end: int):
        self._xml = xml
        self._start = start
        self._end = end
        self.content_start = content_start

    def start(self) -> int:
        return self._start

    def end(self) -> int:
        return self._end

    def group(self, index: int = 0) -> str:
        if index == 1:
            return self.content
        return self._xml[self._start:self._end]

    @property
    def content(self) -> str:
        """The paragraph's content between its open and close tags (``''`` if self-closing)."""
        close = self._end - len('</w:p>')
        return self._xml[self.content_start:close] if close >= self.content_start else ''


def find_paragraph(xml: str, para_id: str) -> Optional[ParagraphMatch]:
    """The ``<w:p>`` with ``w14:paraId`` ``para_id``, ending at its own ``</w:p>``.

    Paragraphs inside a text box nest within their paragraph, so the first
    ``</w:p>`` after the open tag is not always its end.
    """
    m = re.search(r'<w:p\s[^>]*w14:paraId="' + re.escape(para_id) + r'"[^>]*>', xml)
    if not m:
        return None
    end = element_end(xml, m.start(), 'p')
    if end == -1:
        return None
    return ParagraphMatch(xml, m.start(), m.end(), end)


def strip_text_boxes(xml: str) -> str:
    """``xml`` without the content of its text boxes, for measuring a paragraph's own text."""
    parts = []
    pos = 0
    for m in re.finditer(r'<w:txbxContent\b', xml):
        if m.start() < pos:
            continue
        end = element_end(xml, m.start(), 'txbxContent')
        if end == -1:
            break
        parts.append(xml[pos:m.start()])
        pos = end
    parts.append(xml[pos:])
    return ''.join(parts)


TEXT_BOX_MARKER_RE = re.compile(r'\[TEXT_BOX_\d+\]')
# Citation placeholders and text-box markers: each stands for an element of the paragraph.
PLACEHOLDER_RE = re.compile(r'\[(?:CITATION|TEXT_BOX)_\d+\]')


def is_text_box_marker(placeholder: str) -> bool:
    return bool(TEXT_BOX_MARKER_RE.fullmatch(placeholder))


def top_level_text_box_runs(content: str) -> list:
    """``(start, end)`` of each run holding a text box that is a direct child of the paragraph.

    ``content`` is the paragraph's inner XML. Text boxes inside a tracked change or a
    hyperlink are not included.
    """
    spans = []
    pos = 0
    open_tag = re.compile(r'<([\w.-]+:[\w.-]+)\b' + _TAG_ATTRS + r'(/?)>')
    while True:
        m = open_tag.search(content, pos)
        if not m:
            break
        if m.group(2):
            pos = m.end()
            continue
        name = m.group(1)
        pattern = re.compile(r'<(/?)' + re.escape(name) + r'\b' + _TAG_ATTRS + r'(/?)>')
        depth = 0
        end = -1
        for t in pattern.finditer(content, m.start()):
            if t.group(1):
                depth -= 1
            elif not t.group(2):
                depth += 1
            if depth <= 0:
                end = t.end()
                break
        if end == -1:
            break
        if name == 'w:r' and '<w:txbxContent' in content[m.start():end]:
            spans.append((m.start(), end))
        pos = end
    return spans


def first_element(xml: str, tag: str) -> str:
    """The first complete ``<w:{tag}>`` element in ``xml`` (``''`` if none)."""
    m = re.search(r'<w:' + tag + r'\b', xml)
    if not m:
        return ''
    end = element_end(xml, m.start(), tag)
    return xml[m.start():end] if end != -1 else ''


def _sanitize_for_xml(text: str) -> str:
    """
    Make text valid for XML 1.0 so document.xml stays well-formed.

    Keeps tab (0x09), newline (0x0A), carriage return (0x0D). Other control
    chars and surrogate halves are substituted (a dash-low-byte control maps back
    to its dash, everything else to a space) rather than dropped, so a stray
    control char can never fuse adjacent words or digits (M9f). Preserves normal
    Unicode like ≥ (U+2265).
    """
    return scrub_control_chars(text)


# --------------------------------------------------------------------------- #
# Tabs and soft line breaks (H4)
#
# Inside the parser and serializer a run-level <w:tab/> is the character "\t" and
# a text-wrapping <w:br/> is "\n", carried in an ordinary <w:t> (<w:delText> in a
# deletion). Every offset routine counts <w:t> text, so they count these too.
# normalize_run_breaks() is applied when document.xml is read and
# denormalize_run_breaks() when it is written. Tab-stop definitions
# (<w:tab w:val=… w:pos=…/>) always carry attributes and are never matched; page
# and column breaks are left as they are.
# --------------------------------------------------------------------------- #

_RUN_TAB = '<w:tab/>'
_SOFT_BR_RE = re.compile(r'<w:br/>|<w:br w:type="textWrapping"/>')
_MERGE_BEFORE_RE = re.compile(r'<w:t(?:\s[^>]*)?>([^<]*)</w:t><w:t xml:space="preserve">([\t\n]+)</w:t>')
_MERGE_AFTER_RE = re.compile(r'<w:t xml:space="preserve">([^<]*[\t\n])</w:t><w:t(?:\s[^>]*)?>([^<]*)</w:t>')
_TEXT_ELEM_RE = re.compile(r'<w:(t|delText)(\s[^>]*)?>([^<]*[\t\n][^<]*)</w:\1>')


def _breaks_to_text(xml: str, tag: str) -> str:
    xml = xml.replace(_RUN_TAB, f'<w:{tag} xml:space="preserve">\t</w:{tag}>')
    return _SOFT_BR_RE.sub(f'<w:{tag} xml:space="preserve">\n</w:{tag}>', xml)


def normalize_run_breaks(xml: str) -> str:
    """Turn run-level ``<w:tab/>`` / soft ``<w:br/>`` into ``\\t`` / ``\\n`` text."""
    if _RUN_TAB not in xml and '<w:br' not in xml:
        return xml
    xml = DEL_BLOCK_RE.sub(lambda m: _breaks_to_text(m.group(0), 'delText'), xml)
    xml = _breaks_to_text(xml, 't')
    # Fold each break into the neighbouring text of the same run so a run keeps a
    # single <w:t> where it had one ("Methods\tThis"), as run splitting expects.
    prev = None
    while prev != xml:
        prev = xml
        xml = _MERGE_BEFORE_RE.sub(r'<w:t xml:space="preserve">\1\2</w:t>', xml)
        xml = _MERGE_AFTER_RE.sub(r'<w:t xml:space="preserve">\1\2</w:t>', xml)
    return xml


def denormalize_run_breaks(xml: str) -> str:
    """Write ``\\t`` / ``\\n`` inside ``<w:t>``/``<w:delText>`` back as ``<w:tab/>`` / ``<w:br/>``.

    Each text piece gets ``xml:space="preserve"`` only when it has edge
    whitespace (Word's convention); a redundant original attribute is dropped.
    """
    def split(m: re.Match) -> str:
        tag, text = m.group(1), m.group(3)
        out = []
        for piece in re.split(r'([\t\n])', text):
            if piece == '\t':
                out.append(_RUN_TAB)
            elif piece == '\n':
                out.append('<w:br/>')
            elif piece:
                space = ' xml:space="preserve"' if piece != piece.strip() else ''
                out.append(f'<w:{tag}{space}>{piece}</w:{tag}>')
        return ''.join(out)

    return _TEXT_ELEM_RE.sub(split, xml)
