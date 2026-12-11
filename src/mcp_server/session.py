"""The MCP server's open document (Stage 2, Milestone 2).

``McpDocumentSession`` reuses the app's ``WorkspaceSession`` open / restore /
working-snapshot code with its own state folder, ``.stet/mcp/``, so an external
client and the app working in the same folder cannot interfere. It never writes
``.stet/workspace.json`` (the app's chat state) and never reads or creates
``.stet/config.json``.

Saving is copies only: the open document's own file is never overwritten, and
after a save the open document stays the original, so later saves can update
the same copy.
"""

from __future__ import annotations

import logging
import uuid
from pathlib import Path
from typing import Any

from src.agent import tools
from src.agent.errors import ToolError
from src.checkpoints import CheckpointStore
from src.document_model import DocumentModel
from src.workspace.config import WorkspaceConfig
from src.workspace.folder import CHECKPOINTS_DIRNAME, RESERVED_DIR, resolve_path
from src.workspace.state import WorkspaceSession

logger = logging.getLogger(__name__)

MCP_DIRNAME = "mcp"


class McpDocumentSession(WorkspaceSession):
    """One MCP server's document state for one folder (at most one open document)."""

    @classmethod
    def for_folder(cls, workspace_root: Path | str) -> "McpDocumentSession":
        """Create a session for ``workspace_root``; writes nothing until a document is opened."""
        return cls(
            workspace_id=uuid.uuid4().hex,
            workspace_root=Path(workspace_root).expanduser().resolve(),
            config=WorkspaceConfig(),
            checkpoint_store=None,  # created on the first checkpoint
        )

    @property
    def stet_dir(self) -> Path:
        return self.workspace_root / RESERVED_DIR / MCP_DIRNAME

    def persist(self) -> None:
        """No-op: the app's ``.stet/workspace.json`` is never written by the MCP server."""

    # ------------------------------------------------------------------ #
    # Opening
    # ------------------------------------------------------------------ #

    def open(self, path: str, discard_unsaved: bool = False) -> dict[str, Any]:
        """Make ``path`` the open document and return its summary.

        Refuses (``unsaved_changes``) to replace another document that has unsaved
        changes unless ``discard_unsaved``, which deletes that document's working
        snapshot. Re-opening the open document returns its summary unchanged; with
        ``discard_unsaved`` it is re-read from disk.
        """
        target = resolve_path(self.workspace_root, path)
        if not target.is_file():
            raise ToolError("not_found", f"Document not found: {path}")
        if target.suffix.lower() != ".docx":
            raise ToolError("unsupported_format", f"open_document opens .docx files only (got '{target.name}').")
        rel = self._to_rel(target)

        if self.document is not None:
            if rel == self.document_path and not discard_unsaved:
                return self.summary(restored=False)
            if self.unsaved_changes and not discard_unsaved:
                raise ToolError(
                    "unsaved_changes",
                    f"{self.document_path} has unsaved changes. Save a copy with export_document first, "
                    "or call open_document with discard_unsaved: true to drop them.",
                )
            if discard_unsaved:
                logger.info("Discarding unsaved MCP work on %s", self.document_path)
                self.clear_working_model(self.document_path)

        try:
            self.open_document(rel)
        except ToolError:
            raise
        except Exception as exc:  # noqa: BLE001 - surface parse failures as ToolError
            raise ToolError("parse_failed", f"Could not parse document: {exc}") from exc
        return self.summary(restored=self.restored_snapshot_saved_at is not None)

    def summary(self, restored: bool) -> dict[str, Any]:
        """``read_document``-style summary of the open document, plus whether unsaved work was restored."""
        model = self.require_document()
        target = resolve_path(self.workspace_root, self.document_path)
        result = tools.read_document(target)
        props = model.properties
        result.update(
            paragraph_count=model.paragraph_count,
            comment_count=model.comment_count,
            thread_count=model.thread_count,
            revision_count=model.revision_count,
            title=props.title,
            author=props.author,
            restored_unsaved_work=restored,
        )
        if restored:
            result["restored_saved_at"] = self.restored_snapshot_saved_at
        return result

    def require_document(self) -> DocumentModel:
        """Return the open document or raise ``no_document_open``."""
        if self.document is None:
            raise ToolError("no_document_open", "No document is open. Call open_document first.")
        return self.document

    # ------------------------------------------------------------------ #
    # Editing and saving
    # ------------------------------------------------------------------ #

    def checkpoint(self, label: str) -> None:
        """Snapshot the open document to ``.stet/mcp/checkpoints/``."""
        model = self.require_document()
        if self.checkpoint_store is None:
            self.checkpoint_store = CheckpointStore(
                self.stet_dir / CHECKPOINTS_DIRNAME, max_checkpoints=self.config.max_checkpoints
            )
        self.checkpoint_store.save(model, label=label)

    def check_save_target(self, path: str) -> None:
        """Raise ``original_protected`` if ``path`` is the open document's own file."""
        self.require_document()
        target = tools.resolve_in_workspace(self.workspace_root, path)
        original = resolve_path(self.workspace_root, self.document_path)
        if target == original or (target.exists() and target.samefile(original)):
            raise ToolError(
                "original_protected",
                f"{self.document_path} is the original document and is never overwritten. "
                "Save a copy under a new name.",
            )

    def mark_saved(self) -> None:
        """After a save-a-copy: the work is in the copy, so the original has no unsaved work."""
        model = self.require_document()
        model.is_dirty = False
        self.clear_working_model()
