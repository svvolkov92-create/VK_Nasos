"""Меню по этапам: сколько сделано, что мешает. Открыт один этап, остальные свёрнуты."""
from __future__ import annotations

from typing import Any

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import QFrame, QHBoxLayout, QHeaderView, QMenu, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget

from vkcore import docs
from vkcore.project import Project
from vkcore.result import ERROR, WARN, Result

from .style import C, lum
from .widgets import IconButton, button, icon

STAGES = [("Объект и ТУ", ["quick", "obj", "bld", "tu", "inlet"]), ("Потребители и зоны", ["zones", "cons", "gvs"]), ("Системы", ["fire", "wt", "ps", "room", "pref"]), ("Расчёт и подбор", ["calc", "select", "papers"]),
          ("Схема и выпуск", ["scheme", "journal", "docs"]), ("Справочники", ["db", "norms", "rules"])]
ORDER = [k for _, ks in STAGES[:-1] for k in ks]
KEY = Qt.ItemDataRole.UserRole


def state(key: str, p: Project, r: Result) -> tuple[str, int]:
    """(состояние страницы, сколько замечаний): err — не хватает данных или ошибка, warn — нужен ответ, ok — готово, "" — нечего показывать."""
    if key in ("db", "norms", "rules", "home", "quick", "objects"):
        return "", 0
    e = sum(1 for c in r.journal if c.level == ERROR and c.page == key)
    w = sum(1 for c in r.open_warnings(p.comments) if c.page == key)
    if key == "journal":
        e, w = r.count(ERROR), len(r.open_warnings(p.comments))
    if key == "docs":
        fresh = any(not docs.outdated(p, a) for a in p.issues)
        return ("ok", 0) if fresh else ("warn", 0) if p.issues else ("todo", 0)
    if key in ("calc", "select", "papers", "scheme") and not r.ok:
        return "todo", 0
    if key == "papers":                                    # расхождения считает окно: справочник документов лежит рядом с базой
        n = r.x.get("papers_open", 0)
        return ("warn", n) if n else ("ok", 0)
    if key == "scheme" and not e:
        n = sum(1 for a in p.remarks if a["state"] != "closed")
        if n:
            return "warn", n
    if key == "select" and not e:
        none = sum(1 for t in r.x.get("status", {}).values() if t in ("none", "bad", "old"))
        return ("warn", none) if none or w else ("ok", 0)
    return ("err", e) if e else ("warn", w) if w else ("ok", 0)


def mark(kind: str, part: float = 0.0, menu: bool = False) -> QIcon:
    """Знак состояния: галочка, точка, кольцо выполнения. menu — на фоне меню, он бывает тёмным."""
    ok, warn, err, line, acc = (C.NAV_OK, C.NAV_WRN, C.NAV_ERR, C.NAV_LN, C.NAV_SELI if lum(C.NAV) < 0.2 else C.ACC) if menu else (C.OK, C.WRN, C.ERR, C.LINE2, C.ACC)
    pm = QPixmap(32, 32)
    pm.fill(Qt.GlobalColor.transparent)
    q = QPainter(pm)
    q.setRenderHint(QPainter.RenderHint.Antialiasing)
    q.scale(2, 2)
    if kind == "ring":
        q.setPen(QPen(QColor(line), 2))
        q.drawEllipse(QRectF(2.5, 2.5, 11, 11))
        q.setPen(QPen(QColor(ok if part >= 1 else acc), 2))
        q.drawArc(QRectF(2.5, 2.5, 11, 11), 90 * 16, -int(part * 360 * 16))
        if part >= 1:
            q.drawPolyline(QPolygonF([QPointF(5.6, 8.2), QPointF(7.4, 10), QPointF(10.6, 6.2)]))
    elif kind == "ok":
        q.setPen(QPen(QColor(ok), 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        q.drawPolyline(QPolygonF([QPointF(4, 8.4), QPointF(7, 11.2), QPointF(12, 5)]))
    elif kind in ("err", "warn", "todo"):
        q.setPen(Qt.PenStyle.NoPen if kind != "todo" else QPen(QColor(line), 1.4))
        q.setBrush(QColor({"err": err, "warn": warn}[kind]) if kind != "todo" else Qt.BrushStyle.NoBrush)
        q.drawEllipse(QPointF(8, 8), 3.2, 3.2)
    q.end()
    return QIcon(pm)


class Nav(QTreeWidget):
    chosen = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("nav")
        self.setFixedWidth(246)
        self.setColumnCount(2)
        self.setHeaderHidden(True)
        self.setRootIsDecorated(False)
        self.setIndentation(14)
        self.setIconSize(QSize(16, 16))
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.header().setStretchLastSection(False)
        self.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.header().setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        self.setColumnWidth(1, 40)
        self.items: dict[str, QTreeWidgetItem] = {}
        self.stages: list[QTreeWidgetItem] = []
        self.states: dict[str, tuple[str, int]] = {}
        self.itemClicked.connect(self.click)
        self.currentItemChanged.connect(lambda it, _: self.chosen.emit(it.data(0, KEY)) if it and it.data(0, KEY) else None)

    def build(self, titles: dict[str, str]) -> None:
        for k in ("objects", "home"):
            it = QTreeWidgetItem(self, [titles[k], ""])
            it.setData(0, KEY, k)
            self.items[k] = it
        bold = QFont(self.font())
        bold.setWeight(QFont.Weight.DemiBold)
        for t, keys in STAGES:
            top = QTreeWidgetItem(self, [t, ""])
            top.setFont(0, bold)
            top.setFlags(Qt.ItemFlag.ItemIsEnabled)
            top.setTextAlignment(1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.stages.append(top)
            for k in keys:
                it = QTreeWidgetItem(top, [titles[k], ""])
                it.setData(0, KEY, k)
                it.setTextAlignment(1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.items[k] = it

    def click(self, it: QTreeWidgetItem, _: int) -> None:
        """Щелчок по этапу открывает его на первой странице, где ещё есть что сделать."""
        if it in self.stages:
            keys = STAGES[self.stages.index(it)][1]
            if it.isExpanded() and self.currentItem() and self.currentItem().parent() is it:
                it.setExpanded(False)
                return
            self.go(next((k for k in keys if self.states.get(k, ("", 0))[0] in ("err", "warn")), keys[0]))

    def go(self, key: str) -> None:
        it = self.items[key]
        for a in self.stages:
            a.setExpanded(a is it.parent())
        self.setCurrentItem(it)

    def refresh(self, p: Project, r: Result) -> None:
        self.states = {k: state(k, p, r) for k in self.items}
        self.setFixedWidth({14: 262, 15: 286}.get(C.fs, 246))
        for it in self.items.values():
            it.setForeground(0, QColor(C.NAV_MUT if it.parent() else C.NAV_INK))
        for it in self.stages:
            it.setForeground(0, QColor(C.NAV_INK))
        for k, it in self.items.items():
            s, n = self.states[k]
            it.setIcon(0, mark(s, menu=True) if s else QIcon())
            it.setText(1, str(n) if n else "")
            it.setForeground(1, QColor(C.NAV_ERR if s == "err" else C.NAV_WRN))
        for top, (_, keys) in zip(self.stages, STAGES, strict=True):
            done = [k for k in keys if self.states[k][0] == "ok"]
            has = [k for k in keys if self.states[k][0]]
            if has:
                top.setIcon(0, mark("ring", len(done) / len(has), True))
                top.setText(1, f"{len(done)}/{len(has)}")
                top.setForeground(1, QColor(C.NAV_MUT))


class RailButton(IconButton):
    """Этап одним значком: справа вверху — сколько на нём вопросов."""

    def __init__(self, name: str, tip: str, fn: Any):
        self.n, self.bad, self.here = 0, False, False
        super().__init__(name, tip, fn)
        self.setObjectName("rail")

    def paint_icon(self) -> None:
        self.setIcon(icon(self.name_, C.NAV_SELI if self.here else C.NAV_INK))

    def say(self, n: int, bad: bool, here: bool) -> None:
        self.n, self.bad, self.here = n, bad, here
        self.setProperty("st", "on" if here else "")
        self.style().unpolish(self)
        self.style().polish(self)
        self.paint_icon()
        self.update()

    def paintEvent(self, e: Any) -> None:
        super().paintEvent(e)
        if self.n:
            q = QPainter(self)
            q.setRenderHint(QPainter.RenderHint.Antialiasing)
            f = QFont(self.font())
            f.setPixelSize(10)
            f.setBold(True)
            q.setFont(f)
            t = str(self.n) if self.n < 100 else "99+"
            w = max(q.fontMetrics().horizontalAdvance(t) + 7, 15)
            b = QRectF(self.width() - w - 1, 1, w, 14)
            q.setPen(Qt.PenStyle.NoPen)
            q.setBrush(QColor(C.NAV_ERR if self.bad else C.NAV_WRN))
            q.drawRoundedRect(b, 7, 7)
            q.setPen(QColor(C.NAV))
            q.drawText(b, Qt.AlignmentFlag.AlignCenter, t)


class Side(QFrame):
    """Меню целиком или узкой полосой значков."""
    folded = Signal(bool)

    def __init__(self, nav: Nav, folded: bool):
        super().__init__()
        self.setObjectName("side")
        self.nav = nav
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)
        self.full, self.rail = QWidget(), QWidget()
        v = QVBoxLayout(self.full)
        v.setContentsMargins(0, 0, 0, 6)
        v.setSpacing(0)
        v.addWidget(nav, 1)
        b = button("«  Свернуть меню", lambda: self.fold(True), "side")
        b.setToolTip("Оставить только значки: полям и схеме достанется больше места (Ctrl+B)")
        v.addWidget(b)
        self.v = QVBoxLayout(self.rail)
        self.v.setContentsMargins(4, 8, 4, 6)
        self.v.setSpacing(4)
        h.addWidget(self.full)
        h.addWidget(self.rail)
        self.bs: list[tuple[RailButton, list[str]]] = []
        self.set(folded)

    def build(self) -> None:
        for name, keys in zip(("folder", "tiles", "house", "people", "pump", "calc", "doc", "book"), [["objects"], ["home"], *(ks for _, ks in STAGES)], strict=True):
            i = len(self.bs) - 2
            b = RailButton(name, STAGES[i][0] if i >= 0 else self.nav.items[keys[0]].text(0), lambda i=i, ks=keys: self.menu(i) if i >= 0 else self.nav.go(ks[0]))
            b.setIconSize(QSize(20, 20))
            self.v.addWidget(b)
            self.bs.append((b, keys))
        self.v.addStretch(1)
        self.v.addWidget(RailButton("right", "Развернуть меню (Ctrl+B)", lambda: self.fold(False)))

    def items(self, i: int) -> QMenu:
        """Страницы этапа: то, что в развёрнутом меню видно под его названием."""
        m = QMenu(self)
        for k in STAGES[i][1]:
            s, n = self.nav.states.get(k, ("", 0))
            m.addAction(mark(s) if s else QIcon(), self.nav.items[k].text(0) + (f"  ({n})" if n else ""), lambda k=k: self.nav.go(k))
        return m

    def menu(self, i: int) -> None:
        b = self.bs[i + 2][0]
        self.items(i).exec(b.mapToGlobal(b.rect().topRight()))

    def fold(self, on: bool) -> None:
        self.set(on)
        self.folded.emit(on)

    def set(self, on: bool) -> None:
        self.full.setVisible(not on)
        self.rail.setVisible(on)

    def refresh(self, here: str) -> None:
        for b, keys in self.bs:
            ss = [self.nav.states.get(k, ("", 0)) for k in keys]
            b.say(sum(n for _, n in ss), any(s == "err" for s, _ in ss), here in keys)


def left(p: Project, r: Result) -> list[tuple[str, str, str]]:
    """Что осталось: (состояние, текст, страница). Сначала то, без чего нет расчёта."""
    out = [("err", c.title, f"{c.page}#{c.fix}" if c.fix else c.page) for c in r.journal if c.level == ERROR]
    if r.ok:
        n = sum(1 for t in r.x.get("status", {}).values() if t == "none")
        warn = r.open_warnings(p.comments)
        out += [("warn", c.title, "journal") for c in warn if c.level == WARN]
        soft = sum(1 for c in r.journal if c.soft)
        if soft:
            out.append(("todo", f"Пустых полей, без которых можно обойтись: {soft}", "journal"))
        if n:
            out.append(("todo", f"Позиций без марки: {n}", "select"))
        rem = sum(1 for a in p.remarks if a["state"] != "closed")
        if rem:
            out.append(("warn", f"Замечаний на схеме: {rem}", "scheme"))
        if not any(not docs.outdated(p, a) for a in p.issues):
            out.append(("todo", "Документы устарели — нужен новый выпуск" if p.issues else "Документы ещё не выпускались", "docs"))
    return out


__all__ = ["Nav", "Side", "STAGES", "ORDER", "state", "left", "mark", "Any"]
