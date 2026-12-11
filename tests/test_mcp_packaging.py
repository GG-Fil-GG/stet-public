"""Stage 2 M4: stet-mcp entry point, version, and the Claude Desktop extension (.mcpb)."""

import importlib.util
import json
import os
import stat
import zipfile
from pathlib import Path

import anyio
import pytest
from mcp import Client

import stet_mcp
from src.mcp_server import MCP_TOOL_NAMES, build_server
from src.mcp_server.version import UNKNOWN_VERSION, stet_version

REPO_ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("build_mcpb", REPO_ROOT / "scripts" / "build_mcpb.py")
build_mcpb_module = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(build_mcpb_module)

MANIFEST = json.loads((REPO_ROOT / "packaging" / "mcpb" / "manifest.json").read_text(encoding="utf-8"))


def _fake_binary_dir(tmp_path: Path) -> Path:
    folder = tmp_path / "stet-mcp"
    (folder / "_internal" / "lib").mkdir(parents=True)
    exe = folder / "stet-mcp"
    exe.write_bytes(b"#!/bin/sh\necho stet\n")
    exe.chmod(0o755)
    (folder / "_internal" / "pyproject.toml").write_text('[project]\nversion = "9.9.9"\n', encoding="utf-8")
    real = folder / "_internal" / "lib" / "libreal.dylib"
    real.write_bytes(b"binary")
    os.symlink("lib/libreal.dylib", folder / "_internal" / "liblink.dylib")
    return folder


class TestVersion:
    def test_reads_pyproject_version(self):
        assert stet_version() not in ("", UNKNOWN_VERSION)

    def test_prefers_the_bundled_pyproject(self, tmp_path, monkeypatch):
        (tmp_path / "pyproject.toml").write_text('[project]\nversion = "9.9.9"\n', encoding="utf-8")
        monkeypatch.setattr("sys._MEIPASS", str(tmp_path), raising=False)
        assert stet_version() == "9.9.9"

    def test_server_reports_the_version(self, tmp_path):
        async def run():
            async with Client(build_server(tmp_path)) as client:
                return client.server_info

        info = anyio.run(run)
        assert info.name == "stet"
        assert info.version == stet_version()


class TestEntryPoint:
    def test_version_flag(self, capsys):
        with pytest.raises(SystemExit) as exc:
            stet_mcp.main(["--version"])
        assert exc.value.code == 0
        assert capsys.readouterr().out.strip() == f"stet-mcp {stet_version()}"

    def test_missing_root_exits_non_zero(self, tmp_path, capsys):
        assert stet_mcp.main(["--root", str(tmp_path / "nope")]) != 0
        assert "folder not found" in capsys.readouterr().err


class TestManifest:
    def test_required_fields(self):
        assert MANIFEST["manifest_version"] == "0.4"
        assert MANIFEST["name"] == "stet"
        for key in ("version", "description", "author", "server", "user_config"):
            assert key in MANIFEST
        assert MANIFEST["author"]["name"]

    def test_command_runs_the_bundled_executable_on_the_chosen_folder(self):
        server = MANIFEST["server"]
        assert server["type"] == "binary"
        assert server["mcp_config"]["command"] == "${__dirname}/" + server["entry_point"]
        assert server["entry_point"] == f"{build_mcpb_module.SERVER_PREFIX}/stet-mcp"
        assert server["mcp_config"]["args"] == ["--root", "${user_config.folder}"]
        folder = MANIFEST["user_config"]["folder"]
        assert folder["type"] == "directory"
        assert folder["required"] is True

    def test_tool_list_matches_the_server(self):
        assert [t["name"] for t in MANIFEST["tools"]] == list(MCP_TOOL_NAMES)


class TestBuildMcpb:
    def test_writes_manifest_and_executable(self, tmp_path):
        out = build_mcpb_module.build_mcpb(_fake_binary_dir(tmp_path), tmp_path / "out" / "stet.mcpb",
                                           "1.2.3", "darwin-arm64")
        with zipfile.ZipFile(out) as zf:
            manifest = json.loads(zf.read("manifest.json"))
            assert manifest["version"] == "1.2.3"
            assert manifest["compatibility"]["platforms"] == ["darwin"]
            exe = zf.getinfo("server/stet-mcp/stet-mcp")
            assert build_mcpb_module.is_executable(exe)
            assert zf.read("server/stet-mcp/_internal/liblink.dylib") == b"binary"
            link = zf.getinfo("server/stet-mcp/_internal/liblink.dylib")
            assert not stat.S_ISLNK(link.external_attr >> 16)

    def test_missing_executable_is_an_error(self, tmp_path):
        with pytest.raises(FileNotFoundError):
            build_mcpb_module.build_mcpb(tmp_path, tmp_path / "x.mcpb", "1.0.0", "darwin-arm64")
        assert build_mcpb_module.main(["--binary-dir", str(tmp_path), "--out", str(tmp_path / "x.mcpb")]) == 1

    def test_command_line_default_name(self, tmp_path, monkeypatch):
        monkeypatch.setattr(build_mcpb_module, "REPO_ROOT", tmp_path)
        assert build_mcpb_module.main(["--binary-dir", str(_fake_binary_dir(tmp_path)), "--platform", "darwin-arm64"]) == 0
        assert (tmp_path / "dist" / f"stet-{stet_version()}-darwin-arm64.mcpb").is_file()

    def test_default_platform(self):
        os_name, _, arch = build_mcpb_module.default_platform().partition("-")
        assert os_name and arch
