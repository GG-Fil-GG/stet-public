"""MCP front door for Stet's agent tools (Stage 2, Milestones 1–3).

``build_server`` returns a low-level MCP server whose tools are generated from
the agent registry (``src/agent/registry.py``): same names, descriptions and
input schemas the agent loop sends to its model. Calls are dispatched with the
loop's rules — ``workspace_root`` injected, ``path_args`` resolved inside the
folder, arguments bound to the handler signature — and results are returned as
JSON text. Tool failures come back as MCP tool errors carrying the same error
JSON the loop produces, so the client's model can correct itself.

M2 adds the MCP-only ``open_document`` tool and the document tools, which act on
the server's open document (``McpDocumentSession``): a checkpoint before each
mutating tool, the unsaved-work snapshot updated after it, and saving to copies
only. Inbound text gets the loop's boundary cleaning (escape decoding, control
characters); results carry real characters, not placeholders.

M3 adds the server ``instructions`` and a few MCP-only description overrides
(``guidance.py``) for models that never see Stet's system prompt.
"""

from __future__ import annotations

import inspect
import json
import logging
from pathlib import Path
from typing import Any

import mcp_types as types
from mcp.server.lowlevel import Server

from src.agent import unicode_protection
from src.agent.errors import ToolError
from src.agent.registry import ToolSpec, get_tool
from src.agent.tools import resolve_in_workspace

from .guidance import (
    DESCRIPTION_OVERRIDES,
    FIELD_DESCRIPTION_OVERRIDES,
    INSTRUCTIONS,
    OPEN_DOCUMENT_DESCRIPTION,
    OPEN_DOCUMENT_SCHEMA,
)
from .session import McpDocumentSession
from .version import stet_version

logger = logging.getLogger(__name__)

SERVER_NAME = "stet"

OPEN_DOCUMENT = "open_document"

# Tools exposed over MCP, in listing order. All are registry tools except open_document.
MCP_TOOL_NAMES: tuple[str, ...] = (
    "list_workspace_files",
    "read_file",
    "read_document",
    OPEN_DOCUMENT,
    "list_comments",
    "find_in_document",
    "read_paragraph",
    "edit_paragraph",
    "split_paragraph",
    "merge_paragraphs",
    "insert_paragraph",
    "delete_paragraph",
    "move_paragraph",
    "set_paragraph_style",
    "format_text",
    "list_tables",
    "read_table",
    "edit_table",
    "delete_table",
    "add_comment_reply",
    "add_comment",
    "remove_comment",
    "resolve_tracked_changes",
    "export_document",
)


def _to_json(payload: Any) -> str:
    # Real characters, not \uXXXX escapes, so external models see "≥" as "≥".
    return json.dumps(payload, ensure_ascii=False)


def _error_result(error: dict[str, str]) -> types.CallToolResult:
    return types.CallToolResult(
        content=[types.TextContent(type="text", text=_to_json(error))],
        is_error=True,
    )


def _check_signature(name: str, func: Any, kwargs: dict[str, Any]) -> None:
    try:
        inspect.signature(func).bind(**kwargs)
    except TypeError as exc:
        raise ToolError("invalid_arguments", f"{name}: {exc}") from None


def _prepare_arguments(
    spec: ToolSpec, arguments: dict[str, Any], workspace_root: Path, model: Any = None,
    state_dir: Path | None = None,
) -> dict[str, Any]:
    """Inject loop-owned context and resolve path arguments inside the folder."""
    kwargs = dict(arguments)
    if spec.requires_model:
        kwargs["model"] = model
    if spec.requires_workspace_root:
        kwargs["workspace_root"] = workspace_root
    if spec.requires_state_dir:
        kwargs["state_dir"] = state_dir
    for arg in spec.path_args:
        if kwargs.get(arg) is not None:
            kwargs[arg] = str(resolve_in_workspace(workspace_root, kwargs[arg]))
    _check_signature(spec.name, spec.handler, kwargs)
    return kwargs


def _run_tool(name: str, arguments: dict[str, Any], session: McpDocumentSession) -> Any:
    if name == OPEN_DOCUMENT:
        _check_signature(name, session.open, arguments)
        return session.open(**arguments)

    spec = get_tool(name)
    model = session.require_document() if spec.requires_model else None
    kwargs = _prepare_arguments(spec, arguments, session.workspace_root, model, session.stet_dir)
    if name == "export_document":
        session.check_save_target(kwargs["path"])
    if spec.mutating:
        session.checkpoint(f"before {name}")
    result = spec.handler(**kwargs)
    if spec.mutating:
        session.sync_working_model()
    if name == "export_document":
        session.mark_saved()
    return result


def call_registry_tool(
    name: str, arguments: dict[str, Any] | None, session: McpDocumentSession
) -> types.CallToolResult:
    """Run one exposed tool against ``session`` and wrap its result or error for MCP."""
    if name not in MCP_TOOL_NAMES:
        return _error_result({"error": "unknown_tool", "message": f"Unknown tool: {name}"})
    try:
        result = _run_tool(name, unicode_protection.restore_arguments(arguments or {}), session)
    except ToolError as exc:
        logger.info("MCP tool %s failed: %s", name, exc.code)
        return _error_result(exc.to_dict())
    return types.CallToolResult(content=[types.TextContent(type="text", text=_to_json(result))])


def _tool_listing(name: str) -> types.Tool:
    if name == OPEN_DOCUMENT:
        return types.Tool(name=name, description=OPEN_DOCUMENT_DESCRIPTION, input_schema=OPEN_DOCUMENT_SCHEMA)
    spec = get_tool(name)
    schema = spec.json_schema()
    for field_name, text in FIELD_DESCRIPTION_OVERRIDES.get(name, {}).items():
        schema["properties"][field_name]["description"] = text
    description = DESCRIPTION_OVERRIDES.get(name, spec.description)
    return types.Tool(name=spec.name, description=description, input_schema=schema)


def build_server(workspace_root: Path | str) -> Server:
    """Build the Stet MCP server for one workspace folder (one open document at a time)."""
    session = McpDocumentSession.for_folder(workspace_root)
    tools = [_tool_listing(name) for name in MCP_TOOL_NAMES]

    async def on_list_tools(ctx: Any, params: types.PaginatedRequestParams | None) -> types.ListToolsResult:
        return types.ListToolsResult(tools=tools)

    async def on_call_tool(ctx: Any, params: types.CallToolRequestParams) -> types.CallToolResult:
        return call_registry_tool(params.name, params.arguments, session)

    return Server(
        SERVER_NAME,
        version=stet_version(),
        instructions=INSTRUCTIONS,
        on_list_tools=on_list_tools,
        on_call_tool=on_call_tool,
    )
