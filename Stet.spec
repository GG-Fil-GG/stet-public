# -*- mode: python ; coding: utf-8 -*-
import os
import sys

# Optional expiry for tester builds: STET_EXPIRES=2027-03-31 pyinstaller Stet.spec (unset = never expires).
sys.path.insert(0, SPECPATH)
from src.build_info import EXPIRES_ENV_VAR, write_build_info

_build_info = write_build_info(os.path.join(SPECPATH, 'build', 'stet_build_info'), os.environ.get(EXPIRES_ENV_VAR))
print(f"Stet build: expiry {os.environ.get(EXPIRES_ENV_VAR) or 'none'} ({_build_info})")

a = Analysis(
    ['desktop_app.py'],
    pathex=[],
    binaries=[],
    datas=[('templates', 'templates'), ('static', 'static'), ('config', 'config'), ('src', 'src'), ('.env.example', '.'),
           (str(_build_info), '.')],
    hiddenimports=['uvicorn.logging', 'uvicorn.loops', 'uvicorn.loops.auto', 
                   'uvicorn.protocols', 'uvicorn.protocols.http', 'uvicorn.protocols.http.auto',
                   'uvicorn.lifespan', 'uvicorn.lifespan.on',
                   'tiktoken_ext', 'tiktoken_ext.openai_public'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='Stet',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

# macOS app bundle - creates a proper .app that hides console completely
if sys.platform == 'darwin':
    app = BUNDLE(
        exe,
        name='Stet.app',
        icon=None,  # Add icon path here if you have one: 'icon.icns'
        bundle_identifier='com.stet.app',
        info_plist={
            'CFBundleName': 'Stet',
            'CFBundleDisplayName': 'Stet',
            'CFBundleVersion': '1.0.0',
            'CFBundleShortVersionString': '1.0.0',
            'NSHighResolutionCapable': True,
            'LSBackgroundOnly': False,
        },
    )
