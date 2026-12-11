"""Structural checks on a saved document.xml that Word treats as corruption (H8).

Well-formed XML is not enough: Word asks to repair a file with a ``w:del``
nested in a ``w:del``, live text or field instructions inside a deletion, or
unbalanced complex fields.
"""

from lxml import etree

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _ancestor_tags(el) -> list[str]:
    return [a.tag for a in el.iterancestors()]


def structural_problems(document_xml: str) -> list[str]:
    root = etree.fromstring(document_xml.encode("utf-8"))
    problems = []
    for el in root.iter(f"{W}del"):
        if f"{W}del" in _ancestor_tags(el):
            problems.append("w:del nested inside w:del")
    for el in root.iter(f"{W}t"):
        ancestors = _ancestor_tags(el)
        if f"{W}del" in ancestors:
            # A deleted text box keeps its own text as w:t, as Word writes it (H17).
            nearest = next(t for t in ancestors if t in (f"{W}del", f"{W}ins", f"{W}txbxContent"))
            if nearest == f"{W}del":
                problems.append("w:t inside w:del (must be w:delText)")
    for el in root.iter(f"{W}instrText"):
        if f"{W}del" in _ancestor_tags(el):
            problems.append("w:instrText inside w:del (must be w:delInstrText)")
    depth = 0
    for el in root.iter(f"{W}fldChar"):
        kind = el.get(f"{W}fldCharType")
        if kind == "begin":
            depth += 1
        elif kind == "end":
            depth -= 1
            if depth < 0:
                problems.append("field end without begin")
                depth = 0
    if depth:
        problems.append("unclosed field")
    return problems


_ID_PARTS = {
    "word/commentsIds.xml": (r'w16cid:durableId="\{?([0-9A-Fa-f]+)\}?"', 0x7FFFFFFF),
    "word/commentsExtensible.xml": (r'w16cex:durableId="\{?([0-9A-Fa-f]+)\}?"', 0x7FFFFFFF),
    "word/document.xml": (r'w14:textId="([0-9A-Fa-f]+)"', 0x80000000),
    "word/comments.xml": (r'w14:textId="([0-9A-Fa-f]+)"', 0x80000000),
}


def out_of_range_ids(output_docx, source_docx=None) -> list[str]:
    """New comment durableIds and textIds in a saved file outside Word's range (H18).

    An id is checked only if ``source_docx`` does not already have it (a save
    repairs Stet's out-of-range durableIds, which gives them new values).
    """
    import re
    import zipfile

    def read(path, name):
        with zipfile.ZipFile(path) as z:
            return z.read(name).decode("utf-8") if name in z.namelist() else ""

    problems = []
    for name, (pattern, limit) in _ID_PARTS.items():
        values = re.findall(pattern, read(output_docx, name))
        if source_docx is not None:
            before = {v.upper() for v in re.findall(pattern, read(source_docx, name))}
            values = [v for v in values if v.upper() not in before]
        problems += [f"{name}: {v}" for v in values if not 0 < int(v, 16) < limit]
    return problems
