"""Design tokens (see DESIGN.md) and the Qt stylesheet built from them."""

from PySide6.QtGui import QColor

LIGHT = {
    "canvas": "#FAFBFD", "grid_minor": "#EDF1F7", "grid_major": "#DCE3ED",
    "panel": "#FFFFFF", "surface2": "#F3F5F8", "border": "#D6DCE5",
    "ink": "#111827", "ink2": "#4B5563", "muted": "#6B7280",
    "accent": "#1D4ED8", "accent_hover": "#1E40AF", "accent_soft": "#EFF6FF",
    "valid": "#15803D", "warning": "#B45309", "error": "#B91C1C",
    "tension": "#C81E1E", "compression": "#1D4ED8", "coral": "#F0643C",
    "plate": "#DBE6FA", "crossing": "#15803D", "on_accent": "#FFFFFF",
    "load": "#0F766E", "reaction": "#15803D",
}
DARK = {
    "canvas": "#0E1117", "grid_minor": "#171C26", "grid_major": "#232B39",
    "panel": "#141923", "surface2": "#1B2230", "border": "#2A3446",
    "ink": "#E6EDF3", "ink2": "#9BA6B5", "muted": "#7D8796",
    "accent": "#3B82F6", "accent_hover": "#60A5FA", "accent_soft": "#172554",
    "valid": "#22C55E", "warning": "#F59E0B", "error": "#F87171",
    "tension": "#F87171", "compression": "#60A5FA", "coral": "#FB7B55",
    "plate": "#1E3A5F", "crossing": "#22C55E", "on_accent": "#FFFFFF",
    "load": "#2DD4BF", "reaction": "#4ADE80",
}

SANS = "IBM Plex Sans"
MONO = "IBM Plex Mono"


class Theme:
    def __init__(self, dark=False):
        self.dark = dark
        self.t = DARK if dark else LIGHT

    def __getitem__(self, key):
        return self.t[key]

    def c(self, key, alpha=None):
        col = QColor(self.t[key])
        if alpha is not None:
            col.setAlphaF(alpha)
        return col

    def qss(self):
        t = self.t
        return f"""
* {{ font-family: '{SANS}', 'Segoe UI', sans-serif; font-size: 13px; color: {t['ink']}; }}
QMainWindow, QDialog {{ background: {t['panel']}; }}
QWidget#TopBar {{ background: {t['panel']}; border-bottom: 1px solid {t['border']}; }}
QWidget#StepRail {{ background: {t['surface2']}; border-right: 1px solid {t['border']}; }}
QWidget#Inspector, QTabWidget#InspectorTabs > QWidget {{ background: {t['panel']}; }}
QWidget#Inspector {{ border-left: 1px solid {t['border']}; }}
QLabel {{ background: transparent; }}
QLabel#Wordmark {{ font-size: 17px; font-weight: 600; }}
QLabel#SectionHeader {{ font-size: 11px; font-weight: 600; color: {t['muted']};
    letter-spacing: 0.5px; padding-top: 8px; }}
QLabel#PanelTitle {{ font-size: 15px; font-weight: 600; }}
QLabel#Muted, QLabel#Hint {{ color: {t['muted']}; }}
QLabel#FieldError {{ color: {t['error']}; font-size: 12px; }}
QLabel#Mono, QLabel#Pill, QLineEdit, QTableWidget, QPlainTextEdit#Apdl {{
    font-family: '{MONO}', 'Consolas', monospace; }}
QLabel#Pill {{ font-size: 12px; padding: 2px 10px; border: 1px solid {t['border']};
    border-radius: 10px; background: {t['surface2']}; }}
QLabel#Pill[state="busy"] {{ color: {t['warning']}; }}
QLabel#Pill[state="ok"] {{ color: {t['valid']}; }}
QLabel#Pill[state="error"] {{ color: {t['error']}; }}
QPushButton, QToolButton {{ background: {t['panel']}; border: 1px solid {t['border']};
    border-radius: 4px; padding: 4px 10px; }}
QPushButton:hover, QToolButton:hover {{ background: {t['surface2']}; }}
QPushButton:focus, QToolButton:focus, QLineEdit:focus, QComboBox:focus {{ border: 1px solid {t['accent']}; }}
QPushButton:checked, QToolButton:checked {{ background: {t['accent_soft']}; border-color: {t['accent']};
    color: {t['accent']}; }}
QPushButton:disabled {{ color: {t['muted']}; }}
QPushButton#Primary {{ background: {t['accent']}; color: {t['on_accent']}; border-color: {t['accent']};
    font-weight: 600; }}
QPushButton#Primary:hover {{ background: {t['accent_hover']}; }}
QPushButton#Primary:disabled {{ background: {t['border']}; border-color: {t['border']}; color: {t['muted']}; }}
QPushButton#Link {{ border: none; color: {t['accent']}; padding: 2px 0; text-align: left; }}
QPushButton#Chip {{ border-radius: 4px; padding: 1px 6px; font-family: '{MONO}'; font-size: 12px;
    background: {t['surface2']}; }}
QPushButton#Step {{ text-align: left; padding: 8px 10px; border: 1px solid transparent; border-radius: 4px;
    background: transparent; }}
QPushButton#Step:hover {{ background: {t['panel']}; border-color: {t['border']}; }}
QPushButton#Step:checked {{ background: {t['panel']}; border-color: {t['accent']}; color: {t['accent']};
    font-weight: 600; }}
QToolButton#MenuButton {{ border: none; padding: 4px 8px; }}
QToolButton#MenuButton::menu-indicator {{ image: none; }}
QWidget#ToolStrip {{ background: {t['panel']}; border: 1px solid {t['border']}; border-radius: 6px; }}
QWidget#ToolStrip QToolButton {{ border: 1px solid transparent; padding: 3px 8px; }}
QWidget#ToolStrip QToolButton:checked {{ border-color: {t['accent']}; }}
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {{ background: {t['panel']}; border: 1px solid {t['border']};
    border-radius: 4px; padding: 3px 6px; min-height: 18px; selection-background-color: {t['accent']}; }}
QLineEdit[invalid="true"] {{ border: 1px solid {t['error']}; }}
QComboBox QAbstractItemView {{ background: {t['panel']}; border: 1px solid {t['border']};
    selection-background-color: {t['accent_soft']}; selection-color: {t['ink']}; }}
QTabWidget::pane {{ border: none; border-top: 1px solid {t['border']}; }}
QTabBar::tab {{ background: transparent; padding: 6px 12px; border: none; color: {t['ink2']};
    border-bottom: 2px solid transparent; }}
QTabBar::tab:selected {{ color: {t['ink']}; border-bottom: 2px solid {t['accent']}; font-weight: 600; }}
QTableWidget {{ background: {t['panel']}; gridline-color: {t['border']}; border: none; font-size: 12px;
    alternate-background-color: {t['surface2']}; }}
QHeaderView::section {{ background: {t['surface2']}; border: none; border-right: 1px solid {t['border']};
    border-bottom: 1px solid {t['border']}; padding: 3px 6px; font-size: 11px; color: {t['ink2']}; }}
QPlainTextEdit#Apdl {{ background: {t['panel']}; border: none; font-size: 12px; }}
QScrollArea {{ border: none; background: transparent; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QFrame#Card {{ background: {t['panel']}; border: 1px solid {t['border']}; border-radius: 4px; }}
QFrame#Card[level="ERROR"] {{ border-left: 3px solid {t['error']}; }}
QFrame#Card[level="WARNING"] {{ border-left: 3px solid {t['warning']}; }}
QFrame#Card[level="INFO"] {{ border-left: 3px solid {t['accent']}; }}
QFrame#Card[level="OK"] {{ border-left: 3px solid {t['valid']}; }}
QFrame#Hairline {{ background: {t['border']}; max-height: 1px; min-height: 1px; border: none; }}
QWidget#Bottom {{ background: {t['panel']}; border-top: 1px solid {t['border']}; }}
QStatusBar {{ background: {t['surface2']}; border-top: 1px solid {t['border']}; }}
QStatusBar QLabel {{ font-family: '{MONO}'; font-size: 12px; color: {t['ink2']}; padding: 0 8px; }}
QMenu {{ background: {t['panel']}; border: 1px solid {t['border']}; padding: 4px; }}
QMenu::item {{ padding: 5px 24px 5px 12px; border-radius: 4px; }}
QMenu::item:selected {{ background: {t['accent_soft']}; color: {t['ink']}; }}
QMenu::separator {{ height: 1px; background: {t['border']}; margin: 4px 6px; }}
QSlider::groove:horizontal {{ height: 4px; background: {t['border']}; border-radius: 2px; }}
QSlider::handle:horizontal {{ width: 14px; margin: -6px 0; border-radius: 7px; background: {t['accent']}; }}
QCheckBox {{ spacing: 6px; }}
QSplitter::handle {{ background: {t['border']}; }}
QToolTip {{ background: {t['panel']}; color: {t['ink']}; border: 1px solid {t['border']}; padding: 4px; }}
"""
