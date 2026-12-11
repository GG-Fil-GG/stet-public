"""Run Stet's MCP server over stdio: ``python -m src.mcp_server --root <folder>``.

stdout carries MCP messages only; logs and errors go to stderr.
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

import anyio
from mcp.server.stdio import stdio_server

from .server import build_server
from .version import stet_version

DEFAULT_PROG = "python -m src.mcp_server"


def _parse_args(argv: list[str] | None, prog: str) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog=prog, description="Stet MCP server (stdio)")
    parser.add_argument("--root", required=True, help="Workspace folder the server may read")
    parser.add_argument("--version", action="version", version=f"%(prog)s {stet_version()}")
    return parser.parse_args(argv)


async def _serve(root: Path) -> None:
    server = build_server(root)
    async with stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream, server.create_initialization_options())


def main(argv: list[str] | None = None, prog: str = DEFAULT_PROG) -> int:
    """Start the server; return a non-zero exit code if the folder is missing."""
    logging.basicConfig(stream=sys.stderr, level=logging.INFO)
    args = _parse_args(argv, prog)
    root = Path(args.root).expanduser().resolve()
    if not root.is_dir():
        print(f"Stet MCP server: folder not found: {root}", file=sys.stderr)
        return 2
    anyio.run(_serve, root)
    return 0


if __name__ == "__main__":
    sys.exit(main())
