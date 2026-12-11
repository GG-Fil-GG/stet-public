"""
Paragraph and Run data structures for the Document Model.

These represent the content elements of a Word document.
"""

import re
from dataclasses import dataclass, field
from typing import Optional, Dict, Any, List, Tuple
from enum import Enum

from .serializer_common import PLACEHOLDER_RE, TEXT_BOX_MARKER_RE, is_text_box_marker, strip_text_boxes


class RevisionType(Enum):
    """Type of tracked change."""
    INSERTION = "insertion"      # <w:ins>
    DELETION = "deletion"        # <w:del>
    FORMATTING = "formatting"    # <w:rPrChange>
    MOVE_FROM = "move_from"      # <w:moveFrom>
    MOVE_TO = "move_to"          # <w:moveTo>


@dataclass
class RunFormatting:
    """
    Run-level formatting properties.
    
    These map to <w:rPr> elements in Word XML.
    """
    bold: bool = False
    italic: bool = False
    underline: bool = False
    strike: bool = False
    superscript: bool = False
    subscript: bool = False
    
    font_name: Optional[str] = None
    font_size: Optional[float] = None    # Points
    color: Optional[str] = None          # Hex color (e.g., "FF0000")
    highlight: Optional[str] = None      # Highlight color name
    
    # For future expansion
    custom_properties: Dict[str, Any] = field(default_factory=dict)
    
    def __eq__(self, other: object) -> bool:
        """Check formatting equality (ignoring custom_properties for simplicity)."""
        if not isinstance(other, RunFormatting):
            return False
        return (
            self.bold == other.bold and
            self.italic == other.italic and
            self.underline == other.underline and
            self.strike == other.strike and
            self.superscript == other.superscript and
            self.subscript == other.subscript and
            self.font_name == other.font_name and
            self.font_size == other.font_size and
            self.color == other.color and
            self.highlight == other.highlight
        )
    
    def is_empty(self) -> bool:
        """Check if this represents no formatting (all defaults)."""
        return (
            not self.bold and
            not self.italic and
            not self.underline and
            not self.strike and
            not self.superscript and
            not self.subscript and
            self.font_name is None and
            self.font_size is None and
            self.color is None and
            self.highlight is None
        )
    
    def copy(self) -> 'RunFormatting':
        """Create a copy of this formatting."""
        return RunFormatting(
            bold=self.bold,
            italic=self.italic,
            underline=self.underline,
            strike=self.strike,
            superscript=self.superscript,
            subscript=self.subscript,
            font_name=self.font_name,
            font_size=self.font_size,
            color=self.color,
            highlight=self.highlight,
            custom_properties=dict(self.custom_properties)
        )
    
    def to_dict(self) -> Dict[str, Any]:
        """Serialize to dictionary."""
        return {
            'bold': self.bold,
            'italic': self.italic,
            'underline': self.underline,
            'strike': self.strike,
            'superscript': self.superscript,
            'subscript': self.subscript,
            'font_name': self.font_name,
            'font_size': self.font_size,
            'color': self.color,
            'highlight': self.highlight,
            'custom_properties': self.custom_properties,
        }
    
    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> 'RunFormatting':
        """Deserialize from dictionary."""
        return cls(
            bold=data.get('bold', False),
            italic=data.get('italic', False),
            underline=data.get('underline', False),
            strike=data.get('strike', False),
            superscript=data.get('superscript', False),
            subscript=data.get('subscript', False),
            font_name=data.get('font_name'),
            font_size=data.get('font_size'),
            color=data.get('color'),
            highlight=data.get('highlight'),
            custom_properties=data.get('custom_properties', {}),
        )
    
    def to_html(self, text: str) -> str:
        """
        Wrap text in HTML tags based on formatting.
        
        Order matters for proper nesting:
        - Outer: subscript/superscript (structural)
        - Middle: underline, strike
        - Inner: bold, italic (emphasis)
        
        Args:
            text: The plain text to wrap
            
        Returns:
            HTML string with appropriate formatting tags
        """
        import html as html_module
        result = html_module.escape(text)
        
        # Apply formatting from innermost to outermost
        if self.bold:
            result = f'<b>{result}</b>'
        if self.italic:
            result = f'<i>{result}</i>'
        if self.underline:
            result = f'<u>{result}</u>'
        if self.strike:
            result = f'<s>{result}</s>'
        if self.superscript:
            result = f'<sup>{result}</sup>'
        if self.subscript:
            result = f'<sub>{result}</sub>'
        
        return result
    
    def to_formatting_set(self) -> set:
        """
        Convert formatting to a set of format identifiers.
        
        Used for comparing formatting between original and revised text.
        
        Returns:
            Set of strings like {'bold', 'italic', 'subscript'}
        """
        result = set()
        if self.bold:
            result.add('bold')
        if self.italic:
            result.add('italic')
        if self.underline:
            result.add('underline')
        if self.strike:
            result.add('strike')
        if self.superscript:
            result.add('superscript')
        if self.subscript:
            result.add('subscript')
        return result


@dataclass
class Run:
    """
    A run of text with uniform formatting.
    
    In Word, formatting changes require run boundaries. A paragraph like:
    "Hello WORLD today" (where WORLD is bold) has 3 runs.
    """
    # Content
    text: str
    
    # Formatting
    formatting: RunFormatting = field(default_factory=RunFormatting)
    style_id: Optional[str] = None  # Character style reference
    
    # Position within paragraph (computed during parsing, updated on edits)
    start_offset: int = 0   # Character offset in paragraph
    end_offset: int = 0     # Character offset in paragraph
    
    # Track change context (if this run is inside w:ins or w:del)
    revision_type: Optional[RevisionType] = None
    revision_id: Optional[str] = None
    revision_author: Optional[str] = None
    revision_date: Optional[str] = None
    
    # Original XML (for elements we don't fully parse)
    _raw_xml: Optional[str] = None
    
    def __post_init__(self):
        """Ensure end_offset is set correctly if not provided."""
        if self.end_offset == 0 and self.text:
            self.end_offset = self.start_offset + len(self.text)
    
    @property
    def length(self) -> int:
        """Length of this run's text."""
        return len(self.text)
    
    def is_deleted(self) -> bool:
        """Is this run part of a deletion (track change)?"""
        return self.revision_type == RevisionType.DELETION
    
    def is_inserted(self) -> bool:
        """Is this run part of an insertion (track change)?"""
        return self.revision_type == RevisionType.INSERTION
    
    def to_dict(self) -> Dict[str, Any]:
        """Serialize to dictionary."""
        return {
            'text': self.text,
            'formatting': self.formatting.to_dict(),
            'style_id': self.style_id,
            'start_offset': self.start_offset,
            'end_offset': self.end_offset,
            'revision_type': self.revision_type.value if self.revision_type else None,
            'revision_id': self.revision_id,
            'revision_author': self.revision_author,
            'revision_date': self.revision_date,
        }
    
    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> 'Run':
        """Deserialize from dictionary."""
        revision_type = None
        if data.get('revision_type'):
            revision_type = RevisionType(data['revision_type'])
        return cls(
            text=data.get('text', ''),
            formatting=RunFormatting.from_dict(data.get('formatting', {})),
            style_id=data.get('style_id'),
            start_offset=data.get('start_offset', 0),
            end_offset=data.get('end_offset', 0),
            revision_type=revision_type,
            revision_id=data.get('revision_id'),
            revision_author=data.get('revision_author'),
            revision_date=data.get('revision_date'),
        )
    
    def to_html(self) -> str:
        """
        Generate HTML for this run with formatting applied.
        
        Returns:
            HTML string with text wrapped in appropriate tags
        """
        return self.formatting.to_html(self.text)


@dataclass
class ParagraphProperties:
    """
    Paragraph-level formatting properties.
    
    These map to <w:pPr> elements in Word XML.
    """
    alignment: Optional[str] = None      # left, center, right, justify
    indent_left: Optional[float] = None  # Points
    indent_right: Optional[float] = None
    indent_first: Optional[float] = None
    spacing_before: Optional[float] = None
    spacing_after: Optional[float] = None
    line_spacing: Optional[float] = None
    
    # For future expansion
    custom_properties: Dict[str, Any] = field(default_factory=dict)
    
    def to_dict(self) -> Dict[str, Any]:
        """Serialize to dictionary."""
        return {
            'alignment': self.alignment,
            'indent_left': self.indent_left,
            'indent_right': self.indent_right,
            'indent_first': self.indent_first,
            'spacing_before': self.spacing_before,
            'spacing_after': self.spacing_after,
            'line_spacing': self.line_spacing,
            'custom_properties': self.custom_properties,
        }
    
    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> 'ParagraphProperties':
        """Deserialize from dictionary."""
        return cls(
            alignment=data.get('alignment'),
            indent_left=data.get('indent_left'),
            indent_right=data.get('indent_right'),
            indent_first=data.get('indent_first'),
            spacing_before=data.get('spacing_before'),
            spacing_after=data.get('spacing_after'),
            line_spacing=data.get('line_spacing'),
            custom_properties=data.get('custom_properties', {}),
        )


@dataclass
class Paragraph:
    """
    A document paragraph.
    
    Key insight: We track character positions within the paragraph to enable
    plain text ↔ DOM mapping and anchor management.
    """
    # Identity
    para_id: str          # w14:paraId (8-char hex, first char MUST be 0-7)
    text_id: str          # w14:textId (8-char hex, > 0 and < 0x80000000)
    
    # Content
    runs: List[Run] = field(default_factory=list)
    
    # Formatting
    properties: ParagraphProperties = field(default_factory=ParagraphProperties)
    style_id: Optional[str] = None  # Reference to named style (e.g., "Heading1")
    # M5: pending revision on the paragraph mark ("inserted", "deleted",
    # "moved_from", "moved_to") and whether the paragraph holds moved text.
    mark_revision: Optional[str] = None
    has_moved_text: bool = False
    
    # Position in document
    index: int = 0  # Position in body.elements
    
    # Field codes (EndNote citations, etc.) - extracted at parse time
    # Maps placeholder (e.g., "[CITATION_1]") -> original field code XML
    field_codes: Dict[str, str] = field(default_factory=dict)
    
    # Raw text extracted from runs (before placeholder injection)
    # Used to map placeholders back to their display text locations
    _raw_text: Optional[str] = None
    
    # Cached computed properties (invalidated on edit)
    _plain_text: Optional[str] = None
    _char_count: Optional[int] = None
    
    @property
    def plain_text(self) -> str:
        """
        Get concatenated plain text of all runs (excluding deleted text).
        
        If field_codes are present, returns text with placeholders (e.g., [CITATION_1])
        instead of the field code display text (e.g., [1]).
        """
        if self._plain_text is None:
            # Get raw text from runs (a text box's run holds its marker, H17)
            raw = ''.join(
                run.text for run in self.runs 
                if not run.is_deleted()
            )
            self._raw_text = self._without_box_markers(raw)
            
            # Apply field code placeholders if present
            # Replace ALL occurrences of each display text with its placeholder.
            # This ensures consistency between model text and serializer's original text,
            # even when LLM adds new citations that look like "[1]".
            if self.field_codes:
                text_with_placeholders = raw
                for placeholder, field_xml in self.field_codes.items():
                    display_text = self._extract_field_display_text(field_xml)
                    if display_text and display_text in text_with_placeholders:
                        text_with_placeholders = text_with_placeholders.replace(
                            display_text, placeholder
                        )
                self._plain_text = text_with_placeholders
            else:
                self._plain_text = raw
        return self._plain_text
    
    def _extract_field_display_text(self, field_xml: str) -> str:
        """
        Extract the visible display text from a field code XML fragment.
        
        For EndNote citations, this is typically something like "[1]" or "(Author 2023)".
        The display text is in <w:t> elements between the field code markers.
        """
        # Find all text content within the field code (a text box has none, H17)
        text_matches = re.findall(r'<w:t[^>]*>([^<]*)</w:t>', strip_text_boxes(field_xml))
        return ''.join(text_matches)

    def _without_box_markers(self, text: str) -> str:
        if not self.field_codes:
            return text
        return TEXT_BOX_MARKER_RE.sub(lambda m: '' if m.group(0) in self.field_codes else m.group(0), text)

    def is_text_box_run(self, run: 'Run') -> bool:
        """Whether ``run`` is a text box's marker run (H17)."""
        return is_text_box_marker(run.text) and run.text in self.field_codes

    def text_box_markers(self) -> List[str]:
        """The paragraph's ``[TEXT_BOX_n]`` markers, in field-code order (H17)."""
        return [ph for ph in self.field_codes if is_text_box_marker(ph)]

    def to_run_text(self, text_with_placeholders: str) -> str:
        """``text_with_placeholders`` as the runs hold it: citations as their display text, text-box markers kept."""
        result = text_with_placeholders
        for placeholder, field_xml in self.field_codes.items():
            if is_text_box_marker(placeholder):
                continue
            display_text = self._extract_field_display_text(field_xml)
            if display_text and placeholder in result:
                result = result.replace(placeholder, display_text)
        return result
    
    @property
    def raw_text(self) -> str:
        """Get raw text without placeholder substitution (for export); text-box markers removed (H17)."""
        if self._raw_text is None:
            # Trigger plain_text to compute _raw_text
            _ = self.plain_text
        return self._raw_text or ''
    
    def to_html(self, include_deleted: bool = False) -> str:
        """
        Generate HTML representation of the paragraph with formatting.
        
        Concatenates HTML from all runs, applying character-level formatting
        (bold, italic, underline, super/subscript) via HTML tags.
        
        Args:
            include_deleted: If True, include deleted text (for debugging)
            
        Returns:
            HTML string with formatted text
        """
        parts = []
        for run in self.runs:
            if run.is_deleted() and not include_deleted:
                continue
            parts.append(run.to_html())
        return ''.join(parts)
    
    def to_display_html(self) -> str:
        """
        Generate HTML for UI display, with field code placeholders converted.
        
        Similar to to_html() but replaces [CITATION_X] placeholders with
        their original display text (e.g., [1]).
        
        Returns:
            HTML string suitable for UI display
        """
        html = self.to_html()
        
        # Convert placeholders back to display text
        if self.field_codes:
            html = self.get_display_text(html)
        
        return html
    
    def get_display_text(self, text_with_placeholders: str) -> str:
        """
        Convert placeholders back to display text for UI display.
        
        Args:
            text_with_placeholders: Text containing [CITATION_X] placeholders
            
        Returns:
            Text with placeholders replaced by original display text (e.g., [1]);
            text-box markers removed (H17)
        """
        return self._without_box_markers(self.to_run_text(text_with_placeholders))
    
    @property
    def full_text(self) -> str:
        """Get concatenated plain text of all runs (including deleted text)."""
        return ''.join(run.text for run in self.runs)
    
    @property
    def char_count(self) -> int:
        """Total character count (excluding deleted text)."""
        if self._char_count is None:
            self._char_count = len(self.plain_text)
        return self._char_count
    
    def get_run_at_offset(self, char_offset: int) -> Tuple[Optional[Run], int]:
        """
        Find the run containing a character offset.
        
        Args:
            char_offset: Character position in the paragraph's plain text
            
        Returns:
            Tuple of (run, offset_within_run) or (None, -1) if not found
        """
        current_offset = 0
        for run in self.runs:
            if run.is_deleted():
                continue
            run_length = len(run.text)
            if current_offset <= char_offset < current_offset + run_length:
                return (run, char_offset - current_offset)
            current_offset += run_length
        return (None, -1)
    
    def invalidate_cache(self) -> None:
        """Clear cached computed properties after modification."""
        self._plain_text = None
        self._raw_text = None
        self._char_count = None
    
    def recalculate_run_offsets(self) -> None:
        """Recalculate start_offset and end_offset for all runs."""
        current_offset = 0
        for run in self.runs:
            run.start_offset = current_offset
            run.end_offset = current_offset + len(run.text)
            current_offset = run.end_offset
        self.invalidate_cache()
    
    def _run_offset(self, offset: int) -> int:
        """Map an offset in ``plain_text`` (placeholders) to one in the runs' text (citation display text).

        An offset inside a placeholder moves to the placeholder's nearer edge.
        """
        if not self.field_codes:
            return offset
        shift = 0
        for m in re.finditer(r'\[CITATION_\d+\]', self.plain_text):
            if m.start() >= offset:
                break
            display = self._extract_field_display_text(self.field_codes.get(m.group(0), ''))
            if not display:
                continue
            if offset < m.end():
                return m.start() + shift + (len(display) if offset - m.start() > m.end() - offset else 0)
            shift += len(display) - len(m.group(0))
        return offset + shift

    def display_offset(self, offset: int) -> int:
        """Map an offset in ``plain_text`` (citation placeholders, text-box markers) to one in the visible text.

        An offset inside a placeholder or marker moves to its nearer edge; one past the end stays past it.
        """
        if not self.field_codes:
            return offset
        plain = self.plain_text
        if offset > len(plain):
            return len(self.get_display_text(plain)) + offset - len(plain)
        for m in PLACEHOLDER_RE.finditer(plain):
            if m.start() < offset < m.end():
                offset = m.start() if offset - m.start() <= m.end() - offset else m.end()
                break
        return len(self.get_display_text(plain[:offset]))

    def insert_text(self, offset: int, text: str, formatting: Optional[RunFormatting] = None) -> None:
        """
        Insert text at a character offset.
        
        Args:
            offset: Character position to insert at (in ``plain_text``)
            text: Text to insert (citation placeholders are stored as their display text,
                text-box markers as they are)
            formatting: Formatting for the new text (uses run's formatting if None)
        """
        if not text:
            return
        if self.field_codes:
            offset = self._run_offset(offset)
            text = self.to_run_text(text)
            
        run, offset_in_run = self.get_run_at_offset(offset)
        
        if run is None:
            # Insert at end
            new_run = Run(
                text=text,
                formatting=formatting or RunFormatting(),
                start_offset=self.char_count
            )
            self.runs.append(new_run)
        elif offset_in_run == 0:
            # Insert at beginning of run
            if formatting is None or formatting == run.formatting:
                run.text = text + run.text
            else:
                # Insert new run before
                run_idx = self.runs.index(run)
                new_run = Run(text=text, formatting=formatting)
                self.runs.insert(run_idx, new_run)
        elif offset_in_run == len(run.text):
            # Insert at end of run
            if formatting is None or formatting == run.formatting:
                run.text = run.text + text
            else:
                # Insert new run after
                run_idx = self.runs.index(run)
                new_run = Run(text=text, formatting=formatting)
                self.runs.insert(run_idx + 1, new_run)
        else:
            # Split the run
            run_idx = self.runs.index(run)
            before_text = run.text[:offset_in_run]
            after_text = run.text[offset_in_run:]
            
            run.text = before_text
            
            if formatting is None or formatting == run.formatting:
                # Same formatting, just insert text
                new_run = Run(text=text + after_text, formatting=run.formatting.copy())
            else:
                # Different formatting, create two new runs
                new_run = Run(text=text, formatting=formatting)
                after_run = Run(text=after_text, formatting=run.formatting.copy())
                self.runs.insert(run_idx + 1, new_run)
                self.runs.insert(run_idx + 2, after_run)
                self.recalculate_run_offsets()
                return
            
            self.runs.insert(run_idx + 1, new_run)
        
        self.recalculate_run_offsets()
    
    def delete_text(self, start: int, end: int) -> str:
        """
        Delete text between start and end offsets.
        
        Args:
            start: Start character offset
            end: End character offset
            
        Returns:
            The deleted text
        """
        if start >= end or start < 0:
            return ""
        
        deleted_text = self.plain_text[start:end]
        if self.field_codes:
            start, end = self._run_offset(start), self._run_offset(end)
        
        # Find affected runs and modify them
        runs_to_remove = []
        current_offset = 0
        
        for run in self.runs:
            if run.is_deleted():
                continue
                
            run_start = current_offset
            run_end = current_offset + len(run.text)
            
            if run_end <= start:
                # Run is entirely before deletion
                current_offset = run_end
                continue
            elif run_start >= end:
                # Run is entirely after deletion
                break
            elif run_start >= start and run_end <= end:
                # Run is entirely within deletion
                runs_to_remove.append(run)
            elif run_start < start and run_end > end:
                # Deletion is entirely within this run
                delete_start = start - run_start
                delete_end = end - run_start
                run.text = run.text[:delete_start] + run.text[delete_end:]
            elif run_start < start:
                # Deletion starts within this run
                delete_start = start - run_start
                run.text = run.text[:delete_start]
            elif run_end > end:
                # Deletion ends within this run
                delete_end = end - run_start
                run.text = run.text[delete_end:]
            
            current_offset = run_end
        
        for run in runs_to_remove:
            self.runs.remove(run)
        
        self.recalculate_run_offsets()
        return deleted_text

    def has_revision_runs(self) -> bool:
        """Does this paragraph carry tracked insertions/deletions from its source file?"""
        return any(run.revision_type is not None for run in self.runs)

    def replace_text_keeping_revisions(self, start: int, end: int, text: str) -> str:
        """Replace ``plain_text[start:end]`` with ``text`` without disturbing tracked changes (H5).

        Only the words the edit changes are touched: deleted runs stay where
        they were, and surviving text of an inserted run stays inserted (same id,
        author and date). New text joins the neighbouring run's formatting as a
        plain run. Returns the replaced text.
        """
        import difflib

        old_ph = self.plain_text
        replaced = old_ph[start:end]
        new_ph = old_ph[:start] + text + old_ph[end:]
        old_raw = ''.join(run.text for run in self.runs if not run.is_deleted())
        new_raw = self.to_run_text(new_ph) if self.field_codes else new_ph

        spans: List[Tuple[int, int, Run]] = []
        deleted_at: List[Tuple[int, Run]] = []
        offset = 0
        for run in self.runs:
            if run.is_deleted():
                deleted_at.append((offset, run))
            else:
                spans.append((offset, offset + len(run.text), run))
                offset += len(run.text)

        new_runs: List[Run] = []
        next_deleted = 0

        def flush_deleted(upto: int) -> None:
            nonlocal next_deleted
            while next_deleted < len(deleted_at) and deleted_at[next_deleted][0] <= upto:
                new_runs.append(deleted_at[next_deleted][1])
                next_deleted += 1

        def piece_of(run: Run, piece: str, keep_revision: bool) -> Run:
            return Run(
                text=piece,
                formatting=run.formatting.copy(),
                style_id=run.style_id,
                revision_type=run.revision_type if keep_revision else None,
                revision_id=run.revision_id if keep_revision else None,
                revision_author=run.revision_author if keep_revision else None,
                revision_date=run.revision_date if keep_revision else None,
            )

        def run_near(pos: int) -> Optional[Run]:
            for s, e, run in spans:
                if s <= pos < e:
                    return run
            return spans[-1][2] if spans else None

        token_re = r'\[TEXT_BOX_\d+\]|\w+|\s+|[^\w\s]'
        old_tokens = re.findall(token_re, old_raw)
        new_tokens = re.findall(token_re, new_raw)
        old_at = [0]
        for tok in old_tokens:
            old_at.append(old_at[-1] + len(tok))
        new_at = [0]
        for tok in new_tokens:
            new_at.append(new_at[-1] + len(tok))

        for tag, t1, t2, u1, u2 in difflib.SequenceMatcher(
            None, old_tokens, new_tokens, autojunk=False
        ).get_opcodes():
            i1, i2, j1, j2 = old_at[t1], old_at[t2], new_at[u1], new_at[u2]
            if tag == 'equal':
                for s, e, run in spans:
                    a, b = max(s, i1), min(e, i2)
                    if a < b:
                        flush_deleted(a)
                        new_runs.append(piece_of(run, old_raw[a:b], keep_revision=True))
                continue
            flush_deleted(i1)
            if tag in ('replace', 'insert'):
                near = run_near(i1)
                if near is None:
                    new_runs.append(Run(text=new_raw[j1:j2]))
                else:
                    new_runs.append(piece_of(near, new_raw[j1:j2], keep_revision=False))
        flush_deleted(len(old_raw))

        merged: List[Run] = []
        for run in new_runs:
            prev = merged[-1] if merged else None
            if (
                prev is not None
                and prev.revision_type == run.revision_type
                and prev.revision_id == run.revision_id
                and prev.formatting == run.formatting
                and prev.style_id == run.style_id
            ):
                prev.text += run.text
            else:
                merged.append(run)
        self.runs = merged
        self.recalculate_run_offsets()
        return replaced
    
    def to_dict(self) -> Dict[str, Any]:
        """Serialize to dictionary."""
        return {
            'para_id': self.para_id,
            'text_id': self.text_id,
            'runs': [run.to_dict() for run in self.runs],
            'properties': self.properties.to_dict(),
            'style_id': self.style_id,
            'mark_revision': self.mark_revision,
            'has_moved_text': self.has_moved_text,
            'index': self.index,
            'field_codes': self.field_codes,
        }
    
    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> 'Paragraph':
        """Deserialize from dictionary."""
        para = cls(
            para_id=data.get('para_id', ''),
            text_id=data.get('text_id', ''),
            runs=[Run.from_dict(r) for r in data.get('runs', [])],
            properties=ParagraphProperties.from_dict(data.get('properties', {})),
            style_id=data.get('style_id'),
            mark_revision=data.get('mark_revision'),
            has_moved_text=bool(data.get('has_moved_text', False)),
            index=data.get('index', 0),
            field_codes=data.get('field_codes', {}),
        )
        return para
