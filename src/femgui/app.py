"""Application entry point."""

import os
import sys


def resource(*parts):
    """Path to a bundled file, both from source and inside the PyInstaller build."""
    base = getattr(sys, "_MEIPASS", None)
    root = os.path.join(base, "femgui") if base else os.path.dirname(os.path.abspath(__file__))
    return os.path.join(root, *parts)


def main(argv=None):
    from PySide6.QtCore import QTimer
    from PySide6.QtGui import QFontDatabase, QIcon
    from PySide6.QtWidgets import QApplication

    from femgui import APP_NAME
    from femgui.ui.main_window import MainWindow
    from femgui.ui.theme import SANS, Theme

    argv = sys.argv if argv is None else argv
    if sys.platform == "win32":
        try:                                       # own taskbar icon instead of python.exe's
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("FEMSolver.FEMSolver")
        except (AttributeError, OSError):
            pass
    app = QApplication(argv)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName("FEMSolver")
    for name in ("IBMPlexSans-Variable.ttf", "IBMPlexMono-Regular.ttf"):
        QFontDatabase.addApplicationFont(resource("assets", "fonts", name))
    font = app.font()
    font.setFamily(SANS)
    font.setPixelSize(13)
    app.setFont(font)
    icon = resource("assets", "icon.png")
    if os.path.exists(icon):
        app.setWindowIcon(QIcon(icon))

    win = MainWindow(Theme(), app)
    win.show()
    files = [a for a in argv[1:] if a.lower().endswith(".json") and os.path.exists(a)]
    if files:
        win.load_path(files[0])
    elif win.settings.value("show_starter", True, type=bool) or os.path.exists(win.draft_path()):
        QTimer.singleShot(150, win.show_starter)
    return app.exec()
