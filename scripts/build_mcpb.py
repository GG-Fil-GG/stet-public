"""Build Stet's Claude Desktop extension (.mcpb) from a built stet-mcp folder (Stage 2, Milestone 4).

Usage (after ``.venv/bin/pyinstaller StetMCP.spec``)::

    .venv/bin/python scripts/build_mcpb.py
    -> dist/stet-<version>-<platform>.mcpb

The .mcpb is a ZIP: ``manifest.json`` (from ``packaging/mcpb/manifest.json`` with
the version and platform filled in) plus the executable folder under
``server/stet-mcp/``. Symbolic links in the PyInstaller output are stored as the
files they point to, and executable permissions are kept.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import platform as platform_module
import stat
import sys
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.mcp_server.version import stet_version  # noqa: E402

logger = logging.getLogger(__name__)

MANIFEST_TEMPLATE = REPO_ROOT / "packaging" / "mcpb" / "manifest.json"
DEFAULT_BINARY_DIR = REPO_ROOT / "dist" / "stet-mcp"
SERVER_PREFIX = "server/stet-mcp"


def default_platform() -> str:
    """``<os>-<arch>`` of this machine, e.g. ``darwin-arm64``."""
    return f"{sys.platform}-{platform_module.machine().lower()}"


def render_manifest(version: str, platform: str) -> dict:
    """The manifest template with ``version`` and the platform's OS filled in."""
    manifest = json.loads(MANIFEST_TEMPLATE.read_text(encoding="utf-8"))
    manifest["version"] = version
    manifest["compatibility"]["platforms"] = [platform.split("-", 1)[0]]
    return manifest


def _zip_info(path: Path, arcname: str) -> zipfile.ZipInfo:
    info = zipfile.ZipInfo.from_file(path, arcname)  # follows symlinks: stores the target's content and mode
    info.compress_type = zipfile.ZIP_DEFLATED
    return info


def build_mcpb(binary_dir: Path, out_path: Path, version: str, platform: str) -> Path:
    """Write the .mcpb for ``binary_dir`` (a PyInstaller one-folder build) to ``out_path``."""
    binary_dir = Path(binary_dir)
    executable = binary_dir / "stet-mcp"
    if not executable.is_file() and not (binary_dir / "stet-mcp.exe").is_file():
        raise FileNotFoundError(f"No stet-mcp executable in {binary_dir}; run pyinstaller StetMCP.spec first")
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    manifest = render_manifest(version, platform)
    with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("manifest.json", json.dumps(manifest, indent=2, ensure_ascii=False))
        for dirpath, _dirnames, filenames in os.walk(binary_dir, followlinks=True):
            for filename in sorted(filenames):
                path = Path(dirpath) / filename
                rel = path.relative_to(binary_dir).as_posix()
                info = _zip_info(path, f"{SERVER_PREFIX}/{rel}")
                with open(path, "rb") as fh:
                    zf.writestr(info, fh.read())
    logger.info("Wrote %s (%.1f MB)", out_path, out_path.stat().st_size / 1e6)
    return out_path


def is_executable(info: zipfile.ZipInfo) -> bool:
    """Whether a ZIP entry carries a Unix executable bit."""
    return bool((info.external_attr >> 16) & stat.S_IXUSR)


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    version = stet_version()
    parser = argparse.ArgumentParser(description="Build Stet's Claude Desktop extension (.mcpb)")
    parser.add_argument("--binary-dir", type=Path, default=DEFAULT_BINARY_DIR)
    parser.add_argument("--platform", default=default_platform())
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args(argv)
    out = args.out or REPO_ROOT / "dist" / f"stet-{version}-{args.platform}.mcpb"
    try:
        build_mcpb(args.binary_dir, out, version, args.platform)
    except FileNotFoundError as exc:
        logger.error("%s", exc)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
