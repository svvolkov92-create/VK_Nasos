"""Живая схема: лист рисуется из той же модели, что и DXF. Колесо — масштаб, протяжка — сдвиг, щелчок — элемент или труба.

В режиме «Двигать» протяжка переносит модуль, подпись, выноску или таблицу листа; двойной щелчок возвращает на место.
"""
from __future__ import annotations

from math import hypot
from types import SimpleNamespace
from typing import Any

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QFontDatabase, QFontMetricsF, QPainter, QPainterPath, QPen, QPicture, QPixmap, QPolygonF
from PySide6.QtWidgets import QWidget

from vkcore import font
from vkcore.dxf import sys_layer
from vkcore.info import pipe
from vkcore.net import Section
from vkcore.scheme import El, Line, Mov, Txt
from vkcore.sheet import Page
from vkcore.ugo import SYMS, tags

from .style import WHITE, C, lum, mix


def pipe_color(sysm: str, pal: Any = C) -> str:
    """Цвет системы на листе: на тёмном листе трубы светлее."""
    return pal.PIPES.get(sys_layer(sysm)[3:], pal.PIPES["V0"])


PRINT = SimpleNamespace(PAPER="#ffffff", PINK="#000000", PIPES=WHITE)          # на печати лист белый при любой теме


ST = {"ok": "#2d7a33", "pre": "#d99a00", "old": "#d99a00", "bad": "#c4281c", "none": "#c4281c"}
LAYERS = {"kip": "Приборы (КИП)", "callouts": "Выноски позиций", "labels": "Подписи"}
PX = 100                                       # размер шрифта, в котором рисуется текст перед масштабированием


class SchemeView(QWidget):
    picked = Signal(object)                    # El | Section | None
    moved_ = Signal()                          # масштаб или сдвиг листа изменились
    opened = Signal(object)
    dragged = Signal(str, float, float, bool)  # что, сдвиг в мм от начала протяжки, отпущено ли
    restored = Signal(str)                     # вернуть на место
    asked = Signal(object, object, object)     # правая кнопка: элемент или None, точка схемы, точка экрана
    pinned = Signal(int)                       # щёлкнули метку замечания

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
        self.hold = False                      # держать её в окне при смене его размера, пока лист не сдвинули рукой
        self.pipe: Section | None = None
        self.hover: Section | None = None
        self.glow: tuple[list[str], str] = ([], "")          # части схемы, на которые влияет открытое поле, и что меняется
        self.pins: list[tuple[int, tuple[float, float], str, str]] = []       # замечания: номер, точка схемы, состояние, текст
        self.pin = 0                           # выбранное
        self.moving = False                    # режим «Двигать»
        self.mov: Mov | None = None            # под курсором
        self.grab: tuple[str, QPointF] | None = None
        self.fresh: set[str] = set()           # только что изменившиеся элементы
        self.fade = QTimer(self, singleShot=True, interval=4500)
        self.fade.timeout.connect(lambda: self.flash(set()))
        self.result: Any = None                # для подсказок по трубам
        self.pal: Any = C                      # цвета листа: темы или печати
        self.other: Page | None = None         # прежний лист: слева от черты сравнения
        self.pic2: QPicture | None = None
        self.cut = 0.5                         # где черта, доля ширины окна
        self.cutting = False
        self.spot: QRectF | None = None        # строка таблицы, на которую показали; координаты листа
        self.t_spot = QTimer(self, singleShot=True, interval=4500)
        self.t_spot.timeout.connect(lambda: self.show_spot(None))
        self.last: tuple = ()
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
            self.pipe = next((a for a in sc.net if (a.mod, a.sysm) == (self.pipe.mod, self.pipe.sysm) and hypot(a.pts[0][0][0] - self.pipe.pts[0][0][0], a.pts[0][0][1] - self.pipe.pts[0][0][1]) < 6), None) if sc else None
        if self.zone and not (sc and any(m.key == self.zone for m in sc.mods)):
            self.zone = None
        if not same and not self.grab:
            self.fit = self.zone is None
        self._fit()
        self.update()

    def redraw(self) -> None:
        """Слои поменялись: перерисовать тот же лист."""
        self.pic = self._record(self.page) if self.page else None
        self.pic2 = self._record(self.other) if self.other else None
        self.update()

    def compare(self, pg: Page | None) -> None:
        """Показать прежний лист слева от черты; None — убрать сравнение."""
        self.other, self.pic2 = pg, self._record(pg) if pg else None
        self.update()

    def show_spot(self, r: QRectF | None) -> None:
        """Подсветить строку таблицы и подъехать к ней."""
        self.spot = r
        if r is not None:
            self.t_spot.start()
            self.show_rect(QRectF(0, r.center().y() - 60, self.page.w if self.page else 420, 120))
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
        self.zone, self.hold = key, True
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
        self.draw(q, pg)
        q.end()
        return pic

    def draw(self, q: QPainter, pg: Page) -> None:
        """Лист целиком, единица — миллиметр."""
        q.setRenderHint(QPainter.RenderHint.Antialiasing)
        c = self.pal
        q.fillRect(QRectF(0, 0, pg.w, pg.h), QColor(c.PAPER))
        q.translate(0, pg.h)
        q.scale(1, -1)
        if pg.scheme:
            s = pg.scheme
            q.save()
            q.translate(*pg.shift)
            for g in s.segs:
                q.setPen(QPen(QColor(pipe_color(g.sysm, c)), 0.7))
                q.drawPolyline(QPolygonF([QPointF(*a) for a in g.pts]))
            for name, x, y, rot, attrs in s.marks:
                if name == "UZEL_M" and "callouts" in self.hidden:
                    continue
                if name == "UZEL_M":
                    q.setPen(Qt.PenStyle.NoPen)
                    q.setBrush(QColor(c.PINK))
                    q.drawEllipse(QPointF(x, y), 0.4, 0.4)
                else:
                    self._sym(q, name, x, y, rot, attrs)
            for e in s.els:
                if e.kind == "kip" and "kip" in self.hidden:
                    continue
                self._sym(q, e.block, e.x, e.y, e.rot, {"TAG": e.tag, "POS": e.pos}, ("#b5520a" if lum(c.PAPER) > 0.4 else "#ffa866") if e.added else "")
            q.setBrush(Qt.BrushStyle.NoBrush)
            q.setPen(QPen(QColor(c.PINK), 0.2))
            for ln in s.lines:
                if ln.layer == "GRANITSA":
                    self._dash(q, ln)
                    continue
                q.setPen(QPen(QColor(c.PINK), 0.2))
                if ln.layer != "VYNOSKA" or "callouts" not in self.hidden:
                    q.drawPolyline(QPolygonF([QPointF(*a) for a in ln.pts]))
            for t in s.txts:
                kind = "callouts" if t.layer == "VYNOSKA" else "kip" if t.id.startswith("p:") else "labels"
                if kind not in self.hidden:
                    self._text(q, t)
            q.restore()
        for pts, code in pg.pipes:
            q.setPen(QPen(QColor(pipe_color(code, c)), 0.7))
            q.drawPolyline(QPolygonF([QPointF(*a) for a in pts]))
        for name, x, y, rot, attrs in pg.syms:
            self._sym(q, name, x, y, rot, attrs)
        q.setBrush(Qt.BrushStyle.NoBrush)
        for ln in pg.dashes:
            self._dash(q, ln)
        for ln in pg.lines:
            q.setPen(QPen(QColor(c.PINK), 0.25 if ln.layer.endswith("TONK") else 0.5))
            q.drawPolyline(QPolygonF([QPointF(*a) for a in ln.pts]))
        for t in pg.txts:
            self._text(q, t)

    def _dash(self, q: QPainter, ln: Line) -> None:
        """Граница установки: короткий штрих, чтобы читался и на маленьком экране."""
        pen = QPen(QColor(mix(self.pal.PINK, self.pal.PAPER, 0.45)), 0.3)
        pen.setDashPattern([10, 5])
        q.setPen(pen)
        q.drawPolyline(QPolygonF([QPointF(*a) for a in ln.pts]))

    def _sym(self, q: QPainter, name: str, x: float, y: float, rot: int, attrs: dict[str, str], ink: str = "") -> None:
        s, ink = SYMS[name], ink or self.pal.PINK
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
        for tag, tx, ty, h in tags(name, rot):
            if attrs.get(tag):
                self._text(q, Txt(attrs[tag], tx, ty, h, "MC", -rot), ink)
        q.restore()

    def _text(self, q: QPainter, t: Txt, ink: str = "") -> None:
        w, ink = font.width(t.s, t.h), ink or self.pal.PINK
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
        now = (self.scale, self.off.x(), self.off.y(), self.width(), self.height(), id(self.pic))
        if now != self.last:
            self.last = now
            self.moved_.emit()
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
            if self.spot is not None:
                q.setPen(QPen(QColor("#e8731a"), 0.7))
                q.setBrush(QColor(232, 115, 26, 45))
                q.drawRect(self.spot)
            return
        if self.other and self.pic2:
            self._old(q)
            return
        acc = QColor("#e8731a")
        m = next((m for m in s.mods if m.key == self.zone), None)
        if m:                                                      # остальной лист бледнее
            path = QPainterPath()
            path.addRect(QRectF(0, 0, self.page.w, self.page.h))
            hole = QPainterPath()
            hole.addRect(self._r(m.rect).adjusted(-5, -8, 5, 5))
            veil = QColor(C.PAPER)
            veil.setAlpha(190)
            q.fillPath(path - hole, veil)
        for seg, w, alpha in ((self.hover, 2.4, 90), (self.pipe, 2.4, 170)):
            if seg:
                q.setBrush(Qt.BrushStyle.NoBrush)
                q.setPen(QPen(QColor(232, 115, 26, alpha), w, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
                for line in seg.pts:
                    q.drawPolyline(QPolygonF([self._p(*a) for a in line]))
                for k in seg.keys:                                 # арматура на участке: видно, что он не прерывается
                    e = s.el(k)
                    if e:
                        b = self._rect(e)
                        q.drawLine(QPointF(b.left(), self._p(e.x, e.y).y()), QPointF(b.right(), self._p(e.x, e.y).y())) if not e.rot else q.drawLine(QPointF(self._p(e.x, e.y).x(), b.top()), QPointF(self._p(e.x, e.y).x(), b.bottom()))
        self._glow(q, s)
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
        self._pins(q)

    def _old(self, q: QPainter) -> None:
        """Прежняя схема слева от черты. Узлы совмещены по вводу: формат листа мог смениться."""
        assert self.page and self.other and self.pic2
        x = self.cut * self.width()
        d = self._p(0, 0) - QPointF(self.other.shift[0], self.other.h - self.other.shift[1])
        q.save()
        q.setClipRect(QRectF(-self.off.x() / self.scale, -self.off.y() / self.scale, x / self.scale, self.height() / self.scale))
        q.fillRect(QRectF(-self.off.x() / self.scale, -self.off.y() / self.scale, self.width() / self.scale, self.height() / self.scale), QColor(C.DESK))
        q.translate(d)
        q.drawPicture(0, 0, self.pic2)
        q.restore()
        q.resetTransform()
        q.setPen(QPen(QColor("#e8731a"), 3))
        q.drawLine(QPointF(x, 0), QPointF(x, self.height()))
        q.setBrush(QColor("#e8731a"))
        q.drawEllipse(QPointF(x, self.height() / 2), 9, 9)
        f = q.font()
        f.setPixelSize(13)
        f.setBold(True)
        q.setFont(f)
        for t, right in (("Было", True), ("Стало", False)):
            w = QFontMetricsF(f).horizontalAdvance(t) + 18
            b = QRectF(x - w - 10 if right else x + 10, 10, w, 24)
            q.setPen(Qt.PenStyle.NoPen)
            q.setBrush(QColor("#b5520a"))
            q.drawRoundedRect(b, 4, 4)
            q.setPen(QColor("white"))
            q.drawText(b, Qt.AlignmentFlag.AlignCenter, t)

    def on_cut(self, pos: QPointF) -> bool:
        return self.other is not None and abs(pos.x() - self.cut * self.width()) < 10

    def _glow(self, q: QPainter, s: Any) -> None:
        """Рамка у частей схемы, которые меняет открытое поле."""
        keys, text = self.glow
        first = True
        for m in s.mods:
            if m.key not in keys:
                continue
            b = self._r(m.rect).adjusted(-2.5, -2.5, 2.5, 2.5)
            q.setPen(QPen(QColor("#e8731a"), 0.9))
            q.setBrush(QColor(232, 115, 26, 16))
            q.drawRoundedRect(b, 2, 2)
            if first and text:
                first = False
                self.tag(q, b.topLeft(), "Поле меняет: " + text)

    def pin_rect(self, at: tuple[float, float]) -> QRectF:
        """Метка замечания в экранных точках: размер от масштаба не зависит."""
        c = self._p(*at) * self.scale + self.off
        return QRectF(c.x() - 10, c.y() - 26, 20, 20)

    def _pins(self, q: QPainter) -> None:
        q.resetTransform()
        f = q.font()
        f.setPixelSize(11)
        f.setBold(True)
        q.setFont(f)
        for n, at, state, _ in self.pins:
            b = self.pin_rect(at)
            col = QColor({"open": "#c4281c", "answered": "#b07a00"}.get(state, "#2d7a33"))
            q.setPen(QPen(col, 2))
            q.drawLine(QPointF(b.center().x(), b.bottom()), QPointF(b.center().x(), b.bottom() + 6))
            q.setPen(QPen(QColor("white"), 3 if n == self.pin else 1))
            q.setBrush(col)
            q.drawEllipse(b.adjusted(-3, -3, 3, 3) if n == self.pin else b)
            q.setPen(QColor("white"))
            q.drawText(b, Qt.AlignmentFlag.AlignCenter, str(n))

    def pin_at(self, pos: QPointF) -> int:
        return next((n for n, at, *_ in self.pins if self.pin_rect(at).contains(pos)), 0) if self.page and self.page.scheme else 0

    def show_pin(self, n: int) -> None:
        """Подвинуть лист так, чтобы метка была видна."""
        self.pin = n
        at = next((at for k, at, *_ in self.pins if k == n), None)
        if at and self.page and self.page.scheme:
            if self.scale < 2.2:
                self.zone, self.fit, self.hold, self.scale = None, False, False, 2.6
            self.off = QPointF(self.width() / 2, self.height() / 2) - self._p(*at) * self.scale
            self.fit = False
        self.update()

    def contextMenuEvent(self, ev: Any) -> None:
        if self.page and self.page.scheme and not self.moving:
            pos = QPointF(ev.pos())
            p = (pos - self.off) / self.scale
            e = self.at(pos)
            self.asked.emit(e if e and e.name else None, (p.x() - self.page.shift[0], self.page.h - p.y() - self.page.shift[1]), ev.globalPos())

    def tag(self, q: QPainter, at: QPointF, text: str) -> None:
        """Подпись постоянного размера в экранных точках."""
        q.save()
        q.translate(at)
        q.scale(1 / self.scale, 1 / self.scale)
        f = q.font()
        f.setPixelSize(12)
        q.setFont(f)
        w = QFontMetricsF(f).horizontalAdvance(text) + 14
        p = q.combinedTransform().map(QPointF(0, 0))
        x = min(0.0, self.width() - 8 - p.x() - w)
        y = -20.0 if p.y() > 26 else 2.0
        q.setPen(Qt.PenStyle.NoPen)
        q.setBrush(QColor("#b5520a"))
        q.drawRoundedRect(QRectF(x, y, w, 19), 4, 4)
        q.setPen(QColor("white"))
        q.drawText(QRectF(x, y, w, 19), Qt.AlignmentFlag.AlignCenter, text)
        q.restore()

    def set_glow(self, mods: list[str], text: str) -> None:
        if (mods, text) != self.glow:
            self.glow = (mods, text)
            if mods and self.page and self.page.scheme:             # места не видно — подъехать к нему
                see = QRectF(self.rect())
                rs = [self._r(m.rect) for m in self.page.scheme.mods if m.key in mods]
                if self.zone and self.zone not in mods:
                    self.focus_mod(mods[0])
                elif rs and not any(see.contains(b.center() * self.scale + self.off) for b in rs):
                    self.off += QPointF(self.width() / 2, self.height() / 2) - (rs[0].center() * self.scale + self.off)
                    self.fit = False
            self.update()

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

    def pipe_at(self, pos: QPointF) -> Section | None:
        if not self.page or not self.page.scheme:
            return None
        p = (pos - self.off) / self.scale
        tol = max(0.8, 5 / self.scale)
        best: tuple[float, Section | None] = (tol, None)
        for s in self.page.scheme.net:
            for a, b in s.pts:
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
        self.fit = self.hold = False
        self.update()

    def mousePressEvent(self, ev: Any) -> None:
        self.drag, self.moved = ev.position(), False
        if self.on_cut(ev.position()):
            self.cutting, self.drag = True, None
            return
        if self.moving and ev.button() == Qt.MouseButton.LeftButton:
            m = self.mov_at(ev.position())
            if m:
                self.mov, self.grab = m, (m.id, ev.position())

    def mouseMoveEvent(self, ev: Any) -> None:
        pos = ev.position()
        if self.cutting:
            self.cut = min(max(pos.x() / max(self.width(), 1), 0.02), 0.98)
            self.update()
            return
        if self.on_cut(pos):
            self.setCursor(Qt.CursorShape.SplitHCursor)
            self.setToolTip("Тяните черту: слева прежняя схема, справа новая")
            return
        if self.drag is not None and ev.buttons():
            d = pos - self.drag
            if self.moved or abs(d.x()) + abs(d.y()) > 4:
                self.moved = True
                if self.grab:
                    self._send(pos, False)
                    return
                self.fit = self.hold = False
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
        n = self.pin_at(pos)
        if n:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            self.setToolTip(next(t for k, _, _, t in self.pins if k == n))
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
        if self.cutting:
            self.cutting = False
            return
        if self.grab:
            if self.moved:
                self._send(ev.position(), True)
            self.grab = None
        elif self.drag is not None and not self.moved and not self.moving and ev.button() == Qt.MouseButton.LeftButton:
            n = self.pin_at(ev.position())
            if n:
                self.drag = None
                self.pinned.emit(n)
                return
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
        self.fit = self.hold = False
        self.update()

    def whole(self) -> None:
        self.fit, self.zone = True, None
        self._fit()
        self.update()

    def resizeEvent(self, _: Any) -> None:
        self._fit()
        if self.zone and self.hold:
            self.focus_mod(self.zone)


class MiniMap(QWidget):
    """Лист целиком в углу, пока схема показана крупно: где мы и куда перейти."""
    W = 210

    def __init__(self, view: SchemeView):
        super().__init__(view)
        self.view, self.pm, self.of = view, None, None
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Щёлкните узел, чтобы показать его крупно. Щелчок по пустому месту — весь лист")
        self.hide()
        view.moved_.connect(self.place)

    def place(self) -> None:
        v, pg = self.view, self.view.page
        full = min((v.width() - 16) / pg.w, (v.height() - 16) / pg.h) if pg else 1
        if not pg or not pg.scheme or v.scale < full * 1.35 or v.width() < 380 or v.height() < 200:
            self.hide()
            return
        h = round(self.W * pg.h / pg.w)
        if h > v.height() / 2.4:                                      # книжный лист: ограничить высоту
            h = round(v.height() / 2.4)
        self.setGeometry(v.width() - round(h * pg.w / pg.h) - 12, v.height() - h - 12, round(h * pg.w / pg.h), h)
        if self.of is not v.pic or self.pm is None or self.pm.size() != self.size():
            self.of, self.pm = v.pic, QPixmap(self.size())
            self.pm.fill(QColor(C.PAPER))
            q = QPainter(self.pm)
            q.setRenderHint(QPainter.RenderHint.Antialiasing)
            q.scale(self.width() / pg.w, self.height() / pg.h)
            q.drawPicture(0, 0, v.pic)
            q.end()
        self.show()
        self.update()

    def paintEvent(self, _: Any) -> None:
        v, pg = self.view, self.view.page
        if not self.pm or not pg:
            return
        q = QPainter(self)
        q.drawPixmap(0, 0, self.pm)
        k = self.width() / pg.w
        a = (QPointF(0, 0) - v.off) / v.scale * k
        b = (QPointF(v.width(), v.height()) - v.off) / v.scale * k
        q.fillRect(self.rect(), QColor(0, 0, 0, 26))
        q.setBrush(QColor(232, 115, 26, 36))
        q.setPen(QPen(QColor("#e8731a"), 1.6))
        q.drawRect(QRectF(a, b).intersected(QRectF(self.rect()).adjusted(1, 1, -1, -1)))
        q.setBrush(Qt.BrushStyle.NoBrush)
        q.setPen(QPen(QColor(C.LINE2), 1))
        q.drawRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5))

    def mousePressEvent(self, ev: Any) -> None:
        v, pg = self.view, self.view.page
        if pg and pg.scheme:
            p = ev.position() * (pg.w / self.width())
            hits = [m for m in pg.scheme.mods if v._r(m.rect).adjusted(-4, -4, 4, 4).contains(p)]
            v.focus_mod(min(hits, key=lambda m: v._r(m.rect).width() * v._r(m.rect).height()).key if hits else None)
        ev.accept()

    def mouseReleaseEvent(self, ev: Any) -> None:
        ev.accept()

    def mouseDoubleClickEvent(self, ev: Any) -> None:
        ev.accept()
