"""Подбор группами: серия или своя марка сразу на все одинаковые изделия; карточки трёх лучших насосов."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QLineEdit, QScrollArea, QVBoxLayout, QWidget

from vkcore import motor, select
from vkcore.result import Position
from vkcore.select import ZONE, Family, Pick
from vkcore.units import fmt

from .pages_in import clear
from .state import State
from .style import C
from .widgets import Combo, button, label

OWN = ("*", "*")


class FamilyRow(QFrame):
    """Одна группа: что это, чем заполнено, список серий, «Применить» и «Очистить»."""

    def __init__(self, st: State, f: Family, owner: FamiliesView):
        super().__init__()
        self.st, self.f, self.owner = st, f, owner
        self.setObjectName("card")
        g = QGridLayout(self)
        g.setContentsMargins(12, 8, 12, 9)
        g.setHorizontalSpacing(8)
        g.setColumnStretch(0, 1)
        n, done = len(f.els), f.done
        t = label(f"{f.title}", "h2")
        g.addWidget(t, 0, 0)
        dn = ", ".join(f"{a:g}" for a in f.dns)
        state = label(f"подобрано {done} из {n}" if done else "без марки", "pill")
        state.setProperty("st", "ok" if done == n else "pre" if done else "bad")
        g.addWidget(state, 0, 1, 1, 2, Qt.AlignmentFlag.AlignRight)
        text = f"{n} шт." + (f", DN {dn}" if dn else "") + (". Стоит: " + "; ".join(f.marks) if f.marks else "")
        g.addWidget(label(text, "sub", True), 1, 0, 1, 3)
        row = QHBoxLayout()
        self.pick = Combo()
        assert st.db is not None
        self.series = select.series(f, st.db.items)
        cur = 0
        for m, s, k in self.series:
            self.pick.addItem(f"{m} {s} — " + ("на все" if k == n else f"на {k} из {n}"), (m, s))
            if f"{m} {s}".strip() in f.marks and not cur:
                cur = self.pick.count() - 1
        self.pick.addItem("Своя марка…" if self.series else "В базе нет — впишите свою марку", OWN)
        self.pick.setCurrentIndex(cur)
        self.pick.setMinimumContentsLength(12)
        self.pick.currentIndexChanged.connect(lambda _: self.own())
        row.addWidget(self.pick, 1)
        self.maker, self.model = QLineEdit(), QLineEdit()
        self.maker.setPlaceholderText("Изготовитель")
        self.model.setPlaceholderText("Серия, DN допишется" if f.dns else "Марка")
        for e in (self.maker, self.model):
            e.returnPressed.connect(self.apply)
            row.addWidget(e, 1)
        g.addLayout(row, 2, 0, 1, 3)
        row = QHBoxLayout()
        self.b = button("Применить ко всем" if n > 1 else "Применить", self.apply, "pri")
        row.addWidget(self.b)
        self.b_clear = button("Очистить", self.wipe)
        self.b_clear.setEnabled(done > 0)
        self.b_clear.setToolTip("Снять марки со всей группы")
        row.addWidget(self.b_clear)
        b = button("По одной…", lambda: owner.single.emit(f.els[0].key), "link")
        b.setToolTip("Открыть эту позицию в таблице: там марку можно поставить только ей")
        row.addWidget(b)
        row.addStretch(1)
        g.addLayout(row, 3, 0, 1, 3)
        self.own()

    def own(self) -> None:
        on = self.pick.currentData() == OWN
        self.maker.setVisible(on)
        self.model.setVisible(on)

    def apply(self) -> None:
        maker, name = self.pick.currentData()
        els = self.st.project.elements
        if (maker, name) == OWN:
            if not self.model.text().strip():
                self.model.setFocus()
                return
            select.put_own(els, self.f, self.maker.text().strip(), self.model.text().strip())
        else:
            assert self.st.db is not None
            select.put_series(els, self.f, maker, name, self.st.db.items)
        self.st.touch()
        self.st.flush()

    def wipe(self) -> None:
        if select.clear_family(self.st.project.elements, self.f):
            self.st.touch()
            self.st.flush()


class FamiliesView(QScrollArea):
    single = Signal(str)

    def __init__(self, st: State):
        super().__init__()
        self.st, self.shape = st, None
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        w = QWidget()
        w.setObjectName("body")
        self.v = QVBoxLayout(w)
        self.v.setContentsMargins(0, 0, 8, 0)
        self.v.setSpacing(8)
        self.setWidget(w)
        self.rows: list[FamilyRow] = []

    def refresh(self) -> None:
        r = self.st.result
        fs = select.families(r) if r.scheme else []
        shape: Any = [(f.block, len(f.els), f.dns, [(e.maker, e.model) for e in f.els]) for f in fs], self.st.style
        if shape == self.shape:
            return
        self.shape = shape
        pos = self.verticalScrollBar().value()
        clear(self.v)
        left = sum(1 for f in fs if f.done < len(f.els))
        self.v.addWidget(label(f"Групп: {len(fs)}, " + (f"без марок или с пропусками: {left}" if left else "все заполнены") + ". Серия ставится на всю группу, диаметры подставляются сами.", "sub", True))
        self.rows = [FamilyRow(self.st, f, self) for f in fs]
        for a in self.rows:
            self.v.addWidget(a)
        self.v.addStretch(1)
        self.verticalScrollBar().setValue(pos)


class ZoneBar(QWidget):
    """Где рабочая точка: подача в долях номинальной, зелёным — рекомендуемая зона."""

    def __init__(self, z: float | None):
        super().__init__()
        self.z = z
        self.setFixedHeight(20)
        self.setToolTip(f"Зелёное — рекомендуемая зона, {fmt(ZONE[0] * 100, 0)}–{fmt(ZONE[1] * 100, 0)} % номинальной подачи")

    def paintEvent(self, _: Any) -> None:
        q = QPainter(self)
        q.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, k = self.width() - 2, 1.6
        q.setPen(Qt.PenStyle.NoPen)
        q.setBrush(QColor(C.GRID))
        q.drawRoundedRect(QRectF(1, 5, w, 10), 3, 3)
        q.setBrush(QColor(C.OK_LN))
        q.drawRect(QRectF(1 + w * ZONE[0] / k, 5, w * (ZONE[1] - ZONE[0]) / k, 10))
        if self.z:
            x = 1 + w * min(self.z / k, 1)
            q.setPen(QPen(QColor(C.INK), 3))
            q.drawLine(int(x), 2, int(x), 18)


class Trio(QWidget):
    take = Signal(object)                      # запись базы

    def __init__(self) -> None:
        super().__init__()
        self.h = QHBoxLayout(self)
        self.h.setContentsMargins(0, 0, 0, 0)
        self.h.setSpacing(10)
        self.picks: list[Pick] = []

    def fill(self, q: Position, docs: Callable[[dict[str, Any]], str]) -> None:
        """docs — какие документы изготовителя есть на запись базы."""
        clear(self.h)
        self.docs = docs
        self.picks = select.top3(q)
        now = (q.chosen.rec.get("maker"), q.chosen.rec["model"]) if q.chosen else None
        for a in self.picks:
            self.h.addWidget(self.card(a, (a.o.rec.get("maker"), a.o.rec["model"]) == now), 1)
        if not self.picks:
            self.h.addWidget(label("Подходящих насосов в базе нет. Причины — в полном списке: снимите галочку «подходящие».", "sub", True))

    def card(self, a: Pick, on: bool) -> QFrame:
        f = QFrame()
        f.setObjectName("card")
        if on:
            f.setStyleSheet(f"QFrame#card {{ border: 2px solid {C.ACC}; }}")
        v = QVBoxLayout(f)
        v.setContentsMargins(12, 10, 12, 10)
        v.setSpacing(4)
        r, m = a.o.rec, a.o.metrics
        v.addWidget(label(a.head, "sub", True))
        v.addWidget(label(f"{r['maker']} {r['model']}", "h2", True))
        v.addWidget(label(f"{fmt(r.get('n'), 2, True)} кВт, {motor.short(r)}" + (f", масса {fmt(r['mass'], 0)} кг" if r.get("mass") else "")))
        v.addWidget(ZoneBar(m.get("zone")))
        for t, c, s in [*((t, C.OK, "+") for t in a.plus), *((t, C.WRN, "−") for t in a.minus)]:
            q = label(f"<span style='color:{c}'><b>{s}</b></span> {t}", "", True)
            v.addWidget(q)
        v.addWidget(label(f"Документы: {self.docs(r)}", "sub", True))
        v.addStretch(1)
        b = button("Выбран" if on else "Выбрать", lambda: self.take.emit(a.o.rec), "" if on else "pri")
        b.setEnabled(not on)
        v.addWidget(b)
        return f


__all__ = ["FamiliesView", "Trio"]
