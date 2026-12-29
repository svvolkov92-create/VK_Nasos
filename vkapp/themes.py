"""Выбор темы: маленькие картинки окна программы, щелчок — и тема уже действует."""
from __future__ import annotations

from typing import Any

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QToolTip, QWidget

from .style import DAY, NIGHT, THEMES, C

W, H, GAP, PIC = 146, 108, 8, 62                         # карточка, промежуток, высота картинки
AUTO = "system"


class Gallery(QWidget):
    """Карточки тем сеткой. Стрелки и пробел работают, как у обычного списка."""
    picked = Signal(str)

    def __init__(self, current: str):
        super().__init__()
        self.keys = [AUTO, *THEMES]
        self.current = current if current in self.keys else DAY
        self.over = -1
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName("Тема оформления")
        self.setMinimumWidth(5 * W + 4 * GAP)

    def cols(self) -> int:
        return max((self.width() + GAP) // (W + GAP), 1)

    def rows(self) -> int:
        return -(-len(self.keys) // self.cols())

    def sizeHint(self) -> QSize:
        return QSize(5 * W + 4 * GAP, -(-len(self.keys) // 5) * (H + GAP) - GAP)

    def resizeEvent(self, _: Any) -> None:
        self.setFixedHeight(self.rows() * (H + GAP) - GAP)

    def rect_of(self, i: int) -> QRectF:
        n = self.cols()
        return QRectF(i % n * (W + GAP), i // n * (H + GAP), W, H)

    def at(self, p: QPointF) -> int:
        return next((i for i in range(len(self.keys)) if self.rect_of(i).contains(p)), -1)

    def pick(self, i: int) -> None:
        if 0 <= i < len(self.keys):
            self.current = self.keys[i]
            self.picked.emit(self.current)
            self.update()

    def mousePressEvent(self, e: Any) -> None:
        self.pick(self.at(e.position()))

    def mouseMoveEvent(self, e: Any) -> None:
        i = self.at(e.position())
        if i != self.over:
            self.over = i
            self.setCursor(Qt.CursorShape.PointingHandCursor if i >= 0 else Qt.CursorShape.ArrowCursor)
            if i > 0:
                QToolTip.showText(e.globalPosition().toPoint(), THEMES[self.keys[i]].who.capitalize(), self)
            self.update()

    def leaveEvent(self, _: Any) -> None:
        self.over = -1
        self.update()

    def keyPressEvent(self, e: Any) -> None:
        step = {Qt.Key.Key_Left: -1, Qt.Key.Key_Right: 1, Qt.Key.Key_Up: -self.cols(), Qt.Key.Key_Down: self.cols()}.get(e.key())
        i = self.keys.index(self.current)
        if step is None:
            super().keyPressEvent(e)
        elif 0 <= i + step < len(self.keys):
            self.pick(i + step)

    def paintEvent(self, _: Any) -> None:
        q = QPainter(self)
        q.setRenderHint(QPainter.RenderHint.Antialiasing)
        name, small = QFont(self.font()), QFont(self.font())
        name.setPixelSize(13)
        name.setWeight(QFont.Weight.DemiBold)
        small.setPixelSize(11)
        for i, key in enumerate(self.keys):
            r = self.rect_of(i)
            on = key == self.current
            q.setPen(QPen(QColor(C.ACC if on else C.LINE2 if i == self.over else C.LINE), 2.2 if on else 1))
            q.setBrush(QColor(C.SF))
            q.drawRoundedRect(r.adjusted(1.5, 1.5, -1.5, -1.5), 6, 6)
            pic = QRectF(r.x() + 7, r.y() + 7, r.width() - 14, PIC)
            if key == AUTO:
                mini(q, QRectF(pic.x(), pic.y(), pic.width() / 2, pic.height()), THEMES[DAY].c)
                mini(q, QRectF(pic.center().x(), pic.y(), pic.width() / 2, pic.height()), THEMES[NIGHT].c)
            else:
                mini(q, pic, THEMES[key].c)
            t = THEMES.get(key)
            q.setPen(QColor(C.INK))
            q.setFont(name)
            q.drawText(QPointF(r.x() + 8, r.y() + PIC + 22), t.name if t else "Как в Windows")
            q.setPen(QColor(C.MUT))
            q.setFont(small)
            q.drawText(QPointF(r.x() + 8, r.y() + PIC + 36), t.note if t else "«Тандем», днём и ночью")
        if self.hasFocus():
            q.setBrush(Qt.BrushStyle.NoBrush)
            q.setPen(QPen(QColor(C.INK), 1, Qt.PenStyle.DotLine))
            q.drawRoundedRect(self.rect_of(self.keys.index(self.current)).adjusted(4, 4, -4, -4), 4, 4)


def mini(q: QPainter, r: QRectF, c: dict[str, Any]) -> None:
    """Окно в миниатюре: шапка с кнопкой, меню с выбранной строкой, лист со схемой."""
    q.save()
    q.setClipRect(r)
    q.setPen(Qt.PenStyle.NoPen)
    q.fillRect(r, QColor(c["DESK"]))
    side = min(r.width() * 0.3, 44)
    q.fillRect(QRectF(r.x(), r.y(), r.width(), 13), QColor(c["SF"]))
    q.fillRect(QRectF(r.right() - 26, r.y() + 3.5, 20, 6), QColor(c["ACC"]))
    q.fillRect(QRectF(r.x(), r.y() + 13, side, r.height()), QColor(c["NAV"]))
    for k in range(5):
        y = r.y() + 19 + k * 10
        if k == 2:
            q.fillRect(QRectF(r.x(), y - 3, side, 9), QColor(c["NAV_SEL"]))
        q.fillRect(QRectF(r.x() + 6, y, side * (0.62 if k % 2 else 0.5), 2.4), QColor(c["NAV_SELI"] if k == 2 else c["NAV_MUT"]))
    sheet = QRectF(r.x() + side + 7, r.y() + 20, r.width() - side - 14, r.height() - 27)
    q.fillRect(sheet, QColor(c["PAPER"]))
    x, y, w = sheet.x() + 6, sheet.y() + 9, sheet.width() - 12
    for code, pts in (("V0", [(0, 24), (0.3, 24), (0.3, 2), (0.5, 2)]), ("V1", [(0.5, 2), (1, 2)]), ("V2", [(0.3, 16), (1, 16)]), ("T4", [(0.55, 28), (1, 28)])):
        q.setPen(QPen(QColor(c["PIPES"][code]), 1.6))
        q.drawPolyline(QPolygonF([QPointF(x + a * w, y + b) for a, b in pts]))
    q.setPen(QPen(QColor(c["PINK"]), 1))
    q.setBrush(QColor(c["PAPER"]))
    for a, b in ((0.5, 2), (0.6, 16)):
        q.drawEllipse(QPointF(x + a * w, y + b), 3.6, 3.6)
    q.setBrush(Qt.BrushStyle.NoBrush)
    q.setPen(QPen(QColor(c["LINE2"]), 1))
    q.drawRect(r.adjusted(0.5, 0.5, -0.5, -0.5))
    q.restore()


__all__ = ["Gallery", "mini"]
