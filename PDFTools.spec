# -*- mode: python ; coding: utf-8 -*-


a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=[],
    datas=[('PDFTools.ico', '.')],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)


def _is_excluded_bundle_entry(dest):
    """Drop components that the application never uses (lightweight build)."""
    name = dest.replace("\\", "/").lstrip("/")
    if name.startswith("_internal/"):
        name = name[len("_internal/"):]
    lower = name.lower()

    # PyMuPDF ships ONNX layout models and development headers/libs that are
    # not needed for the PDF operations used by the application.
    if lower.startswith(("pymupdf/layout/", "pymupdf/mupdf-devel/")):
        return True

    # Pillow codecs for formats not offered by the stamp image picker.
    if lower.startswith(("pil/_avif", "pil/_webp")):
        return True

    if lower.startswith("pyside6/"):
        top = lower[len("pyside6/"):]
        # Only QtCore/QtGui/QtWidgets are used by the UI.
        if top in {
            "opengl32sw.dll",
            "qt6network.dll",
            "qtnetwork.pyd",
            "qt6opengl.dll",
            "qt6pdf.dll",
            "qt6qml.dll",
            "qt6qmlmeta.dll",
            "qt6qmlmodels.dll",
            "qt6qmlworkerscript.dll",
            "qt6quick.dll",
            "qt6svg.dll",
            "qt6virtualkeyboard.dll",
        }:
            return True
        if top.startswith("translations/"):
            return True
        if top.startswith("plugins/"):
            plugin = top[len("plugins/"):]
            if plugin.startswith("platforms/"):
                return plugin != "platforms/qwindows.dll"
            if plugin.startswith("styles/"):
                return False
            if plugin.startswith("imageformats/"):
                return plugin not in {
                    "imageformats/qjpeg.dll",
                    "imageformats/qtiff.dll",
                    "imageformats/qico.dll",
                }
            return True
    return False


a.binaries = [
    entry for entry in a.binaries if not _is_excluded_bundle_entry(entry[0])
]
a.datas = [
    entry for entry in a.datas if not _is_excluded_bundle_entry(entry[0])
]

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='PDFTools',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['PDFTools.ico'],
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='PDFTools',
)
