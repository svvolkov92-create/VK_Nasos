"""Живая схема: лист рисуется из той же модели, что и DXF. Колесо — масштаб, протяжка — сдвиг, щелчок — элемент."""
from __future__ import annotations

from math import hypot
from typing import Any

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QFontDatabase, QFontMetricsF, QPainter, QPen, QPicture, QPolygonF
from PySide6.QtWidgets import QWidget

from vkcore import font
from vkcore.dxf import sys_layer
from vkcore.scheme import El, Txt
from vkcore.sheet import Page
from vkcore.ugo import SYMS

COL = {"VK_V1": "#0f6fc6", "VK_V2": "#d0211c", "VK_T3": "#c2410c", "VK_T4": "#15803d", "VK_DRENAZH": "#7a756c"}
INK = "#1b1a18"
PX = 100                                       # размер шрифта, в котором рисуется текст перед масштабированием


class SchemeView(QWidget):
    picked = Signal(object)                    # El | None
    opened = Signal(object)

    def __init__(self) -> None:
        super().__init__()
        self.setMinimumSize(260, 200)
        self.setMouseTracking(True)
        self.page: Page | None = None
        self.pic: QPicture | None = None
        self.scale, self.off = 1.0, QPointF(0, 0)
        self.fit = True
        self.sel: str | None = None
        self.drag: QPointF | None = None
        self.moved = False
        self.message = ""
        self.load_font()

    def load_font(self) -> None:
        """GOST type B, если он есть на компьютере; иначе Arial, сжатый до той же ширины надписей."""
        f = font.gost_file()
        fams = QFontDatabase.applicationFontFamilies(QFontDatabase.addApplicationFont(str(f))) if f else []
        self.gost = bool(fams)
        self.font_ = QFont(fams[0] if fams else "Arial")
        self.font_.setPixelSize(PX)
        self.font_.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
        self.fm = QFontMetricsF(self.font_)
        self.cap = font.cap() * PX if self.gost else self.fm.capHeight() or 0.72 * PX

    # ---------------------------------------------------------------- данные
    def show_page(self, pg: Page | None, message: str = "") -> None:
        same = self.page is not None and pg is not None and (self.page.w, self.page.h) == (pg.w, pg.h)
        self.page, self.message = pg, message
        self.pic = self._record(pg) if pg else None
        if not same:
            self.fit = True
        self._fit()
        self.update()

    def select(self, key: str | None) -> None:
        self.sel = key
        self.update()

    def _fit(self) -> None:
        if self.page and self.fit:
            self.scale = min((self.width() - 16) / self.page.w, (self.height() - 16) / self.page.h)
            self.off = QPointF((self.width() - self.page.w * self.scale) / 2, (self.height() - self.page.h * self.scale) / 2)

    # ---------------------------------------------------------------- рисование
    def _record(self, pg: Page) -> QPicture:
        pic = QPicture()
        q = QPainter(pic)
        q.setRenderHint(QPainter.RenderHint.Antialiasing)
        q.fillRect(QRectF(0, 0, pg.w, pg.h), QColor("white"))
        q.translate(0, pg.h)
        q.scale(1, -1)
        if pg.scheme:
            s = pg.scheme
            q.save()
            q.translate(*pg.shift)
            for g in s.segs:
                q.setPen(QPen(QColor(COL[sys_layer(g.sysm)]), 0.7))
                q.drawPolyline(QPolygonF([QPointF(*a) for a in g.pts]))
            for name, x, y, rot, attrs in s.marks:
                if name == "UZEL_M":
                    q.setPen(Qt.PenStyle.NoPen)
                    q.setBrush(QColor(INK))
                    q.drawEllipse(QPointF(x, y), 0.4, 0.4)
                else:
                    self._sym(q, name, x, y, rot, attrs)
            for e in s.els:
                self._sym(q, e.block, e.x, e.y, e.rot, {"TAG": e.tag, "POS": e.pos}, "#b5520a" if e.added else INK)
            q.setBrush(Qt.BrushStyle.NoBrush)
            q.setPen(QPen(QColor(INK), 0.2))
            for ln in s.lines:
                q.drawPolyline(QPolygonF([QPointF(*a) for a in ln.pts]))
            for t in s.txts:
                self._text(q, t)
            q.restore()
        q.setBrush(Qt.BrushStyle.NoBrush)
        for ln in pg.lines:
            q.setPen(QPen(QColor(INK), 0.25 if ln.layer.endswith("TONK") else 0.5))
            q.drawPolyline(QPolygonF([QPointF(*a) for a in ln.pts]))
        for t in pg.txts:
            self._text(q, t)
        q.end()
        return pic

    def _sym(self, q: QPainter, name: str, x: float, y: float, rot: int, attrs: dict[str, str], ink: str = INK) -> None:
        s = SYMS[name]
        q.save()
        q.translate(x, y)
        q.rotate(rot)
        pen = QPen(QColor(ink), 0.5)
        for p in s.prims:
            q.setBrush(Qt.BrushStyle.NoBrush)
            q.setPen(pen)
            if p[0] == "poly":
                if p[3]:
                    d = QPen(QColor(ink), 0.35)
                    d.setDashPattern([5, 3])
                    q.setPen(d)
                pts = QPolygonF([QPointF(*a) for a in p[1]])
                q.drawPolygon(pts) if p[2] else q.drawPolyline(pts)
            elif p[0] == "fill":
                q.setBrush(QBrush(QColor(ink)))
                q.drawPolygon(QPolygonF([QPointF(*a) for a in p[1]]))
            elif p[0] in ("circle", "disc"):
                if p[0] == "disc":
                    q.setBrush(QBrush(QColor(ink)))
                q.drawEllipse(QPointF(p[1], p[2]), p[3], p[3])
            else:
                self._text(q, Txt(p[1], p[2], p[3], p[4], "MC", -rot), ink)
        for tag, tx, ty, h in s.tags:
            if attrs.get(tag):
                self._text(q, Txt(attrs[tag], tx, ty, h, "MC", -rot), ink)
        q.restore()

    def _text(self, q: QPainter, t: Txt, ink: str = INK) -> None:
        w = font.width(t.s, t.h)
        q.save()
        q.translate(t.x, t.y)
        q.rotate(t.rot)
        k = t.h / self.cap
        dy = {"B": 0.0, "M": -t.h / 2, "T": -t.h}[t.al[0]]
        q.translate({"L": 0.0, "C": -w / 2, "R": -w}[t.al[1]], dy)
        s = font.clean(t.s)
        real = 0.0 if self.gost else self.fm.horizontalAdvance(s) * k
        q.scale(k * min(1.0, w / real) if real else k, -k)
        q.setFont(self.font_)
        q.setPen(QColor(ink))
        q.drawText(QPointF(0, 0), s)
        q.restore()

    def paintEvent(self, _: Any) -> None:
        q = QPainter(self)
        q.fillRect(self.rect(), QColor("#e4e2dd"))
        if not self.page or not self.pic:
            q.setPen(QColor("#68655f"))
            q.drawText(self.rect().adjusted(24, 24, -24, -24), int(Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap), self.message)
            return
        q.setRenderHint(QPainter.RenderHint.Antialiasing)
        q.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        q.translate(self.off)
        q.scale(self.scale, self.scale)
        q.drawPicture(0, 0, self.pic)
        e = self.page.scheme.el(self.sel) if self.page.scheme and self.sel else None
        if e:
            q.setPen(QPen(QColor("#e8731a"), 0.8))
            q.setBrush(QColor(232, 115, 26, 40))
            q.drawRoundedRect(self._rect(e).adjusted(-1.5, -1.5, 1.5, 1.5), 1, 1)

    def _rect(self, e: El) -> QRectF:
        assert self.page is not None
        x0, y0, x1, y1 = e.rect()
        dx, dy = self.page.shift
        return QRectF(x0 + dx, self.page.h - y1 - dy, x1 - x0, y1 - y0)

    # ---------------------------------------------------------------- мышь
    def at(self, pos: QPointF) -> El | None:
        if not self.page or not self.page.scheme:
            return None
        p = (pos - self.off) / self.scale
        hits = [e for e in self.page.scheme.els if self._rect(e).adjusted(-1.5, -2, 1.5, 2).contains(p)]
        return min(hits, key=lambda e: hypot(self._rect(e).center().x() - p.x(), self._rect(e).center().y() - p.y()), default=None)

    def wheelEvent(self, ev: Any) -> None:
        k = 1.2 ** (ev.angleDelta().y() / 120)
        k = max(0.2, min(self.scale * k, 40)) / self.scale
        self.off = ev.position() - (ev.position() - self.off) * k
        self.scale *= k
        self.fit = False
        self.update()

    def mousePressEvent(self, ev: Any) -> None:
        self.drag, self.moved = ev.position(), False

    def mouseMoveEvent(self, ev: Any) -> None:
        if self.drag is not None and ev.buttons():
            d = ev.position() - self.drag
            if self.moved or abs(d.x()) + abs(d.y()) > 4:
                self.moved, self.fit = True, False
                self.off += d
                self.drag = ev.position()
                self.update()
            return
        e = self.at(ev.position())
        self.setCursor(Qt.CursorShape.PointingHandCursor if e else Qt.CursorShape.ArrowCursor)
        self.setToolTip(f"поз. {e.pos}. {e.name}" + (f"\n{e.maker} {e.model}" if e.model else "") if e and e.name else "")

    def mouseReleaseEvent(self, ev: Any) -> None:
        if self.drag is not None and not self.moved:
            e = self.at(ev.position())
            self.select(e.key if e else None)
            self.picked.emit(e)
        self.drag = None

    def mouseDoubleClickEvent(self, ev: Any) -> None:
        e = self.at(ev.position())
        if e:
            self.opened.emit(e)
        else:
            self.whole()

    def whole(self) -> None:
        self.fit = True
        self._fit()
        self.update()

    def resizeEvent(self, _: Any) -> None:
        self._fit()
