# PyInstaller build: one folder with FEMSolver.exe (wrapped by the Inno Setup installer).
#   pyinstaller packaging/femsolver.spec --noconfirm
import os
import sys

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))
sys.path.insert(0, os.path.join(ROOT, "src"))
from femgui import __version__  # noqa: E402

# Qt modules the app never uses; leaving them out keeps the download small.
QT_UNUSED = ["QtWebEngineCore", "QtWebEngineWidgets", "QtWebChannel", "QtQml", "QtQuick", "QtQuickWidgets",
             "Qt3DCore", "Qt3DRender", "QtMultimedia", "QtMultimediaWidgets", "QtPdf", "QtPdfWidgets",
             "QtCharts", "QtDataVisualization", "QtGraphs", "QtBluetooth", "QtNfc", "QtPositioning",
             "QtLocation", "QtSensors", "QtSerialPort", "QtSql", "QtTest", "QtDesigner", "QtNetworkAuth",
             "QtRemoteObjects", "QtScxml", "QtSpatialAudio", "QtTextToSpeech", "QtWebSockets", "QtHttpServer"]

a = Analysis(
    [os.path.join(ROOT, "packaging", "launch.py")],
    pathex=[os.path.join(ROOT, "src")],
    datas=[(os.path.join(ROOT, "src", "femgui", "assets"), os.path.join("femgui", "assets"))],
    excludes=["matplotlib", "prompt_toolkit", "tkinter", "pytest", "IPython", "PIL"]
             + [f"PySide6.{m}" for m in QT_UNUSED],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="FEMSolver",
    console=False,
    icon=os.path.join(ROOT, "packaging", "icon.ico") if sys.platform == "win32" else None,
    upx=False,                 # UPX-packed exes trigger antivirus false positives on lab PCs
)
coll = COLLECT(exe, a.binaries, a.datas, name="FEMSolver", upx=False)
