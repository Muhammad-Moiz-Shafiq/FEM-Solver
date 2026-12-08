"""Draws the app icon (a truss on a blueprint-blue tile) to PNG and ICO.
Run once after changing the design:  python packaging/make_icon.py"""

import os
import sys

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter, QPen

HERE = os.path.dirname(os.path.abspath(__file__))
ASSETS = os.path.join(HERE, "..", "src", "femgui", "assets")


def draw(size):
    img = QImage(size, size, QImage.Format_ARGB32)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    s = size / 256
    p.setPen(Qt.NoPen)
    p.setBrush(QColor("#1D4ED8"))
    p.drawRoundedRect(QRectF(8 * s, 8 * s, 240 * s, 240 * s), 44 * s, 44 * s)
    white = QColor("white")
    p.setPen(QPen(white, 13 * s, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    a, b, c = QPointF(48 * s, 178 * s), QPointF(208 * s, 178 * s), QPointF(128 * s, 70 * s)
    m = QPointF(128 * s, 178 * s)
    for u, v in ((a, b), (b, c), (c, a), (c, m)):
        p.drawLine(u, v)
    p.setBrush(white)
    for pt in (a, b, c, m):
        p.drawEllipse(pt, 13 * s, 13 * s)
    p.setBrush(QColor("#1D4ED8"))
    p.setPen(Qt.NoPen)
    for pt in (a, b, c, m):
        p.drawEllipse(pt, 5.5 * s, 5.5 * s)
    p.end()
    return img


if __name__ == "__main__":
    app = QGuiApplication(sys.argv[:1])
    draw(512).save(os.path.join(ASSETS, "icon.png"))
    draw(256).save(os.path.join(HERE, "icon.ico"))
    print("written")
