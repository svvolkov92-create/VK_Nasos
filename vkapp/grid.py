"""Таблица одним виджетом: значки, метки состояния, ссылки и кнопки в ячейках. Высота — по содержимому, прокрутка снаружи."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from PySide6.QtCore import QEvent, QPointF, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QSizePolicy, QToolTip, QWidget

from .style import C

PAD, GAP = 8, 7
WRAP = int(Qt.TextFlag.TextWordWrap)


@dataclass
class Col:
    title: str
    w: int                                                 # ширина; у растяжимых — наименьшая
    grow: int = 0                                          # доля лишнего места
    drop: int = 0                                          # прятать, когда таблица уже этого
    right: bool = False


@dataclass
class Cell:
    text: str = ""
    sub: str = ""                                          # вторая строка, мельче
    look: str = ""                                         # b, mut, err, wrn
    pill: str = ""                                         # ok, wait, warn, bad, own
    act: str = ""                                          # щелчок по тексту: ссылка
    buttons: list[tuple[str, str, str]] = field(default_factory=list)         # надпись, действие, подсказка — столбиком
    marks: list[tuple[str, str, str, str]] = field(default_factory=list)      # значок, вид (yes, no, warn), подсказка, действие
    arrow: str = ""                                        # open, shut
    tip: str = ""


@dataclass
class Line:
    key: str
    cells: list[Cell]
    sec: bool = False                                      # строка раздела
    on: bool = False
    pick: bool = False                                     # щелчок по всей строке


class Grid(QWidget):
    act = Signal(str, str)                                 # ключ строки, действие; пустое действие — щелчок по строке

    def __init__(self, cols: list[Col], head: bool = True, framed: bool = True):
        super().__init__()
        self.cols, self.head, self.framed = cols, head, framed
        self.lines: list[Line] = []
        self.ys: list[int] = []
        self.hits: dict[int, list[tuple[QRect, str, str, str]]] = {}      # строка → где, ключ, действие, подсказка
        self.spots: list[tuple[QRect, str, str, str]] = []
        self.hot = -1
        self.cur = -1
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    # ---------------------------------------------------------------- раскладка
    def fill(self, lines: list[Line]) -> None:
        self.lines, self.hot, self.hits = lines, -1, {}
        self.cur = min(self.cur, len(lines) - 1)
        self.place()

    def fonts(self) -> tuple[QFont, QFont, QFont]:
        self.ensurePolished()
        a, b, s = QFont(self.font()), QFont(self.font()), QFont(self.font())
        b.setWeight(QFont.Weight.DemiBold)
        s.setPixelSize(max(self.font().pixelSize(), 13) - 1)
        return a, b, s

    def xs(self) -> list[tuple[int, int]]:
        """Начало и ширина каждого столбца; у спрятанного ширина 0."""
        w = self.width() - 2
        show = [w >= c.drop for c in self.cols]
        free = w - sum(c.w for c, s in zip(self.cols, show, strict=True) if s)
        parts = sum(c.grow for c, s in zip(self.cols, show, strict=True) if s) or 1
        out, x = [], 1
        for c, s in zip(self.cols, show, strict=True):
            cw = (max(c.w + free * c.grow // parts, 36) if c.grow else c.w) if s else 0
            out.append((x, cw))
            x += cw
        return out

    def height_of(self, ln: Line, xs: list[tuple[int, int]], fs: tuple[QFont, QFont, QFont]) -> int:
        if ln.sec:
            return 30
        best = 20
        for c, (_, w) in zip(ln.cells, xs, strict=True):
            if not w:
                continue
            h = 0
            if c.marks:
                h = self.flow(c, w)[1]
            elif c.text and not c.pill:
                h = QFontMetrics(fs[1] if c.look == "b" else fs[0]).boundingRect(QRect(0, 0, w - 2 * PAD, 9999), WRAP, c.text).height()
            elif c.buttons:
                h = 27 * len(c.buttons) - 7
            if c.sub:
                h += QFontMetrics(fs[2]).boundingRect(QRect(0, 0, w - 2 * PAD, 9999), WRAP, c.sub).height() + 1
            best = max(best, h)
        return best + 2 * GAP

    def flow(self, c: Cell, w: int) -> tuple[list[tuple[int, int, int]], int]:
        """Места значков (x, y, ширина) с переносом и общая высота."""
        fm = QFontMetrics(self.fonts()[1])
        out, x, y = [], 0, 0
        for t, *_ in c.marks:
            mw = fm.horizontalAdvance(t) + 10
            if x and x + mw > w - 2 * PAD:
                x, y = 0, y + 24
            out.append((x, y, mw))
            x += mw + 4
        return out, y + 20

    def place(self) -> None:
        fs, xs = self.fonts(), self.xs()
        y = 30 if self.head else 0
        self.ys = [y]
        for ln in self.lines:
            y += self.height_of(ln, xs, fs)
            self.ys.append(y)
        if self.height() != y + 1:
            self.setFixedHeight(y + 1)
        self.update()

    def resizeEvent(self, e: Any) -> None:
        super().resizeEvent(e)
        if e.oldSize().width() != self.width():
            self.place()

    def changeEvent(self, e: Any) -> None:
        super().changeEvent(e)
        if e.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange):
            self.place()

    # ---------------------------------------------------------------- рисование
    def paintEvent(self, e: Any) -> None:
        q = QPainter(self)
        q.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h, xs, fs = self.width(), self.height(), self.xs(), self.fonts()
        q.fillRect(0, 0, w, h, QColor(C.SF))
        if self.head:
            q.fillRect(0, 0, w, 30, QColor(C.HOV))
            q.setFont(fs[1])
            q.setPen(QColor(C.MUT))
            for c, (x, cw) in zip(self.cols, xs, strict=True):
                if cw:
                    q.drawText(QRect(x + PAD, 0, cw - 2 * PAD, 30), Qt.AlignmentFlag.AlignVCenter | (Qt.AlignmentFlag.AlignRight if c.right else Qt.AlignmentFlag.AlignLeft), c.title)
            q.setPen(QColor(C.LINE))
            q.drawLine(0, 30, w, 30)
        for i, ln in enumerate(self.lines):
            y0, y1 = self.ys[i], self.ys[i + 1]
            if y1 < e.rect().top() or y0 > e.rect().bottom():      # при прокрутке рисуем только то, что показалось
                continue
            self.hits[i] = self.spots = []
            if ln.sec:
                q.fillRect(0, y0, w, y1 - y0, QColor(C.HOV))
                q.setFont(fs[1])
                q.setPen(QColor(C.INK))
                q.drawText(QRect(PAD + 1, y0, w - 2 * PAD, y1 - y0), Qt.AlignmentFlag.AlignVCenter, ln.cells[0].text)
            else:
                if ln.on or ln.pick and i == self.hot:
                    q.fillRect(0, y0, w, y1 - y0, QColor(C.ACC_BG if ln.on else C.HOV))
                for c, col, (x, cw) in zip(ln.cells, self.cols, xs, strict=True):
                    if cw:
                        self.cell(q, ln, c, col, QRect(x + PAD, y0 + GAP, cw - 2 * PAD, y1 - y0 - 2 * GAP), fs)
            if i + 1 < len(self.lines) or not self.framed:
                q.setPen(QColor(C.GRID))
                q.drawLine(0, y1, w, y1)
            if self.hasFocus() and i == self.cur and ln.pick:
                q.setPen(QPen(QColor(C.ACC), 1.5))
                q.setBrush(Qt.BrushStyle.NoBrush)
                q.drawRect(QRectF(1.5, y0 + 1.5, w - 3, y1 - y0 - 3))
        q.setPen(QColor(C.LINE))
        q.setBrush(Qt.BrushStyle.NoBrush)
        q.drawRect(QRectF(.5, .5, w - 1, h - 1)) if self.framed else (q.drawLine(0, 0, 0, h), q.drawLine(w - 1, 0, w - 1, h))

    def cell(self, q: QPainter, ln: Line, c: Cell, col: Col, r: QRect, fs: tuple[QFont, QFont, QFont]) -> None:
        side = Qt.AlignmentFlag.AlignRight if col.right else Qt.AlignmentFlag.AlignLeft
        mid = 0 if not ln.pick else None                   # в кликабельной строке всё по середине, в списке документов — по верху
        if c.arrow:
            m = QPointF(r.center())
            q.setPen(Qt.PenStyle.NoPen)
            q.setBrush(QColor(C.MUT))
            q.drawPolygon(QPolygonF([m + QPointF(-4, -2), m + QPointF(4, -2), m + QPointF(0, 3)] if c.arrow == "open" else [m + QPointF(-2, -4), m + QPointF(-2, 4), m + QPointF(3, 0)]))
        elif c.marks:
            spots, h = self.flow(c, r.width() + 2 * PAD)
            y0 = r.y() + max((r.height() - h) // 2, 0)
            q.setFont(fs[1])
            for (t, look, tip, act), (x, y, mw) in zip(c.marks, spots, strict=True):
                box = QRect(r.x() + x, y0 + y, mw, 20)
                ink = C.ERR if look == "no" else C.WRN if look == "warn" else C.INK
                q.setPen(QPen(QColor(ink if look != "yes" else C.LINE2), 1, Qt.PenStyle.DashLine if look == "no" else Qt.PenStyle.SolidLine))
                q.setBrush(QColor(C.WRN_BG if look == "warn" else C.SF) if look != "no" else Qt.BrushStyle.NoBrush)
                q.drawRoundedRect(QRectF(box).adjusted(.5, .5, -.5, -.5), 4, 4)
                q.setPen(QColor(ink))
                q.drawText(box, Qt.AlignmentFlag.AlignCenter, t)
                self.spots.append((box, ln.key, act, tip))
        elif c.pill:
            ink, bg = {"ok": (C.OK, C.OK_BG), "warn": (C.WRN, C.WRN_BG), "bad": (C.ERR, C.ERR_BG), "own": (C.ACC_INK, C.ACC_BG)}.get(c.pill, (C.MUT, C.GRID))
            q.setFont(fs[2])
            box = QRect(r.x(), r.y(), min(QFontMetrics(fs[2]).horizontalAdvance(c.text) + 16, r.width()), 20)
            q.setPen(Qt.PenStyle.NoPen)
            q.setBrush(QColor(bg))
            q.drawRoundedRect(box, 9, 9)
            q.setPen(QColor(ink))
            q.drawText(box, Qt.AlignmentFlag.AlignCenter, c.text)
            self.spots.append((box, ln.key, "", c.tip))
        elif c.buttons:
            q.setFont(fs[0])
            for i, (t, act, tip) in enumerate(c.buttons):
                bw = QFontMetrics(fs[0]).horizontalAdvance(t) + 18
                box = QRect(r.right() - bw + 1 if col.right else r.x(), r.y() - 2 + 27 * i, bw, 24)
                q.setPen(QColor(C.LINE2))
                q.setBrush(QColor(C.SF))
                q.drawRoundedRect(QRectF(box).adjusted(.5, .5, -.5, -.5), 5, 5)
                q.setPen(QColor(C.INK))
                q.drawText(box, Qt.AlignmentFlag.AlignCenter, t)
                self.spots.append((box, ln.key, act, tip))
        elif c.text:
            f = QFont(fs[1] if c.look == "b" else fs[0])
            f.setUnderline(bool(c.act))
            fm = QFontMetrics(f)
            need = fm.boundingRect(QRect(0, 0, r.width(), 9999), WRAP, c.text)
            low = QFontMetrics(fs[2]).boundingRect(QRect(0, 0, r.width(), 9999), WRAP, c.sub).height() + 1 if c.sub else 0
            y = r.y() if mid == 0 else r.y() + max((r.height() - need.height() - low) // 2, 0)
            q.setFont(f)
            q.setPen(QColor(C.ACC_INK if c.act else {"mut": C.MUT, "err": C.ERR, "wrn": C.WRN}.get(c.look, C.INK)))
            q.drawText(QRect(r.x(), y, r.width(), need.height()), WRAP | int(side), c.text)
            if low:
                q.setFont(fs[2])
                q.setPen(QColor({"err": C.ERR, "wrn": C.WRN}.get(c.look, C.MUT)))
                q.drawText(QRect(r.x(), y + need.height() + 1, r.width(), low), WRAP | int(side), c.sub)
            if c.act:
                self.spots.append((QRect(r.x(), y, need.width(), need.height()), ln.key, c.act, c.tip))

    # ---------------------------------------------------------------- мышь и клавиатура
    def row_at(self, y: float) -> int:
        return next((i for i in range(len(self.lines)) if self.ys[i] <= y < self.ys[i + 1]), -1)

    def hit(self, p: Any) -> tuple[QRect, str, str, str] | None:
        return next((h for h in self.hits.get(self.row_at(p.y()), []) if h[0].contains(p.toPoint() if hasattr(p, "toPoint") else p)), None)

    def mouseMoveEvent(self, e: Any) -> None:
        i, h = self.row_at(e.position().y()), self.hit(e.position())
        pick = i >= 0 and self.lines[i].pick
        self.setCursor(Qt.CursorShape.PointingHandCursor if h and h[2] or pick else Qt.CursorShape.ArrowCursor)
        self.warm(i if pick else -1)

    def leaveEvent(self, _: Any) -> None:
        self.warm(-1)

    def warm(self, i: int) -> None:
        """Подсветить строку под курсором: перерисовать только её и прежнюю."""
        was, self.hot = self.hot, i
        for k in {was, i} - {-1} if was != i else ():
            if k < len(self.lines):
                self.update(0, self.ys[k], self.width(), self.ys[k + 1] - self.ys[k])

    def mouseReleaseEvent(self, e: Any) -> None:
        if e.button() != Qt.MouseButton.LeftButton or not self.rect().contains(e.position().toPoint()):
            return
        h, i = self.hit(e.position()), self.row_at(e.position().y())
        if h and h[2]:
            self.act.emit(h[1], h[2])
        elif i >= 0 and self.lines[i].pick:
            self.cur = i
            self.act.emit(self.lines[i].key, "")

    def keyPressEvent(self, e: Any) -> None:
        picks = [i for i, ln in enumerate(self.lines) if ln.pick]
        d = {Qt.Key.Key_Down: 1, Qt.Key.Key_Up: -1}.get(e.key())
        if d and picks:
            k = picks.index(self.cur) + d if self.cur in picks else 0
            if 0 <= k < len(picks):
                self.cur = picks[k]
                self.update()
                return
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space) and self.cur in picks:
            self.act.emit(self.lines[self.cur].key, "")
            return
        super().keyPressEvent(e)

    def event(self, e: Any) -> bool:
        if e.type() == QEvent.Type.ToolTip:
            h = self.hit(e.pos())
            QToolTip.showText(e.globalPos(), h[3] if h else "", self)
            return True
        return super().event(e)


__all__ = ["Col", "Cell", "Line", "Grid"]
