"""Guidance for external models using Stet over MCP (Stage 2, Milestone 3).

External clients never see Stet's agent system prompt (``src/agent/prompts.py``),
so its rules travel in the server ``instructions`` and in a few MCP-only tool
descriptions. The registry's own descriptions and the app are unchanged.

OpenAI's MCP hosts guarantee only the first 512 characters of ``instructions``
when deciding how to use a server, so the core rules come first and stand alone.
"""

from __future__ import annotations

from typing import Any

INSTRUCTIONS_CORE_LIMIT = 512
INSTRUCTIONS_MAX_LENGTH = 2500

_CORE = (
    "Stet revises existing Word (.docx) manuscripts with real tracked changes. Workflow: open_document, then "
    "list_comments / find_in_document / read_paragraph, then edit_paragraph with the full revised paragraph "
    "(tracked by default; leave author unset), then export_document to a NEW file name (the original is never "
    "overwritten). When an edit answers a reviewer comment, set addresses_thread_id and add a short "
    "add_comment_reply. Copy every [CITATION_n] token and every number exactly."
)

_DETAILS = """
More rules:
- Never guess a para_id: get it from list_comments, find_in_document or read_paragraph.
- Do not reply to a comment for edits made on the user's direct instruction; leave addresses_thread_id unset there.
- [CITATION_n] stands for a real Word citation field (e.g. EndNote). Drop a token only when deleting the cited \
material. If edit_paragraph returns degraded_citations, redo the edit keeping each token in its original wording.
- [TEXT_BOX_n] marks where a text box sits (read_paragraph lists its text, which cannot be edited). Keep each \
marker where the box should be; remove it only to delete the box; never invent one.
- Keep every number, year, percentage and statistic exactly, and keep the dash between the two numbers of a range. \
Add no count, percentage or trend the source does not state.
- Tabs and line breaks in a paragraph's text are part of it; keep them.
- To split, join, insert, delete or move paragraphs or change a paragraph's style (e.g. to a heading), use \
split_paragraph, merge_paragraphs, insert_paragraph, delete_paragraph, move_paragraph and set_paragraph_style; \
never use a line break to imitate a new paragraph.
- Tables: read_table shows a table as a grid; change it with edit_table (see its description). Merges, splits \
and columns are for the user in Word.
- Change bold, italic, underline, superscript, subscript or highlight with format_text; never retype text to \
change its formatting. Comments and replies accept **bold**, *italic* and ==highlight==.
- Tracked changes already in the document are kept when you edit. Accept or reject them with \
resolve_tracked_changes only when the user asks.
- Ask the user before calling export_document with overwrite=true.
- Write special characters (≥, ±, –) as the characters themselves.
- Reference files in the folder (PDF, spreadsheets, text) are read with read_file; list_workspace_files lists them.
- When finished, give a short summary of what you changed and the name of the saved copy."""

INSTRUCTIONS = _CORE + "\n" + _DETAILS

OPEN_DOCUMENT_DESCRIPTION = (
    "Open a Word document (.docx) in the folder so the document tools (list_comments, find_in_document, "
    "read_paragraph, edit_paragraph, the paragraph tools, format_text, the table tools, add_comment_reply, add_comment, "
    "remove_comment, "
    "resolve_tracked_changes, export_document) act on it. One document is open at a time. Unsaved work from an earlier session is "
    "restored (restored_unsaved_work). Save with export_document under a new name: the original file is never "
    "overwritten."
)
OPEN_DOCUMENT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "path": {"type": "string", "description": "Path of the .docx file, relative to the folder."},
        "discard_unsaved": {
            "type": "boolean",
            "default": False,
            "description": "Drop unsaved changes to the currently open document (or re-read this document from disk).",
        },
    },
    "required": ["path"],
}

DESCRIPTION_OVERRIDES: dict[str, str] = {
    "read_document": (
        "Summarize a .docx without opening it (counts, title, author, existing tracked changes). "
        "To read or edit a document, call open_document."
    ),
    "export_document": (
        "Save the open document, with its tracked changes and comments, as a copy (.docx) under a new path in the "
        "folder. The original file is never overwritten."
    ),
}

FIELD_DESCRIPTION_OVERRIDES: dict[str, dict[str, str]] = {
    "export_document": {
        "overwrite": "Replace an existing copy at this path. Ask the user before setting this.",
    },
}
