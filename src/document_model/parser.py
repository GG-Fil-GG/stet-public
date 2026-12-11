"""
Document Parser - Parse DOCX files into DocumentModel.

Uses a hybrid approach:
- python-docx for standard document structure (when possible)
- lxml for direct XML access (comments, track changes, comment anchors)

This parser focuses on comments and their relationships. Full document
structure parsing will be expanded in future phases.
"""

import logging
import zipfile
from pathlib import Path
from datetime import datetime
from typing import Optional, Dict, List, Set, Tuple
from dataclasses import dataclass
import re

logger = logging.getLogger(__name__)

from lxml import etree

from .model import DocumentModel, DocumentBody, Table, TableCell
from .table_layout import grid_widths, is_header_row, row_change, row_layout
from .paragraph import Paragraph, Run, RunFormatting, RevisionType
from .comments import Comment, CommentStore, CommentAnchor, CommentParagraph
from .revisions import RevisionStore
from .serializer_common import normalize_run_breaks, strip_text_boxes, top_level_text_box_runs
from .utils import find_run_start, is_valid_para_id


def _read_document_xml(zf: zipfile.ZipFile) -> bytes:
    """``word/document.xml`` with run tabs/soft breaks as ``\\t``/``\\n`` text (H4)."""
    return normalize_run_breaks(zf.read('word/document.xml').decode('utf-8')).encode('utf-8')


# XML Namespaces used in DOCX
NS = {
    'w': 'http://schemas.openxmlformats.org/wordprocessingml/2006/main',
    'w14': 'http://schemas.microsoft.com/office/word/2010/wordml',
    'w15': 'http://schemas.microsoft.com/office/word/2012/wordml',
    'w16cid': 'http://schemas.microsoft.com/office/word/2016/wordml/cid',
    'w16': 'http://schemas.microsoft.com/office/word/2018/wordml',
    'r': 'http://schemas.openxmlformats.org/officeDocument/2006/relationships',
    'mc': 'http://schemas.openxmlformats.org/markup-compatibility/2006',
}

# Namespace URIs for attribute access
NS_W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
NS_W14 = '{http://schemas.microsoft.com/office/word/2010/wordml}'
NS_W15 = '{http://schemas.microsoft.com/office/word/2012/wordml}'
NS_W16CID = '{http://schemas.microsoft.com/office/word/2016/wordml/cid}'
NS_W16CEX = '{http://schemas.microsoft.com/office/word/2018/wordml/cex}'


def _texts_outside_text_boxes(run_elem, tag: str) -> list:
    """The run's ``w:{tag}`` texts, skipping any inside a text box (``w:txbxContent``)."""
    parts = []
    for t_elem in run_elem.iter(f'{NS_W}{tag}'):
        ancestor = t_elem.getparent()
        while ancestor is not None and ancestor is not run_elem and ancestor.tag != f'{NS_W}txbxContent':
            ancestor = ancestor.getparent()
        if t_elem.text and (ancestor is None or ancestor is run_elem):
            parts.append(t_elem.text)
    return parts


_MARK_REVISIONS = (
    ('del', 'deleted'), ('moveFrom', 'moved_from'), ('moveTo', 'moved_to'), ('ins', 'inserted'),
)


def _paragraph_style_and_mark(para_elem) -> Tuple[Optional[str], Optional[str]]:
    """The paragraph's ``pStyle`` id and pending paragraph-mark revision (M5)."""
    ppr = para_elem.find('w:pPr', NS)
    if ppr is None:
        return None, None
    style = ppr.find('w:pStyle', NS)
    style_id = style.get(f'{NS_W}val') if style is not None else None
    mark = None
    mark_rpr = ppr.find('w:rPr', NS)
    if mark_rpr is not None:
        for tag, label in _MARK_REVISIONS:
            if mark_rpr.find(f'w:{tag}', NS) is not None:
                mark = label
                break
    return style_id, mark


def parse_paragraph_styles(styles_xml: bytes) -> Dict[str, Dict]:
    """``styles.xml`` paragraph styles as ``{style_id: {"name", "type"}}`` (M5)."""
    root = etree.fromstring(styles_xml)
    styles: Dict[str, Dict] = {}
    for style in root.findall('w:style', NS):
        if style.get(f'{NS_W}type') != 'paragraph':
            continue
        style_id = style.get(f'{NS_W}styleId')
        if not style_id:
            continue
        name = style.find('w:name', NS)
        styles[style_id] = {
            'name': name.get(f'{NS_W}val') if name is not None else style_id,
            'type': 'paragraph',
        }
    return styles


def _toggle_on(rpr, tag: str) -> bool:
    el = rpr.find(tag, NS)
    return el is not None and el.get(f'{NS_W}val', 'true') not in ('0', 'false', 'off')


def _comment_display_segments(comment_elem) -> Optional[List[Dict]]:
    """Bold / italic / highlight pieces of a comment's text, for display (M3).

    Pieces join to the comment's text (every ``w:t`` in order). None when no
    piece is formatted.
    """
    segments: List[Dict] = []
    for run in comment_elem.iter(f'{NS_W}r'):
        text = ''.join(t.text or '' for t in run.findall('w:t', NS))
        if not text:
            continue
        rpr = run.find('w:rPr', NS)
        fmt = {'bold': False, 'italic': False, 'highlight': False}
        if rpr is not None:
            hl = rpr.find('w:highlight', NS)
            fmt = {
                'bold': _toggle_on(rpr, 'w:b'),
                'italic': _toggle_on(rpr, 'w:i'),
                'highlight': hl is not None and hl.get(f'{NS_W}val', 'none') != 'none',
            }
        if segments and all(segments[-1][k] == v for k, v in fmt.items()):
            segments[-1]['text'] += text
        else:
            segments.append({'text': text, **fmt})
    if not any(s['bold'] or s['italic'] or s['highlight'] for s in segments):
        return None
    return segments


@dataclass
class AnchorPosition:
    """Temporary structure for tracking anchor positions during parsing."""
    para_id: str
    para_index: int
    char_offset: int


class DocumentParser:
    """
    Parse DOCX files into DocumentModel.
    
    This parser extracts:
    - Document paragraphs with their para_ids and text
    - Comments from comments.xml
    - Threading relationships from commentsExtended.xml
    - Durable IDs from commentsIds.xml
    - UTC timestamps from commentsExtensible.xml (if present)
    - Comment anchors from document.xml
    """
    
    def __init__(self, docx_path: str | Path):
        """
        Initialize parser with path to DOCX file.
        
        Args:
            docx_path: Path to the .docx file
        """
        self.docx_path = Path(docx_path)
        if not self.docx_path.exists():
            raise FileNotFoundError(f"DOCX file not found: {docx_path}")
        self._field_code_counter = 0
        self._text_box_counter = 0
    
    def parse(self) -> DocumentModel:
        """
        Parse the DOCX file into a DocumentModel.
        
        Returns:
            A fully populated DocumentModel
        """
        model = DocumentModel(
            source_path=self.docx_path,
            created_at=datetime.now()
        )
        
        with zipfile.ZipFile(self.docx_path, 'r') as zf:
            # Parse document structure
            self._parse_document_body(zf, model)
            if 'word/styles.xml' in zf.namelist():
                try:
                    model.styles.styles = parse_paragraph_styles(zf.read('word/styles.xml'))
                except etree.XMLSyntaxError as exc:
                    logger.warning("Could not read styles.xml (%s); style names unavailable", exc)
            
            # Parse comments (if present)
            if 'word/comments.xml' in zf.namelist():
                self._parse_comments(zf, model)
                self._parse_comment_anchors(zf, model)
        
        return model
    
    def _parse_document_body(self, zf: zipfile.ZipFile, model: DocumentModel) -> None:
        """
        Parse document.xml to extract paragraphs and tables.
        
        Builds the document body structure with proper para_ids and text content.
        """
        doc_xml = _read_document_xml(zf)
        doc_root = etree.fromstring(doc_xml)
        
        body = doc_root.find('.//w:body', NS)
        if body is None:
            return
        
        # Track which paragraphs are inside tables
        table_para_ids: Set[str] = set()
        for table in body.findall('.//w:tbl', NS):
            for para in table.findall('.//w:p', NS):
                para_id = para.get(f'{NS_W14}paraId')
                if para_id:
                    table_para_ids.add(para_id)
        
        # Walk body children in order
        for child in body:
            tag_name = etree.QName(child).localname
            
            if tag_name == 'tbl':
                self._parse_table(child, model)
            elif tag_name == 'p':
                para_id = child.get(f'{NS_W14}paraId')
                if para_id and para_id in table_para_ids:
                    continue  # Skip table paragraphs at body level
                self._parse_paragraph(child, model)
    
    def _parse_paragraph(
        self, para_elem, model: DocumentModel, add_to_body: bool = True, missing_id: Optional[str] = None
    ) -> Optional[Paragraph]:
        """
        Parse a single paragraph element.
        
        Extracts:
        - para_id and text_id
        - Runs with text and formatting
        - Handles track changes (w:ins, w:del)
        - Field codes (EndNote citations, etc.)

        Table cell paragraphs (M4) pass ``add_to_body=False`` and their own
        ``missing_id`` for when the paragraph has no ``w14:paraId``.
        """
        para_id = para_elem.get(f'{NS_W14}paraId', '')
        text_id = para_elem.get(f'{NS_W14}textId', '')
        
        if not para_id:
            # Generate a placeholder ID if missing
            para_id = missing_id or f"NOID{model.body.element_count:04d}"
        
        # Extract field codes from the paragraph XML before processing runs
        field_codes = self._extract_field_codes_from_element(para_elem)
        # H17: each text box directly in the paragraph is a [TEXT_BOX_n] marker run;
        # its run XML is kept with the citations' field XML.
        box_runs = self._text_box_runs(para_elem)
        
        runs = []
        current_offset = 0
        has_moved_text = False
        
        # Process all children, handling runs, insertions, deletions
        for child in para_elem:
            tag_name = etree.QName(child).localname
            
            if tag_name == 'r' and child.find('.//w:txbxContent', NS) is not None and box_runs:
                self._text_box_counter += 1
                marker = f"[TEXT_BOX_{self._text_box_counter}]"
                field_codes[marker] = box_runs.pop(0)
                runs.append(Run(
                    text=marker,
                    formatting=self._parse_run_formatting(child),
                    start_offset=current_offset,
                    end_offset=current_offset + len(marker),
                ))
                current_offset += len(marker)
            elif tag_name == 'r':
                run = self._parse_run(child, current_offset)
                if run:
                    runs.append(run)
                    current_offset += len(run.text)
            
            elif tag_name in ('ins', 'moveTo'):
                # Moved-to text reads like an insertion, moved-from text like a deletion (M5).
                has_moved_text = has_moved_text or tag_name == 'moveTo'
                # Track change insertion - extract runs inside (and a deletion
                # nested in it: "A inserted, B deleted")
                for sub in child:
                    sub_name = etree.QName(sub).localname
                    if sub_name == 'r':
                        run = self._parse_run(sub, current_offset, RevisionType.INSERTION, child)
                        if run:
                            runs.append(run)
                            current_offset += len(run.text)
                    elif sub_name == 'del':
                        for run_elem in sub.findall('w:r', NS):
                            run = self._parse_run(run_elem, current_offset, RevisionType.DELETION, sub)
                            if run:
                                runs.append(run)
            
            elif tag_name in ('del', 'moveFrom'):
                # Track change deletion - extract runs but mark as deleted
                has_moved_text = has_moved_text or tag_name == 'moveFrom'
                for run_elem in child.findall('w:r', NS):
                    run = self._parse_run(run_elem, current_offset, RevisionType.DELETION, child)
                    if run:
                        runs.append(run)
                        # Don't advance offset for deleted text
            
            elif tag_name == 'hyperlink':
                # Extract runs from hyperlinks
                for run_elem in child.findall('w:r', NS):
                    run = self._parse_run(run_elem, current_offset)
                    if run:
                        runs.append(run)
                        current_offset += len(run.text)
        
        style_id, mark_revision = _paragraph_style_and_mark(para_elem)
        paragraph = Paragraph(
            para_id=para_id,
            text_id=text_id,
            runs=runs,
            index=model.body.element_count,
            field_codes=field_codes,
            style_id=style_id,
            mark_revision=mark_revision,
            has_moved_text=has_moved_text,
        )
        
        if field_codes:
            logger.debug("Paragraph %s: Found %d field code(s)", para_id, len(field_codes))
        
        if add_to_body:
            model.body.add_element(paragraph)
        return paragraph
    
    def _parse_run(
        self, 
        run_elem, 
        start_offset: int,
        revision_type: Optional[RevisionType] = None,
        revision_elem=None,
    ) -> Optional[Run]:
        """
        Parse a single run element.
        
        Extracts text content and formatting. ``revision_elem`` is the enclosing
        ``<w:ins>``/``<w:del>``, whose id, author and date the run records (H5).
        """
        # A text box's text belongs to its own paragraphs (not modelled), not to this run.
        text_parts = _texts_outside_text_boxes(run_elem, 't')
        # Deleted runs (inside <w:del>) carry their text in <w:delText>, not
        # <w:t>. Capture it so tracked deletions survive into the model (and can
        # be rendered struck-through); plain_text/offsets still exclude deleted
        # runs, and the serializer skips them, so round-tripping is unaffected.
        text_parts += _texts_outside_text_boxes(run_elem, 'delText')
        
        text = ''.join(text_parts)
        if not text:
            return None
        
        # Parse formatting
        formatting = self._parse_run_formatting(run_elem)
        
        run = Run(
            text=text,
            formatting=formatting,
            start_offset=start_offset,
            end_offset=start_offset + len(text),
            revision_type=revision_type
        )
        if revision_elem is not None:
            run.revision_id = revision_elem.get(f'{NS_W}id')
            run.revision_author = revision_elem.get(f'{NS_W}author')
            run.revision_date = revision_elem.get(f'{NS_W}date')
        return run
    
    def _parse_run_formatting(self, run_elem) -> RunFormatting:
        """Parse run properties (w:rPr) into RunFormatting."""
        formatting = RunFormatting()
        
        rPr = run_elem.find('w:rPr', NS)
        if rPr is None:
            return formatting
        
        # Bold
        if rPr.find('w:b', NS) is not None:
            formatting.bold = True
        
        # Italic
        if rPr.find('w:i', NS) is not None:
            formatting.italic = True
        
        # Underline
        if rPr.find('w:u', NS) is not None:
            formatting.underline = True
        
        # Strikethrough
        if rPr.find('w:strike', NS) is not None:
            formatting.strike = True
        
        # Superscript/Subscript
        vertAlign = rPr.find('w:vertAlign', NS)
        if vertAlign is not None:
            val = vertAlign.get(f'{NS_W}val', '')
            if val == 'superscript':
                formatting.superscript = True
            elif val == 'subscript':
                formatting.subscript = True
        
        highlight = rPr.find('w:highlight', NS)
        if highlight is not None and highlight.get(f'{NS_W}val', 'none') != 'none':
            formatting.highlight = highlight.get(f'{NS_W}val')
        
        # Font size
        sz = rPr.find('w:sz', NS)
        if sz is not None:
            val = sz.get(f'{NS_W}val', '')
            if val and val.isdigit():
                # Word stores font size in half-points
                formatting.font_size = int(val) / 2.0
        
        return formatting
    
    def _extract_field_codes_from_element(self, para_elem) -> Dict[str, str]:
        """
        Extract field codes (EndNote citations, etc.) from a paragraph element.
        
        Field codes in Word XML span multiple runs:
          <w:fldChar w:fldCharType="begin"/> ... <w:fldChar w:fldCharType="end"/>
        
        EndNoteXML citations use nested field codes (EN.CITE wraps EN.CITE.DATA).
        We use a stack-based approach to capture only outermost field codes,
        keeping the entire nested structure as a single unit.
        
        Returns:
            Dict mapping placeholder (e.g., "[CITATION_1]") to original field code XML
        """
        para_xml = strip_text_boxes(etree.tostring(para_elem, encoding='unicode'))
        
        begin_count = para_xml.count('w:fldCharType="begin"')
        end_count = para_xml.count('w:fldCharType="end"')
        
        if begin_count != end_count:
            return {}
        
        if begin_count == 0:
            return {}
        
        field_codes: Dict[str, str] = {}
        
        # Stack-based approach: track nesting depth to capture outermost field codes
        field_code_ranges: List[Tuple[int, int]] = []
        stack: List[int] = []
        
        for match in re.finditer(r'<w:fldChar[^>]*w:fldCharType="(begin|end)"', para_xml):
            marker_type = match.group(1)
            if marker_type == "begin":
                run_start = find_run_start(para_xml, match.start())
                if run_start != -1:
                    stack.append(run_start)
            elif marker_type == "end":
                run_end = para_xml.find('</w:r>', match.end())
                if run_end != -1 and stack:
                    run_end += len('</w:r>')
                    begin_run_start = stack.pop()
                    if not stack:
                        field_code_ranges.append((begin_run_start, run_end))
        
        if stack:
            return {}
        
        for begin_pos, end_pos in field_code_ranges:
            if begin_pos < end_pos:
                field_xml = para_xml[begin_pos:end_pos]
                
                self._field_code_counter += 1
                placeholder = f"[CITATION_{self._field_code_counter}]"
                
                field_codes[placeholder] = field_xml
                
                display_text = self._extract_field_display_text(field_xml)
                logger.debug("Found field code: '%s' -> %s", display_text, placeholder)
        
        return field_codes
    
    @staticmethod
    def _text_box_runs(para_elem) -> List[str]:
        """XML of each run holding a text box directly in the paragraph, in order (H17)."""
        if para_elem.find('.//w:txbxContent', NS) is None:
            return []
        para_xml = etree.tostring(para_elem, encoding='unicode')
        content_start = para_xml.index('>') + 1
        content = para_xml[content_start:]
        return [content[s:e] for s, e in top_level_text_box_runs(content)]

    def _extract_field_display_text(self, field_xml: str) -> str:
        """
        Extract the visible display text from a field code XML fragment.
        
        For EndNote citations, this is typically something like "[1]" or "(Author 2023)".
        A text box (H17) has none.
        """
        # Find all text content within the field code (in <w:t> elements)
        text_matches = re.findall(r'<w:t[^>]*>([^<]*)</w:t>', strip_text_boxes(field_xml))
        return ''.join(text_matches)
    
    def _parse_table(self, table_elem, model: DocumentModel) -> None:
        """
        Parse a table element: rows of cells, each cell holding every paragraph
        directly in it, parsed as body paragraphs are (M4). A nested table's
        paragraphs are not modelled.
        """
        rows = []
        row_changes = []
        header_rows = []
        table_number = model.body.element_count
        
        for r, row_elem in enumerate(table_elem.findall('w:tr', NS)):
            row_cells = []
            for c, layout in enumerate(row_layout(row_elem)):
                paragraphs = []
                for p, para_elem in enumerate(layout.tc.findall('w:p', NS)):
                    missing_id = f"NOID{table_number:04d}R{r}C{c}P{p}"
                    paragraphs.append(
                        self._parse_paragraph(para_elem, model, add_to_body=False, missing_id=missing_id)
                    )
                row_cells.append(TableCell(
                    paragraphs=paragraphs, grid_col=layout.grid_col, span=layout.span, v_merge=layout.v_merge,
                ))
            
            if row_cells:
                if is_header_row(row_elem):
                    header_rows.append(len(rows))
                rows.append(row_cells)
                row_changes.append(row_change(row_elem))
        
        if rows:
            table = Table(
                rows=rows, index=model.body.element_count, row_changes=row_changes,
                header_rows=header_rows, grid_width=len(grid_widths(table_elem)),
            )
            model.body.add_element(table)
    
    def _parse_comments(self, zf: zipfile.ZipFile, model: DocumentModel) -> None:
        """
        Parse all comment-related XML files.
        
        This handles Word's 4-file comment system:
        - comments.xml: Comment content and basic metadata
        - commentsExtended.xml: Threading (paraIdParent) and resolved status
        - commentsIds.xml: Durable IDs
        - commentsExtensible.xml: UTC timestamps
        """
        # Step 1: Parse comments.xml for basic comment data
        comments_xml = zf.read('word/comments.xml')
        comments_root = etree.fromstring(comments_xml)
        
        # Temporary storage for building relationships
        comment_data: Dict[str, Comment] = {}
        para_id_to_comment: Dict[str, Comment] = {}
        
        for comment_elem in comments_root.findall('.//w:comment', NS):
            comment_id = comment_elem.get(f'{NS_W}id')
            if not comment_id:
                continue
            
            # Basic metadata
            author = comment_elem.get(f'{NS_W}author', 'Unknown')
            initials = comment_elem.get(f'{NS_W}initials', '')
            date_str = comment_elem.get(f'{NS_W}date', '')
            
            # Parse date
            date = None
            if date_str:
                try:
                    date = datetime.fromisoformat(date_str.replace('Z', '+00:00'))
                except ValueError:
                    pass
            
            # Extract comment text and para_ids.
            text_parts = []
            comment_para_id = ''
            comment_para_ids: List[str] = []

            # A comment body can span several paragraphs. We keep the LAST
            # paraId as Comment.para_id (what Stet writes), but we must index
            # EVERY paragraph's paraId below: the auxiliary files
            # (commentsExtended/commentsIds) may key on any of them, not
            # necessarily the last, so indexing only the last loses the lookup.
            comment_paras = comment_elem.findall('.//w:p', NS)
            for para in comment_paras:
                para_id = para.get(f'{NS_W14}paraId')
                if para_id:
                    comment_para_id = para_id  # last wins -> Comment.para_id
                    comment_para_ids.append(para_id)
            
            # Extract text
            for t_elem in comment_elem.findall('.//w:t', NS):
                if t_elem.text:
                    text_parts.append(t_elem.text)
            
            text = ''.join(text_parts)
            
            # Create comment object
            comment = Comment(
                comment_id=comment_id,
                para_id=comment_para_id,
                text=text,
                author=author,
                author_initials=initials,
                date=date,
                display_segments=_comment_display_segments(comment_elem),
            )
            
            comment_data[comment_id] = comment
            # Index every paragraph paraId -> comment, case-insensitively (Word
            # can emit the same hex value in mixed case across the aux files).
            for pid in comment_para_ids:
                para_id_to_comment[pid.lower()] = comment
        
        # Step 2: Parse commentsExtended.xml for threading and resolved status
        if 'word/commentsExtended.xml' in zf.namelist():
            self._parse_comments_extended(zf, para_id_to_comment)
        
        # Step 3: Parse commentsIds.xml for durable IDs (must precede step 4,
        # which joins on the durable id).
        if 'word/commentsIds.xml' in zf.namelist():
            self._parse_comments_ids(zf, para_id_to_comment)
        
        # Step 4: Parse commentsExtensible.xml for UTC timestamps, keyed on the
        # durable id resolved in step 3.
        if 'word/commentsExtensible.xml' in zf.namelist():
            durable_id_to_comment = {
                c.durable_id.lower(): c
                for c in comment_data.values()
                if c.durable_id
            }
            self._parse_comments_extensible(zf, durable_id_to_comment)
        
        # Add all comments to model's CommentStore
        for comment in comment_data.values():
            model.comments.add_comment(comment)
    
    def _parse_comments_extended(
        self, 
        zf: zipfile.ZipFile,
        para_id_to_comment: Dict[str, Comment]
    ) -> None:
        """
        Parse commentsExtended.xml for threading and resolved status.
        
        This file contains:
        - w15:paraId: Links to one of the comment's paragraph paraIds
        - w15:paraIdParent: Parent comment's paraId (for threading)
        - w15:done: Resolved status (0 or 1)

        Entries are matched by paraId only (case-insensitive, against every
        comment paragraph indexed in :meth:`_parse_comments`). An entry whose
        paraId cannot be resolved is skipped: guessing by file position can land
        a resolved flag or a reply relationship on the wrong comment.
        """
        extended_xml = zf.read('word/commentsExtended.xml')
        extended_root = etree.fromstring(extended_xml)

        for comment_ex in extended_root.iter():
            if etree.QName(comment_ex).localname != 'commentEx':
                continue

            w15_para_id = comment_ex.get(f'{NS_W15}paraId')
            if not w15_para_id:
                continue

            comment = para_id_to_comment.get(w15_para_id.lower())
            if not comment:
                continue

            # Set resolved status
            comment.is_resolved = comment_ex.get(f'{NS_W15}done', '0') == '1'

            # Set parent relationship (flat threading: parent is always root)
            para_id_parent = comment_ex.get(f'{NS_W15}paraIdParent')
            if para_id_parent:
                parent_comment = para_id_to_comment.get(para_id_parent.lower())
                if parent_comment:
                    comment.parent_para_id = parent_comment.para_id
    
    def _parse_comments_ids(
        self, 
        zf: zipfile.ZipFile,
        para_id_to_comment: Dict[str, Comment]
    ) -> None:
        """
        Parse commentsIds.xml for durable IDs.
        
        Durable IDs persist across document saves and are used for
        cross-document comment tracking.
        """
        ids_xml = zf.read('word/commentsIds.xml')
        ids_root = etree.fromstring(ids_xml)
        
        for comment_id_elem in ids_root.iter():
            if etree.QName(comment_id_elem).localname == 'commentId':
                # commentsIds.xml uses w16cid namespace for both paraId and durableId
                para_id = comment_id_elem.get(f'{NS_W16CID}paraId')
                durable_id = comment_id_elem.get(f'{NS_W16CID}durableId')
                
                if para_id and durable_id:
                    comment = para_id_to_comment.get(para_id.lower())
                    if comment:
                        comment.durable_id = durable_id
    
    def _parse_comments_extensible(
        self, 
        zf: zipfile.ZipFile,
        durable_id_to_comment: Dict[str, Comment]
    ) -> None:
        """
        Parse commentsExtensible.xml for UTC timestamps.

        Entries are keyed on ``w16cex:durableId`` (NOT ``w15:paraId``) and carry
        ``w16cex:dateUtc`` — matching what the serializer writes. We join the
        durable id back to the comment resolved in commentsIds.xml. The
        ``w:date`` in comments.xml remains the timestamp Word displays; this
        fills ``Comment.date_utc`` with the precise UTC value when present.
        """
        try:
            extensible_xml = zf.read('word/commentsExtensible.xml')
            extensible_root = etree.fromstring(extensible_xml)
            
            for comment_ext in extensible_root.iter():
                if etree.QName(comment_ext).localname != 'commentExtensible':
                    continue

                durable_id = comment_ext.get(f'{NS_W16CEX}durableId')
                date_utc_str = comment_ext.get(f'{NS_W16CEX}dateUtc')
                if not (durable_id and date_utc_str):
                    continue

                comment = durable_id_to_comment.get(durable_id.lower())
                if not comment:
                    continue

                try:
                    comment.date_utc = datetime.fromisoformat(
                        date_utc_str.replace('Z', '+00:00')
                    )
                except ValueError:
                    pass
        except Exception:
            # commentsExtensible.xml is optional and may have issues
            pass
    
    def _parse_comment_anchors(self, zf: zipfile.ZipFile, model: DocumentModel) -> None:
        """
        Parse comment anchors.

        Finds commentRangeStart/commentRangeEnd pairs in word/document.xml and
        maps them to character positions within body paragraphs. Ranges that
        live in word/footnotes.xml or word/endnotes.xml have no body paragraph,
        so they are mapped to the body paragraph at the note's reference mark
        (see :meth:`_anchor_note_comments`) — otherwise a comment on note text
        would have no target paragraph at all.
        """
        doc_xml = _read_document_xml(zf)
        doc_root = etree.fromstring(doc_xml)
        
        # Build para_id -> paragraph mapping
        para_id_to_para: Dict[str, Paragraph] = {}
        for para in model.body.iter_paragraphs():
            para_id_to_para[para.para_id] = para
        
        # Find all comment ranges
        # Structure: track (comment_id -> start_info, end_info)
        comment_ranges: Dict[str, Dict] = {}
        # (kind, note_id) -> (body_para_id, char_offset) of the reference mark
        note_ref_positions: Dict[tuple[str, str], tuple[str, int]] = {}
        
        all_paras = doc_root.findall('.//w:p', NS)
        
        for para_elem in all_paras:
            para_id = para_elem.get(f'{NS_W14}paraId', '')
            if not para_id or para_id not in para_id_to_para:
                continue
            
            # Track character position as we walk through elements
            char_pos = 0
            
            for child in para_elem.iter():
                tag_name = etree.QName(child).localname
                if next(child.iterancestors(f'{NS_W}txbxContent'), None) is not None:
                    continue
                
                if tag_name == 'commentRangeStart':
                    comment_id = child.get(f'{NS_W}id')
                    if comment_id:
                        if comment_id not in comment_ranges:
                            comment_ranges[comment_id] = {}
                        comment_ranges[comment_id]['start_para_id'] = para_id
                        comment_ranges[comment_id]['start_offset'] = char_pos
                
                elif tag_name == 'commentRangeEnd':
                    comment_id = child.get(f'{NS_W}id')
                    if comment_id:
                        if comment_id not in comment_ranges:
                            comment_ranges[comment_id] = {}
                        comment_ranges[comment_id]['end_para_id'] = para_id
                        comment_ranges[comment_id]['end_offset'] = char_pos
                
                elif tag_name == 'footnoteReference':
                    note_id = child.get(f'{NS_W}id')
                    if note_id:
                        note_ref_positions[('footnote', note_id)] = (para_id, char_pos)
                
                elif tag_name == 'endnoteReference':
                    note_id = child.get(f'{NS_W}id')
                    if note_id:
                        note_ref_positions[('endnote', note_id)] = (para_id, char_pos)
                
                elif tag_name == 't':
                    # Only count text in non-deleted runs
                    parent = child.getparent()
                    if parent is not None:
                        grandparent = parent.getparent()
                        # Skip text inside w:del
                        if grandparent is not None and etree.QName(grandparent).localname == 'del':
                            continue
                    if child.text:
                        char_pos += len(child.text)
        
        # Create anchors for body-anchored comments
        for comment_id, range_info in comment_ranges.items():
            comment = model.comments.get_comment(comment_id)
            if not comment:
                continue
            
            start_para_id = range_info.get('start_para_id')
            start_offset = range_info.get('start_offset', 0)
            end_para_id = range_info.get('end_para_id')
            end_offset = range_info.get('end_offset', 0)
            
            if start_para_id:
                anchor = CommentAnchor(
                    comment_id=comment_id,
                    para_id=start_para_id,
                    start_offset=start_offset,
                    # Relative to end_para_id when the range ends in another paragraph (H10).
                    end_offset=end_offset if end_para_id else start_offset,
                    end_para_id=end_para_id if end_para_id != start_para_id else None
                )
                comment.anchor = anchor

        # Map any remaining (note-anchored) comments to their body reference.
        self._anchor_note_comments(zf, model, note_ref_positions)

    def _anchor_note_comments(
        self,
        zf: zipfile.ZipFile,
        model: DocumentModel,
        note_ref_positions: Dict[tuple[str, str], tuple[str, int]],
    ) -> None:
        """
        Anchor comments whose range lives in a footnote or endnote.

        A comment range inside word/footnotes.xml / word/endnotes.xml has no
        paragraph in the body model, so the comment is placed at the note's
        reference mark in the body (the position recorded while walking
        document.xml). Comments already anchored in the body are left untouched.
        """
        note_parts = (
            ('footnote', 'word/footnotes.xml'),
            ('endnote', 'word/endnotes.xml'),
        )
        for kind, part_name in note_parts:
            if part_name not in zf.namelist():
                continue
            try:
                note_root = etree.fromstring(zf.read(part_name))
            except Exception:
                # Note parts are optional; never let a bad one break parsing.
                continue

            for note_elem in note_root.iter():
                if etree.QName(note_elem).localname != kind:
                    continue
                note_id = note_elem.get(f'{NS_W}id')
                if not note_id:
                    continue
                ref = note_ref_positions.get((kind, note_id))
                if ref is None:
                    # Separator/continuation notes are never referenced.
                    continue
                ref_para_id, ref_offset = ref

                for child in note_elem.iter():
                    if etree.QName(child).localname != 'commentRangeStart':
                        continue
                    comment_id = child.get(f'{NS_W}id')
                    if not comment_id:
                        continue
                    comment = model.comments.get_comment(comment_id)
                    if not comment or comment.anchor is not None:
                        continue
                    comment.anchor = CommentAnchor(
                        comment_id=comment_id,
                        para_id=ref_para_id,
                        start_offset=ref_offset,
                        end_offset=ref_offset,
                        end_para_id=None,
                    )


def parse_docx(docx_path: str | Path) -> DocumentModel:
    """
    Convenience function to parse a DOCX file.
    
    Args:
        docx_path: Path to the .docx file
        
    Returns:
        A populated DocumentModel
    """
    parser = DocumentParser(docx_path)
    return parser.parse()
