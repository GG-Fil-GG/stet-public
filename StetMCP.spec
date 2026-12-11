# -*- mode: python ; coding: utf-8 -*-
# stet-mcp: Stet's MCP server as a one-folder console executable (Stage 2 M4).
# Build: .venv/bin/pyinstaller StetMCP.spec  ->  dist/stet-mcp/stet-mcp
# Console (not windowed) so stdin/stdout carry MCP messages on every platform.

a = Analysis(
    ['stet_mcp.py'],
    pathex=[],
    binaries=[],
    datas=[('pyproject.toml', '.')],
    hiddenimports=['tiktoken_ext', 'tiktoken_ext.openai_public'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    # Not used by the MCP server; pyarrow alone (an optional pandas backend) is ~110 MB.
    excludes=['webview', 'tkinter', 'pyarrow', 'mypy'],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='stet-mcp',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name='stet-mcp',
)
