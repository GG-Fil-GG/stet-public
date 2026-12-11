"""Revision serialization and diff application to paragraphs."""

import html
import logging
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

logger = logging.getLogger(__name__)

from .model import DocumentModel
from .paragraph import Paragraph, RevisionType
from .revisions import Revision
from .utils import generate_hex_id

from .serializer_common import (
    DEL_BLOCK_RE,
    MOVE_BLOCK_RE,
    PLACEHOLDER_RE,
    _sanitize_for_xml,
    element_end,
    find_paragraph,
    first_element,
    is_text_box_marker,
    strip_text_boxes,
)


class _EmitContext:
    """Revision ids and attribution shared while one paragraph is rebuilt (H5)."""

    def __init__(self, safe_author: str, timestamp_str: str, next_rev_id: int):
        self.safe_author = safe_author
        self.timestamp_str = timestamp_str
        self.next_rev_id = next_rev_id
        self.used_ins_keys: Set[int] = set()
        # Original offsets where zero-width elements go back (wrappers close there)
        self.cuts: Set[int] = set()

    def take_id(self) -> int:
        rev_id = self.next_rev_id
        self.next_rev_id += 1
        return rev_id

    def existing_ins_open(self, ins_open: str, ins_key: Optional[int]) -> str:
        """The existing insertion's open tag: verbatim on first use, then with a fresh id."""
        if ins_key is not None and ins_key not in self.used_ins_keys:
            self.used_ins_keys.add(ins_key)
            return ins_open
        return re.sub(r'w:id="[^"]*"', f'w:id="{self.take_id()}"', ins_open, count=1)


# The paragraph mark's run properties inside a pPr (<w:rPr …>…</w:rPr> or <w:rPr/>)
_MARK_RPR_RE = re.compile(r'<w:rPr\b[^>]*/>|<w:rPr\b[^>]*>.*?</w:rPr>', re.DOTALL)


def _with_mark(ppr: str, mark: str) -> str:
    """``ppr`` (possibly empty) with ``mark`` added to the paragraph mark's run properties (H14)."""
    if not ppr or re.fullmatch(r'<w:pPr\s*/>', ppr):
        return f'<w:pPr><w:rPr>{mark}</w:rPr></w:pPr>'
    rpr = _MARK_RPR_RE.search(ppr)
    if rpr is None:
        cut = re.search(r'<w:sectPr\b|<w:pPrChange\b|</w:pPr>', ppr).start()
        return f'{ppr[:cut]}<w:rPr>{mark}</w:rPr>{ppr[cut:]}'
    text = rpr.group(0)
    if text.endswith('/>'):
        new = f'{text[:-2].rstrip()}>{mark}</w:rPr>'
    else:
        ins = re.match(r'(<w:rPr\b[^>]*>)(<w:ins\b[^>]*/>)?', text)
        new = text[:ins.end()] + mark + text[ins.end():]
    return ppr[:rpr.start()] + new + ppr[rpr.end():]


def _clean_ppr(ppr: str) -> str:
    """A copy of ``ppr`` for a new paragraph: no section break, revision records or paragraph-mark revisions."""
    ppr = re.sub(r'<w:sectPr\b.*?</w:sectPr>|<w:sectPr\b[^>]*/>', '', ppr, flags=re.DOTALL)
    ppr = re.sub(r'<w:pPrChange\b.*?</w:pPrChange>', '', ppr, flags=re.DOTALL)
    ppr = re.sub(r'<w:rPrChange\b.*?</w:rPrChange>', '', ppr, flags=re.DOTALL)
    ppr = re.sub(r'<w:(?:ins|del|moveFrom|moveTo)\b[^>]*/>', '', ppr)
    ppr = re.sub(r'<w:rPr\b[^>]*>\s*</w:rPr>|<w:rPr\b[^>]*/>', '', ppr)
    return '' if re.fullmatch(r'<w:pPr\b[^>]*>\s*</w:pPr>|<w:pPr\b[^>]*/>', ppr) else ppr


class SerializerRevisionsMixin:
    """Mixin providing serializer methods."""

    def _serialize_revisions(self, model: DocumentModel, doc_xml: str) -> str:
        """
        Insert track change markup into document.xml using diff-based approach.
        
        Handles three types of changes:
        1. Modified paragraphs - word-level diffs with <w:ins>/<w:del> for changes
        2. New paragraphs - entire content wrapped in <w:ins>
        3. Deleted paragraphs - entire content wrapped in <w:del>
        
        Field codes (EndNote, Zotero citations) are preserved:
        1. Use field codes stored in paragraph (extracted at parse time)
        2. Model's plain_text already has placeholders (e.g., [CITATION_1])
        3. Extract original text and inject same placeholders for diff
        4. Compute diff on placeholder-containing texts (citations appear as EQUAL)
        5. Generate track changes with placeholders
        6. Restore field codes (replace placeholders with original XML)
        
        This produces cleaner track changes (showing only what changed, not
        full paragraph replacements) while preserving field codes exactly.
        """
        from src.diff_utils import compute_diff, DiffOperation
        
        modified_xml = doc_xml
        self._tracked_rebuilt: Set[str] = set()
        
        # Get revision metadata from first revision (author, timestamp)
        first_revision = next(iter(model.revisions.get_pending_revisions()), None)
        author = first_revision.author if first_revision else "Stet"
        timestamp = first_revision.timestamp if first_revision else datetime.now(timezone.utc)
        para_timestamps = self._latest_revision_timestamps(model)
        
        # Track the next revision ID to use
        next_rev_id = self._get_max_revision_id(doc_xml) + 1
        
        # =================================================================
        # STRUCTURAL CHANGES (Phase 5): Handle new and deleted paragraphs
        # =================================================================
        
        # Get all para_ids from original document and current model
        original_para_ids = self._extract_all_para_ids(doc_xml)
        model_para_ids = set(p.para_id for p in model.body.iter_paragraphs())
        
        # Identify new paragraphs (in model but not in original). Untracked ones
        # are written by _insert_plain_paragraphs (H14).
        pending_para_ids = {r.para_id for r in model.revisions.get_pending_revisions()}
        new_para_ids = (model_para_ids - original_para_ids) & pending_para_ids
        
        # Deleted paragraphs: only those removed by a tracked paragraph deletion.
        # The set difference alone would also catch paragraphs the model never
        # held (later paragraphs of a table cell, text-box content) (H9).
        deleted_para_ids = self._tracked_deleted_para_ids(model, original_para_ids, model_para_ids)
        
        # Process deleted paragraphs first (mark with <w:del>)
        for para_id in deleted_para_ids:
            modified_xml, next_rev_id = self._mark_paragraph_as_deleted(
                modified_xml, para_id, author, para_timestamps.get(para_id, timestamp), next_rev_id
            )
        
        # Process new paragraphs (insert with <w:ins>)
        # Process in model order, each placed after the ones already written (H14)
        placed_para_ids = set(original_para_ids)
        for paragraph in model.body.iter_paragraphs():
            if paragraph.para_id in new_para_ids:
                # Find where to insert this paragraph
                after_para_id, before_para_id = self._find_insertion_position(
                    model, paragraph.para_id, placed_para_ids
                )
                modified_xml, next_rev_id = self._insert_new_paragraph(
                    modified_xml, paragraph, after_para_id, before_para_id, author,
                    para_timestamps.get(paragraph.para_id, timestamp), next_rev_id,
                    source_para_id=model._inserted_para_ids.get(paragraph.para_id, (None, None))[1],
                )
                placed_para_ids.add(paragraph.para_id)
        
        # =================================================================
        # CONTENT CHANGES: Handle modified paragraphs (word-level diffs)
        # =================================================================
        
        # Find paragraphs that have been modified by checking RevisionStore
        # We use revision para_ids to identify which paragraphs need diff processing
        modified_para_ids = set()
        for revision in model.revisions.get_pending_revisions():
            # Only process paragraphs that exist in both original and model
            if revision.para_id in original_para_ids and revision.para_id in model_para_ids:
                modified_para_ids.add(revision.para_id)
        
        if not modified_para_ids and not new_para_ids and not deleted_para_ids:
            return doc_xml
        
        # Process each modified paragraph (content changes within existing paragraphs)
        for para_id in modified_para_ids:
            paragraph = model.get_paragraph(para_id)
            if not paragraph:
                continue
            modified_xml, next_rev_id = self._revise_modified_paragraph(
                modified_xml, paragraph, author, para_timestamps.get(para_id, timestamp), next_rev_id, model
            )
            self._tracked_rebuilt.add(para_id)
        
        return modified_xml

    @staticmethod
    def _latest_revision_timestamps(model: DocumentModel) -> Dict[str, datetime]:
        """``para_id -> timestamp`` of each paragraph's latest pending revision (H8)."""
        latest: Dict[str, datetime] = {}
        for revision in model.revisions.get_pending_revisions():
            ts = revision.timestamp
            if ts is None:
                continue
            if ts.tzinfo is None:
                ts = ts.replace(tzinfo=timezone.utc)
            if revision.para_id not in latest or ts > latest[revision.para_id]:
                latest[revision.para_id] = ts
        return latest

    def _revise_modified_paragraph(
        self,
        modified_xml: str,
        paragraph: Paragraph,
        author: str,
        timestamp: datetime,
        next_rev_id: int,
        model: DocumentModel,
        tracked: bool = True,
    ) -> Tuple[str, int]:
        """Apply one existing paragraph's word-level diff to ``modified_xml``.

        ``tracked=False`` writes the same diff as a plain edit (H5). ``modified_xml``
        may be the whole document or just that paragraph's ``<w:p>`` (the H3
        degrade probe). Returns it unchanged if the paragraph is absent or has no
        changes.
        """
        from src.diff_utils import compute_diff

        para_id = paragraph.para_id
        # Get the current text from the model (already has placeholders if field_codes exist)
        current_text = paragraph.plain_text
        
        # Extract the original paragraph XML
        match = find_paragraph(modified_xml, para_id)
        if not match:
            return modified_xml, next_rev_id
        
        original_para_content = match.group(1)
        
        # Use field codes from paragraph (stored at parse time)
        # This ensures consistent placeholders between model text and original
        field_codes = paragraph.field_codes
        
        if field_codes:
            # Extract original visible text and inject the same placeholders
            original_text = self._visible_text_with_box_markers(original_para_content, field_codes)
            original_text_with_placeholders = self._inject_placeholders_into_text(
                original_text, field_codes
            )
            logger.debug("Paragraph %s has %d field code(s)", para_id, len(field_codes))
        else:
            # No field codes - extract original text directly
            _, _, original_text_with_placeholders = self._extract_field_codes(
                original_para_content
            )
            if original_text_with_placeholders is None:
                return modified_xml, next_rev_id
        
        # current_text already has placeholders (from paragraph.plain_text)
        # Compute word-level diff (on placeholder-containing texts)
        diff_result = compute_diff(original_text_with_placeholders, current_text)
        
        if not diff_result.has_changes:
            return modified_xml, next_rev_id
        
        # Apply diff-based track changes to this paragraph
        # Pass field_codes so they can be restored after generating content
        return self._apply_diff_to_paragraph(
            modified_xml, para_id, diff_result, author, timestamp, next_rev_id, model,
            field_codes=field_codes, tracked=tracked,
            original_text=original_text_with_placeholders, paragraph=paragraph,
        )
    
    def _get_max_revision_id(self, doc_xml: str) -> int:
        """Find the highest revision ID used in document.xml."""
        max_id = 0
        for match in re.finditer(r'w:id="(\d+)"', doc_xml):
            try:
                max_id = max(max_id, int(match.group(1)))
            except ValueError:
                pass
        return max_id
    
    def _extract_original_para_text(self, doc_xml: str, para_id: str) -> Optional[str]:
        """Extract the visible text from a paragraph in the original DOCX XML."""
        # Find the paragraph by para_id
        match = find_paragraph(doc_xml, para_id)
        if not match:
            return None
        
        para_content = strip_text_boxes(match.group(1))
        
        # Extract text from <w:t> elements, excluding <w:delText>
        # First remove deletion content
        para_without_del = re.sub(r'<w:delText[^>]*>.*?</w:delText>', '', para_content, flags=re.DOTALL)
        
        # Extract all text
        text_parts = re.findall(r'<w:t[^>]*>([^<]*)</w:t>', para_without_del)
        return ''.join(text_parts)
    
    def _extract_original_anchors_from_paragraph(self, para_content: str) -> List[Dict]:
        """
        Extract comment anchor positions from the original paragraph XML.
        
        Walks through the paragraph content, tracking character positions
        (excluding deleted text) and recording where commentRangeStart/End markers appear.
        
        Returns:
            List of dicts with 'comment_id', 'start_offset', 'end_offset'
        """
        # Track comment ranges: comment_id -> {'start': int, 'end': int}
        comment_ranges = {}
        char_pos = 0
        
        # Remove existing deletions for character counting
        # (We count visible text only, same as how the parser does it)
        content_without_del = strip_text_boxes(MOVE_BLOCK_RE.sub('', DEL_BLOCK_RE.sub('', para_content)))
        
        # Parse through the content looking for markers and text
        # Use a simple sequential scan
        pos = 0
        while pos < len(content_without_del):
            # Check for commentRangeStart
            start_match = re.match(r'<w:commentRangeStart\s+w:id="(\d+)"\s*/>', content_without_del[pos:])
            if start_match:
                comment_id = start_match.group(1)
                if comment_id not in comment_ranges:
                    comment_ranges[comment_id] = {}
                comment_ranges[comment_id]['start'] = char_pos
                pos += len(start_match.group(0))
                continue
            
            # Check for commentRangeEnd
            end_match = re.match(r'<w:commentRangeEnd\s+w:id="(\d+)"\s*/>', content_without_del[pos:])
            if end_match:
                comment_id = end_match.group(1)
                if comment_id not in comment_ranges:
                    comment_ranges[comment_id] = {}
                comment_ranges[comment_id]['end'] = char_pos
                pos += len(end_match.group(0))
                continue
            
            # Check for text content (w:t)
            text_match = re.match(r'<w:t[^>]*>([^<]*)</w:t>', content_without_del[pos:])
            if text_match:
                text = text_match.group(1)
                char_pos += len(text)
                pos += len(text_match.group(0))
                continue
            
            # Skip other tags
            tag_match = re.match(r'<[^>]+>', content_without_del[pos:])
            if tag_match:
                pos += len(tag_match.group(0))
                continue
            
            # Skip single characters (shouldn't happen often)
            pos += 1
        
        # Convert to list format
        result = []
        for comment_id, range_info in comment_ranges.items():
            if 'start' in range_info and 'end' in range_info:
                result.append({
                    'comment_id': comment_id,
                    'start_offset': range_info['start'],
                    'end_offset': range_info['end']
                })
        
        return result
    
    def _map_anchor_positions_through_diff(
        self,
        diff_result,
        anchors: List[Dict],
        deleted_in_output: bool = True,
    ) -> List[Dict]:
        """
        Map comment anchor positions from original text to OUTPUT text through diff operations.

        ``deleted_in_output=False`` is the plain-edit case (H5): deleted text is
        dropped rather than kept in ``<w:del>``, so it takes no output space.
        
        Key insight: The OUTPUT text includes BOTH visible and deleted text:
        - EQUAL: text appears in output at current position
        - DELETE: text appears in output at current position (will be in <w:del>)
        - INSERT: text appears in output at current position (will be in <w:ins>)
        
        Anchor positions should map to where the ORIGINAL characters appear in the output,
        whether in normal runs or in deletion runs. This preserves the semantic meaning
        of comments even when their referenced text is deleted.
        
        Enhancement: When an anchor covers text that is ENTIRELY deleted and immediately
        followed by an INSERT (i.e., a replacement), extend the anchor to also cover the
        replacement text. This ensures comments remain visible in Word even when their
        originally referenced text has been replaced.
        
        Args:
            diff_result: The diff result with operations
            anchors: List of dicts with 'comment_id', 'start_offset', 'end_offset'
            
        Returns:
            List of dicts with 'comment_id', 'new_start', 'new_end' positions
        """
        from src.diff_utils import DiffOperation
        
        if not anchors:
            return []
        
        # Build position mapping: for each original position, where does it appear in output?
        # 
        # Key insight: At any original position, we need to know where the CHARACTER at that
        # position appears in the output. This is determined by which operation contains it.
        #
        # We build a list of (orig_start, orig_end, output_start, output_end) chunks.
        # Only EQUAL and DELETE operations consume original text.
        # INSERT operations add to output but don't consume original positions.
        
        chunks = []  # Each chunk: (orig_start, orig_end, output_start, output_end)
        orig_pos = 0
        output_pos = 0
        
        # Also track all operations with their output ranges for replacement detection
        op_ranges = []  # Each: (op_type, orig_start, orig_end, output_start, output_end)
        
        for op in diff_result.operations:
            op_len = len(op.text)
            
            if op.op == DiffOperation.EQUAL:
                # Original chars map 1:1 to output
                chunks.append((orig_pos, orig_pos + op_len, output_pos, output_pos + op_len))
                op_ranges.append(('EQUAL', orig_pos, orig_pos + op_len, output_pos, output_pos + op_len))
                orig_pos += op_len
                output_pos += op_len
                
            elif op.op == DiffOperation.DELETE:
                # Deleted text: original chars appear in output (inside <w:del>)
                out_len = op_len if deleted_in_output else 0
                chunks.append((orig_pos, orig_pos + op_len, output_pos, output_pos + out_len))
                op_ranges.append(('DELETE', orig_pos, orig_pos + op_len, output_pos, output_pos + out_len))
                orig_pos += op_len
                output_pos += out_len
                
            elif op.op == DiffOperation.INSERT:
                # Inserted text adds to output but doesn't consume original positions
                # No chunk created - this just shifts output_pos
                op_ranges.append(('INSERT', None, None, output_pos, output_pos + op_len))
                output_pos += op_len
        
        final_output_pos = output_pos
        
        logger.debug("Built %d chunks for mapping", len(chunks))
        for i, (os, oe, ns, ne) in enumerate(chunks[:10]):
            logger.debug("  Chunk %d: orig[%d:%d] -> output[%d:%d]", i, os, oe, ns, ne)
        
        def map_position(pos: int) -> int:
            """Map a position from original text to output text.
            
            For boundary positions (where one chunk ends and another begins),
            we want the chunk where that CHARACTER lives. A position at the end
            of a DELETE chunk (e.g., pos=242 when DELETE is 235-242) should map
            to the START of the next chunk (e.g., EQUAL 242-341), not the end
            of the DELETE.
            
            The rule: Use orig_start <= pos < orig_end, except for the last chunk
            which needs to include its end boundary.
            """
            for i, (orig_start, orig_end, output_start, output_end) in enumerate(chunks):
                is_last = (i == len(chunks) - 1)
                
                if is_last:
                    # Last chunk: include end boundary
                    if orig_start <= pos <= orig_end:
                        offset = pos - orig_start
                        return output_start + min(offset, output_end - output_start)
                else:
                    # Not last chunk: exclude end boundary so next chunk gets it
                    if orig_start <= pos < orig_end:
                        offset = pos - orig_start
                        return output_start + min(offset, output_end - output_start)
            
            # Beyond all chunks - return final output position
            return final_output_pos
        
        def check_if_entirely_deleted_and_replaced(orig_start: int, orig_end: int, new_start: int, new_end: int) -> Optional[int]:
            """
            Check if the anchor covers text that is entirely within DELETE operations
            and if there's an INSERT immediately following (indicating a replacement).
            
            Returns the extended end position if replacement is detected, None otherwise.
            """
            # Find which operations the anchor spans
            anchor_ops = []
            for i, (op_type, op_orig_start, op_orig_end, op_out_start, op_out_end) in enumerate(op_ranges):
                if op_type == 'INSERT':
                    continue  # INSERTs don't consume original positions
                
                # Check if this operation overlaps with the anchor's original range
                if op_orig_start < orig_end and op_orig_end > orig_start:
                    anchor_ops.append((i, op_type, op_orig_start, op_orig_end, op_out_start, op_out_end))
            
            if not anchor_ops:
                return None
            
            # Check if ALL operations are DELETE
            all_delete = all(op[1] == 'DELETE' for op in anchor_ops)
            if not all_delete:
                return None
            
            # Find the last DELETE operation in the anchor
            last_delete_idx = anchor_ops[-1][0]
            last_delete_out_end = anchor_ops[-1][5]
            
            # Check if there's an INSERT immediately following
            if last_delete_idx + 1 < len(op_ranges):
                next_op = op_ranges[last_delete_idx + 1]
                if next_op[0] == 'INSERT':
                    # Found a replacement! Extend anchor to include the INSERT
                    insert_out_end = next_op[4]
                    logger.debug("  Detected replacement: extending anchor end from %d to %d", new_end, insert_out_end)
                    return insert_out_end
            
            return None
        
        # Map each anchor
        result = []
        for anchor in anchors:
            new_start = map_position(anchor['start_offset'])
            new_end = map_position(anchor['end_offset'])
            
            # Ensure end >= start
            if new_end < new_start:
                new_end = new_start
            
            # Check for replacement extension
            extended_end = check_if_entirely_deleted_and_replaced(
                anchor['start_offset'], anchor['end_offset'], new_start, new_end
            )
            if extended_end is not None:
                new_end = extended_end
            
            logger.debug("Comment %s: orig[%d:%d] -> output[%d:%d]",
                         anchor['comment_id'], anchor['start_offset'], anchor['end_offset'], new_start, new_end)
            
            result.append({
                'comment_id': anchor['comment_id'],
                'new_start': new_start,
                'new_end': new_end
            })
        
        return result
    
    def _insert_anchor_markers_at_positions(
        self,
        content_xml: str,
        anchor_positions: List[Dict],
        original_runs: List[Dict],
        extra_items: Optional[List[Tuple[int, str]]] = None,
    ) -> str:
        """
        Insert comment anchor markers at the specified character positions.
        
        This walks through the content XML and inserts markers at run boundaries
        closest to the target positions.
        
        Args:
            content_xml: The generated content XML (runs with track changes)
            anchor_positions: List with 'comment_id', 'new_start', 'new_end'
            original_runs: The original runs with formatting info
            extra_items: ``(output_pos, xml)`` zero-width elements kept from the
                source paragraph (existing deletions, bookmarks …; H5), placed in
                the same pass so their own text is never counted
            
        Returns:
            Content XML with anchor markers inserted
        """
        if not anchor_positions and not extra_items:
            return content_xml
        
        # Build list of markers to insert: (char_pos, marker_xml, is_end)
        markers = [(pos, xml, False) for pos, xml in (extra_items or [])]
        for ap in anchor_positions:
            start_marker = f'<w:commentRangeStart w:id="{ap["comment_id"]}"/>'
            end_marker = f'<w:commentRangeEnd w:id="{ap["comment_id"]}"/>'
            markers.append((ap['new_start'], start_marker, False))
            markers.append((ap['new_end'], end_marker, True))
        
        # Sort: by position, then starts before ends at same position
        markers.sort(key=lambda x: (x[0], x[2]))
        
        # Build result by inserting markers at appropriate positions
        # We need to track character position in the output text
        result_parts = []
        current_char_pos = 0
        marker_idx = 0
        
        # Find all runs in the content and track their text positions
        run_pattern = re.compile(
            r'(?:<w:(?:ins|del)\b[^>]*>){0,2}<w:r[^>]*>.*?</w:r>(?:</w:(?:ins|del)>){0,2}', re.DOTALL
        )
        
        last_end = 0
        for match in run_pattern.finditer(content_xml):
            run_xml = match.group(0)
            run_start_in_xml = match.start()
            run_end_in_xml = match.end()
            
            # Extract text length from this run
            # Use a pattern that handles escaped characters in text content
            text_matches = re.findall(r'<w:(?:t|delText)[^>]*>(.*?)</w:(?:t|delText)>', run_xml, re.DOTALL)
            # IMPORTANT: Unescape XML entities to get true character count
            # (the mapping positions are based on plain text, not XML text)
            run_text_len = sum(len(html.unescape(t)) for t in text_matches)
            
            # Check if any markers should be inserted before this run
            pending_markers = []
            while marker_idx < len(markers) and markers[marker_idx][0] <= current_char_pos:
                pending_markers.append(markers[marker_idx][1])
                marker_idx += 1
            
            # Add any content before this run (shouldn't be much)
            result_parts.append(content_xml[last_end:run_start_in_xml])
            
            # Add pending markers
            result_parts.extend(pending_markers)
            
            # Check if any markers should be inserted within this run
            # For simplicity, we insert at the start of the run if the position
            # falls within the run
            in_run_markers = []
            while marker_idx < len(markers) and markers[marker_idx][0] < current_char_pos + run_text_len:
                in_run_markers.append(markers[marker_idx][1])
                marker_idx += 1
            
            if in_run_markers:
                # Insert markers before the run
                result_parts.extend(in_run_markers)
            
            result_parts.append(run_xml)
            current_char_pos += run_text_len
            last_end = run_end_in_xml
        
        # Add any remaining content after the last run
        result_parts.append(content_xml[last_end:])
        
        # Add any remaining markers at the end
        while marker_idx < len(markers):
            result_parts.append(markers[marker_idx][1])
            marker_idx += 1
        
        return ''.join(result_parts)
    
    def _apply_diff_to_paragraph(
        self,
        doc_xml: str,
        para_id: str,
        diff_result,
        author: str,
        timestamp: datetime,
        next_rev_id: int,
        model: Optional['DocumentModel'] = None,
        field_codes: Optional[Dict[str, str]] = None,
        tracked: bool = True,
        original_text: Optional[str] = None,
        paragraph: Optional[Paragraph] = None,
    ) -> Tuple[str, int]:
        """
        Apply diff-based track changes to a paragraph.

        H5: existing tracked changes survive — runs inside an existing ``<w:ins>``
        keep that wrapper, and existing ``<w:del>`` blocks (and other zero-width
        elements) are re-emitted at their mapped offsets. ``tracked=False``
        writes the diff as a plain edit (deleted text dropped, inserted text in
        plain runs). ``original_text`` is the diff's original side, used to place
        zero-width elements when it differs from the visible run text.
        
        Uses word-level diff to identify what changed, then generates:
        - Regular runs for EQUAL text
        - <w:del> for DELETE operations
        - <w:ins> for INSERT operations
        
        Strategy:
        1. Find the complete paragraph (opening tag to closing tag)
        2. Extract pPr (paragraph properties) - these go at the start
        3. Get comment anchors and map their positions through the diff
        4. Generate diff-based content (with track changes)
        5. Insert comment markers at the mapped positions
        6. Restore field codes (replace placeholders with original XML)
        7. Extract commentReference runs - these go at the end
        8. Rebuild and replace the paragraph
        """
        from src.diff_utils import DiffOperation
        
        # Find the paragraph opening tag
        para_start_pattern = r'<w:p\s[^>]*w14:paraId="' + re.escape(para_id) + r'"[^>]*>'
        start_match = re.search(para_start_pattern, doc_xml)
        if not start_match:
            logger.warning("Could not find paragraph with paraId=%s", para_id)
            return doc_xml, next_rev_id
        
        para_start_pos = start_match.start()
        open_tag = start_match.group(0)
        content_start = start_match.end()
        
        # Check if this is a self-closing paragraph (<w:p ... />)
        # Self-closing paragraphs have no content and no closing tag
        if open_tag.endswith('/>'):
            logger.debug("Paragraph %s is self-closing (empty) - skipping diff application", para_id)
            return doc_xml, next_rev_id
        
        # Find the paragraph's own closing </w:p> (text boxes nest paragraphs)
        para_end_pos = element_end(doc_xml, para_start_pos, 'p')
        if para_end_pos == -1:
            logger.warning("Could not find closing </w:p> for paraId=%s", para_id)
            return doc_xml, next_rev_id
        
        para_content = doc_xml[content_start:para_end_pos - len('</w:p>')]
        
        logger.debug("Processing para %s", para_id)
        logger.debug("  Original content length: %d", len(para_content))
        
        # Extract paragraph properties (pPr) - its first child, nesting-aware (H5)
        pPr = first_element(para_content, 'pPr') if para_content.lstrip().startswith('<w:pPr') else ''
        
        # Get comment anchors from the ORIGINAL XML, not from the model
        # (Model anchors may have been shifted during editing)
        anchors_to_map = self._extract_original_anchors_from_paragraph(para_content)
        for a in anchors_to_map:
            logger.debug("  Found original anchor for comment %s: chars %d-%d", a['comment_id'], a['start_offset'], a['end_offset'])
        
        # commentReference runs go back at the end (any rPr, including a tracked
        # formatting change; never one inside an existing deletion)
        comment_ref_runs = [
            m.group(0)
            for m in re.finditer(r'<w:r(?=[\s>])[^>]*>.*?</w:r>', DEL_BLOCK_RE.sub('', strip_text_boxes(para_content)), re.DOTALL)
            if '<w:commentReference' in m.group(0)
        ]
        
        logger.debug("  Found: %d anchors to map, %d refRuns", len(anchors_to_map), len(comment_ref_runs))
        
        # Original runs (with formatting and any existing <w:ins> wrapper) and the
        # zero-width elements that must survive in place (H5)
        # Text boxes carried by [TEXT_BOX_n] markers are written back from the markers (H17)
        box_markers = bool(field_codes) and any(is_text_box_marker(ph) for ph in field_codes)
        original_runs, zero_width = self._scan_paragraph_content(para_content, skip_text_boxes=box_markers)
        logger.debug("  Extracted %d original runs, %d zero-width items", len(original_runs), len(zero_width))
        
        # Anchor positions are visible-text offsets; the diff's original side may hold
        # placeholders and markers, so carry them across first
        if anchors_to_map and original_text is not None:
            to_diff = self._offset_mapper(''.join(r['text'] for r in original_runs), original_text)
            for a in anchors_to_map:
                a['start_offset'], a['end_offset'] = to_diff(a['start_offset']), to_diff(a['end_offset'])

        # Map anchor positions through the diff
        mapped_anchors = self._map_anchor_positions_through_diff(
            diff_result, anchors_to_map, deleted_in_output=tracked
        )
        for ma in mapped_anchors:
            logger.debug("  Mapped anchor %s: new chars %d-%d", ma['comment_id'], ma['new_start'], ma['new_end'])
        
        # Generate diff-based content with formatting preservation
        timestamp_str = timestamp.strftime('%Y-%m-%dT%H:%M:%SZ')
        safe_author = html.escape(author)
        rsid = generate_hex_id(set())
        ctx = _EmitContext(safe_author, timestamp_str, next_rev_id)
        ctx.cuts = {z['pos'] for z in zero_width}
        if paragraph is None and model is not None:
            paragraph = model.get_paragraph(para_id)
        
        # Get revised HTML formatting if available
        revised_html = self._formatting_info.get(para_id, '')
        revised_formatting_segments = self._parse_html_formatting_segments(revised_html) if revised_html else []
        has_revised_formatting = bool(revised_formatting_segments)
        
        if has_revised_formatting:
            logger.debug("  Using revised HTML formatting (%d segments)", len(revised_formatting_segments))
        
        content_parts = []
        original_text_pos = 0  # Track position in original text for formatting lookup
        revised_text_pos = 0  # Track position in revised text for formatting lookup
        operations = diff_result.operations
        last_delete_start: Optional[int] = None  # original pos of a DELETE directly before this op
        
        for op_index, op in enumerate(operations):
            if op.op == DiffOperation.DELETE:
                delete_start = original_text_pos
            if op.op == DiffOperation.EQUAL:
                if field_codes and PLACEHOLDER_RE.search(op.text):
                    # Field code placeholders are longer than their display text,
                    # so we must split to keep original_text_pos aligned with original_runs
                    segments = self._split_text_at_field_code_placeholders(op.text, field_codes)
                    for seg_type, seg_text, orig_advance in segments:
                        if seg_type == 'placeholder':
                            safe_text = html.escape(_sanitize_for_xml(seg_text))
                            content_parts.append(
                                f'<w:r w:rsidR="{rsid}"><w:t xml:space="preserve">{safe_text}</w:t></w:r>'
                            )
                        elif has_revised_formatting:
                            runs_xml = self._generate_equal_runs_with_formatting(
                                original_runs, seg_text, original_text_pos, revised_text_pos,
                                revised_formatting_segments, rsid, safe_author, timestamp_str, ctx.next_rev_id
                            )
                            ctx.next_rev_id += runs_xml.count('<w:rPrChange')
                            content_parts.append(runs_xml)
                        else:
                            content_parts.append(self._emit_original_range(
                                original_runs, seg_text, original_text_pos, rsid, ctx,
                                delete=False, tracked=tracked,
                            ))
                        original_text_pos += orig_advance
                        revised_text_pos += len(seg_text)
                elif has_revised_formatting:
                    runs_xml = self._generate_equal_runs_with_formatting(
                        original_runs, op.text, original_text_pos, revised_text_pos,
                        revised_formatting_segments, rsid, safe_author, timestamp_str, ctx.next_rev_id
                    )
                    ctx.next_rev_id += runs_xml.count('<w:rPrChange')
                    content_parts.append(runs_xml)
                    original_text_pos += len(op.text)
                    revised_text_pos += len(op.text)
                else:
                    content_parts.append(self._emit_original_range(
                        original_runs, op.text, original_text_pos, rsid, ctx,
                        delete=False, tracked=tracked,
                    ))
                    original_text_pos += len(op.text)
                    revised_text_pos += len(op.text)
                
            elif op.op == DiffOperation.DELETE:
                if field_codes and PLACEHOLDER_RE.search(op.text):
                    segments = self._split_text_at_field_code_placeholders(op.text, field_codes)
                    for seg_type, seg_text, orig_advance in segments:
                        if seg_type == 'placeholder':
                            # The whole placeholder, so output offsets match the diff side;
                            # _restore_field_codes swaps it for the field in deleted form (H8).
                            if tracked:
                                content_parts.append(
                                    f'<w:del w:id="{ctx.take_id()}" w:author="{ctx.safe_author}" '
                                    f'w:date="{ctx.timestamp_str}"><w:r w:rsidDel="{rsid}">'
                                    f'<w:delText xml:space="preserve">{html.escape(seg_text)}</w:delText>'
                                    f'</w:r></w:del>'
                                )
                        else:
                            content_parts.append(self._emit_original_range(
                                original_runs, seg_text, original_text_pos, rsid, ctx,
                                delete=True, tracked=tracked,
                            ))
                        original_text_pos += orig_advance
                else:
                    content_parts.append(self._emit_original_range(
                        original_runs, op.text, original_text_pos, rsid, ctx,
                        delete=True, tracked=tracked,
                    ))
                    original_text_pos += len(op.text)
                # DELETE doesn't advance revised_text_pos since text is removed
                
            elif op.op == DiffOperation.INSERT:
                # Inserted text - wrap in <w:ins>, apply user's formatting if available
                if has_revised_formatting:
                    # Generate runs with formatting from revised HTML, with rPrChange
                    runs_xml = self._generate_insert_runs_with_formatting(
                        op.text, revised_text_pos, revised_formatting_segments,
                        rsid, safe_author, timestamp_str, ctx.next_rev_id
                    )
                    # Count IDs used (both ins and rPrChange)
                    ctx.next_rev_id += runs_xml.count('<w:ins ') + runs_xml.count('<w:rPrChange')
                    content_parts.append(runs_xml)
                else:
                    # No formatting info (plain-text edit): inherit from the original runs
                    replaced_pos = last_delete_start
                    if replaced_pos is None and op_index + 1 < len(operations) \
                            and operations[op_index + 1].op == DiffOperation.DELETE:
                        replaced_pos = original_text_pos
                    rPr = self._inherited_rpr_for_insert(original_runs, original_text_pos, replaced_pos)
                    if tracked:
                        safe_text = html.escape(_sanitize_for_xml(op.text))
                        content_parts.append(
                            f'<w:ins w:id="{ctx.take_id()}" w:author="{safe_author}" w:date="{timestamp_str}">'
                            f'<w:r w:rsidR="{rsid}">{rPr}<w:t xml:space="preserve">{safe_text}</w:t></w:r>'
                            f'</w:ins>'
                        )
                    else:
                        content_parts.append(
                            self._plain_insert_runs(op.text, revised_text_pos, rPr, rsid, paragraph)
                        )
                
                revised_text_pos += len(op.text)
                # INSERT doesn't advance original_text_pos since it's new text

            last_delete_start = delete_start if op.op == DiffOperation.DELETE else None
        
        # Zero-width elements (existing deletions, bookmarks, page breaks …) go
        # back at their mapped offsets, in the same pass as the comment markers
        extra_items = self._map_zero_width_items(
            zero_width, original_runs, original_text, diff_result, ctx, tracked
        )
        next_rev_id = ctx.next_rev_id
        
        # Join content and insert anchor markers at mapped positions
        content_xml = ''.join(content_parts)
        if mapped_anchors or extra_items:
            content_xml = self._insert_anchor_markers_at_positions(
                content_xml, mapped_anchors, original_runs, extra_items
            )
        
        # Restore field codes (replace placeholders with original field code XML)
        if field_codes:
            content_xml = self._restore_field_codes(content_xml, field_codes, para_id)
        
        # Rebuild paragraph in correct order:
        # 1. pPr (paragraph properties)
        # 2. content with embedded comment markers and restored field codes
        # 3. commentReference runs
        new_para_content = pPr + content_xml + ''.join(comment_ref_runs)
        
        new_para = open_tag + new_para_content + '</w:p>'
        
        logger.debug("  New content length: %d", len(new_para_content))
        logger.debug("  Replacing chars %d-%d (%d chars)", para_start_pos, para_end_pos, para_end_pos - para_start_pos)
        logger.debug("  With new para of %d chars", len(new_para))
        
        result = doc_xml[:para_start_pos] + new_para + doc_xml[para_end_pos:]
        
        logger.debug("  Result length: %d (was %d)", len(result), len(doc_xml))
        
        return result, next_rev_id

    @staticmethod
    def _split_by_existing_insertion(
        original_runs: List[Dict], text: str, start_pos: int, cuts: Set[int] = frozenset()
    ) -> List[list]:
        """Cut original text ``[start_pos, +len(text))`` where its existing-``<w:ins>``
        membership changes, and at every offset in ``cuts`` (where a zero-width
        element goes back, so it never lands inside a wrapper):
        ``[[text, start, ins_open, ins_key], …]``."""
        groups: List[list] = []
        offset = 0
        while offset < len(text):
            pos = start_pos + offset
            run = next((r for r in original_runs if r['start_pos'] <= pos < r['end_pos']), None)
            n = len(text) - offset if run is None else min(run['end_pos'] - pos, len(text) - offset)
            next_cut = min((c for c in cuts if pos < c < pos + n), default=None)
            if next_cut is not None:
                n = next_cut - pos
            key = run.get('ins_key') if run else None
            if groups and groups[-1][3] == key and pos not in cuts:
                groups[-1][0] += text[offset:offset + n]
            else:
                groups.append([text[offset:offset + n], pos, run.get('ins_open') if run else None, key])
            offset += n
        return groups

    def _emit_original_range(
        self,
        original_runs: List[Dict],
        text: str,
        start_pos: int,
        rsid: str,
        ctx: _EmitContext,
        *,
        delete: bool,
        tracked: bool,
    ) -> str:
        """Runs for original text kept (EQUAL) or deleted (DELETE) by the diff (H5).

        Text from an existing insertion stays wrapped in that insertion. A tracked
        deletion of it nests Stet's ``<w:del>`` inside the insertion, as Word does
        ("A inserted, B deleted"). An untracked deletion emits nothing.
        """
        if delete and not tracked:
            return ''
        parts = []
        for group_text, group_start, ins_open, ins_key in self._split_by_existing_insertion(
            original_runs, text, start_pos, ctx.cuts
        ):
            runs_xml = self._generate_runs_for_text_range(
                original_runs, group_text, group_start, rsid, is_delete=delete
            )
            if delete:
                runs_xml = (
                    f'<w:del w:id="{ctx.take_id()}" w:author="{ctx.safe_author}" w:date="{ctx.timestamp_str}">'
                    f'{runs_xml}</w:del>'
                )
            if ins_open:
                runs_xml = ctx.existing_ins_open(ins_open, ins_key) + runs_xml + '</w:ins>'
            parts.append(runs_xml)
        return ''.join(parts)

    def _plain_insert_runs(
        self,
        text: str,
        revised_pos: int,
        inherited_rpr: str,
        rsid: str,
        paragraph: Optional[Paragraph],
    ) -> str:
        """Plain (untracked) runs for inserted text (H5).

        Formatting is inherited as for a tracked insertion (H1), unless the model's
        run at that position carries different explicit character formatting
        (bold, italic, …), which then wins.
        """
        out = []
        for piece, formatting in self._model_formatting_pieces(paragraph, text, revised_pos):
            rpr = inherited_rpr
            if formatting is not None and not formatting.is_empty():
                model_set = {
                    name for name in ('bold', 'italic', 'underline', 'superscript', 'subscript')
                    if getattr(formatting, name)
                }
                if model_set != self._parse_rPr_to_formatting_set(inherited_rpr):
                    rpr = self._build_rpr_xml(formatting)
            safe_text = html.escape(_sanitize_for_xml(piece))
            out.append(f'<w:r w:rsidR="{rsid}">{rpr}<w:t xml:space="preserve">{safe_text}</w:t></w:r>')
        return ''.join(out)

    @staticmethod
    def _model_formatting_pieces(
        paragraph: Optional[Paragraph], text: str, revised_pos: int
    ) -> List[Tuple[str, object]]:
        """Split inserted ``text`` at the model's run boundaries: ``[(piece, RunFormatting|None)]``."""
        if paragraph is None or paragraph.field_codes:
            return [(text, None)]
        spans = []
        offset = 0
        for run in paragraph.runs:
            if run.is_deleted():
                continue
            spans.append((offset, offset + len(run.text), run.formatting))
            offset += len(run.text)
        pieces: List[Tuple[str, object]] = []
        i = 0
        while i < len(text):
            pos = revised_pos + i
            span = next((s for s in spans if s[0] <= pos < s[1]), None)
            n = len(text) - i if span is None else min(span[1] - pos, len(text) - i)
            pieces.append((text[i:i + n], span[2] if span else None))
            i += n
        return pieces

    def _map_zero_width_items(
        self,
        zero_width: List[Dict],
        original_runs: List[Dict],
        original_text: Optional[str],
        diff_result,
        ctx: _EmitContext,
        tracked: bool,
    ) -> List[Tuple[int, str]]:
        """``(output_pos, xml)`` for each zero-width element of the source paragraph (H5).

        Positions are visible-run offsets; when the diff's original side differs
        from the run text (citation placeholders), they are first carried across.
        An element that sat inside an existing insertion is re-wrapped in it.
        """
        if not zero_width:
            return []
        raw = ''.join(r['text'] for r in original_runs)
        to_diff = self._offset_mapper(raw, original_text if original_text is not None else raw)
        pseudo = [
            {'comment_id': str(i), 'start_offset': to_diff(z['pos']), 'end_offset': to_diff(z['pos'])}
            for i, z in enumerate(zero_width)
        ]
        mapped = self._map_anchor_positions_through_diff(diff_result, pseudo, deleted_in_output=tracked)
        items = []
        for z, m in zip(zero_width, mapped):
            xml = z['xml']
            if z.get('ins_open'):
                xml = ctx.existing_ins_open(z['ins_open'], z.get('ins_key')) + xml + '</w:ins>'
            items.append((m['new_start'], xml))
        return items

    @staticmethod
    def _offset_mapper(source: str, target: str):
        """Map offsets in ``source`` to the matching offsets in ``target``."""
        if source == target:
            return lambda pos: pos
        import difflib
        opcodes = difflib.SequenceMatcher(None, source, target, autojunk=False).get_opcodes()

        def to_target(pos: int) -> int:
            for tag, i1, i2, j1, _j2 in opcodes:
                if i1 <= pos < i2:
                    return j1 + (pos - i1 if tag == 'equal' else 0)
            return len(target)
        return to_target
    
    def _apply_revisions_to_paragraph(
        self,
        doc_xml: str,
        paragraph: Paragraph,
        revisions: List[Revision]
    ) -> str:
        """
        Apply revisions to a specific paragraph in document.xml.
        
        Uses the diff_utils approach for track changes.
        """
        # Find the paragraph by para_id
        match = find_paragraph(doc_xml, paragraph.para_id)
        if not match:
            return doc_xml
        
        para_xml = match.group(0)
        
        # Sort revisions by position (reverse for safe modification)
        sorted_revisions = sorted(revisions, key=lambda r: r.start_offset, reverse=True)
        
        # Apply each revision
        modified_para = para_xml
        for revision in sorted_revisions:
            modified_para = self._apply_single_revision(modified_para, revision)
        
        return doc_xml[:match.start()] + modified_para + doc_xml[match.end():]
    
    def _apply_single_revision(self, para_xml: str, revision: Revision) -> str:
        """Apply a single revision to paragraph XML."""
        timestamp = revision.timestamp.strftime('%Y-%m-%dT%H:%M:%SZ') if revision.timestamp else datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
        safe_author = html.escape(revision.author)
        safe_text = html.escape(_sanitize_for_xml(revision.text))
        
        if revision.revision_type == RevisionType.INSERTION:
            # Create insertion markup
            ins_xml = (
                f'<w:ins w:id="{revision.revision_id}" w:author="{safe_author}" w:date="{timestamp}">'
                f'<w:r><w:t xml:space="preserve">{safe_text}</w:t></w:r>'
                f'</w:ins>'
            )
            # Insert after finding the position in paragraph runs
            return self._insert_at_offset(para_xml, revision.start_offset, ins_xml)
            
        elif revision.revision_type == RevisionType.DELETION:
            # Create deletion markup
            del_xml = (
                f'<w:del w:id="{revision.revision_id}" w:author="{safe_author}" w:date="{timestamp}">'
                f'<w:r><w:delText xml:space="preserve">{safe_text}</w:delText></w:r>'
                f'</w:del>'
            )
            # Replace text range with deletion markup
            return self._replace_at_offset(
                para_xml, revision.start_offset, revision.end_offset, del_xml, keep_deleted=True
            )
        
        return para_xml
    
    def _insert_at_offset(self, para_xml: str, offset: int, content: str) -> str:
        """Insert content at a character offset in paragraph XML."""
        # Find the run containing the offset
        runs_info = self._analyze_runs(para_xml)
        
        current_offset = 0
        for run_info in runs_info:
            run_end = current_offset + run_info['length']
            if current_offset <= offset < run_end:
                # Insert within this run
                offset_in_run = offset - current_offset
                if offset_in_run == 0:
                    # Insert before this run
                    return para_xml[:run_info['start']] + content + para_xml[run_info['start']:]
                elif offset_in_run == run_info['length']:
                    # Insert after this run
                    return para_xml[:run_info['end']] + content + para_xml[run_info['end']:]
                else:
                    # Split the run and insert
                    return self._split_run_and_insert(para_xml, run_info, offset_in_run, content)
            current_offset = run_end
        
        # Insert at end (before </w:p>)
        p_close = para_xml.rfind('</w:p>')
        if p_close != -1:
            return para_xml[:p_close] + content + para_xml[p_close:]
        return para_xml + content
    
    def _replace_at_offset(
        self,
        para_xml: str,
        start_offset: int,
        end_offset: int,
        content: str,
        keep_deleted: bool = False
    ) -> str:
        """Replace text at offset range in paragraph XML."""
        # For track changes with keep_deleted, we don't actually remove text
        # Instead, we wrap existing text in del markup
        if keep_deleted:
            return self._wrap_range_in_del(para_xml, start_offset, end_offset, content)
        
        # For actual replacement, find and modify runs
        return self._replace_runs_in_range(para_xml, start_offset, end_offset, content)
    
    def _wrap_range_in_del(
        self,
        para_xml: str,
        start_offset: int,
        end_offset: int,
        del_markup: str
    ) -> str:
        """Wrap a character range in deletion markup without removing text."""
        runs_info = self._analyze_runs(para_xml)
        
        # Find runs that overlap with the deletion range
        affected_runs = []
        current_offset = 0
        
        for run_info in runs_info:
            run_end = current_offset + run_info['length']
            if run_end > start_offset and current_offset < end_offset:
                affected_runs.append({
                    **run_info,
                    'text_start': current_offset,
                    'text_end': run_end
                })
            current_offset = run_end
        
        if not affected_runs:
            return para_xml
        
        # Build replacement: use the provided del_markup which already has the deleted text
        # Find the range of XML to replace
        first_run = affected_runs[0]
        last_run = affected_runs[-1]
        xml_start = first_run['start']
        xml_end = last_run['end']
        
        # Extract comment-related elements from the range being replaced
        range_xml = para_xml[xml_start:xml_end]
        preserved_elements = self._extract_comment_elements(range_xml)
        
        return para_xml[:xml_start] + del_markup + preserved_elements + para_xml[xml_end:]
    
    def _extract_comment_elements(self, xml_fragment: str) -> str:
        """
        Extract comment-related elements from an XML fragment.
        
        Preserves:
        - <w:commentRangeStart w:id="X"/>
        - <w:commentRangeEnd w:id="X"/>
        - <w:r>...<w:commentReference w:id="X"/>...</w:r>
        """
        preserved = []
        
        # Extract commentRangeStart elements
        for match in re.finditer(r'<w:commentRangeStart[^>]*/>', xml_fragment):
            preserved.append(match.group(0))
        
        # Extract commentRangeEnd elements
        for match in re.finditer(r'<w:commentRangeEnd[^>]*/>', xml_fragment):
            preserved.append(match.group(0))
        
        # Extract runs containing commentReference
        # Pattern: <w:r ...>...</w:commentReference .../></w:r>
        for match in re.finditer(r'<w:r[^>]*>.*?<w:commentReference[^/]*/></w:r>', xml_fragment, re.DOTALL):
            preserved.append(match.group(0))
        
        return ''.join(preserved)
    
    def _replace_runs_in_range(
        self,
        para_xml: str,
        start_offset: int,
        end_offset: int,
        content: str
    ) -> str:
        """Actually replace runs in a character range."""
        runs_info = self._analyze_runs(para_xml)
        
        if not runs_info:
            return para_xml
        
        # Find XML positions to replace
        affected = []
        current_offset = 0
        
        for run_info in runs_info:
            run_end = current_offset + run_info['length']
            if run_end > start_offset and current_offset < end_offset:
                affected.append({
                    **run_info,
                    'text_start': current_offset,
                    'text_end': run_end
                })
            current_offset = run_end
        
        if not affected:
            return para_xml
        
        first = affected[0]
        last = affected[-1]
        
        return para_xml[:first['start']] + content + para_xml[last['end']:]
    
    def _split_run_and_insert(
        self,
        para_xml: str,
        run_info: Dict,
        offset_in_run: int,
        content: str
    ) -> str:
        """Split a run at ``offset_in_run`` and insert ``content`` between halves.

        Both halves keep the original run opening + ``<w:rPr>`` and a balanced
        ``<w:t>``. If the run has no single ``<w:t>`` (e.g. a field-code run),
        fall back to inserting before the run so the output stays well-formed.
        """
        run_xml = para_xml[run_info['start']:run_info['end']]
        
        # Find the text element
        text_match = re.search(r'(<w:t[^>]*>)(.*?)(</w:t>)', run_xml, re.DOTALL)
        if not text_match:
            return para_xml[:run_info['start']] + content + para_xml[run_info['start']:]
        
        run_open = run_xml[:text_match.start(1)]   # <w:r ...> + <w:rPr>...</w:rPr>
        t_open = self._ensure_space_preserve(text_match.group(1))
        t_close = text_match.group(3)              # </w:t>
        run_tail = run_xml[text_match.end(3):]     # after </w:t>, incl. </w:r>
        
        text_before = text_match.group(2)[:offset_in_run]
        text_after = text_match.group(2)[offset_in_run:]
        
        # Both halves replicate the run opening + rPr; keep <w:t> balanced.
        first_run = run_open + t_open + text_before + t_close + '</w:r>'
        second_run = run_open + t_open + text_after + t_close + run_tail
        
        return (
            para_xml[:run_info['start']] + 
            first_run + content + second_run + 
            para_xml[run_info['end']:]
        )
    
    @staticmethod
    def _ensure_space_preserve(t_open_tag: str) -> str:
        """Ensure a ``<w:t>`` open tag preserves surrounding whitespace."""
        if 'xml:space' in t_open_tag:
            return t_open_tag
        return t_open_tag[:-1] + ' xml:space="preserve">'
    
    def _analyze_runs(self, para_xml: str) -> List[Dict]:
        """
        Analyze runs in paragraph XML to map character offsets to XML positions.
        
        Returns list of dicts: {start, end, length, text}
        """
        runs = []
        
        run_open = re.compile(r'<w:r(?:\s[^>]*)?>')

        pos = 0
        while True:
            match = run_open.search(para_xml, pos)
            if not match:
                break
            end = element_end(para_xml, match.start(), 'r')
            if end == -1:
                break
            pos = end
            # A run holding a text box adds no text of its own.
            run_content = para_xml[match.end():end]
            if '<w:txbxContent' in run_content:
                continue

            # Get text (not delText)
            text = ''
            for t_match in re.finditer(r'<w:t[^>]*>([^<]*)</w:t>', run_content):
                text += t_match.group(1)

            if text:
                runs.append({
                    'start': match.start(),
                    'end': end,
                    'length': len(text),
                    'text': text
                })
        
        return runs
    
    def _extract_all_para_ids(self, doc_xml: str) -> set:
        """
        Extract all paragraph IDs from document XML.
        
        Args:
            doc_xml: The document.xml content
            
        Returns:
            Set of all w14:paraId values found
        """
        para_id_pattern = re.compile(r'w14:paraId="([^"]+)"')
        return set(para_id_pattern.findall(doc_xml))
    
    @staticmethod
    def _tracked_deleted_para_ids(
        model: DocumentModel, original_para_ids: set, model_para_ids: set
    ) -> set:
        """Paragraphs to mark as deleted: recorded tracked deletions, plus pending
        deletion revisions for paragraphs no longer in the model (models saved
        before H9 lack the record)."""
        candidates = {pid for pid, tracked in model._deleted_para_ids.items() if tracked}
        candidates |= {
            r.para_id for r in model.revisions.get_pending_revisions()
            if r.revision_type == RevisionType.DELETION and r.para_id not in model_para_ids
        }
        missing = candidates - original_para_ids
        if missing:
            logger.warning("Deleted paragraphs not in the source, skipped: %s", sorted(missing))
        return (candidates & original_para_ids) - model_para_ids

    def _mark_paragraph_as_deleted(
        self,
        doc_xml: str,
        para_id: str,
        author: str,
        timestamp: datetime,
        next_rev_id: int
    ) -> Tuple[str, int]:
        """
        Mark an entire paragraph as deleted by wrapping its content in <w:del>.
        
        This is used when a paragraph exists in the original document but has
        been removed from the model. The paragraph remains in the XML but its
        visible content is wrapped in deletion markup for track changes.
        
        Args:
            doc_xml: The document.xml content
            para_id: ID of the paragraph to mark as deleted
            author: Author name for the revision
            timestamp: Timestamp for the revision
            next_rev_id: Next available revision ID
            
        Returns:
            Tuple of (modified XML, next revision ID to use)
        """
        from datetime import timezone
        
        # Find the paragraph
        para_pattern = re.compile(
            r'(<w:p\s[^>]*w14:paraId="' + re.escape(para_id) + r'"[^>]*>)(.*?)(</w:p>)',
            re.DOTALL
        )
        match = para_pattern.search(doc_xml)
        if not match:
            return doc_xml, next_rev_id
        
        open_tag = match.group(1)
        content = match.group(2)
        close_tag = match.group(3)
        
        # Extract paragraph properties (pPr) - these should NOT be wrapped in del
        pPr = first_element(content, 'pPr') if content.startswith('<w:pPr') else ''
        remaining_content = content[len(pPr):] if pPr else content
        
        # Format timestamp
        if timestamp.tzinfo is None:
            timestamp = timestamp.replace(tzinfo=timezone.utc)
        timestamp_str = timestamp.strftime('%Y-%m-%dT%H:%M:%SZ')
        safe_author = html.escape(author)
        rsid = generate_hex_id(set())  # Generate a unique session ID

        # The paragraph mark is deleted too, so accepting removes the paragraph (H14)
        if '<w:del ' not in (_MARK_RPR_RE.search(pPr) or [''])[0]:
            mark = f'<w:del w:id="{next_rev_id}" w:author="{safe_author}" w:date="{timestamp_str}"/>'
            next_rev_id += 1
            pPr = _with_mark(pPr, mark)
        
        # Wrap all runs in <w:del>
        # Find all runs and wrap each one
        run_pattern = re.compile(r'(<w:r(?:\s[^>]*)?>)(.*?)(</w:r>)', re.DOTALL)
        
        def wrap_run_in_del(m):
            nonlocal next_rev_id
            run_open = m.group(1)
            run_content = m.group(2)
            run_close = m.group(3)
            
            # Convert <w:t> to <w:delText>
            converted_content = re.sub(
                r'<w:t(\s[^>]*)?>([^<]*)</w:t>',
                r'<w:delText\1>\2</w:delText>',
                run_content
            )
            
            # Add rsidDel attribute to run
            if 'w:rsidDel' not in run_open:
                run_open = run_open.replace('<w:r', f'<w:r w:rsidDel="{rsid}"', 1)
            
            del_xml = (
                f'<w:del w:id="{next_rev_id}" w:author="{safe_author}" w:date="{timestamp_str}">'
                f'{run_open}{converted_content}{run_close}'
                f'</w:del>'
            )
            next_rev_id += 1
            return del_xml
        
        # Existing deletions are already deleted: keep them as they are (H5)
        pieces = []
        last = 0
        for block in DEL_BLOCK_RE.finditer(remaining_content):
            pieces.append(run_pattern.sub(wrap_run_in_del, remaining_content[last:block.start()]))
            pieces.append(block.group(0))
            last = block.end()
        pieces.append(run_pattern.sub(wrap_run_in_del, remaining_content[last:]))
        wrapped_content = ''.join(pieces)
        
        # Reconstruct the paragraph
        new_para = f'{open_tag}{pPr}{wrapped_content}{close_tag}'
        
        # Replace in document
        result = doc_xml[:match.start()] + new_para + doc_xml[match.end():]
        
        logger.debug("Marked paragraph %s as deleted", para_id)
        return result, next_rev_id
    
    def _insert_new_paragraph(
        self,
        doc_xml: str,
        paragraph: 'Paragraph',
        after_para_id: Optional[str],
        before_para_id: Optional[str],
        author: str,
        timestamp: datetime,
        next_rev_id: int,
        tracked: bool = True,
        source_para_id: Optional[str] = None,
    ) -> Tuple[str, int]:
        """
        Insert a new paragraph into the document XML, wrapped in <w:ins>.
        
        This is used when a paragraph exists in the model but not in the original
        document. The entire paragraph content is marked as inserted, and so is
        its paragraph mark (H14). It takes the properties of ``source_para_id``
        (the paragraph it was added next to; default: its neighbour), as Word
        does when Enter splits a paragraph.
        Untracked (``tracked=False``) it is written without revision markup.
        
        Args:
            doc_xml: The document.xml content
            paragraph: The Paragraph object to insert
            after_para_id: ID of the paragraph to insert after, or None
            before_para_id: ID of the paragraph to insert before (takes precedence)
            author: Author name for the revision
            timestamp: Timestamp for the revision
            next_rev_id: Next available revision ID
            
        Returns:
            Tuple of (modified XML, next revision ID to use)
        """
        from datetime import timezone
        
        # Format timestamp
        if timestamp.tzinfo is None:
            timestamp = timestamp.replace(tzinfo=timezone.utc)
        timestamp_str = timestamp.strftime('%Y-%m-%dT%H:%M:%SZ')
        safe_author = html.escape(author)
        rsid = generate_hex_id(set())  # Generate a unique session ID
        
        ppr = self._neighbour_ppr(doc_xml, source_para_id or after_para_id or before_para_id)
        if tracked:
            ppr = _with_mark(ppr, f'<w:ins w:id="{next_rev_id}" w:author="{safe_author}" w:date="{timestamp_str}"/>')
            next_rev_id += 1

        # Generate the paragraph XML
        para_xml = self._generate_paragraph_xml(
            paragraph, author, timestamp_str, rsid, next_rev_id, ppr=ppr, tracked=tracked
        )
        
        # Count how many revision IDs we used
        ins_count = para_xml.count('<w:ins ') - ppr.count('<w:ins ')
        next_rev_id += ins_count if ins_count > 0 else 1
        
        # Find insertion position
        # before_para_id takes precedence over after_para_id
        if before_para_id:
            # Find the opening tag of the paragraph to insert before
            before_pattern = re.compile(
                r'<w:p\s[^>]*w14:paraId="' + re.escape(before_para_id) + r'"',
                re.DOTALL
            )
            match = before_pattern.search(doc_xml)
            if match:
                insert_pos = match.start()
                logger.debug("Inserting before paragraph %s", before_para_id)
            else:
                # Fallback: insert before first paragraph
                first_para = re.search(r'<w:p\s', doc_xml)
                insert_pos = first_para.start() if first_para else len(doc_xml)
        elif after_para_id:
            # Find the closing tag of the paragraph to insert after
            match = find_paragraph(doc_xml, after_para_id)
            if match:
                insert_pos = match.end()
                
                # CRITICAL: Check if this paragraph is inside a table cell (<w:tc>)
                # If so, we need to insert AFTER the entire table, not inside the cell
                # Look backwards from the match to see if we're inside a table
                before_match = doc_xml[:match.start()]
                
                # Count open vs closed table tags before the paragraph
                # If we have more opens than closes, we're inside a table
                table_opens = len(re.findall(r'<w:tbl\b', before_match))
                table_closes = len(re.findall(r'</w:tbl>', before_match))
                
                if table_opens > table_closes:
                    # We're inside a table - find the end of the containing table
                    # and insert after it
                    logger.debug("after_para_id %s is inside a table - adjusting insertion position", after_para_id)
                    
                    # Find the next </w:tbl> after our position
                    remaining = doc_xml[match.end():]
                    
                    # We need to find the matching </w:tbl> for our nesting level
                    nesting = table_opens - table_closes  # Current nesting level
                    pos = 0
                    while nesting > 0 and pos < len(remaining):
                        next_open = remaining.find('<w:tbl', pos)
                        next_close = remaining.find('</w:tbl>', pos)
                        
                        if next_close == -1:
                            # No more closing tags - shouldn't happen in valid XML
                            break
                        
                        if next_open != -1 and next_open < next_close:
                            # Found nested table open before the close
                            nesting += 1
                            pos = next_open + 6
                        else:
                            # Found closing tag
                            nesting -= 1
                            pos = next_close + 8  # len('</w:tbl>')
                            if nesting == 0:
                                # This is our matching close tag
                                insert_pos = match.end() + pos
                                logger.debug("Adjusted insert position to after table")
                                break
            else:
                # Fallback: insert before first paragraph
                first_para = re.search(r'<w:p\s', doc_xml)
                insert_pos = first_para.start() if first_para else len(doc_xml)
        else:
            # Insert before first paragraph
            first_para = re.search(r'<w:p\s', doc_xml)
            insert_pos = first_para.start() if first_para else len(doc_xml)
        
        # Insert the paragraph
        result = doc_xml[:insert_pos] + '\n' + para_xml + doc_xml[insert_pos:]
        
        logger.debug("Inserted new paragraph %s", paragraph.para_id)
        return result, next_rev_id
    
    def _neighbour_ppr(self, doc_xml: str, para_id: Optional[str]) -> str:
        """The cleaned pPr of body paragraph ``para_id``, or '' (none, not found, or in a table)."""
        if not para_id:
            return ''
        match = re.search(r'<w:p\s[^>]*w14:paraId="' + re.escape(para_id) + r'"[^>]*>', doc_xml)
        if not match:
            return ''
        before = doc_xml[:match.start()]
        if len(re.findall(r'<w:tbl\b', before)) > len(re.findall(r'</w:tbl>', before)):
            return ''
        rest = doc_xml[match.end():]
        if not rest.startswith('<w:pPr'):
            return ''
        return _clean_ppr(first_element(rest, 'pPr'))

    def _generate_paragraph_xml(
        self,
        paragraph: 'Paragraph',
        author: str,
        timestamp_str: str,
        rsid: str,
        rev_id: int,
        ppr: str = '',
        tracked: bool = True,
    ) -> str:
        """
        Generate Word XML for a new paragraph, with content wrapped in <w:ins>.
        
        Args:
            paragraph: The Paragraph object
            author: Author name for the revision
            timestamp_str: ISO formatted timestamp
            rsid: Revision session ID
            rev_id: Revision ID for the insertion
            
        Returns:
            Complete paragraph XML string
        """
        safe_author = html.escape(author)
        
        # Build the content - wrap in <w:ins>
        text = paragraph.plain_text
        
        # Check if paragraph has field codes that need to be restored
        field_codes = paragraph.field_codes if hasattr(paragraph, 'field_codes') and paragraph.field_codes else {}
        
        if field_codes:
            # Generate runs for each segment, restoring field codes
            runs_xml = self._generate_runs_with_field_codes(
                text, field_codes, rsid, rev_id, safe_author, timestamp_str, tracked=tracked
            )
            
            para_xml = (
                f'<w:p w14:paraId="{paragraph.para_id}" w14:textId="{paragraph.text_id}" '
                f'w:rsidR="{rsid}" w:rsidRDefault="{rsid}">'
                f'{ppr}{runs_xml}'
                f'</w:p>'
            )
            logger.debug("Generated new paragraph %s with %d field code(s)", paragraph.para_id, len(field_codes))
        else:
            # Simple case: no field codes, just plain text
            safe_text = html.escape(_sanitize_for_xml(text))
            run = f'<w:r w:rsidR="{rsid}"><w:t xml:space="preserve">{safe_text}</w:t></w:r>'
            if tracked:
                run = f'<w:ins w:id="{rev_id}" w:author="{safe_author}" w:date="{timestamp_str}">{run}</w:ins>'

            para_xml = (
                f'<w:p w14:paraId="{paragraph.para_id}" w14:textId="{paragraph.text_id}" '
                f'w:rsidR="{rsid}" w:rsidRDefault="{rsid}">'
                f'{ppr}{run}'
                f'</w:p>'
            )
        
        return para_xml
    
    def _generate_runs_with_field_codes(
        self,
        text: str,
        field_codes: Dict[str, str],
        rsid: str,
        rev_id: int,
        author: str,
        timestamp_str: str,
        tracked: bool = True,
    ) -> str:
        """
        Generate Word runs for text containing field code placeholders.
        
        Splits the text at placeholder positions and generates:
        - <w:ins> wrapped runs for regular text
        - Field code XML (not wrapped in ins) for placeholders
        
        Args:
            text: Plain text possibly containing [CITATION_X] placeholders
            field_codes: Dict mapping placeholder -> field code XML
            rsid: Revision session ID
            rev_id: Starting revision ID
            author: Author name for revisions
            timestamp_str: ISO formatted timestamp
            
        Returns:
            XML string with runs and field codes
        """
        import re
        
        # Find all placeholders and their positions
        placeholder_pattern = re.compile(r'\[CITATION_\d+\]')
        
        result_parts = []
        current_pos = 0
        current_rev_id = rev_id

        def text_run(segment: str) -> str:
            nonlocal current_rev_id
            safe_text = html.escape(_sanitize_for_xml(segment))
            run = f'<w:r w:rsidR="{rsid}"><w:t xml:space="preserve">{safe_text}</w:t></w:r>'
            if not tracked:
                return run
            current_rev_id += 1
            return f'<w:ins w:id="{current_rev_id - 1}" w:author="{author}" w:date="{timestamp_str}">{run}</w:ins>'
        
        for match in placeholder_pattern.finditer(text):
            placeholder = match.group()
            start = match.start()
            end = match.end()
            
            # Add text before the placeholder (wrapped in <w:ins>)
            if start > current_pos:
                result_parts.append(text_run(text[current_pos:start]))
            
            # Add the field code XML (not wrapped in ins - it's preserved content)
            if placeholder in field_codes:
                result_parts.append(field_codes[placeholder])
                logger.debug("Restored field code %s in new paragraph", placeholder)
            else:
                # Placeholder not found in field_codes - keep as text
                result_parts.append(text_run(placeholder))
            
            current_pos = end
        
        # Add any remaining text after the last placeholder
        if current_pos < len(text):
            result_parts.append(text_run(text[current_pos:]))
        
        return ''.join(result_parts)
    
    def _find_insertion_position(
        self,
        model: 'DocumentModel',
        para_id: str,
        original_para_ids: set
    ) -> Tuple[Optional[str], Optional[str]]:
        """
        Find the insertion position for a new paragraph in the XML.
        
        Returns either:
        - (after_para_id, None): Insert after this paragraph
        - (None, before_para_id): Insert before this paragraph
        - (None, None): Insert at beginning of document
        
        IMPORTANT: We use body-level elements (not iter_paragraphs) to avoid
        confusion with table cell paragraphs. This ensures we find the correct
        position relative to tables, not inside them.
        
        Args:
            model: The DocumentModel
            para_id: ID of the new paragraph we want to insert
            original_para_ids: Set of para_ids that exist in the original document
            
        Returns:
            Tuple of (after_para_id, before_para_id) - one or both may be None
        """
        # Find our paragraph's position in body.elements
        para_elem_index = model.body.get_element_index(para_id)
        if para_elem_index < 0:
            return None, None
        
        # Walk backwards through body-level elements to find insertion position
        # This correctly handles tables as single units, not as individual cells
        for i in range(para_elem_index - 1, -1, -1):
            element = model.body.elements[i]
            
            if hasattr(element, 'para_id'):
                # It's a paragraph
                if element.para_id in original_para_ids:
                    logger.debug("Insert after body-level paragraph %s", element.para_id)
                    return element.para_id, None
            elif hasattr(element, 'rows'):
                # It's a table - we need to insert AFTER the table
                # Find the next original paragraph to insert BEFORE it
                # (inserting before X puts us right after the table)
                for j in range(para_elem_index + 1, len(model.body.elements)):
                    next_elem = model.body.elements[j]
                    if hasattr(next_elem, 'para_id') and next_elem.para_id in original_para_ids:
                        logger.debug("Table before us - insert before paragraph %s", next_elem.para_id)
                        return None, next_elem.para_id
                
                # No original paragraph after us - use the last cell of the table as
                # "after" reference, which will trigger the table-detection logic in
                # _insert_new_paragraph
                last_cell_para = None
                for para in element.iter_paragraphs():
                    last_cell_para = para.para_id
                if last_cell_para:
                    logger.debug("Table before us, no original paragraph after - insert after table via last cell %s", last_cell_para)
                    return last_cell_para, None
                
                # Shouldn't happen, but fall through to continue searching
                logger.debug("Table has no cells, continuing search")
        
        # No suitable position found walking backwards
        # Try to find the NEXT original paragraph to insert BEFORE
        for i in range(para_elem_index + 1, len(model.body.elements)):
            element = model.body.elements[i]
            if hasattr(element, 'para_id') and element.para_id in original_para_ids:
                logger.debug("No element before us - insert before %s", element.para_id)
                return None, element.para_id
        
        return None, None
