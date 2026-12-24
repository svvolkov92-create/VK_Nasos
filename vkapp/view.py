"""Живая схема: лист рисуется из той же модели, что и DXF. Колесо — масштаб, протяжка — сдвиг, щелчок — элемент или труба.

В режиме «Двигать» протяжка переносит модуль, подпись, выноску или таблицу листа; двойной щелчок возвращает на место.
"""
from __future__ import annotations

from math import hypot
from typing import Any

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QFontDatabase, QFontMetricsF, QPainter, QPainterPath, QPen, QPicture, QPolygonF
from PySide6.QtWidgets import QWidget

from vkcore import font
from vkcore.dxf import sys_layer
from vkcore.info import pipe, run_of
from vkcore.scheme import El, Line, Mov, Seg, Txt
from vkcore.sheet import Page
from vkcore.ugo import SYMS

from .style import C

COL = {"VK_V0": "#2323c8", "VK_V1": "#0f7fe0", "VK_V1_2": "#123a8c", "VK_V1_3": "#17a2d6", "VK_V1_4": "#0c8a8a", "VK_V2": "#d911c9", "VK_V2_2": "#a00f5a", "VK_V2_3": "#b23ad9", "VK_V2_4": "#7a2bb8", "VK_T3": "#d0211c", "VK_T4": "#15803d", "VK_DRENAZH": "#7a756c"}
INK = "#1b1a18"
ST = {"ok": "#2d7a33", "pre": "#d99a00", "old": "#d99a00", "bad": "#c4281c", "none": "#c4281c"}
LAYERS = {"kip": "Приборы (КИП)", "callouts": "Выноски позиций", "labels": "Подписи"}
PX = 100                                       # размер шрифта, в котором рисуется текст перед масштабированием


class SchemeView(QWidget):
    picked = Signal(object)                    # El | Seg | None
    opened = Signal(object)
    dragged = Signal(str, float, float, bool)  # что, сдвиг в мм от начала протяжки, отпущено ли
    restored = Signal(str)                     # вернуть на место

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
        self.hidden: set[str] = set()
        self.status: dict[str, str] = {}       # ключ элемента → статус подбора; пусто — не показывать
        self.zone: str | None = None           # показанная крупно часть схемы: остальное бледнее
        self.pipe: Seg | None = None
        self.hover: Seg | None = None
        self.moving = False                    # режим «Двигать»
        self.mov: Mov | None = None            # под курсором
        self.grab: tuple[str, QPointF] | None = None
        self.fresh: set[str] = set()           # только что изменившиеся элементы
        self.fade = QTimer(self, singleShot=True, interval=4500)
        self.fade.timeout.connect(lambda: self.flash(set()))
        self.result: Any = None                # для подсказок по трубам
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
        self.hover = None
        sc = pg.scheme if pg else None
        if self.pipe is not None:              # тот же участок в новой схеме
            self.pipe = next((a for a in sc.segs if (a.mod, a.sysm) == (self.pipe.mod, self.pipe.sysm) and hypot(a.pts[0][0] - self.pipe.pts[0][0], a.pts[0][1] - self.pipe.pts[0][1]) < 6), None) if sc else None
        if self.zone and not (sc and any(m.key == self.zone for m in sc.mods)):
            self.zone = None
        if not same and not self.grab:
            self.fit = self.zone is None
        self._fit()
        self.update()

    def redraw(self) -> None:
        """Слои поменялись: перерисовать тот же лист."""
        self.pic = self._record(self.page) if self.page else None
        self.update()

    def flash(self, keys: set[str]) -> None:
        self.fresh = keys
        if keys:
            self.fade.start()
        self.update()

    def focus_mod(self, key: str | None) -> None:
        """Показать часть схемы крупно; None — весь лист."""
        self.zone = None
        m = next((m for m in self.page.scheme.mods if m.key == key), None) if self.page and self.page.scheme else None
        if m is None:
            self.whole()
            return
        self.zone = key
        self.show_rect(self._r(m.rect).adjusted(-8, -8, 8, 8))

    def show_rect(self, r: QRectF) -> None:
        """Вписать область листа в окно."""
        self.scale = min(self.width() / r.width(), self.height() / r.height(), 12.0)
        self.off = QPointF(self.width() / 2, self.height() / 2) - r.center() * self.scale
        self.fit = False
        self.update()

    def select(self, key: str | None, show: bool = False) -> None:
        """show — подвинуть лист, если элемента не видно."""
        self.sel, self.pipe = key, None
        e = self.page.scheme.el(key) if show and key and self.page and self.page.scheme else None
        if e:
            c = self._rect(e).center() * self.scale + self.off
            if not QRectF(self.rect()).adjusted(20, 20, -20, -20).contains(c):
                self.off += QPointF(self.width() / 2, self.height() / 2) - c
                self.fit = False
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
                if name == "UZEL_M" and "callouts" in self.hidden:
                    continue
                if name == "UZEL_M":
                    q.setPen(Qt.PenStyle.NoPen)
                    q.setBrush(QColor(INK))
                    q.drawEllipse(QPointF(x, y), 0.4, 0.4)
                else:
                    self._sym(q, name, x, y, rot, attrs)
            for e in s.els:
                if e.kind == "kip" and "kip" in self.hidden:
                    continue
                self._sym(q, e.block, e.x, e.y, e.rot, {"TAG": e.tag, "POS": e.pos}, "#b5520a" if e.added else INK)
            q.setBrush(Qt.BrushStyle.NoBrush)
            q.setPen(QPen(QColor(INK), 0.2))
            for ln in s.lines:
                if ln.layer == "GRANITSA":
                    self._dash(q, ln)
                    continue
                q.setPen(QPen(QColor(INK), 0.2))
                if ln.layer != "VYNOSKA" or "callouts" not in self.hidden:
                    q.drawPolyline(QPolygonF([QPointF(*a) for a in ln.pts]))
            for t in s.txts:
                kind = "callouts" if t.layer == "VYNOSKA" else "kip" if t.id.startswith("p:") else "labels"
                if kind not in self.hidden:
                    self._text(q, t)
            q.restore()
        for pts, code in pg.pipes:
            q.setPen(QPen(QColor(COL[sys_layer(code)]), 0.7))
            q.drawPolyline(QPolygonF([QPointF(*a) for a in pts]))
        for name, x, y, rot, attrs in pg.syms:
            self._sym(q, name, x, y, rot, attrs)
        q.setBrush(Qt.BrushStyle.NoBrush)
        for ln in pg.dashes:
            self._dash(q, ln)
        for ln in pg.lines:
            q.setPen(QPen(QColor(INK), 0.25 if ln.layer.endswith("TONK") else 0.5))
            q.drawPolyline(QPolygonF([QPointF(*a) for a in ln.pts]))
        for t in pg.txts:
            self._text(q, t)
        q.end()
        return pic

    def _dash(self, q: QPainter, ln: Line) -> None:
        """Граница установки: короткий штрих, чтобы читался и на маленьком экране."""
        pen = QPen(QColor("#7a756c"), 0.3)
        pen.setDashPattern([10, 5])
        q.setPen(pen)
        q.drawPolyline(QPolygonF([QPointF(*a) for a in ln.pts]))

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
        q.fillRect(self.rect(), QColor(C.DESK))
        if not self.page or not self.pic:
            q.setPen(QColor(C.MUT))
            q.drawText(self.rect().adjusted(24, 24, -24, -24), int(Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap), self.message)
            return
        q.setRenderHint(QPainter.RenderHint.Antialiasing)
        q.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        q.translate(self.off)
        q.scale(self.scale, self.scale)
        q.drawPicture(0, 0, self.pic)
        s = self.page.scheme
        if s is None:
            return
        acc = QColor("#e8731a")
        m = next((m for m in s.mods if m.key == self.zone), None)
        if m:                                                      # остальной лист бледнее
            path = QPainterPath()
            path.addRect(QRectF(0, 0, self.page.w, self.page.h))
            hole = QPainterPath()
            hole.addRect(self._r(m.rect).adjusted(-5, -8, 5, 5))
            q.fillPath(path - hole, QColor(255, 255, 255, 190))
        for seg, w, alpha in ((self.hover, 2.4, 90), (self.pipe, 2.4, 170)):
            if seg:
                q.setBrush(Qt.BrushStyle.NoBrush)
                q.setPen(QPen(QColor(232, 115, 26, alpha), w, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
                for g in run_of(s.segs, seg):
                    q.drawPolyline(QPolygonF([self._p(*a) for a in g.pts]))
        for e in s.els:
            st = self.status.get(e.key)
            if st and not (e.kind == "kip" and "kip" in self.hidden):
                c = QColor(ST[st])
                q.setPen(QPen(c, 0.5))
                c.setAlpha(45)
                q.setBrush(c)
                q.drawRoundedRect(self._rect(e).adjusted(-0.8, -0.8, 0.8, 0.8), 0.8, 0.8)
            if e.key in self.fresh:
                q.setPen(QPen(QColor("#2f6fc4"), 0.7))
                q.setBrush(QColor(47, 111, 196, 45))
                q.drawRoundedRect(self._rect(e).adjusted(-1.6, -1.6, 1.6, 1.6), 1, 1)
        if self.moving:
            q.setBrush(Qt.BrushStyle.NoBrush)
            pen = QPen(QColor(232, 115, 26, 120), 0.25)
            pen.setDashPattern([6, 5])
            q.setPen(pen)
            for v, r in self.movs():
                if v.id[:2] in ("m:", "s:"):
                    q.drawRect(r)
            if self.mov:
                r = next((r for v, r in self.movs() if v.id == self.mov.id), None)
                if r is not None:
                    q.setPen(QPen(acc, 0.6))
                    q.setBrush(QColor(232, 115, 26, 30))
                    q.drawRect(r.adjusted(-0.6, -0.6, 0.6, 0.6))
            return
        e = s.el(self.sel) if self.sel else None
        if e:
            q.setPen(QPen(acc, 0.8))
            q.setBrush(QColor(232, 115, 26, 40))
            q.drawRoundedRect(self._rect(e).adjusted(-1.5, -1.5, 1.5, 1.5), 1, 1)

    # ---------------------------------------------------------------- координаты
    def _p(self, x: float, y: float) -> QPointF:
        """Точка схемы → точка листа, ось Y вниз."""
        assert self.page is not None
        return QPointF(x + self.page.shift[0], self.page.h - y - self.page.shift[1])

    def _r(self, r: tuple[float, float, float, float]) -> QRectF:
        return QRectF(self._p(r[0], r[3]), self._p(r[2], r[1]))

    def _rect(self, e: El) -> QRectF:
        return self._r(e.rect())

    def movs(self) -> list[tuple[Mov, QRectF]]:
        """Всё, что можно двигать, с местом на листе."""
        if not self.page or not self.page.scheme:
            return []
        out = [(m, self._r(m.rect)) for m in self.page.scheme.movs if not (m.id[:2] == "c:" and "callouts" in self.hidden or m.id[:2] == "t:" and "labels" in self.hidden or m.id[:2] == "p:" and "kip" in self.hidden)]
        return out + [(m, QRectF(m.rect[0], self.page.h - m.rect[3], m.rect[2] - m.rect[0], m.rect[3] - m.rect[1])) for m in self.page.movs]

    # ---------------------------------------------------------------- мышь
    def at(self, pos: QPointF) -> El | None:
        if not self.page or not self.page.scheme:
            return None
        p = (pos - self.off) / self.scale
        hits = [e for e in self.page.scheme.els if self._rect(e).adjusted(-1.5, -2, 1.5, 2).contains(p) and not (e.kind == "kip" and "kip" in self.hidden)]
        return min(hits, key=lambda e: hypot(self._rect(e).center().x() - p.x(), self._rect(e).center().y() - p.y()), default=None)

    def pipe_at(self, pos: QPointF) -> Seg | None:
        if not self.page or not self.page.scheme:
            return None
        p = (pos - self.off) / self.scale
        tol = max(0.8, 5 / self.scale)
        best: tuple[float, Seg | None] = (tol, None)
        for s in self.page.scheme.segs:
            for a, b in zip(s.pts, s.pts[1:], strict=False):
                a_, b_ = self._p(*a), self._p(*b)
                d = b_ - a_
                n = d.x() ** 2 + d.y() ** 2
                t = min(max(((p.x() - a_.x()) * d.x() + (p.y() - a_.y()) * d.y()) / n, 0), 1) if n else 0
                c = a_ + d * t - p
                if hypot(c.x(), c.y()) < best[0]:
                    best = (hypot(c.x(), c.y()), s)
        return best[1]

    def mov_at(self, pos: QPointF) -> Mov | None:
        """Наименьшее из того, что под курсором: подпись раньше модуля."""
        p, k = (pos - self.off) / self.scale, 2 / self.scale
        hits = [(r.width() * r.height(), i, m) for i, (m, r) in enumerate(self.movs()) if r.adjusted(-k, -k, k, k).contains(p)]
        return min(hits)[2] if hits else None

    def wheelEvent(self, ev: Any) -> None:
        k = 1.2 ** (ev.angleDelta().y() / 120)
        k = max(0.2, min(self.scale * k, 40)) / self.scale
        self.off = ev.position() - (ev.position() - self.off) * k
        self.scale *= k
        self.fit = False
        self.update()

    def mousePressEvent(self, ev: Any) -> None:
        self.drag, self.moved = ev.position(), False
        if self.moving and ev.button() == Qt.MouseButton.LeftButton:
            m = self.mov_at(ev.position())
            if m:
                self.mov, self.grab = m, (m.id, ev.position())

    def mouseMoveEvent(self, ev: Any) -> None:
        pos = ev.position()
        if self.drag is not None and ev.buttons():
            d = pos - self.drag
            if self.moved or abs(d.x()) + abs(d.y()) > 4:
                self.moved = True
                if self.grab:
                    self._send(pos, False)
                    return
                self.fit = False
                self.off += d
                self.drag = pos
                self.update()
            return
        if self.moving:
            m = self.mov_at(pos)
            if (m.id if m else "") != (self.mov.id if self.mov else ""):
                self.mov = m
                self.update()
            self.setCursor(Qt.CursorShape.SizeAllCursor if m else Qt.CursorShape.ArrowCursor)
            self.setToolTip(m.title if m else "")
            return
        e = self.at(pos)
        s = None if e else self.pipe_at(pos)
        if s is not self.hover:
            self.hover = s
            self.update()
        self.setCursor(Qt.CursorShape.PointingHandCursor if e or s else Qt.CursorShape.ArrowCursor)
        tip = f"поз. {e.pos}. {e.name}" + (f"\n{e.maker} {e.model}" if e.model else "") if e and e.name else ""
        if s and self.result:
            t, rows = pipe(self.result, s)
            tip = t + "".join(f"\n{a}: {b}" for a, b in rows)
        self.setToolTip(tip)

    def _send(self, pos: QPointF, done: bool) -> None:
        assert self.grab is not None
        d = (pos - self.grab[1]) / self.scale
        self.dragged.emit(self.grab[0], round(d.x() * 2) / 2, round(-d.y() * 2) / 2, done)

    def mouseReleaseEvent(self, ev: Any) -> None:
        if self.grab:
            if self.moved:
                self._send(ev.position(), True)
            self.grab = None
        elif self.drag is not None and not self.moved and not self.moving and ev.button() == Qt.MouseButton.LeftButton:
            e = self.at(ev.position())
            s = None if e else self.pipe_at(ev.position())
            self.select(e.key if e else None)
            self.pipe = s
            self.picked.emit(e or s)
        self.drag = None

    def mouseDoubleClickEvent(self, ev: Any) -> None:
        if self.moving:
            m = self.mov_at(ev.position())
            if m:
                self.restored.emit(m.id)
            return
        e = self.at(ev.position())
        if e:
            self.opened.emit(e)
        elif not self.pipe_at(ev.position()):
            self.focus_mod(None)

    def leaveEvent(self, _: Any) -> None:
        self.hover = None
        if not self.grab:
            self.mov = None
        self.update()

    def zoom(self, k: float) -> None:
        """Увеличить или уменьшить вокруг середины окна."""
        c = QPointF(self.width() / 2, self.height() / 2)
        k = max(0.2, min(self.scale * k, 40)) / self.scale
        self.off = c - (c - self.off) * k
        self.scale *= k
        self.fit = False
        self.update()

    def whole(self) -> None:
        self.fit, self.zone = True, None
        self._fit()
        self.update()

    def resizeEvent(self, _: Any) -> None:
        self._fit()
