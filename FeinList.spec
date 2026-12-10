# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files
from feinlist.sources import CATALOGS

root = Path(SPECPATH)
catalog_adapters = sorted({
    'feinlist.' + source.adapter[0] for source in CATALOGS.values() if source.enabled
})
analysis = Analysis(
    [str(root / 'main.py')],
    pathex=[str(root)],
    datas=collect_data_files('webview', includes=['js/**', 'lib/**']),
    hiddenimports=[
        'webview.platforms.winforms', 'webview.platforms.edgechromium',
        'clr', 'clr_loader', '_cffi_backend', 'bottle', *catalog_adapters,
    ],
    excludes=[
        'tests', 'pytest', 'PyQt5', 'PyQt6', 'PySide2', 'PySide6',
        'webview.platforms.qt', 'webview.platforms.gtk', 'webview.platforms.cocoa',
        'webview.platforms.android', 'webview.platforms.cef',
    ],
)
executable = EXE(
    PYZ(analysis.pure), analysis.scripts, [],
    exclude_binaries=True, name='FeinList', debug=False,
    bootloader_ignore_signals=False, strip=False, upx=False, console=False,
    icon=str(root / 'web/assets/feinlist.ico'),
    version=str(root / 'scripts/portable_version.txt'),
    contents_directory='_internal',
)
distribution = COLLECT(
    executable, analysis.binaries, analysis.datas,
    strip=False, upx=False, name='FeinList',
)
