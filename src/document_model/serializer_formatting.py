"""HTML/formatting-to-Word-runs conversion."""

import html
import logging
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

logger = logging.getLogger(__name__)

from .paragraph import RunFormatting

from .serializer_common import _TAG_ATTRS, _sanitize_for_xml, element_end, first_element

_ZERO_WIDTH_MARKERS = (
    'bookmarkStart', 'bookmarkEnd',
    'moveFromRangeStart', 'moveFromRangeEnd', 'moveToRangeStart', 'moveToRangeEnd',
)
_COMMENT_MARKERS = ('commentRangeStart', 'commentRangeEnd')
_SCAN_RE = re.compile(
    r'<w:(pPr|del|ins|r|moveFrom|moveTo|' + '|'.join(_ZERO_WIDTH_MARKERS + _COMMENT_MARKERS) + r')\b'
    + _TAG_ATTRS + r'(/?)>|</w:ins>'
)


class SerializerFormattingMixin:
    """Mixin providing serializer methods."""

    def _extract_runs_with_formatting(self, para_content: str) -> List[Dict]:
        """
        Extract runs from paragraph content with their formatting.
        
        Returns a list of dicts, each containing:
        - 'text': The text content of the run
        - 'rPr': The run properties XML (formatting)
        - 'start_pos': Character position where this run starts
        - 'end_pos': Character position where this run ends
        - 'in_field': True if the run is a field's display text (e.g. a citation)
        
        - 'ins_open' / 'ins_key': the existing ``<w:ins …>`` open tag wrapping the
          run and an index identifying that element (``None`` outside one)

        This allows mapping diff operations back to original runs and preserving formatting.
        """
        return self._scan_paragraph_content(para_content)[0]

    def _scan_paragraph_content(
        self, para_content: str, skip_text_boxes: bool = False
    ) -> Tuple[List[Dict], List[Dict]]:
        """Walk a ``<w:p>``'s content into visible runs and zero-width items (H5).

        ``skip_text_boxes``: a run holding a text box directly in the paragraph is
        left out, because the paragraph's ``[TEXT_BOX_n]`` marker writes it back (H17).

        Returns ``(runs, zero_width)``. ``runs`` is as documented on
        ``_extract_runs_with_formatting``. ``zero_width`` lists elements that carry
        no visible text but must survive a rebuild in place: existing ``<w:del>``
        blocks, move blocks and bookmarks, as ``{'pos', 'xml', 'ins_open'}`` with
        ``pos`` the visible-text offset they sit at. ``w:pPr`` is skipped (the
        caller copies it), as are reference runs and comment ranges that open and
        close in this paragraph (handled by the anchor code). The single
        ``commentRange*`` marker of a range spanning paragraphs is zero-width.
        """
        runs: List[Dict] = []
        zero_width: List[Dict] = []
        current_pos = 0
        field_depth = 0
        ins_open: Optional[str] = None
        ins_key: Optional[int] = None
        ins_count = 0
        comment_markers: List[Tuple[str, str, Dict]] = []
        pos = 0
        while True:
            m = _SCAN_RE.search(para_content, pos)
            if not m:
                break
            if m.group(0) == '</w:ins>':
                ins_open = ins_key = None
                pos = m.end()
                continue
            tag = m.group(1)
            if m.group(2):  # self-closing (bookmarks, move ranges, comment ranges)
                if tag in _COMMENT_MARKERS:
                    cid = re.search(r'w:id="([^"]*)"', m.group(0))
                    item = {'pos': current_pos, 'xml': m.group(0), 'ins_open': ins_open, 'ins_key': ins_key}
                    comment_markers.append((tag, cid.group(1) if cid else '', item))
                    zero_width.append(item)
                elif tag in _ZERO_WIDTH_MARKERS and field_depth == 0:
                    zero_width.append({'pos': current_pos, 'xml': m.group(0), 'ins_open': ins_open, 'ins_key': ins_key})
                pos = m.end()
                continue
            if tag == 'ins':
                ins_count += 1
                ins_open, ins_key = m.group(0), ins_count
                pos = m.end()
                continue
            end = element_end(para_content, m.start(), tag)
            if end == -1:
                break
            if tag != 'r':
                # Inside a field, the field's own XML (restored whole) carries it
                if tag != 'pPr' and field_depth == 0:
                    zero_width.append({
                        'pos': current_pos, 'xml': para_content[m.start():end],
                        'ins_open': ins_open, 'ins_key': ins_key,
                    })
                pos = end
                continue

            run_xml = para_content[m.start():end]
            pos = end

            # A text box: its text is not the paragraph's, so the run goes back whole
            if '<w:txbxContent' in run_xml:
                if skip_text_boxes and ins_open is None:
                    continue
                zero_width.append({'pos': current_pos, 'xml': run_xml, 'ins_open': ins_open, 'ins_key': ins_key})
                continue

            field_depth += run_xml.count('w:fldCharType="begin"')
            field_depth -= run_xml.count('w:fldCharType="end"')

            # Skip commentReference / annotationRef runs (no visible text)
            if '<w:commentReference' in run_xml or '<w:annotationRef' in run_xml:
                continue

            rPr = first_element(run_xml, 'rPr')
            run_text = ''.join(re.findall(r'<w:t[^>]*>([^<]*)</w:t>', run_xml))
            if not run_text:
                # Page breaks, footnote references, drawings, symbols. Field-code
                # runs are restored from the paragraph's field codes instead.
                if field_depth == 0 and 'w:fldChar' not in run_xml and 'w:instrText' not in run_xml:
                    zero_width.append({'pos': current_pos, 'xml': run_xml, 'ins_open': ins_open, 'ins_key': ins_key})
                continue
            if run_text:
                runs.append({
                    'text': run_text,
                    'rPr': rPr,
                    'formatting': self._parse_rPr_to_formatting_set(rPr),
                    'start_pos': current_pos,
                    'end_pos': current_pos + len(run_text),
                    'in_field': field_depth > 0,
                    'ins_open': ins_open,
                    'ins_key': ins_key,
                })
                current_pos += len(run_text)
        tags_by_id: Dict[str, set] = {}
        for tag, cid, _item in comment_markers:
            tags_by_id.setdefault(cid, set()).add(tag)
        paired = {id(item) for _tag, cid, item in comment_markers if len(tags_by_id[cid]) > 1}
        return runs, [z for z in zero_width if id(z) not in paired]

    def _inherited_rpr_for_insert(
        self,
        original_runs: List[Dict],
        orig_pos: int,
        replaced_pos: Optional[int] = None,
    ) -> str:
        """Return the ``<w:rPr>`` a plain-text insertion at ``orig_pos`` should carry.

        Mirrors typing in Word: a replacement takes the formatting of the first
        replaced character; a pure insertion takes the formatting of the run it
        lands in, or of the preceding run at a boundary (following run at the
        paragraph start). Field display runs and superscript/subscript runs are
        never inherited from, so text typed next to a citation marker or
        footnote reference does not become superscript.
        """
        def run_at(pos: int) -> Optional[Dict]:
            for run in original_runs:
                if run['start_pos'] <= pos < run['end_pos']:
                    return run
            return None

        def usable(run: Optional[Dict]) -> bool:
            return (
                run is not None
                and not run.get('in_field')
                and not ({'superscript', 'subscript'} & run.get('formatting', set()))
            )

        candidates: List[Optional[Dict]] = []
        if replaced_pos is not None:
            candidates.append(run_at(replaced_pos))
        before = run_at(orig_pos - 1) if orig_pos > 0 else None
        after = run_at(orig_pos)
        if before is not None and before is after:
            candidates.append(before)
        else:
            candidates.extend([before, after])

        for run in candidates:
            if usable(run):
                return self._strip_rpr_for_insert(run['rPr'])
        return ''

    @staticmethod
    def _strip_rpr_for_insert(rpr: str) -> str:
        """Drop tracked-format history and vertical alignment from an inherited rPr."""
        if not rpr:
            return ''
        rpr = re.sub(r'<w:rPrChange\b.*?</w:rPrChange>', '', rpr, flags=re.DOTALL)
        rpr = re.sub(r'<w:vertAlign\b[^>]*/>', '', rpr)
        if re.fullmatch(r'<w:rPr[^>]*>\s*</w:rPr>', rpr):
            return ''
        return rpr
    
    def _parse_rPr_to_formatting_set(self, rPr_xml: str) -> set:
        """
        Parse Word run properties XML into a set of formatting flags.
        
        Returns a set containing any of: 'bold', 'italic', 'underline', 'superscript', 'subscript'
        """
        formatting = set()
        if not rPr_xml:
            return formatting
        
        # Check for bold
        if '<w:b/>' in rPr_xml or '<w:b ' in rPr_xml:
            formatting.add('bold')
        
        # Check for italic
        if '<w:i/>' in rPr_xml or '<w:i ' in rPr_xml:
            formatting.add('italic')
        
        # Check for underline
        if '<w:u ' in rPr_xml or '<w:u/>' in rPr_xml:
            formatting.add('underline')
        
        # Check for superscript/subscript via vertAlign
        if 'w:val="superscript"' in rPr_xml:
            formatting.add('superscript')
        elif 'w:val="subscript"' in rPr_xml:
            formatting.add('subscript')
        
        return formatting
    
    def _formatting_set_to_rPr_xml(self, formatting: set) -> str:
        """
        Convert a formatting set to Word run properties XML.
        
        Args:
            formatting: Set containing any of: 'bold', 'italic', 'underline', 'superscript', 'subscript'
            
        Returns:
            XML string for <w:rPr> content (without the rPr tags themselves)
        """
        parts = []
        if 'bold' in formatting:
            parts.append('<w:b/>')
        if 'italic' in formatting:
            parts.append('<w:i/>')
        if 'underline' in formatting:
            parts.append('<w:u w:val="single"/>')
        if 'superscript' in formatting:
            parts.append('<w:vertAlign w:val="superscript"/>')
        elif 'subscript' in formatting:
            parts.append('<w:vertAlign w:val="subscript"/>')
        return ''.join(parts)
    
    def _generate_rPrChange_run(
        self,
        text: str,
        old_formatting: set,
        new_formatting: set,
        rev_id: int,
        author: str,
        timestamp: str,
        rsid: str
    ) -> str:
        """
        Generate a Word run with tracked formatting change using <w:rPrChange>.
        
        This is used when text content is identical but formatting differs.
        The run will show the NEW formatting but record the OLD formatting
        inside <w:rPrChange> for tracking.
        
        Args:
            text: The text content
            old_formatting: Set of formatting flags from original text
            new_formatting: Set of formatting flags from revised text
            rev_id: Revision ID for the change
            author: Author name
            timestamp: ISO timestamp
            rsid: Revision Save ID
            
        Returns:
            Word XML string for the run with tracked formatting change
        """
        safe_author = html.escape(author)
        safe_text = html.escape(_sanitize_for_xml(text))

        # Build the new formatting properties
        new_rPr_content = self._formatting_set_to_rPr_xml(new_formatting)
        
        # Build the old formatting properties (stored in rPrChange)
        old_rPr_content = self._formatting_set_to_rPr_xml(old_formatting)
        
        # Construct the rPrChange element
        rPrChange = (
            f'<w:rPrChange w:id="{rev_id}" w:author="{safe_author}" w:date="{timestamp}">'
            f'<w:rPr>{old_rPr_content}</w:rPr>'
            f'</w:rPrChange>'
        )
        
        # Build the complete run
        # The rPr contains: new formatting + rPrChange (which contains old formatting)
        run = (
            f'<w:r w:rsidR="{rsid}">'
            f'<w:rPr>{new_rPr_content}{rPrChange}</w:rPr>'
            f'<w:t xml:space="preserve">{safe_text}</w:t>'
            f'</w:r>'
        )
        
        return run
    
    def _parse_html_formatting_segments(self, html_text: str) -> List[Tuple[str, set]]:
        """
        Parse HTML text into segments with their formatting.
        
        Extracts text and its formatting (bold, italic, etc.) from HTML.
        
        Args:
            html_text: HTML string (e.g., "<b>bold</b> normal <i>italic</i>")
            
        Returns:
            List of (text, formatting_set) tuples
        """
        segments = []
        
        if not html_text:
            return segments
        
        # Use regex to parse HTML tags and text
        # Track current formatting state
        current_formatting = set()
        current_text = []
        
        # Simple state machine to parse HTML
        pos = 0
        while pos < len(html_text):
            # Check for opening tags
            tag_match = re.match(r'<(b|i|u|s|sub|sup|strong|em)(?:\s[^>]*)?>', html_text[pos:], re.IGNORECASE)
            if tag_match:
                # Flush current text if any
                if current_text:
                    text = ''.join(current_text)
                    if text:
                        segments.append((text, current_formatting.copy()))
                    current_text = []
                
                # Add formatting
                tag_name = tag_match.group(1).lower()
                if tag_name in ('b', 'strong'):
                    current_formatting.add('bold')
                elif tag_name in ('i', 'em'):
                    current_formatting.add('italic')
                elif tag_name == 'u':
                    current_formatting.add('underline')
                elif tag_name == 's':
                    current_formatting.add('strike')
                elif tag_name == 'sup':
                    current_formatting.add('superscript')
                elif tag_name == 'sub':
                    current_formatting.add('subscript')
                
                pos += len(tag_match.group(0))
                continue
            
            # Check for closing tags
            close_match = re.match(r'</(b|i|u|s|sub|sup|strong|em)>', html_text[pos:], re.IGNORECASE)
            if close_match:
                # Flush current text if any
                if current_text:
                    text = ''.join(current_text)
                    if text:
                        segments.append((text, current_formatting.copy()))
                    current_text = []
                
                # Remove formatting
                tag_name = close_match.group(1).lower()
                if tag_name in ('b', 'strong'):
                    current_formatting.discard('bold')
                elif tag_name in ('i', 'em'):
                    current_formatting.discard('italic')
                elif tag_name == 'u':
                    current_formatting.discard('underline')
                elif tag_name == 's':
                    current_formatting.discard('strike')
                elif tag_name == 'sup':
                    current_formatting.discard('superscript')
                elif tag_name == 'sub':
                    current_formatting.discard('subscript')
                
                pos += len(close_match.group(0))
                continue
            
            # Check for other tags (skip them, but preserve their text content)
            other_tag_match = re.match(r'<[^>]+>', html_text[pos:])
            if other_tag_match:
                pos += len(other_tag_match.group(0))
                continue
            
            # Check for HTML entities
            entity_match = re.match(r'&(amp|lt|gt|quot|apos|#\d+|#x[0-9a-fA-F]+);', html_text[pos:])
            if entity_match:
                entity = entity_match.group(0)
                # Decode common entities
                decoded = html.unescape(entity)
                current_text.append(decoded)
                pos += len(entity)
                continue
            
            # Regular character
            current_text.append(html_text[pos])
            pos += 1
        
        # Flush remaining text
        if current_text:
            text = ''.join(current_text)
            if text:
                segments.append((text, current_formatting.copy()))
        
        return segments
    
    def _get_formatting_at_position(
        self,
        formatting_segments: List[Tuple[str, set]],
        position: int
    ) -> set:
        """
        Get the formatting that applies at a given character position.
        
        Args:
            formatting_segments: List of (text, formatting_set) from _parse_html_formatting_segments
            position: Character position (0-based)
            
        Returns:
            Set of formatting flags at that position
        """
        current_pos = 0
        for text, formatting in formatting_segments:
            seg_end = current_pos + len(text)
            if current_pos <= position < seg_end:
                return formatting
            current_pos = seg_end
        
        # Position beyond text - return empty formatting
        return set()
    
    def _generate_runs_for_text_range(
        self,
        original_runs: List[Dict],
        text: str,
        start_pos: int,
        rsid: str,
        is_delete: bool = False
    ) -> str:
        """
        Generate Word runs for a text range, preserving original formatting.
        
        If is_delete is True, wraps runs in <w:del> elements.
        Returns the XML string for the runs.
        """
        result_parts = []
        text_pos = 0
        orig_pos = start_pos
        
        while text_pos < len(text):
            # Find which original run covers this position
            matching_run = None
            for run in original_runs:
                if run['start_pos'] <= orig_pos < run['end_pos']:
                    matching_run = run
                    break
            
            if matching_run:
                # Calculate how much text we can take from this run
                run_remaining = matching_run['end_pos'] - orig_pos
                text_remaining = len(text) - text_pos
                chunk_len = min(run_remaining, text_remaining)
                
                chunk_text = text[text_pos:text_pos + chunk_len]
                safe_text = html.escape(_sanitize_for_xml(chunk_text))
                rPr = matching_run['rPr']
                
                if is_delete:
                    run_xml = (
                        f'<w:r w:rsidDel="{rsid}">'
                        f'{rPr}'
                        f'<w:delText xml:space="preserve">{safe_text}</w:delText>'
                        f'</w:r>'
                    )
                else:
                    run_xml = (
                        f'<w:r w:rsidR="{rsid}">'
                        f'{rPr}'
                        f'<w:t xml:space="preserve">{safe_text}</w:t>'
                        f'</w:r>'
                    )
                
                result_parts.append(run_xml)
                text_pos += chunk_len
                orig_pos += chunk_len
            else:
                # No matching run found - use plain formatting for remaining text
                remaining_text = text[text_pos:]
                safe_text = html.escape(_sanitize_for_xml(remaining_text))
                
                if is_delete:
                    run_xml = (
                        f'<w:r w:rsidDel="{rsid}">'
                        f'<w:delText xml:space="preserve">{safe_text}</w:delText>'
                        f'</w:r>'
                    )
                else:
                    run_xml = (
                        f'<w:r w:rsidR="{rsid}">'
                        f'<w:t xml:space="preserve">{safe_text}</w:t>'
                        f'</w:r>'
                    )
                
                result_parts.append(run_xml)
                break
        
        return ''.join(result_parts)
    
    def _generate_equal_runs_with_formatting(
        self,
        original_runs: List[Dict],
        text: str,
        original_start_pos: int,
        revised_start_pos: int,
        revised_formatting_segments: List[Tuple[str, set]],
        rsid: str,
        author: str,
        timestamp: str,
        next_rev_id: int
    ) -> str:
        """
        Generate runs for EQUAL text, checking for formatting changes.
        
        For each character position:
        - Get original formatting from original_runs
        - Get revised formatting from revised_formatting_segments
        - If different, generate rPrChange; otherwise preserve original run
        
        Args:
            original_runs: Original runs with formatting
            text: The EQUAL text
            original_start_pos: Position in original text
            revised_start_pos: Position in revised text
            revised_formatting_segments: Parsed HTML formatting
            rsid: Revision save ID
            author: Author name (already escaped)
            timestamp: ISO timestamp string
            next_rev_id: Next available revision ID
            
        Returns:
            XML string for the runs (may contain rPrChange elements)
        """
        result_parts = []
        text_pos = 0
        orig_pos = original_start_pos
        rev_pos = revised_start_pos
        current_rev_id = next_rev_id
        
        while text_pos < len(text):
            # Find which original run covers this position
            matching_run = None
            for run in original_runs:
                if run['start_pos'] <= orig_pos < run['end_pos']:
                    matching_run = run
                    break
            
            if matching_run:
                # Calculate how much text we can take from this run
                run_remaining = matching_run['end_pos'] - orig_pos
                text_remaining = len(text) - text_pos
                
                # Also check formatting boundaries in revised text
                # Find the extent of consistent formatting in revised text
                revised_formatting = self._get_formatting_at_position(
                    revised_formatting_segments, rev_pos
                )
                
                # Find how far this formatting extends
                formatting_extent = 1
                for i in range(1, text_remaining + 1):
                    if self._get_formatting_at_position(revised_formatting_segments, rev_pos + i) != revised_formatting:
                        break
                    formatting_extent = i + 1
                
                chunk_len = min(run_remaining, text_remaining, formatting_extent)
                
                chunk_text = text[text_pos:text_pos + chunk_len]
                safe_text = html.escape(_sanitize_for_xml(chunk_text))
                original_formatting = matching_run.get('formatting', set())
                
                # Compare formatting
                if original_formatting != revised_formatting:
                    # Formatting differs - generate rPrChange
                    run_xml = self._generate_rPrChange_run(
                        chunk_text, original_formatting, revised_formatting,
                        current_rev_id, author, timestamp, rsid
                    )
                    current_rev_id += 1
                else:
                    # Same formatting - preserve original
                    rPr = matching_run['rPr']
                    run_xml = (
                        f'<w:r w:rsidR="{rsid}">'
                        f'{rPr}'
                        f'<w:t xml:space="preserve">{safe_text}</w:t>'
                        f'</w:r>'
                    )
                
                result_parts.append(run_xml)
                text_pos += chunk_len
                orig_pos += chunk_len
                rev_pos += chunk_len
            else:
                # No matching original run - use revised formatting
                remaining_text = text[text_pos:]
                revised_formatting = self._get_formatting_at_position(
                    revised_formatting_segments, rev_pos
                )
                
                if revised_formatting:
                    # Apply revised formatting with rPrChange (original was empty)
                    run_xml = self._generate_rPrChange_run(
                        remaining_text, set(), revised_formatting,
                        current_rev_id, author, timestamp, rsid
                    )
                    current_rev_id += 1
                else:
                    # No formatting - plain run
                    safe_text = html.escape(_sanitize_for_xml(remaining_text))
                    run_xml = (
                        f'<w:r w:rsidR="{rsid}">'
                        f'<w:t xml:space="preserve">{safe_text}</w:t>'
                        f'</w:r>'
                    )
                
                result_parts.append(run_xml)
                break
        
        return ''.join(result_parts)
    
    def _generate_insert_runs_with_formatting(
        self,
        text: str,
        revised_start_pos: int,
        revised_formatting_segments: List[Tuple[str, set]],
        rsid: str,
        author: str,
        timestamp: str,
        next_rev_id: int
    ) -> str:
        """
        Generate runs for INSERT text with user formatting.
        
        The inserted text is wrapped in <w:ins>. If the user applied formatting,
        we add <w:rPr> with the formatting AND <w:rPrChange> to track that the
        formatting was added (original was no formatting).
        
        Args:
            text: The INSERT text
            revised_start_pos: Position in revised text
            revised_formatting_segments: Parsed HTML formatting
            rsid: Revision save ID
            author: Author name (already escaped)
            timestamp: ISO timestamp string
            next_rev_id: Next available revision ID
            
        Returns:
            XML string with <w:ins> elements (may contain rPrChange for formatting)
        """
        result_parts = []
        text_pos = 0
        rev_pos = revised_start_pos
        current_rev_id = next_rev_id
        
        while text_pos < len(text):
            # Get formatting at this position
            formatting = self._get_formatting_at_position(revised_formatting_segments, rev_pos)
            
            # Find how far this formatting extends
            text_remaining = len(text) - text_pos
            formatting_extent = 1
            for i in range(1, text_remaining + 1):
                if self._get_formatting_at_position(revised_formatting_segments, rev_pos + i) != formatting:
                    break
                formatting_extent = i + 1
            
            chunk_text = text[text_pos:text_pos + formatting_extent]
            safe_text = html.escape(_sanitize_for_xml(chunk_text))
            
            if formatting:
                # User applied formatting - include rPrChange to track it
                # The rPrChange shows original was empty (no formatting)
                rPr_content = self._formatting_set_to_rPr_xml(formatting)
                rPrChange = (
                    f'<w:rPrChange w:id="{current_rev_id}" w:author="{author}" w:date="{timestamp}">'
                    f'<w:rPr/>'  # Original formatting was empty
                    f'</w:rPrChange>'
                )
                current_rev_id += 1
                
                run_xml = (
                    f'<w:ins w:id="{current_rev_id}" w:author="{author}" w:date="{timestamp}">'
                    f'<w:r w:rsidR="{rsid}">'
                    f'<w:rPr>{rPr_content}{rPrChange}</w:rPr>'
                    f'<w:t xml:space="preserve">{safe_text}</w:t>'
                    f'</w:r>'
                    f'</w:ins>'
                )
                current_rev_id += 1
            else:
                # No formatting - plain insert
                run_xml = (
                    f'<w:ins w:id="{current_rev_id}" w:author="{author}" w:date="{timestamp}">'
                    f'<w:r w:rsidR="{rsid}"><w:t xml:space="preserve">{safe_text}</w:t></w:r>'
                    f'</w:ins>'
                )
                current_rev_id += 1
            
            result_parts.append(run_xml)
            text_pos += formatting_extent
            rev_pos += formatting_extent
        
        return ''.join(result_parts)
    
