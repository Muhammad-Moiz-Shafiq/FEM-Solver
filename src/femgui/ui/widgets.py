"""Small shared widgets: unit-aware number input, headers, hairlines."""

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QLineEdit, QVBoxLayout, QWidget

from femgui.core import units


def header(text):
    lab = QLabel(text.upper())
    lab.setObjectName("SectionHeader")
    lab.setWordWrap(True)
    return lab


def muted(text, wrap=True):
    lab = QLabel(text)
    lab.setObjectName("Muted")
    lab.setWordWrap(wrap)
    return lab


def hairline():
    f = QFrame()
    f.setObjectName("Hairline")
    return f


def title(text):
    lab = QLabel(text)
    lab.setObjectName("PanelTitle")
    lab.setWordWrap(True)
    return lab


class QuantityEdit(QWidget):
    """Number input in display units with a unit suffix. Accepts typed units
    ("200 GPa"), validates with a physics guard before committing, and shows
    the problem right under the field instead of a dialog."""

    committed = Signal(float)

    def __init__(self, kind, preset, value=None, check=None, key=None, mixed=False):
        super().__init__()
        self.kind, self.preset, self.check = kind, preset, check
        self.setObjectName(key or "")
        self._value = value
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        row = QHBoxLayout()
        row.setSpacing(6)
        self.edit = QLineEdit()
        self.edit.setAlignment(Qt.AlignRight)
        self.edit.setAccessibleName(key or kind)
        if mixed:
            self.edit.setPlaceholderText("Mixed")
        row.addWidget(self.edit, 1)
        u = units.unit(kind, preset)
        self.suffix = QLabel(u)
        self.suffix.setObjectName("Muted")
        self.suffix.setMinimumWidth(44)
        row.addWidget(self.suffix)
        lay.addLayout(row)
        self.error = QLabel()
        self.error.setObjectName("FieldError")
        self.error.setWordWrap(True)
        self.error.hide()
        lay.addWidget(self.error)
        self.set_value(None if mixed else value)
        self.edit.editingFinished.connect(self._commit)

    def set_value(self, v):
        self._value = v
        self.edit.setText("" if v is None else units.fmt_num(units.to_display(v, self.kind, self.preset), digits=6))

    def _commit(self):
        text = self.edit.text().strip()
        if not text:
            self.set_value(self._value)
            return
        try:
            v = units.parse(text, self.kind, self.preset)
        except units.UnitError as exc:
            return self._fail(str(exc))
        msg = self.check(v) if self.check else None
        if msg:
            return self._fail(msg)
        self._ok()
        old = self._value
        self.set_value(v)
        if old is None or abs(v - old) > 1e-12 * max(abs(v), abs(old), 1e-300):
            self.committed.emit(v)

    def _fail(self, msg):
        self.edit.setProperty("invalid", True)
        self.edit.style().polish(self.edit)
        self.error.setText(msg)
        self.error.show()

    def _ok(self):
        self.edit.setProperty("invalid", False)
        self.edit.style().polish(self.edit)
        self.error.hide()
