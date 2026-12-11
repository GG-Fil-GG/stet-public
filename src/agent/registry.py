"""Agent tool registry: maps tool name -> handler + schema + metadata.

The registry is the single lookup surface the agent loop (Milestone 3) uses to
discover tools, obtain their JSON schemas, and dispatch calls. The
``requires_model`` / ``requires_workspace_root`` flags tell the loop which
context arguments to inject (the LLM never supplies these).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from pydantic import BaseModel

from . import table_tools, tools, tool_schemas


@dataclass(frozen=True)
class ToolSpec:
    """A registered tool: its handler, input schema, and injection metadata.

    ``mutating`` marks tools that change the in-memory ``DocumentModel`` (drives
    the agent loop's ``per_mutating_tool`` checkpoint policy in M3). File writers
    (``export_document`` / ``create_document``) are *not* mutating in this sense —
    they write files, not the model, and a model snapshot would not undo them.
    """

    name: str
    handler: Callable[..., dict]
    input_schema: type[BaseModel]
    description: str
    requires_model: bool = False
    requires_workspace_root: bool = False
    # M5: the session's state folder (.stet/ or .stet/mcp/), where base copies go.
    requires_state_dir: bool = False
    mutating: bool = False
    path_args: tuple[str, ...] = ()

    def json_schema(self) -> dict:
        """JSON Schema for the LLM-facing input parameters."""
        return self.input_schema.model_json_schema()


_SPECS: tuple[ToolSpec, ...] = (
    ToolSpec(
        name="list_workspace_files",
        handler=tools.list_workspace_files,
        input_schema=tool_schemas.ListWorkspaceFilesInput,
        description="List user files in the workspace folder (excludes the .stet/ namespace).",
        requires_workspace_root=True,
    ),
    ToolSpec(
        name="read_document",
        handler=tools.read_document,
        input_schema=tool_schemas.ReadDocumentInput,
        description="Parse a .docx and return a summary (counts, title, author).",
        path_args=("path",),
    ),
    ToolSpec(
        name="read_file",
        handler=tools.read_file,
        input_schema=tool_schemas.ReadFileInput,
        description="Read a reference file (pdf, xlsx, xls, csv, docx, rtf, pptx, txt, md) and return extracted text.",
        path_args=("path",),
    ),
    ToolSpec(
        name="create_document",
        handler=tools.create_document,
        input_schema=tool_schemas.CreateDocumentInput,
        description="Create a new blank .docx at a path from the bundled template.",
        requires_workspace_root=True,
    ),
    ToolSpec(
        name="list_comments",
        handler=tools.list_comments,
        input_schema=tool_schemas.ListCommentsInput,
        description=(
            "List comment threads in the open document, filtered by status. Each thread's "
            "para_id (and end_para_id when the comment spans paragraphs or table cells) is "
            "where the comment is anchored: pass these ids to read_paragraph and "
            "edit_paragraph. Comments in a table include table_row and table_header; "
            "comments on a single point include context, with ▮ at the comment's position."
        ),
        requires_model=True,
    ),
    ToolSpec(
        name="find_in_document",
        handler=tools.find_in_document,
        input_schema=tool_schemas.FindInDocumentInput,
        description=(
            "Find paragraphs in the open document whose text contains a query "
            "(case-insensitive, whitespace-tolerant). Use this to get the para_id "
            "of a sentence the user pasted or described, before reading or editing it."
        ),
        requires_model=True,
    ),
    ToolSpec(
        name="read_paragraph",
        handler=tools.read_paragraph,
        input_schema=tool_schemas.ReadParagraphInput,
        description="Read a paragraph's text, style, formatting, comments, and revision state.",
        requires_model=True,
    ),
    ToolSpec(
        name="edit_paragraph",
        handler=tools.edit_paragraph,
        input_schema=tool_schemas.EditParagraphInput,
        description=(
            "Replace a paragraph's text, as a tracked change or plain edit. If the "
            "result contains degraded_citations, those citations would be saved as "
            "plain text: re-issue the edit keeping each [CITATION_n] placeholder in "
            "its original word context. To split, join, insert, delete or move "
            "paragraphs, use the paragraph tools; never use a line break to imitate "
            "a new paragraph. In a table cell, edit each paragraph separately: a blank "
            "line in new_text is refused there."
        ),
        requires_model=True,
        mutating=True,
    ),
    ToolSpec(
        name="split_paragraph",
        handler=tools.split_paragraph,
        input_schema=tool_schemas.SplitParagraphInput,
        description=(
            "Split a paragraph in two, Word-style (tracked by default). The second paragraph starts at "
            "before_text and gets a new para_id (new_para_id); formatting, citations and comments stay in place."
        ),
        requires_model=True,
        requires_state_dir=True,
        mutating=True,
    ),
    ToolSpec(
        name="merge_paragraphs",
        handler=tools.merge_paragraphs,
        input_schema=tool_schemas.MergeParagraphsInput,
        description=(
            "Join a paragraph with the paragraph after it (tracked by default: Word shows them joined; "
            "the join completes when the change is accepted)."
        ),
        requires_model=True,
        requires_state_dir=True,
        mutating=True,
    ),
    ToolSpec(
        name="insert_paragraph",
        handler=tools.insert_paragraph,
        input_schema=tool_schemas.InsertParagraphInput,
        description=(
            "Insert a new paragraph after or before an existing one (tracked by default). Its style matches "
            "the surrounding text unless style is given (e.g. 'Heading 2')."
        ),
        requires_model=True,
        requires_state_dir=True,
        mutating=True,
    ),
    ToolSpec(
        name="delete_paragraph",
        handler=tools.delete_paragraph,
        input_schema=tool_schemas.DeleteParagraphInput,
        description=(
            "Delete a whole paragraph including its paragraph break (tracked by default), so accepting the "
            "change in Word leaves no empty paragraph."
        ),
        requires_model=True,
        requires_state_dir=True,
        mutating=True,
    ),
    ToolSpec(
        name="move_paragraph",
        handler=tools.move_paragraph,
        input_schema=tool_schemas.MoveParagraphInput,
        description=(
            "Move a paragraph after or before another one. Tracked (default), Word shows it as a move and the "
            "paragraph at the new position has a new para_id (new_para_id). As in Word, a paragraph with a tracked "
            "deletion is recorded as deleted and re-inserted instead (recorded_as)."
        ),
        requires_model=True,
        requires_state_dir=True,
        mutating=True,
    ),
    ToolSpec(
        name="set_paragraph_style",
        handler=tools.set_paragraph_style,
        input_schema=tool_schemas.SetParagraphStyleInput,
        description=(
            "Change a paragraph's style, e.g. make it a heading ('Heading 1') or body text ('Normal'). "
            "Tracked by default as a formatting change. Unknown styles are refused with the document's style list."
        ),
        requires_model=True,
        requires_state_dir=True,
        mutating=True,
    ),
    ToolSpec(
        name="format_text",
        handler=tools.format_text,
        input_schema=tool_schemas.FormatTextInput,
        description=(
            "Set or remove bold, italic, underline, superscript, subscript or highlight on exact text in a "
            "paragraph (tracked by default, as Word records a formatting change). Use this for any formatting "
            "change; never retype text to change its formatting."
        ),
        requires_model=True,
        requires_state_dir=True,
        mutating=True,
    ),
    ToolSpec(
        name="list_tables",
        handler=table_tools.list_tables,
        input_schema=tool_schemas.ListTablesInput,
        description="List the open document's tables: id (t1, t2, …), size, first row and the text just above each.",
        requires_model=True,
    ),
    ToolSpec(
        name="read_table",
        handler=table_tools.read_table,
        input_schema=tool_schemas.ReadTableInput,
        description=(
            "Read a whole table (or a slice of a long one) as a grid: one line per row (r1, r2, …), one cell per "
            "grid column (c1, c2, …). < means merged with the cell to the left, ^ merged with the cell above, · no "
            "cell; <br> separates paragraphs in a cell. Returns the version and each cell's paragraph ids. Read a "
            "table before changing it."
        ),
        requires_model=True,
    ),
    ToolSpec(
        name="edit_table",
        handler=table_tools.edit_table,
        input_schema=tool_schemas.EditTableInput,
        description=(
            "Change a table by sending back its edited grid from read_table (tracked by default): edit cell text, "
            "leave out a row's line to delete the row, add a line with id 'new' to insert a row. Stet compares by "
            "row and column ids; the whole edit is refused, naming the row and column, if any part cannot be made. "
            "Merging or splitting cells and changing columns are not supported yet. A deleted row stays visible "
            "as deleted until accepted. Use dry_run to check a large edit first."
        ),
        requires_model=True,
        requires_state_dir=True,
        mutating=True,
    ),
    ToolSpec(
        name="delete_table",
        handler=table_tools.delete_table,
        input_schema=tool_schemas.DeleteTableInput,
        description="Delete a whole table (tracked by default: every row becomes a tracked row deletion, as in Word).",
        requires_model=True,
        requires_state_dir=True,
        mutating=True,
    ),
    ToolSpec(
        name="add_comment_reply",
        handler=tools.add_comment_reply,
        input_schema=tool_schemas.AddCommentReplyInput,
        description="Add a reply to an existing comment thread. Supports **bold**, *italic* and ==highlight== markup.",
        requires_model=True,
        mutating=True,
    ),
    ToolSpec(
        name="add_comment",
        handler=tools.add_comment,
        input_schema=tool_schemas.AddCommentInput,
        description=(
            "Add a new root comment anchored to a character range in a paragraph. "
            "Supports **bold**, *italic* and ==highlight== markup."
        ),
        requires_model=True,
        mutating=True,
    ),
    ToolSpec(
        name="remove_comment",
        handler=tools.remove_comment,
        input_schema=tool_schemas.RemoveCommentInput,
        description="Remove a comment (a root removes its whole thread; a reply removes itself).",
        requires_model=True,
        mutating=True,
    ),
    ToolSpec(
        name="resolve_tracked_changes",
        handler=tools.resolve_tracked_changes,
        input_schema=tool_schemas.ResolveTrackedChangesInput,
        description=(
            "Accept or reject tracked changes the document already carries (other "
            "authors', or Stet's from an earlier session). Use only when the user asks. "
            "Not tracked itself; Stet's edits from this session are not covered. A table "
            "row's tracked insertion or deletion is resolved with the row (rows)."
        ),
        requires_model=True,
        requires_state_dir=True,
        mutating=True,
    ),
    ToolSpec(
        name="export_document",
        handler=tools.export_document,
        input_schema=tool_schemas.ExportDocumentInput,
        description="Serialize the open document to a .docx at a path.",
        requires_model=True,
        requires_workspace_root=True,
    ),
)

TOOLS: dict[str, ToolSpec] = {spec.name: spec for spec in _SPECS}


def get_tool(name: str) -> ToolSpec:
    """Return the ToolSpec for ``name``, or raise KeyError if unknown."""
    return TOOLS[name]


def list_tools() -> list[ToolSpec]:
    """Return all registered tool specs in registration order."""
    return list(_SPECS)
