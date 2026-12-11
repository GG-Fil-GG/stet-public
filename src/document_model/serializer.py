"""
DocumentSerializer - Serialize DocumentModel back to DOCX.

Thin orchestrator: ZIP lifecycle and document.xml coordination.
Implementation details live in serializer_*.py mixins.
"""

import logging
import re
import shutil
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Optional

import html

logger = logging.getLogger(__name__)

_source_xml_cache: dict = {}


def _read_source_document_xml(source_path: Path) -> str:
    """Return the source's ``word/document.xml``, cached by path + mtime + size."""
    stat = source_path.stat()
    key = (str(source_path.resolve()), stat.st_mtime_ns, stat.st_size)
    cached = _source_xml_cache.get("entry")
    if cached and cached[0] == key:
        return cached[1]
    with zipfile.ZipFile(source_path, "r") as zin:
        xml = normalize_run_breaks(zin.read("word/document.xml").decode("utf-8"))
    _source_xml_cache["entry"] = (key, xml)
    return xml

from .model import DocumentModel
from .paragraph import Paragraph, RunFormatting
from .serializer_common import (
    _sanitize_for_xml,
    denormalize_run_breaks,
    element_end,
    find_paragraph,
    normalize_run_breaks,
)
from .serializer_comments import SerializerCommentsMixin
from .serializer_field_codes import SerializerFieldCodesMixin
from .serializer_formatting import SerializerFormattingMixin
from .serializer_revisions import SerializerRevisionsMixin
from .tracked_changes import change_filter, resolve_paragraph_xml

class DocumentSerializer(
    SerializerFieldCodesMixin,
    SerializerFormattingMixin,
    SerializerCommentsMixin,
    SerializerRevisionsMixin,
):
    """Serializes a DocumentModel back to DOCX."""

    """
    Serializes a DocumentModel back to DOCX.
    
    Strategy:
    1. Copy original DOCX as base (preserve unknown elements)
    2. Use string manipulation for XML updates (preserves namespaces)
    3. Write comment XML files with proper threading
    4. Insert revision markup into document.xml
    """
    
    # XML namespaces
    NS = {
        'w': 'http://schemas.openxmlformats.org/wordprocessingml/2006/main',
        'w14': 'http://schemas.microsoft.com/office/word/2010/wordml',
        'w15': 'http://schemas.microsoft.com/office/word/2012/wordml',
        'w16cid': 'http://schemas.microsoft.com/office/word/2016/wordml/cid',
        'w16cex': 'http://schemas.microsoft.com/office/word/2018/wordml/cex',
    }
    
    NS_W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
    NS_W14 = '{http://schemas.microsoft.com/office/word/2010/wordml}'
    NS_W15 = '{http://schemas.microsoft.com/office/word/2012/wordml}'
    NS_W16CID = '{http://schemas.microsoft.com/office/word/2016/wordml/cid}'
    NS_W16CEX = '{http://schemas.microsoft.com/office/word/2018/wordml/cex}'
    
    def __init__(self):
        """Initialize the serializer."""
        # Formatting info for track changes (set during serialize())
        self._formatting_info: Dict[str, str] = {}
        # Comments present in the source DOCX but absent from the model are
        # treated as removed and stripped from every comment part. Populated
        # per-serialize by _compute_removed_comments().
        self._removed_comment_ids: set = set()
        self._removed_para_ids: set = set()
        self._removed_durable_ids: set = set()
        # Citations the M9e safety net kept as static text, recorded per
        # serialize/probe (H3): [{"para_id", "placeholder", "display_text"}].
        self.degraded_fields: list = []
    
    def serialize(
        self,
        model: DocumentModel,
        output_path: Path,
        include_track_changes: bool = True,
        preserve_original: bool = True,
        formatting_info: Optional[Dict[str, str]] = None
    ) -> None:
        """
        Serialize DocumentModel to DOCX file.
        
        Args:
            model: The DocumentModel to serialize
            output_path: Path where the output .docx will be written
            include_track_changes: Whether to include track change markup
            preserve_original: If True, use original DOCX as template
            formatting_info: Optional dict mapping para_id to revised_text_html.
                            Used for generating rPrChange on EQUAL text with
                            different formatting, and for applying formatting
                            to INSERT text.
            
        Raises:
            FileNotFoundError: If source_path not set and preserve_original=True
            ValueError: If model has no source_path when needed
        """
        # Store formatting info for use by _apply_diff_to_paragraph
        self._formatting_info = formatting_info or {}
        self.degraded_fields = []
        if preserve_original and not model.source_path:
            raise ValueError("Cannot preserve original: model has no source_path")
        
        if preserve_original and not model.source_path.exists():
            raise FileNotFoundError(f"Source file not found: {model.source_path}")
        
        output_path = Path(output_path)
        
        # Use a temp file for atomic write
        temp_path = output_path.with_suffix('.docx.tmp')
        
        try:
            with zipfile.ZipFile(model.source_path, 'r') as zin:
                # Determine which comments were removed (present in source, gone
                # from the model) so each comment part can strip them.
                self._compute_removed_comments(zin, model)
                self._plan_durable_id_repairs(zin, model)
                with zipfile.ZipFile(temp_path, 'w', zipfile.ZIP_DEFLATED) as zout:
                    # Process each item in the original archive
                    for item in zin.namelist():
                        if item == 'word/document.xml':
                            # Update document.xml with changes
                            original_xml = normalize_run_breaks(zin.read(item).decode('utf-8'))
                            modified_xml = denormalize_run_breaks(self._serialize_document_xml(
                                model, original_xml, include_track_changes
                            ))
                            zout.writestr(item, modified_xml.encode('utf-8'))
                            
                        elif item == 'word/comments.xml':
                            # Generate comments.xml from model
                            original_xml = zin.read(item).decode('utf-8')
                            modified_xml = self._serialize_comments_xml(model, original_xml)
                            zout.writestr(item, modified_xml.encode('utf-8'))
                            
                        elif item == 'word/commentsExtended.xml':
                            # Generate commentsExtended.xml (threading)
                            original_xml = zin.read(item).decode('utf-8')
                            modified_xml = self._serialize_comments_extended_xml(model, original_xml)
                            zout.writestr(item, modified_xml.encode('utf-8'))
                            
                        elif item == 'word/commentsIds.xml':
                            # Generate commentsIds.xml (durable IDs)
                            original_xml = zin.read(item).decode('utf-8')
                            modified_xml = self._serialize_comments_ids_xml(model, original_xml)
                            modified_xml = self._repair_durable_ids(modified_xml, 'w16cid:durableId')
                            zout.writestr(item, modified_xml.encode('utf-8'))
                            
                        elif item == 'word/commentsExtensible.xml':
                            # Generate commentsExtensible.xml (UTC timestamps)
                            # Need commentsIds.xml to map para_id to durable_id
                            original_xml = zin.read(item).decode('utf-8')
                            comments_ids_xml = zin.read('word/commentsIds.xml').decode('utf-8') if 'word/commentsIds.xml' in zin.namelist() else ''
                            modified_xml = self._serialize_comments_extensible_xml(model, original_xml, comments_ids_xml)
                            modified_xml = self._repair_durable_ids(modified_xml, 'w16cex:durableId')
                            zout.writestr(item, modified_xml.encode('utf-8'))
                            
                        else:
                            # Copy other files unchanged
                            zout.writestr(item, zin.read(item))
            
            # Atomic move
            shutil.move(str(temp_path), str(output_path))
            
        except Exception:
            # Clean up temp file on error
            if temp_path.exists():
                temp_path.unlink()
            raise
    
    def probe_field_degrades(self, model: DocumentModel, para_ids) -> list:
        """Predict which citations a save would keep as static text (H3).

        Runs the same per-paragraph restore paths a save does — the tracked diff
        against the paragraph's source ``<w:p>`` and/or the plain-edit rebuild —
        for each of ``para_ids`` only (no file written, model untouched), and
        returns the M9e safety-net degrades:
        ``[{"para_id", "placeholder", "display_text"}]``. Returns ``[]`` when the
        model has no readable source file.
        """
        wanted = {
            pid for pid in para_ids
            if (p := model.get_paragraph(pid)) is not None and p.field_codes
        }
        if not wanted or model.source_path is None:
            return []
        try:
            original_xml = _read_source_document_xml(Path(model.source_path))
        except (OSError, KeyError, zipfile.BadZipFile):
            logger.warning("Degrade probe: could not read %s", model.source_path)
            return []
        original_xml = self._apply_resolutions(model, original_xml)
        self.degraded_fields = []
        pending = list(model.revisions.get_pending_revisions())
        revised_ids = {r.para_id for r in pending}
        author = pending[0].author if pending else "Stet"
        timestamp = pending[0].timestamp if pending else datetime.now(timezone.utc)
        for para_id in wanted:
            paragraph = model.get_paragraph(para_id)
            if para_id in revised_ids:
                match = find_paragraph(original_xml, para_id)
                if match:
                    self._revise_modified_paragraph(
                        match.group(0), paragraph, author, timestamp, 1, model
                    )
            elif para_id in model._plain_edited_para_ids:
                match = find_paragraph(original_xml, para_id)
                if match:
                    self._revise_modified_paragraph(
                        match.group(0), paragraph, author, timestamp, 1, model, tracked=False
                    )
        return [d for d in self.degraded_fields if d["para_id"] in wanted]

    def _serialize_document_xml(
        self,
        model: DocumentModel,
        original_xml: str,
        include_track_changes: bool
    ) -> str:
        """
        Update document.xml with paragraph changes and comment anchors.
        
        Args:
            model: The DocumentModel
            original_xml: Original document.xml content
            include_track_changes: Whether to include revision markup
            
        Returns:
            Modified document.xml content
        """
        modified_xml = self._apply_resolutions(model, original_xml)
        self._tracked_rebuilt = set()
        
        # Insert track changes if enabled and there are pending revisions
        if include_track_changes and model.revisions.pending_count > 0:
            modified_xml = self._serialize_revisions(model, modified_xml)
        modified_xml = self._insert_plain_paragraphs(model, modified_xml)
        
        # Apply plain edits (paragraphs modified without track changes)
        modified_xml = self._serialize_plain_edits(model, modified_xml)
        modified_xml = self._remove_plain_deleted_paragraphs(model, modified_xml)
        
        # Update/insert comment anchors
        modified_xml = self._serialize_comment_anchors(model, modified_xml)
        
        return modified_xml
    
    def _insert_plain_paragraphs(self, model: DocumentModel, doc_xml: str) -> str:
        """Write paragraphs added without track changes (H14)."""
        wanted = {pid for pid, (tracked, _) in model._inserted_para_ids.items() if not tracked}
        for paragraph in model.body.iter_paragraphs():
            if paragraph.para_id not in wanted:
                continue
            present = self._extract_all_para_ids(doc_xml)
            if paragraph.para_id in present:
                continue
            after_para_id, before_para_id = self._find_insertion_position(model, paragraph.para_id, present)
            doc_xml, _ = self._insert_new_paragraph(
                doc_xml, paragraph, after_para_id, before_para_id, "Stet", datetime.now(), 1, tracked=False,
                source_para_id=model._inserted_para_ids[paragraph.para_id][1],
            )
        return doc_xml

    def _remove_plain_deleted_paragraphs(self, model: DocumentModel, doc_xml: str) -> str:
        """Remove paragraphs deleted without track changes (H9)."""
        model_para_ids = {p.para_id for p in model.body.iter_paragraphs()}
        for para_id, tracked in model._deleted_para_ids.items():
            if tracked or para_id in model_para_ids:
                continue
            match = re.search(r'<w:p\s[^>]*w14:paraId="' + re.escape(para_id) + r'"', doc_xml)
            end = element_end(doc_xml, match.start(), 'p') if match else -1
            if end == -1:
                logger.warning("Deleted paragraph %s not found in the source", para_id)
                continue
            doc_xml = doc_xml[:match.start()] + doc_xml[end:]
        return doc_xml

    def _apply_resolutions(self, model: DocumentModel, doc_xml: str) -> str:
        """Replay this session's accept/reject of existing tracked changes on the source paragraphs (H5).

        Runs before any Stet edit is diffed, so an edit's baseline is the
        resolved paragraph.
        """
        for para_id, entries in model._resolved_changes.items():
            match = find_paragraph(doc_xml, para_id)
            if not match:
                logger.warning("Resolved paragraph %s not found in the source", para_id)
                continue
            para_xml = match.group(0)
            for action, ids in entries:
                para_xml = resolve_paragraph_xml(para_xml, action, change_filter(change_ids=set(ids))).xml
            doc_xml = doc_xml[:match.start()] + para_xml + doc_xml[match.end():]
        return doc_xml

    def _serialize_plain_edits(self, model: DocumentModel, doc_xml: str) -> str:
        """
        Write plain (non-tracked) edits to document.xml.
        
        Processes only paragraphs explicitly edited with track_change=False
        (tracked via model._plain_edited_para_ids). Each is rewritten from the
        same word-level diff as a tracked edit, applied untracked (H5), so its
        properties, comment anchors, field codes and any existing tracked
        changes survive in place. A paragraph the tracked path already rebuilt
        is skipped: its diff covers the plain edit too.
        """
        if not model._plain_edited_para_ids:
            return doc_xml
        
        modified_xml = doc_xml
        already_rebuilt = self._tracked_rebuilt
        next_rev_id = self._get_max_revision_id(doc_xml) + 1
        timestamp = datetime.now(timezone.utc)
        
        for paragraph in model.body.iter_paragraphs():
            if paragraph.para_id not in model._plain_edited_para_ids:
                continue
            if paragraph.para_id in already_rebuilt:
                continue
            modified_xml, next_rev_id = self._revise_modified_paragraph(
                modified_xml, paragraph, "Stet", timestamp, next_rev_id, model, tracked=False
            )
        
        return modified_xml
    
    def _build_rpr_xml(self, formatting: RunFormatting) -> str:
        """Build <w:rPr> XML from a RunFormatting object. Returns empty string if no formatting."""
        if formatting.is_empty():
            return ''
        
        props = []
        if formatting.bold:
            props.append('<w:b/>')
        if formatting.italic:
            props.append('<w:i/>')
        if formatting.underline:
            props.append('<w:u w:val="single"/>')
        if formatting.strike:
            props.append('<w:strike/>')
        if formatting.superscript:
            props.append('<w:vertAlign w:val="superscript"/>')
        if formatting.subscript:
            props.append('<w:vertAlign w:val="subscript"/>')
        if formatting.font_name:
            safe_name = _sanitize_for_xml(html.escape(formatting.font_name, quote=True))
            props.append(f'<w:rFonts w:ascii="{safe_name}" w:hAnsi="{safe_name}"/>')
        if formatting.font_size is not None:
            half_points = int(formatting.font_size * 2)
            props.append(f'<w:sz w:val="{half_points}"/>')
        if formatting.color:
            props.append(f'<w:color w:val="{formatting.color}"/>')
        if formatting.highlight:
            props.append(f'<w:highlight w:val="{formatting.highlight}"/>')
        
        if not props:
            return ''
        return '<w:rPr>' + ''.join(props) + '</w:rPr>'
    
    def _get_timestamp(self) -> str:
        """Get current timestamp in Word format."""
        return datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
    
    # =========================================================================
    # Field Code Handling (EndNote, Zotero, etc.)
    # =========================================================================
    
