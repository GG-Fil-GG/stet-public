"""Canonical, provider-neutral input schemas for agent tools.

Each tool's **LLM-facing** parameters are described by one Pydantic model.
These emit JSON Schema via ``model_json_schema()``. Per-provider translation
(OpenAI ``tools``, Ollama tool format, later Anthropic ``tools``) is the agent
loop's job in Milestone 3 — these schemas are the single source of truth it
translates from.

Note: handler-injected arguments (``model``, ``workspace_root``) are **not**
included here — they are resolved by the loop/workspace session, not supplied
by the LLM.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class ListWorkspaceFilesInput(BaseModel):
    """No LLM-supplied parameters; the workspace root is injected by the loop."""


class ReadDocumentInput(BaseModel):
    path: str = Field(..., description="Path to the .docx document to summarize.")


class ReadFileInput(BaseModel):
    path: str = Field(
        ...,
        description="Path to a reference file (pdf, xlsx, xls, csv, docx, rtf, pptx, txt, md).",
    )


class CreateDocumentInput(BaseModel):
    path: str = Field(..., description="Destination path for the new blank .docx file.")
    overwrite: bool = Field(
        False,
        description="Replace an existing file at the path. Requires explicit confirmation.",
    )


class ListCommentsInput(BaseModel):
    comment_filter: Literal["all", "open", "resolved"] = Field(
        "open", description="Which comment threads to include."
    )


class FindInDocumentInput(BaseModel):
    query: str = Field(
        ...,
        description=(
            "Text to locate in the open document. Matching is case-insensitive and "
            "whitespace-normalized, so a sentence pasted from the document will match "
            "even if spacing differs. Use this to find the para_id of a paragraph you "
            "want to read or edit."
        ),
    )
    max_results: int = Field(
        10, ge=1, le=100, description="Maximum number of matching paragraphs to return."
    )


class ReadParagraphInput(BaseModel):
    para_id: str = Field(..., description="The paragraph's w14:paraId.")


class EditParagraphInput(BaseModel):
    para_id: str = Field(..., description="The paragraph to edit (w14:paraId).")
    new_text: str = Field(
        ...,
        description=(
            "The full revised paragraph text. Reproduce every [CITATION_n] "
            "placeholder verbatim unless you are deliberately removing the cited "
            "material. Keep every [TEXT_BOX_n] marker where the text box should be; "
            "remove it only to delete the text box."
        ),
    )
    track_changes: bool = Field(
        True, description="Record the edit as a tracked change (True) or a plain edit (False)."
    )
    author: str = Field("Stet", description="Author name attributed to the edit.")
    addresses_thread_id: str | None = Field(
        None,
        description=(
            "Set to the comment thread's root id ONLY when this edit is made to "
            "address that reviewer comment. Leave unset for edits driven by the "
            "user's direct instructions rather than a specific comment. After a "
            "comment-driven edit, also call add_comment_reply on the same thread."
        ),
    )


class AddCommentReplyInput(BaseModel):
    thread_id: str = Field(..., description="Root comment id of the thread to reply to.")
    text: str = Field(..., description="Reply text. Markup: **bold**, *italic*, ==highlight== (yellow), nestable; \\* for a literal asterisk.")
    author: str = Field("Stet", description="Author name attributed to the reply.")


class AddCommentInput(BaseModel):
    para_id: str = Field(..., description="The paragraph to anchor the comment to (w14:paraId).")
    start: int = Field(..., description="Highlight start offset (inclusive) into the paragraph text as the tools return it (counting [CITATION_n] and [TEXT_BOX_n] as written).")
    end: int = Field(..., description="Highlight end offset (exclusive).")
    text: str = Field(..., description="The comment text. Markup: **bold**, *italic*, ==highlight== (yellow), nestable; \\* for a literal asterisk.")
    author: str = Field("Stet", description="Author name attributed to the comment.")


class RemoveCommentInput(BaseModel):
    comment_id: str = Field(
        ...,
        description="Comment id to remove. A root removes its whole thread; a reply removes itself.",
    )


class ResolveTrackedChangesInput(BaseModel):
    action: Literal["accept", "reject"] = Field(
        ..., description="Accept or reject the selected existing tracked changes."
    )
    para_ids: list[str] | None = Field(
        None,
        description=(
            'Paragraphs to cover (w14:paraId). Use ["*"] for the whole document; '
            "omit to cover every paragraph matching authors/change_ids."
        ),
    )
    authors: list[str] | None = Field(None, description="Only changes by these authors.")
    change_ids: list[str] | None = Field(
        None, description="Only these changes (change_id values from read_paragraph.tracked_changes)."
    )


def _track_field():
    return Field(True, description="Record the change as a tracked change (True) or apply it untracked (False).")


def _author_field():
    return Field("Stet", description="Author name attributed to the change.")


def _after_field():
    return Field(None, description="Place it directly after this paragraph (w14:paraId). Give this or before_para_id.")


def _before_field():
    return Field(None, description="Place it directly before this paragraph (w14:paraId). Give this or after_para_id.")


class SplitParagraphInput(BaseModel):
    para_id: str = Field(..., description="The paragraph to split (w14:paraId).")
    before_text: str = Field(
        ...,
        description=(
            "The text the new second paragraph starts with, copied exactly from the paragraph "
            "(e.g. its first few words). Must occur only once in the paragraph."
        ),
    )
    track_changes: bool = _track_field()
    author: str = _author_field()


class MergeParagraphsInput(BaseModel):
    para_id: str = Field(..., description="The first paragraph (w14:paraId); it is joined with the paragraph after it.")
    separator: str = Field(
        " ",
        description="Text placed between the two parts (default one space; skipped when either side already has whitespace there).",
    )
    track_changes: bool = _track_field()
    author: str = _author_field()


class InsertParagraphInput(BaseModel):
    text: str = Field(..., description="The new paragraph's text (one paragraph; no citations).")
    after_para_id: str | None = _after_field()
    before_para_id: str | None = _before_field()
    style: str | None = Field(
        None,
        description="Paragraph style name as shown in Word (e.g. 'Heading 2'). Default: matches the neighbouring text.",
    )
    track_changes: bool = _track_field()
    author: str = _author_field()


class DeleteParagraphInput(BaseModel):
    para_id: str = Field(..., description="The paragraph to delete (w14:paraId).")
    track_changes: bool = _track_field()
    author: str = _author_field()


class MoveParagraphInput(BaseModel):
    para_id: str = Field(..., description="The paragraph to move (w14:paraId).")
    after_para_id: str | None = _after_field()
    before_para_id: str | None = _before_field()
    track_changes: bool = _track_field()
    author: str = _author_field()


class SetParagraphStyleInput(BaseModel):
    para_id: str = Field(..., description="The paragraph to restyle (w14:paraId).")
    style: str = Field(
        ..., description="Paragraph style name as shown in Word (e.g. 'Heading 1', 'Normal') or its style id."
    )
    track_changes: bool = _track_field()
    author: str = _author_field()


def _format_field(what: str):
    return Field(None, description=f"True makes the text {what}, False removes it; omit to leave unchanged.")


class FormatTextInput(BaseModel):
    para_id: str = Field(..., description="The paragraph holding the text (w14:paraId).")
    text: str = Field(
        ...,
        description=(
            "The exact text to format, copied from read_paragraph. Must occur once in the paragraph "
            "unless all_occurrences is set."
        ),
    )
    bold: bool | None = _format_field("bold")
    italic: bool | None = _format_field("italic")
    underline: bool | None = _format_field("underlined")
    superscript: bool | None = _format_field("superscript")
    subscript: bool | None = _format_field("subscript")
    highlight: str | None = Field(
        None,
        description=(
            "Highlight colour (Word's names: yellow, green, cyan, magenta, blue, red, darkBlue, darkCyan, "
            "darkGreen, darkMagenta, darkRed, darkYellow, darkGray, lightGray, black), or \"none\" to remove it."
        ),
    )
    all_occurrences: bool = Field(False, description="Format every occurrence of text in the paragraph.")
    track_changes: bool = _track_field()
    author: str = _author_field()


def _table_field():
    return Field(..., description="The table: its id from list_tables or read_table (t1, t2, …), or a paragraph id in it.")


def _version_field():
    return Field(..., description="The version read_table returned with the grid you edited.")


class ListTablesInput(BaseModel):
    """No LLM-supplied parameters."""


class ReadTableInput(BaseModel):
    table: str = _table_field()
    start_row: int = Field(1, ge=1, description="First row to return (1 = r1).")
    max_rows: int = Field(50, ge=1, le=500, description="Maximum number of rows to return.")


class EditTableInput(BaseModel):
    table: str = _table_field()
    version: str = _version_field()
    grid: str = Field(
        ...,
        description=(
            "The edited grid, in read_table's form, header line (| id | c1 | …) included. Edit cell text in place; "
            "leave a row's line out to delete the row; add a line with id 'new' to insert a row there. Every row "
            "lists every column; keep < and ^ (merged positions) and · (no cell) as they are; separate a cell's "
            "paragraphs with <br> and keep their number; keep [CITATION_n] and [TEXT_BOX_n] exactly."
        ),
    )
    rows: str | None = Field(
        None,
        description="The rows the grid covers, as read_table returned them (e.g. 'r1-r50'). Omit for the whole table.",
    )
    track_changes: bool = _track_field()
    dry_run: bool = Field(False, description="Only check the edit and list the changes it would make.")
    author: str = _author_field()


class DeleteTableInput(BaseModel):
    table: str = _table_field()
    version: str = _version_field()
    track_changes: bool = _track_field()
    author: str = _author_field()


class ExportDocumentInput(BaseModel):
    path: str = Field(..., description="Destination path for the exported .docx.")
    include_track_changes: bool = Field(
        True, description="Emit tracked changes in the exported document."
    )
    overwrite: bool = Field(
        False,
        description="Replace an existing file at the path. Requires explicit confirmation.",
    )
