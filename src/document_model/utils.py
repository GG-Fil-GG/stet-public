"""
Utility functions for the Document Model.

Includes ID generators with proper constraints and collision checking.
"""

import uuid
import random
from typing import Set


def generate_valid_para_id(existing_ids: Set[str], max_attempts: int = 100) -> str:
    """
    Generate a unique, valid w14:paraId value.
    
    CRITICAL: First character MUST be 0-7. Word interprets paraId as a signed
    32-bit integer and rejects values >= 0x80000000 (first char 8-F).
    
    textId and durableId have their own limits (generate_text_id,
    generate_durable_id); only rsid values can use the full 0-F range.
    
    Args:
        existing_ids: Set of all paraIds already in the document
        max_attempts: Maximum generation attempts before raising error
    
    Returns:
        A unique 8-character uppercase hex string with first char 0-7
    
    Raises:
        RuntimeError: If unable to generate unique ID after max_attempts
    
    Validated 2026-02-16: Tested all 16 first-char values (0-F) across 4 comments.
    """
    for _ in range(max_attempts):
        raw = uuid.uuid4().hex[:8].upper()
        first_char = raw[0]
        if first_char in '89ABCDEF':
            # Map 8-F to 0-7 by taking modulo 8
            new_first = str(int(first_char, 16) % 8)
            raw = new_first + raw[1:]
        if raw not in existing_ids:
            return raw
    raise RuntimeError(f"Failed to generate unique paraId after {max_attempts} attempts")


def generate_hex_id(existing_ids: Set[str], max_attempts: int = 100) -> str:
    """
    Generate a unique random hex ID with no first-char constraint.
    
    Use for: rsidR
    Do NOT use for: paraId, textId or durableId (they must stay below
    0x80000000 / 0x7FFFFFFF; use generate_valid_para_id, generate_text_id,
    generate_durable_id)
    
    Args:
        existing_ids: Set of existing IDs of this type in the document
        max_attempts: Maximum generation attempts before raising error
    
    Returns:
        A unique 8-character uppercase hex string
    
    Raises:
        RuntimeError: If unable to generate unique ID after max_attempts
    """
    for _ in range(max_attempts):
        new_id = uuid.uuid4().hex[:8].upper()
        if new_id not in existing_ids:
            return new_id
    raise RuntimeError(f"Failed to generate unique hex ID after {max_attempts} attempts")


# [MS-DOCX] 2.6.2.4 and CT_CommentId: textId is > 0 and < 0x80000000; a comment's
# durableId is > 0 and < 0x7FFFFFFF. Word collapses a comment whose durableId is
# out of range to a point (H18).
TEXT_ID_LIMIT = 0x80000000
DURABLE_ID_LIMIT = 0x7FFFFFFF


def _generate_id_below(limit: int, existing_ids: Set[str], max_attempts: int, kind: str) -> str:
    existing = {e.upper() for e in existing_ids}
    for _ in range(max_attempts):
        new_id = f"{random.randint(1, limit - 1):08X}"
        if new_id not in existing:
            return new_id
    raise RuntimeError(f"Failed to generate unique {kind} after {max_attempts} attempts")


def generate_text_id(existing_ids: Set[str], max_attempts: int = 100) -> str:
    """A unique ``w14:textId``: 8 uppercase hex digits, from 00000001 to 7FFFFFFF (H18)."""
    return _generate_id_below(TEXT_ID_LIMIT, existing_ids, max_attempts, "textId")


def generate_durable_id(existing_ids: Set[str], max_attempts: int = 100) -> str:
    """A unique comment ``durableId``: 8 uppercase hex digits, from 00000001 to 7FFFFFFE (H18)."""
    return _generate_id_below(DURABLE_ID_LIMIT, existing_ids, max_attempts, "durableId")


def is_valid_durable_id(durable_id: str) -> bool:
    """Whether a comment ``durableId`` is in Word's range (> 0 and < 0x7FFFFFFF) (H18)."""
    try:
        return 0 < int(durable_id.strip("{}"), 16) < DURABLE_ID_LIMIT
    except ValueError:
        return False


def generate_comment_id(existing_ids: Set[int], max_attempts: int = 1000) -> str:
    """
    Generate a unique comment ID (integer as string).
    
    Word uses sequential IDs but random IDs work fine for threading.
    We use random to avoid conflicts with existing IDs.
    
    Args:
        existing_ids: Set of existing comment IDs (as integers)
        max_attempts: Maximum generation attempts before raising error
    
    Returns:
        A unique integer as string (e.g., "1234")
    
    Raises:
        RuntimeError: If unable to generate unique ID after max_attempts
    """
    for _ in range(max_attempts):
        new_id = random.randint(100, 9999)
        if new_id not in existing_ids:
            return str(new_id)
    raise RuntimeError(f"Failed to generate unique comment ID after {max_attempts} attempts")


def is_valid_para_id(para_id: str) -> bool:
    """
    Check if a paraId value is valid (first char 0-7).
    
    Args:
        para_id: The paraId to validate
        
    Returns:
        True if valid, False otherwise
    """
    if not para_id or len(para_id) != 8:
        return False
    try:
        # Check it's valid hex
        int(para_id, 16)
        # Check first char constraint
        return para_id[0] in '01234567'
    except ValueError:
        return False


def find_run_start(xml: str, before: int) -> int:
    """Return the index of the last ``<w:r>``/``<w:r …>`` start tag before ``before``.

    A bare ``rfind('<w:r')`` also matches ``<w:rPr>``, ``<w:rFonts>``, ``<w:rStyle>``
    etc., which splits a formatted run in half. Returns -1 if there is none.
    """
    pos = before
    while True:
        pos = xml.rfind('<w:r', 0, pos)
        if pos == -1:
            return -1
        if xml[pos + 4:pos + 5] in (' ', '>'):
            return pos


def is_valid_hex_id(hex_id: str) -> bool:
    """
    Check if a hex ID is valid (8 uppercase hex chars).
    
    Args:
        hex_id: The ID to validate
        
    Returns:
        True if valid, False otherwise
    """
    if not hex_id or len(hex_id) != 8:
        return False
    try:
        int(hex_id, 16)
        return hex_id == hex_id.upper()
    except ValueError:
        return False
