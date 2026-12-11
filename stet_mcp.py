"""Entry point of the ``stet-mcp`` executable (Stage 2, Milestone 4).

Built with PyInstaller from ``StetMCP.spec``; runs Stet's MCP server over stdio:
``stet-mcp --root <folder>``. Same as ``python -m src.mcp_server``.
"""

from __future__ import annotations

import sys

from src.mcp_server.__main__ import main as _server_main

PROG = "stet-mcp"


def main(argv: list[str] | None = None) -> int:
    """Run the MCP server under the ``stet-mcp`` program name."""
    return _server_main(argv, prog=PROG)


if __name__ == "__main__":
    sys.exit(main())
