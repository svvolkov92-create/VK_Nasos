"""Разрез здания: этажи, зоны, отметки. Границу зоны тянут мышью, отметки считаются сами."""
from __future__ import annotations

from typing import Any

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QWidget

from vkcore import zoning
from vkcore.units import elev, fmt

from .state import State
from .style import C

COLS = ["#0f7fe0", "#5b48c2", "#0c8a8a", "#a0570f"]


class Building(QWidget):
    moved = Signal(list)                       # новые верхние этажи зон
    picked = Signal(int)                       # щёлкнули зону

    def __init__(self, st: State):
        super().__init__()
        self.st, self.tops, self.grab, self.sel = st, [1], -1, 0
        self.setFixedWidth(222)
        self.setMouseTracking(True)
        self.setToolTip("Щёлкните зону — справа её поля. Границу между зонами тяните мышью")

    def refresh(self) -> None:
        if self.grab < 0:
            self.tops = zoning.bounds(self.st.project.data)
        self.setFixedHeight(min(max(self.floors * 15 + 60, 230), 460))
        self.update()

    @property
    def floors(self) -> int:
        return max(self.tops[-1], 1)

    # ------------------------------------------------------------ геометрия
    @property
    def fh(self) -> float:
        return max(min((self.height() - 50) / self.floors, 30.0), 4.0)

    def y(self, floor: int) -> float:
        """Верх этажа."""
        return 18 + (self.floors - floor) * self.fh

    def edge(self, i: int) -> float:
        """Граница между зонами i и i + 1."""
        return self.y(self.tops[i])

    # ------------------------------------------------------------ рисование
    def paintEvent(self, _: Any) -> None:
        q = QPainter(self)
        q.setRenderHint(QPainter.RenderHint.Antialiasing)
        d, r = self.st.project.data, self.st.result
        x, w, fh = 44.0, self.width() - 62.0, self.fh
        small = QFont(self.font())
        small.setPixelSize(11)
        lo = 1
        step = 1 if fh >= 13 else 2 if fh >= 7 else 5
        for i, top in enumerate(self.tops):
            col = QColor(COLS[i % 4])
            regs = {a["floor"] for z in r.zones if z.idx == i for a in z.regs} if self.grab < 0 else set()
            for f in range(lo, top + 1):
                y = self.y(f)
                b = QColor(col)
                b.setAlpha(90 if i == self.sel else 34)
                q.setPen(QPen(col, .8))
                q.setBrush(b)
                q.drawRect(QRectF(x, y, w, fh - 1))
                if fh >= 9:
                    q.setBrush(QColor(C.SF))
                    for k in range(4):
                        q.drawRect(QRectF(x + w * (.12 + .21 * k), y + fh * .22, w * .1, fh * .5))
                if f in regs:
                    q.setBrush(QColor(C.WRN))
                    q.setPen(Qt.PenStyle.NoPen)
                    q.drawEllipse(QPointF(x + w + 8, y + fh / 2), 2.6, 2.6)
                if f % step == 0 or f == self.floors:
                    q.setPen(QColor(C.MUT))
                    q.setFont(small)
                    q.drawText(QRectF(0, y, x - 8, fh), int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter), str(f))
            z = d["zones"][i] if i < len(d["zones"]) else None
            zr = next((a for a in r.zones if a.idx == i), None)
            name = f"Зона {z['n'] if z else i + 1}"
            band = QRectF(x, self.y(top), w, self.y(lo) + fh - 1 - self.y(top))
            if i == self.sel:
                q.setPen(QPen(col, 2.4))
                q.setBrush(Qt.BrushStyle.NoBrush)
                q.drawRect(band)
            lines = [name, f"эт. {lo}–{top}" if top > lo else f"эт. {top}"]
            if zr and self.grab < 0:
                lines.append(f"{fmt(zr.group.h, 1)} м" if zr.group else "от сети")
            while len(lines) > 1 and len(lines) * 16 > band.height() - 4:
                lines.pop()
            if len(lines) == 1:
                lines = [f"{name}, эт. {top}"] if band.height() > 14 else []
            if lines:                                                 # табличка поверх окон
                bw, bh = 92.0, len(lines) * 16.0 + 6
                plate = QRectF(band.center().x() - bw / 2, band.center().y() - bh / 2, bw, bh)
                q.setPen(QPen(col, 1.4 if i == self.sel else .6))
                q.setBrush(QColor(C.SF))
                q.drawRoundedRect(plate, 4, 4)
                for k, t in enumerate(lines):
                    f_ = QFont(self.font())
                    f_.setPixelSize(13 if k == 0 else 12)
                    f_.setBold(k == 0)
                    q.setFont(f_)
                    q.setPen(QColor(C.INK if k == 0 else C.MUT))
                    q.drawText(QRectF(plate.x(), plate.y() + 3 + k * 16, bw, 16), Qt.AlignmentFlag.AlignCenter, t)
            lo = top + 1
        base = self.y(1) + fh
        q.setPen(QPen(QColor(C.MUT), 1))
        q.setBrush(QColor(C.GRID))
        q.drawRect(QRectF(x, base, w, 24))
        q.setFont(small)
        q.setPen(QColor(C.INK))
        zp = r.data["bld"]["z_pump"] if r.data else d["bld"]["z_pump"]
        q.drawText(QRectF(x, base, w, 24), Qt.AlignmentFlag.AlignCenter, f"насосная {elev(zp)}" if zp is not None else "насосная")
        for i in range(len(self.tops) - 1):
            y = self.edge(i) - .5
            q.setPen(QPen(QColor(C.ACC), 2.6 if i == self.grab else 2))
            q.drawLine(QPointF(x - 12, y), QPointF(self.width() - 4, y))
            q.setBrush(QColor(C.ACC))
            q.drawEllipse(QPointF(x - 14, y), 5, 5)

    # ------------------------------------------------------------ мышь
    def near(self, y: float) -> int:
        return next((i for i in range(len(self.tops) - 1) if abs(self.edge(i) - y) < max(self.fh / 2, 7)), -1)

    def mousePressEvent(self, ev: Any) -> None:
        y = ev.position().y()
        self.grab = self.near(y)
        if self.grab < 0 and y >= 18:
            top = self.floors - int((y - 18) / self.fh)
            i = next((i for i, t in enumerate(self.tops) if top <= t), len(self.tops) - 1)
            if top >= 1 and i != self.sel:
                self.picked.emit(i)
        self.update()

    def mouseMoveEvent(self, ev: Any) -> None:
        y = ev.position().y()
        if self.grab < 0:
            self.setCursor(Qt.CursorShape.SizeVerCursor if self.near(y) >= 0 else Qt.CursorShape.PointingHandCursor)
            return
        i = self.grab
        top = self.floors - round((y - 18) / self.fh)
        lo, hi = (self.tops[i - 1] if i else 0) + 1, self.tops[i + 1] - 1
        top = min(max(top, lo), hi)
        if top != self.tops[i]:
            self.tops[i] = top
            self.update()

    def mouseReleaseEvent(self, _: Any) -> None:
        if self.grab >= 0:
            self.grab = -1
            if self.tops != zoning.bounds(self.st.project.data):
                self.moved.emit(list(self.tops))
            self.update()
