"""Панели с рисунками на страницах исходных данных: сеть дома, насосы ночью, резервуар, диафрагмы.

Число само по себе не убеждает: рисунок показывает, откуда оно взялось и что изменится, если поправить поле рядом.
"""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import QButtonGroup, QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from vkcore import house
from vkcore import pumps as P
from vkcore.schema import GROUPS, Group
from vkcore.select import pump_curve
from vkcore.units import LS, M3H, M_PER_MPA, fmt, ranges

from .state import State
from .style import BLACK, WHITE, C, mix
from .widgets import Combo, Form, Table, button, label, plural, set_st

LEFT, RIGHT, MID = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, Qt.AlignmentFlag.AlignCenter
NIGHT = ("ps.q_low", "ps.starts", "ps.night_drop", "ps.tank_v")
TANK = ("ps.res_fill", "ps.res_hours", "ps.res_top", "ps.res_n", "ps.res_level", "ps.res_w", "ps.tank_level")
DISK = ("fire.disk_n", "fire.n_floor")


def pipe(code: str) -> QColor:
    """Цвет системы на фоне карточки, а не листа."""
    return QColor((BLACK if C.dark else WHITE)[code])


def part(key: str, title: str, names: tuple[str, ...]) -> Group:
    """Часть группы полей под своим заголовком."""
    g = next(g for g in GROUPS if g.key == key)
    return Group(key, title, [f for f in g.fields if f.key in names])


def rest(key: str, names: tuple[str, ...]) -> Group:
    g = next(g for g in GROUPS if g.key == key)
    return Group(key, g.title, [f for f in g.fields if f.key not in names])


class Pic(QWidget):
    """Рисунок: шрифт программы, сглаживание, подписи в прямоугольнике."""

    def __init__(self, h: int):
        super().__init__()
        self.setMinimumHeight(h)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(h)

    def paintEvent(self, _: Any) -> None:
        q = QPainter(self)
        q.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.draw(q, float(self.width()), float(self.height()))

    def draw(self, q: QPainter, w: float, h: float) -> None:
        raise NotImplementedError

    def font_(self, q: QPainter, size: int = 12, bold: bool = False) -> None:
        f = QFont(self.font())
        f.setPixelSize(size + max(C.fs - 13, 0))
        f.setBold(bold)
        q.setFont(f)

    def say(self, q: QPainter, r: QRectF, t: str, color: str = "", al: Any = LEFT, size: int = 12, bold: bool = False) -> None:
        self.font_(q, size, bold)
        q.setPen(QColor(color or C.INK))
        q.drawText(r, int(al), t)

    def tag(self, q: QPainter, x: float, y: float, t: str, al: Any = MID) -> None:
        """Подпись на подложке: читается поверх линий."""
        self.font_(q, 11, True)
        w = q.fontMetrics().horizontalAdvance(t) + 6
        r = QRectF(x - (w / 2 if al == MID else w if al == RIGHT else 0), y - 8, w, 16)
        q.setPen(Qt.PenStyle.NoPen)
        q.setBrush(QColor(C.SF))
        q.drawRoundedRect(r, 3, 3)
        q.setPen(QColor(C.INK))
        q.drawText(r, int(MID), t)


class Segs(QWidget):
    """Кнопки-переключатели в ряд; один всегда выбран."""

    def __init__(self, fn: Callable[[Any], None]):
        super().__init__()
        self.row = QHBoxLayout(self)
        self.row.setContentsMargins(1, 0, 0, 0)
        self.row.setSpacing(0)
        self.group = QButtonGroup(self)
        self.fn, self.items, self.value = fn, [], None

    def fill(self, items: list[tuple[Any, str]]) -> None:
        if items != self.items:
            self.items = items
            for b in self.group.buttons():
                self.group.removeButton(b)
                b.hide()
                b.deleteLater()
            for k, t in items:
                b = QPushButton(t)
                b.setObjectName("seg")
                b.setCheckable(True)
                b.clicked.connect(lambda _=False, k=k: self.pick(k))
                self.group.addButton(b)
                self.row.addWidget(b)
        keys = [k for k, _ in items]
        if self.value not in keys:
            self.value = keys[0] if keys else None
        for b, k in zip(self.group.buttons(), keys, strict=True):
            b.setChecked(k == self.value)
        self.setVisible(len(items) > 1)

    def pick(self, k: Any) -> None:
        self.value = k
        self.fn(k)


class Figures(QWidget):
    """Крупные числа в ряд, под каждым — что это."""

    def __init__(self) -> None:
        super().__init__()
        self.g = QGridLayout(self)
        self.g.setContentsMargins(0, 0, 0, 0)
        self.g.setVerticalSpacing(0)
        self.cells: list[tuple[QLabel, QLabel]] = []

    def fill(self, items: list[tuple[str, str]]) -> None:
        while len(self.cells) < len(items):
            a, b = label("", "big"), label("", "sub", True)
            n = len(self.cells)
            self.g.addWidget(a, 0, n)
            self.g.addWidget(b, 1, n, Qt.AlignmentFlag.AlignTop)
            self.g.setColumnStretch(n, 1)
            self.cells.append((a, b))
        for i, (a, b) in enumerate(self.cells):
            on = i < len(items)
            a.setVisible(on)
            b.setVisible(on)
            if on:
                a.setText(items[i][0])
                b.setText(items[i][1])


class Note(QLabel):
    """Вывод одной строкой: в порядке, внимание или нельзя."""

    def __init__(self) -> None:
        super().__init__("")
        self.setObjectName("note")
        self.setWordWrap(True)

    def say(self, st: str, text: str) -> None:
        self.setText(text)
        self.setVisible(bool(text))
        set_st(self, st)


def card(title: str = "") -> tuple[QFrame, QVBoxLayout]:
    f = QFrame()
    f.setObjectName("card")
    v = QVBoxLayout(f)
    v.setContentsMargins(16, 12, 16, 14)
    v.setSpacing(9)
    if title:
        v.addWidget(label(title, "h2"))
    return f, v


class Full(Table):
    """Таблица во всю высоту: прокручивается страница, а не таблица в ней."""

    def __init__(self, head: list[str], widths: list[int], stretch: int = -1):
        super().__init__(head, widths, stretch)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

    def fit(self) -> None:
        self.resizeRowsToContents()
        self.setFixedHeight(self.horizontalHeader().sizeHint().height() + sum(self.rowHeight(i) for i in range(self.rowCount())) + 4)

    def resizeEvent(self, e: Any) -> None:
        super().resizeEvent(e)
        if e.size().width() != e.oldSize().width():          # от ширины зависит, во сколько строк лягут названия
            self.fit()


# ------------------------------------------------------------------------------ сеть дома
class HouseView(Pic):
    """Разрез дома: стояки зоны, выделен путь до диктующего прибора, у каждого куска — DN."""

    def __init__(self) -> None:
        super().__init__(330)
        self.net: house.Net | None = None
        self.top, self.scheme, self.mid = 1, "risers", False

    def show_net(self, net: house.Net | None, d: dict[str, Any]) -> None:
        self.net = net
        self.top = max(int(d["bld"]["floors"] or 1), *(house.floors(z, d["bld"]["floor_h"])[1] for z in d["zones"]), net.f2 if net else 1)
        self.scheme, self.mid = d["net"]["scheme"], d["net"]["place"] == "mid"
        self.setFixedHeight(int(min(max(self.top * 15 + 74, 210), 470)))
        self.update()

    def draw(self, q: QPainter, w: float, h: float) -> None:
        net = self.net
        if net is None:
            return
        x0, x1, y0 = 52.0, w - 16, 12.0
        fh = (h - y0 - 50) / self.top
        base = y0 + self.top * fh
        ym = base + 24                                       # труба в подвале

        def fy(f: float) -> float:
            """Середина этажа."""
            return y0 + (self.top - f) * fh + fh / 2
        q.fillRect(QRectF(x0, y0, x1 - x0, self.top * fh), QColor(C.BG))
        tint = pipe("V1")
        tint.setAlpha(38)
        q.fillRect(QRectF(x0, fy(net.f2) - fh / 2, x1 - x0, (net.f2 - net.f1 + 1) * fh), tint)
        q.setPen(QPen(QColor(C.GRID), 1))
        step = 1 if fh >= 13 else 2 if fh >= 7 else 5
        for f in range(1, self.top + 1):
            y = fy(f) - fh / 2
            q.setPen(QPen(QColor(C.GRID), 1))
            q.drawLine(QPointF(x0, y), QPointF(x1, y))
            if f % step == 0 or f in (self.top, 1):
                self.say(q, QRectF(0, fy(f) - 8, x0 - 8, 16), str(f), C.MUT, RIGHT, 11)
        q.setPen(QPen(QColor(C.LINE2), 1))
        q.setBrush(QColor(C.GRID))
        q.drawRect(QRectF(x0, base, x1 - x0, 42))
        self.say(q, QRectF(0, ym - 8, x0 - 8, 16), "подвал", C.MUT, RIGHT, 11)
        q.setBrush(Qt.BrushStyle.NoBrush)
        q.setPen(QPen(QColor(C.LINE2), 1))
        q.drawRect(QRectF(x0, y0, x1 - x0, self.top * fh + 42))
        col = pipe({"В1": "V1", "Т3": "T3"}.get(net.sysm, "V2"))
        risers, floors = max(net.risers, 1), self.scheme == "floors"
        gap = (x1 - x0 - 60) / risers
        xs = [x0 + 30 + gap * (i + 0.5) for i in range(risers)] if not floors else [(x0 + x1) / 2]
        half = risers // 2 if self.mid and risers > 1 and not floors else 0          # слева от насосной — короткая сторона
        xp = (xs[half - 1] + xs[half]) / 2 if half else x0 + 14
        far = xs[-1]
        q.setPen(QPen(col, 1.4))
        fire = net.sysm.startswith("В2")
        if not fire:
            q.drawLine(QPointF(min(xp, xs[0]), ym), QPointF(far, ym))
            if risers <= 40:
                for x in xs[:-1] if not floors else []:
                    q.drawLine(QPointF(x, ym), QPointF(x, fy(net.f2)))
                    for f in range(net.f1, net.f2 + 1):
                        q.drawLine(QPointF(x, fy(f)), QPointF(x + min(gap * 0.3, 10), fy(f)))
            for f in range(net.f1, net.f2 + 1):
                q.drawLine(QPointF(far, fy(f)), QPointF(x1 - 24 if floors else far + min(gap * 0.3, 10), fy(f)))
        end = QPointF(x1 - 24 if floors and not fire else far + min(max(gap * 0.36, 8), 20), fy(net.f2))
        q.setPen(QPen(QColor(C.ACC), 4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        q.drawPolyline(QPolygonF([QPointF(xp, ym), QPointF(far, ym), QPointF(far, fy(net.f2)), end]))
        q.setPen(QPen(QColor(C.SF), 2))
        q.setBrush(QColor(C.ACC))
        q.drawEllipse(end, 6, 6)
        self.dns(q, net, xp, xs[half:], ym, fy, end)
        box = QRectF(xp - 11, ym - 10, 22, 20)
        q.setPen(Qt.PenStyle.NoPen)
        q.setBrush(QColor(C.INK))
        q.drawRoundedRect(box, 3, 3)
        self.say(q, box, "Н", C.SF, MID, 12, True)

    def dns(self, q: QPainter, net: house.Net, xp: float, xs: list[float], ym: float, fy: Callable[[float], float], end: QPointF) -> None:
        """DN вдоль пути; одинаковые подряд подписаны один раз."""
        main = [s for s in net.segs if s.part == "main"]
        spots = [xp + 12, *xs]
        was, free = None, -1e9
        for i, s in enumerate(main):
            a, b = spots[min(i, len(spots) - 2)], spots[min(i + 1, len(spots) - 1)] if len(main) > 1 else xs[-1]
            x = max((a + b) / 2, xp + 34)
            if s.pipe and s.pipe.dn != was and x - free > 40:
                self.tag(q, x, ym + 11, f"DN {s.pipe.dn:g}")
                was, free = s.pipe.dn, x
        last = 1e9
        for s in (s for s in net.segs if s.part == "riser" and s.pipe):
            y = ym - 18 if not s.a and s.b == net.f1 and net.f1 == 1 else (ym + fy(s.b)) / 2 if not s.a else (fy(s.a) + fy(s.b)) / 2
            if last - y > 15 and s.pipe:
                self.tag(q, xs[-1] - 8, y, f"DN {s.pipe.dn:g}", RIGHT)
                last = y


HEAD = ["Участок", "Кв.", "л/с", "DN", "м/с", "м", "Потери, м"]


class HousePanel(QWidget):
    """Потери до диктующего прибора по схеме дома: поля, разрез, итог, участки с диаметрами."""

    def __init__(self, st: State):
        super().__init__()
        self.st = st
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(12)
        v.addWidget(Form(st, next(g for g in GROUPS if g.key == "net")))
        f, b = card("Путь до самого дальнего прибора")
        self.card = f
        row = QHBoxLayout()
        self.zones, self.systems = Segs(lambda _: self.fresh()), Segs(lambda _: self.fresh())
        row.addWidget(self.zones)
        row.addStretch(1)
        row.addWidget(self.systems)
        b.addLayout(row)
        self.view = HouseView()
        b.addWidget(self.view)
        self.fig = Figures()
        b.addWidget(self.fig)
        row = QHBoxLayout()
        self.b_use = button("Взять в расчёт", self.use, "pri")
        self.about = label("", "sub", True)
        row.addWidget(self.b_use)
        row.addWidget(self.about, 1)
        b.addLayout(row)
        self.t = Full(HEAD, [130, 46, 53, 70, 53, 53, 78], 0)
        b.addWidget(self.t)
        self.foot = label("Расход участка — по числу квартир, которые он питает (СП 30.13330.2020, прил. Б). Диаметр — наименьший по скорости; свой выберите в столбце DN.", "sub", True)
        b.addWidget(self.foot)
        v.addWidget(f)
        self.shown: Any = None

    @property
    def key(self) -> tuple[int, str]:
        nets = self.st.result.x.get("house", {})
        i, s = self.zones.value or 0, self.systems.value or "В1"
        return next(((a, b) for a, b in nets if a == i and b.startswith(s)), next(((a, b) for a, b in nets if b.startswith(s)), next(iter(nets), (0, "В1"))))

    def fresh(self) -> None:
        r = self.st.result
        nets = r.x.get("house", {})
        self.card.setVisible(bool(nets) and r.data is not None)
        if not nets or r.data is None:
            return
        d = r.data
        self.zones.fill([(i, f"Зона {z['n']}, эт. " + "–".join(str(a) for a in dict.fromkeys(house.floors(z, d["bld"]["floor_h"])))) for i, z in enumerate(d["zones"])])
        have = {b.split(".")[0] for _, b in nets}
        self.systems.fill([(k, t) for k, t in (("В1", "Холодная"), ("Т3", "Горячая"), ("В2", "Пожарная")) if k in have])
        net = nets[self.key]
        self.view.show_net(net, d)
        self.figures(net, d)
        self.table(net)

    def figures(self, net: house.Net, d: dict[str, Any]) -> None:
        r, own = self.st.result, self.st.project.data
        fire = net.sysm.startswith("В2")
        on = bool(own["net"]["on"] and (own["net"]["fire"] or not fire))
        z = own["zones"][net.zone]
        zr = next((a for a in r.zones if a.idx == net.zone), None)
        num = (z["h_pk_net"] if "." in net.sysm else own["fire"]["h_net"]) if fire else z["h_c" if net.sysm == "В1" else "h_h"]
        out = [(f"{fmt(net.total, 1)} м", "потери по расчёту"), (f"{fmt(num, 1)} м" if num is not None else "—", "было числом" if on else "сейчас числом")]
        manual = [s for s in z["segments"] if s["sys"] == ("c" if net.sysm == "В1" else "h")] if not fire else []
        if zr and zr.group and not fire and not manual:
            c = house.compare(zr, z, r.x["house"])
            a, b = zr.group.h + c["h_num"], zr.group.h + c["h_net"]
            out.append((f"{fmt(b, 1)} м" if num is None else f"{fmt(a, 1)} → {fmt(b, 1)} м", f"напор насосов зоны, ведёт {zr.lead}"))
        self.fig.fill(out)
        self.b_use.setText("Вернуть число" if on else "Взять в расчёт")
        self.b_use.setObjectName("" if on else "pri")
        self.b_use.style().unpolish(self.b_use)
        self.b_use.style().polish(self.b_use)
        self.b_use.setEnabled(not manual)
        self.about.setText("Для этой сети заданы свои участки (кнопка «Участки…» в таблице зон): расчёт идёт по ним." if manual else
                           "Расчёт идёт по схеме дома." if on else "Включит и расчёт остальных зон." if fire else "В1 и Т3 всех зон подставятся вместе.")

    def use(self) -> None:
        p = self.st.project
        fire = self.key[1].startswith("В2")
        on = bool(p.data["net"]["on"] and (p.data["net"]["fire"] or not fire))
        if fire:
            p.set("net.fire", not on)
        if not on or not fire:
            p.set("net.on", not on)
        self.st.touch()
        self.st.flush()

    def table(self, net: house.Net) -> None:
        t = self.t
        size = tuple((s.name, tuple(s.keys), tuple(s.dns)) for s in net.segs)
        rows = [[s.name, fmt(s.units, 1 if s.units % 1 else 0) if s.units else "", fmt(s.q / LS, 2), "", fmt(s.v, 2) if s.pipe else "", fmt(s.length, 1) if s.pipe else "", fmt(s.h, 2)] for s in net.segs]
        rows.append([f"До {'диктующего крана' if net.sysm.startswith('В2') else 'диктующего прибора'}, эт. {net.f2}", "", "", "", "", "", fmt(net.total, 2)])
        t.fill(rows, keep=False)
        for i in range(len(rows)):
            for j in range(1, 7):
                t.item(i, j).setTextAlignment(int(RIGHT))
        for j in range(7):
            it = t.item(len(rows) - 1, j)
            f = QFont(it.font())
            f.setBold(True)
            it.setFont(f)
            it.setBackground(QColor(C.ACC_BG))
        if (net.zone, net.sysm, size) != self.shown:
            for i in range(t.rowCount()):
                t.removeCellWidget(i, 3)
            for i, s in enumerate(net.segs):
                if s.keys:
                    c = Combo()
                    c.setMinimumContentsLength(3)
                    c.setAccessibleName(f"DN: {s.name}")
                    c.activated.connect(lambda _, c=c, s=s, z=net.zone: self.put(z, s.keys, c.currentData()))
                    t.setCellWidget(i, 3, c)
            self.shown = net.zone, net.sysm, size
        for i, s in enumerate(net.segs):
            c = t.cellWidget(i, 3)
            if not isinstance(c, Combo) or not s.pipe:
                continue
            c.clear()
            c.addItem("подобрать" if s.manual else f"{s.pipe.dn:g}", None)
            for dn in s.dns:
                c.addItem(f"{dn:g}", dn)
            c.setCurrentIndex(max(c.findData(s.pipe.dn), 0) if s.manual else 0)
            c.setToolTip("Задан вручную. «Подобрать» — вернуть выбор программе" if s.manual else "Подобран по скорости")
            set_st(c, "допущение" if s.manual else "")
        t.fit()

    def put(self, zone: int, keys: list[str], dn: float | None) -> None:
        own = self.st.project.data["zones"][zone].setdefault("net_dn", {})
        for k in keys:
            if dn is None:
                own.pop(k, None)
            else:
                own[k] = dn
        self.st.touch()
        self.st.flush()


# ------------------------------------------------------------------------------ насосы ночью
class NightChart(Pic):
    """Один насос: кривые днём и ночью, где ему нельзя и где он окажется."""

    def __init__(self) -> None:
        super().__init__(270)
        self.d: dict[str, Any] = {}

    def show_zone(self, zr: Any) -> None:
        g, n, rec = zr.group, zr.night, zr.pos.chosen.rec if zr.pos and zr.pos.chosen else {}
        cv = pump_curve(rec) if rec else None
        self.d = {}
        if cv:
            self.d = {"cv": cv, "r": n.ratio, "h0": P.shutoff(cv), "low": n.q_low, "night": n.q, "day": g.q / g.n_work, "h": g.h, "n": g.n_work, "cat": min((a for a, _ in cv if a > 0), default=0.0)}
        self.update()

    def draw(self, q: QPainter, w: float, h: float) -> None:
        d = self.d
        if not d:
            self.say(q, QRectF(0, 0, w, h), "Кривой насоса в базе нет: график не построить.", C.MUT, MID)
            return
        cv, h0, qx = d["cv"], d["h0"], max(d["cv"][-1][0], d["day"]) * 1.05
        hx = h0 * 1.12
        x0, x1, y0, y1 = 38.0, w - 10, 10.0, h - 38

        def X(a: float) -> float:
            return x0 + a / qx * (x1 - x0)

        def Y(a: float) -> float:
            return y1 - a / hx * (y1 - y0)

        def curve(r: float, color: QColor | str, width: float) -> None:
            path = QPainterPath(QPointF(X(0), Y(h0 * r * r)))
            for i in range(1, 61):
                a = cv[-1][0] * i / 60
                v = P.at(cv, a) if a >= d["cat"] else h0 - (h0 - cv[0 if cv[0][0] > 0 else 1][1]) * (a / d["cat"]) ** 2
                if v is not None:
                    path.lineTo(X(a * r), Y(v * r * r))
            q.setBrush(Qt.BrushStyle.NoBrush)
            q.setPen(QPen(QColor(color), width))
            q.drawPath(path)
        bad, good = QColor(C.ERR), QColor(C.OK)
        bad.setAlpha(42)
        good.setAlpha(26)
        q.fillRect(QRectF(X(d["cat"]), y0, X(cv[-1][0]) - X(d["cat"]), y1 - y0), good)
        q.fillRect(QRectF(x0, y0, max(X(d["low"]) - x0, 2), y1 - y0), bad)
        q.setPen(QPen(QColor(C.GRID), 1))
        for v in ticks(hx):
            q.setPen(QPen(QColor(C.GRID), 1))
            q.drawLine(QPointF(x0, Y(v)), QPointF(x1, Y(v)))
            self.say(q, QRectF(0, Y(v) - 8, x0 - 6, 16), fmt(v, 0), C.MUT, RIGHT, 11)
        for v in ticks(qx / M3H):
            self.say(q, QRectF(X(v * M3H) - 24, y1 + 3, 48, 15), fmt(v, 0 if v >= 1 or not v else 1), C.MUT, MID, 11)
        self.say(q, QRectF(x0, h - 18, x1 - x0, 16), "расход одного насоса, м³/ч", C.MUT, RIGHT, 11)
        self.say(q, QRectF(x0 + 5, y0, 90, 16), "напор, м", C.MUT, LEFT, 11)
        curve(1.0, C.LINE2, 2)
        curve(d["r"], pipe("V1"), 2.6)
        q.setPen(QPen(QColor(C.MUT), 1, Qt.PenStyle.DashLine))
        q.drawLine(QPointF(x0, Y(d["h"])), QPointF(x1, Y(d["h"])))
        half = cv[-1][0] * 0.62
        self.say(q, QRectF(X(half), Y(P.at(cv, half) or h0) - 22, x1 - X(half), 16), "полные обороты", C.MUT, LEFT, 11)
        self.say(q, QRectF(x0, Y((P.at(cv, cv[-1][0]) or 0) * d["r"] ** 2) - 2, X(cv[-1][0] * d["r"]) - x0 - 26, 16), f"ночью, {fmt(d['r'] * 100, 0)} % оборотов", pipe("V1").name(), RIGHT, 11)
        ok = d["night"] >= d["low"]
        for a, color in ((d["day"], C.OK), (d["night"], C.OK if ok else C.ERR)):
            q.setPen(QPen(QColor(C.SF), 1.5))
            q.setBrush(QColor(color))
            q.drawEllipse(QPointF(X(a), Y(d["h"])), 6.5, 6.5)
        self.say(q, QRectF(X(d["day"]) - 150, Y(d["h"]) - 25, 300, 16), f"день, {'каждый из ' + str(d['n']) if d['n'] > 1 else 'один насос'}: {fmt(d['day'] / M3H, 1)}", C.INK, MID, 11, True)
        self.say(q, QRectF(X(d["night"]) + 11, Y(d["h"]) + 5, 160, 16), f"ночь: {fmt(d['night'] / M3H, 2)}", C.OK if ok else C.ERR, LEFT, 11, True)


def ticks(top: float) -> list[float]:
    """Круглые деления от нуля, не больше семи."""
    s = next(k * 10.0 ** e for e in range(-3, 6) for k in (1, 2, 5) if top / (k * 10.0 ** e) <= 7)
    return [i * s for i in range(int(top / s) + 1)]


class Hour(Pic):
    """Один час ночи: давление на выходе и включения насоса."""

    def __init__(self) -> None:
        super().__init__(128)
        self.d: tuple[float, float, float, float] | None = None

    def show_night(self, n: Any, v: float) -> None:
        stop, run = n.cycle(v)
        self.d = (stop, run, n.on, n.out) if stop > 0 else None
        self.update()

    def draw(self, q: QPainter, w: float, h: float) -> None:
        if not self.d:
            return
        stop, run, on, out = self.d
        x0, x1, y0, y1 = 44.0, w - 10, 24.0, 76.0

        def X(t: float) -> float:
            return x0 + t / 60 * (x1 - x0)
        self.say(q, QRectF(x0, 0, x1 - x0, 16), "давление на выходе, МПа", C.MUT, LEFT, 11)
        for y, v in ((y0, out), (y1, on)):
            q.setPen(QPen(QColor(C.LINE2), 1, Qt.PenStyle.DashLine))
            q.drawLine(QPointF(x0, y), QPointF(x1, y))
            self.say(q, QRectF(0, y - 8, x0 - 6, 16), fmt(v / M_PER_MPA), C.MUT, RIGHT, 11)
        pts, t = [QPointF(X(0), y0)], 0.0
        q.setPen(Qt.PenStyle.NoPen)
        q.setBrush(QColor(C.ACC))
        while t < 60:
            a = t + stop
            pts.append(QPointF(X(min(a, 60)), y1 if a <= 60 else y0 + (60 - t) / stop * (y1 - y0)))
            if a > 60:
                break
            t = a + max(run, 0.02)
            q.drawRect(QRectF(X(a), y1 + 9, max(X(min(t, 60)) - X(a), 3), 9))
            pts.append(QPointF(X(min(t, 60)), y0))
        self.say(q, QRectF(0, y1 + 5, x0 - 6, 16), "насос", C.MUT, RIGHT, 11)
        q.setBrush(Qt.BrushStyle.NoBrush)
        q.setPen(QPen(pipe("V1"), 2.2))
        q.drawPolyline(QPolygonF(pts))
        for m in (0, 15, 30, 45, 60):
            self.say(q, QRectF(min(max(X(m) - 30, x0 - 14), x1 - 60), h - 24, 60, 16), f"{m} мин", C.MUT, LEFT if not m else RIGHT if m == 60 else MID, 11)


class NightPanel(QWidget):
    """Хватает ли насосу ночного расхода и чем это закрыть."""

    def __init__(self, st: State):
        super().__init__()
        self.st = st
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(12)
        f, b = card("Насосы ночью")
        self.card = f
        self.zones = Segs(lambda _: self.fresh())
        b.addWidget(self.zones, alignment=LEFT)
        self.note = Note()
        b.addWidget(self.note)
        self.chart = NightChart()
        b.addWidget(self.chart)
        self.b_way: dict[str, QPushButton] = {}
        self.l_way: dict[str, QLabel] = {}
        self.ways = QWidget()
        w = QVBoxLayout(self.ways)
        w.setContentsMargins(0, 0, 0, 0)
        w.setSpacing(3)
        for k, t in (("tank", "Режим сна и бак"), ("small", "Малый ночной насос"), ("none", "Оставить как есть")):
            x = QPushButton(t)
            x.setObjectName("way")
            x.setCheckable(True)
            x.clicked.connect(lambda _=False, k=k: self.pick(k))
            self.b_way[k], self.l_way[k] = x, label("", "sub", True)
            w.addWidget(x)
            w.addWidget(self.l_way[k])
        b.addWidget(self.ways)
        self.h_hour, self.hour = label("", "h2"), Hour()
        self.l_hour = label("", "sub", True)
        for x in (self.h_hour, self.hour, self.l_hour):
            b.addWidget(x)
        v.addWidget(f)
        self.form = Form(st, part("ps", "Данные для ночного режима", NIGHT))
        v.addWidget(self.form)

    def pick(self, k: str) -> None:
        self.st.project.set("ps.night", k)
        self.st.touch()
        self.st.flush()

    def fresh(self) -> None:
        zs = [z for z in self.st.result.zones if z.night and z.group]
        self.card.setVisible(bool(zs))
        self.form.setVisible(bool(zs))
        if not zs:
            return
        self.zones.fill([(z.idx, f"Зона {z.n}") for z in zs])
        zr = next(z for z in zs if z.idx == self.zones.value)
        n, g = zr.night, zr.group
        self.chart.show_zone(zr)
        lim = f"{fmt(n.q_low / M3H)} м³/ч" + ("" if n.known else " — допущение, в базе минимума нет")
        self.note.say("bad" if n.bad and n.way == "none" else "warn" if n.bad else "ok", f"Ночью нужно {fmt(n.q / M3H)} м³/ч, а насосу нельзя меньше {lim}: вода в корпусе греется." if n.bad else f"Ночью {fmt(n.q / M3H)} м³/ч, насосу можно от {lim}. Бак для ночи не нужен.")
        self.ways.setVisible(n.bad)
        sleep = n.bad and n.way == "tank" and bool(g.tank_v)
        for w in (self.h_hour, self.hour, self.l_hour):
            w.setVisible(bool(sleep))
        if not n.bad:
            return
        for k, b in self.b_way.items():
            b.setChecked(k == n.way)
        self.l_way["tank"].setText(f"Расчётный объём бака {fmt(n.v * 1000, 0)} л. Насос включается при {fmt(n.on / M_PER_MPA)} МПа, отключается при {fmt(n.out / M_PER_MPA)} МПа." if n.way == "tank" else "Насос наполняет бак и стоит, пока вода не израсходуется. Лишних агрегатов нет.")
        self.l_way["small"].setText(f"{zr.small.title}: {fmt(zr.small.q / M3H, 1)} м³/ч, {fmt(zr.small.h, 1)} м. Попадёт в схему и спецификацию." if zr.small else "Отдельный насос на ночной расход. Большой бак не нужен, но в установке ещё один агрегат.")
        self.l_way["none"].setText("Только с письменным подтверждением изготовителя; замечание останется в журнале и отчёте.")
        if sleep:
            stop, run = n.cycle(g.tank_v)
            self.h_hour.setText(f"Час ночью с баком {fmt(g.tank_v * 1000, 0)} л")
            self.hour.show_night(n, g.tank_v)
            self.l_hour.setText(f"Насос стоит {span(stop)}, качает {span(run)}. " + (f"Верхним этажам напора хватит: ночью потерь в сети почти нет, это запас {fmt(n.spare, 1)} м." if n.drop <= n.spare + 1e-6 else f"Верхним этажам может не хватить: давление падает на {fmt(n.drop, 1)} м, а запас {fmt(n.spare, 1)} м."))


def span(m: float) -> str:
    return f"{fmt(m * 60, 0)} с" if m < 1 else f"{fmt(m, 1)} мин" if m < 90 else f"{fmt(m / 60, 1)} ч"


# ------------------------------------------------------------------------------ резервуар
class TankPic(Pic):
    def __init__(self) -> None:
        super().__init__(236)
        self.t: Any = None

    def draw(self, q: QPainter, w: float, h: float) -> None:
        t = self.t
        if t is None:
            return
        x0, x1, y0, y1 = 74.0, w - 128, 20.0, h - 32

        def Y(z: float) -> float:
            return y1 - z / t.height * (y1 - y0)
        hf = t.level * t.fire / t.v if t.v else 0.0
        wet, red = pipe("V1"), QColor(C.ERR)
        wet.setAlpha(48)
        red.setAlpha(36)
        q.fillRect(QRectF(x0, Y(t.level), x1 - x0, Y(hf) - Y(t.level)), wet)
        q.fillRect(QRectF(x0, Y(hf), x1 - x0, y1 - Y(hf)), red)
        for z, s in ((t.level, "верхний"), (hf, "пожарный"), (0.0, "дно")):
            if z or s == "дно":
                q.setPen(QPen(QColor(C.MUT), 1, Qt.PenStyle.DashLine))
                q.drawLine(QPointF(x0, Y(z)), QPointF(x1 + 12, Y(z)))
                self.say(q, QRectF(x1 + 16, Y(z) - 8, 112, 16), f"{s} {fmt(z)} м", C.INK, LEFT, 12)
        q.setPen(QPen(QColor(C.INK), 3))
        q.setBrush(Qt.BrushStyle.NoBrush)
        q.drawPolyline(QPolygonF([QPointF(x0, y0), QPointF(x0, y1), QPointF(x1, y1), QPointF(x1, y0)]))
        q.setPen(QPen(pipe("V0"), 5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap, Qt.PenJoinStyle.MiterJoin))
        q.drawPolyline(QPolygonF([QPointF(4, y0 - 8), QPointF(x0 + 30, y0 - 8), QPointF(x0 + 30, y0 + 8)]))          # излив выше верха воды: разрыв струи
        q.drawLine(QPointF(x1 + 2, y1 - 14), QPointF(w - 4, y1 - 14))
        self.say(q, QRectF(4, y0 - 2, 66, 16), "из сети", C.MUT, LEFT, 11)
        self.say(q, QRectF(x1 + 16, y1 - 36, w - x1 - 20, 16), "к насосам", C.MUT, RIGHT, 11)
        for a, b, s, v in ((hf, t.level, "регулирующий", (t.v - t.fire) / t.n), (0.0, hf, "пожарный запас, для В1 недоступен", t.fire / t.n)):
            if v and Y(a) - Y(b) > 16:
                mid = (Y(a) + Y(b)) / 2
                two = Y(a) - Y(b) > 36
                self.say(q, QRectF(x0, mid - (17 if two else 8), x1 - x0, 16), s if two else f"{s}: {fmt(v, 1)} м³", C.INK, MID, 12, True)
                if two:
                    self.say(q, QRectF(x0, mid + 1, x1 - x0, 16), f"{fmt(v, 1)} м³", C.INK, MID, 12)
        self.say(q, QRectF(x0, y1 + 8, x1 - x0, 18), f"{'один из ' + str(t.n) if t.n > 1 else 'в плане'}: {fmt(t.length, 1)} × {fmt(t.width, 1)} м", C.MUT, MID, 12)


class TankPanel(QWidget):
    """Объём и размеры резервуара с разрывом струи."""

    def __init__(self, st: State):
        super().__init__()
        self.st = st
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(12)
        f, b = card("Резервуар перед насосами")
        self.fig, self.text, self.note, self.pic = Figures(), label("", "sub", True), Note(), TankPic()
        for w in (self.fig, self.text, self.note, self.pic):
            b.addWidget(w)
        v.addWidget(f)
        v.addWidget(Form(st, part("ps", "Данные для резервуара", TANK)))

    def fresh(self) -> None:
        r = self.st.result
        t = r.x.get("tank") if r.x.get("reservoir") else None
        self.setVisible(t is not None)
        if t is None:
            return
        self.fig.fill([(f"{fmt(t.v, 1)} м³", "всего"), (f"{t.n} × {fmt(t.one, 1)} м³", plural(t.n, "резервуар", "резервуара", "резервуаров")), (f"{fmt(t.length, 1)} × {fmt(t.width, 1)} × {fmt(t.height, 1)} м", "размер одного внутри")])
        self.text.setText("\n".join([f"Регулирующий: φ = {fmt(t.phi, 3)}; {fmt(t.w, 1)} м³" if t.phi else f"Регулирующий: {fmt(t.w, 1)} м³", f"Пожарный запас: {fmt(t.fire, 1)} м³" if t.fire else "Пожарный запас не нужен", f"Сеть даёт {fmt(t.fill / M3H)} м³/ч, дом в среднем берёт {fmt(t.q_t / M3H)} м³/ч"]))
        old = t.hours > self.st.norms.data["water_age"]["value"]
        self.note.say("bad" if not t.enough else "warn" if old else "ok", "Сеть не успевает наполнять резервуар: он опустеет, какой бы ни был объём. Нужен больший расход по ТУ." if not t.enough else
                      f"Вода обновляется за {fmt(t.hours, 0)} ч" + (": это долго, вода застоится. Уменьшите объём." if old else ", застоя нет."))
        self.pic.t = t
        self.pic.update()


# ------------------------------------------------------------------------------ диафрагмы
class DiskBars(Pic):
    """Давление у крана по этажам: что останется и что погасит диафрагма."""

    def __init__(self) -> None:
        super().__init__(100)
        self.rows: list[dict[str, Any]] = []
        self.lim = 45.0

    def show_rows(self, rows: list[dict[str, Any]], lim: float) -> None:
        self.rows, self.lim = sorted(rows, key=lambda a: (-a["floor"], a["code"])), lim
        self.setFixedHeight(len(rows) * 20 + 6)
        self.update()

    def draw(self, q: QPainter, w: float, h: float) -> None:
        if not self.rows:
            return
        x0, x1 = 34.0, max(w - 176, 120.0)
        top = max(max(a["h"] for a in self.rows), self.lim) * 1.06
        was = None
        for i, a in enumerate(self.rows):
            y = 3 + i * 20
            hole = a.get("hole")
            if i and hole != was and (hole or was):
                q.setPen(QPen(QColor(C.LINE), 1, Qt.PenStyle.DashLine))
                q.drawLine(QPointF(0, y - 2), QPointF(w, y - 2))
            was = hole
            self.say(q, QRectF(0, y, x0 - 8, 16), str(a["floor"]), C.INK, RIGHT, 12)
            q.fillRect(QRectF(x0, y + 1, x1 - x0, 13), QColor(C.GRID))
            k = (x1 - x0) / top
            q.fillRect(QRectF(x0, y + 1, (a["after"] if hole else a["h"]) * k, 13), pipe("V1"))
            if hole:
                q.fillRect(QRectF(x0 + a["after"] * k, y + 1, (a["h"] - a["after"]) * k, 13), QColor(mix(C.ERR, C.SF, 0.72)))
                q.fillRect(QRectF(x0 + a["after"] * k, y + 1, (a["h"] - a["after"]) * k, 13), QBrush(QColor(C.ERR), Qt.BrushStyle.BDiagPattern))
            q.setPen(QPen(QColor(C.INK), 2))
            q.drawLine(QPointF(x0 + self.lim * k, y), QPointF(x0 + self.lim * k, y + 15))
            p = f"{fmt(a['h'] / M_PER_MPA)} → {fmt(a['after'] / M_PER_MPA)}" if hole else fmt(a["h"] / M_PER_MPA)
            self.say(q, QRectF(x1 + 4, y, 86, 16), p, C.INK, RIGHT, 12)
            self.say(q, QRectF(x1 + 98, y, w - x1 - 98, 16), f"⌀ {fmt(hole, 1)} мм" if hole else "не нужна", C.INK if hole else C.MUT, LEFT, 12, bool(hole))


class DiskPanel(QWidget):
    """Отверстия диафрагм у пожарных кранов."""

    def __init__(self, st: State):
        super().__init__()
        self.st = st
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(12)
        f, b = card("Давление у кранов по этажам, МПа")
        self.zones = Segs(lambda _: self.fresh())
        b.addWidget(self.zones, alignment=LEFT)
        self.bars, self.text = DiskBars(), label("", "sub", True)
        b.addWidget(self.bars)
        b.addWidget(self.text)
        self.head = label("Диафрагмы в спецификацию", "h2")
        b.addWidget(self.head)
        self.t = Full(["Этажи", "Отверстие", "Гасит, м", "Кол."], [120, 110, 90, 60], 0)
        b.addWidget(self.t)
        self.note = Note()
        b.addWidget(self.note)
        v.addWidget(f)
        v.addWidget(Form(st, part("fire", "Данные для диафрагм", DISK)))

    def fresh(self) -> None:
        r = self.st.result
        rows, disks = r.x.get("pk_rows", []), r.x.get("disks", [])
        self.setVisible(bool(rows) and r.data is not None and r.data["fire"]["cut"] == "disk")
        if self.isHidden():
            return
        codes = list(dict.fromkeys(a["code"] for a in rows))
        self.zones.fill([(c, c) for c in codes])
        mine = [a for a in rows if a["code"] == self.zones.value]
        lim, need = self.st.norms.data["pk_h_max"]["value"] * M_PER_MPA, r.x["h_pk"]
        self.bars.show_rows(mine, lim)
        ds = [a for a in disks if a.code == self.zones.value]
        self.text.setText(f"Черта — предел {fmt(lim / M_PER_MPA)} МПа." + (" Заштриховано то, что гасит диафрагма." if ds else "") + f" Крану нужно не меньше {fmt(need / M_PER_MPA)} МПа.")
        for w in (self.head, self.t):
            w.setVisible(bool(ds))
        self.t.fill([[ranges(a.floors), f"⌀ {fmt(a.d, 1)} мм", fmt(a.dh, 1), str(a.n)] for a in ds], keep=False)
        self.t.fit()
        bad = [a for a in mine if a["over"] and not need - 1e-6 <= a.get("after", a["h"]) <= lim + 1e-6]
        self.note.say("bad" if bad else "ok", f"Одной диафрагмой не обойтись, этажи: {ranges([a['floor'] for a in bad])}. Уменьшите число этажей на одно отверстие." if bad else
                      ("На всех этажах давление в пределах: и не выше предела, и струи хватает." + (f" Количество: {r.x['disk_note']}." if r.x.get("disk_note") else "")) if ds else "Давление в пределах на всех этажах: диафрагмы не нужны.")


__all__ = ["DISK", "NIGHT", "TANK", "DiskPanel", "HousePanel", "NightPanel", "TankPanel", "rest"]
