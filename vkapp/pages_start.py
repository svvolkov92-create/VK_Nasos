"""Быстрый старт: семь вопросов, схема строится по мере ответов. Подсказки применяются кнопкой."""
from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QVBoxLayout

from vkcore import zoning
from vkcore.schema import CONS, FIELDS, ZONE, F

from .pages_in import clear
from .state import State
from .style import C
from .widgets import Edit, Page, button, label, set_st

U = next(f for f in CONS if f.key == "u")
HC = next(f for f in ZONE if f.key == "h_c")
KEYS = ["bld.floors", "bld.flats", "*u", "tu.h_gar", "tu.h_gar_fire", "*h", "gvs.scheme", "bld.z_pump"]
TITLE = {"bld.floors": "Этажей", "bld.flats": "Квартир", "*u": "Жителей", "tu.h_gar": "Напор сети по ТУ", "tu.h_gar_fire": "Напор сети при пожаре", "*h": "Потери в сети до верхнего прибора", "gvs.scheme": "Горячая вода", "bld.z_pump": "Отметка пола насосной"}
HELP = {"*u": "Все жители здания. По зонам программа разделит их сама, пропорционально этажам. Другие потребители — на странице «Потребители».", "*h": "От насосной до самого далёкого прибора. Одно число на все зоны; точнее — на странице «Зоны»."}


class QuickPage(Page):
    go = Signal(str)

    def __init__(self, st: State):
        super().__init__("Быстрый старт", "Ответьте на вопросы — и схема готова. Остальное программа берёт по нормам и отмечает допущениями; уточнить можно потом на обычных страницах.")
        self.st = st
        card = QFrame()
        card.setObjectName("card")
        g = QGridLayout(card)
        g.setContentsMargins(16, 12, 16, 14)
        g.setVerticalSpacing(7)
        g.setColumnStretch(1, 1)
        self.eds: dict[str, Edit] = {}
        self.b_people = button("", self.guess, "link")
        n = 0
        for k in KEYS:
            f = FIELDS.get(k) or F(k, TITLE[k], "int" if k == "*u" else "num", unit="len" if k == "*h" else "num", nd=1)
            e = Edit(f, alt=True, key=k if k[0] != "*" else {"*u": "cons0.u", "*h": "zone0.h_c"}[k])
            e.setMaximumWidth(420)
            e.changed.connect(lambda v, k=k: self.put(k, v))
            t = label(TITLE[k], wrap=True)
            t.setMinimumWidth(180)
            t.setToolTip(HELP.get(k, FIELDS[k].help if k in FIELDS else ""))
            top = Qt.AlignmentFlag.AlignTop if e.alt else Qt.AlignmentFlag(0)
            g.addWidget(t, n, 0, top)
            g.addWidget(e, n, 1)
            self.eds[k] = e
            n += 1
            if k == "*u":
                g.addWidget(self.b_people, n, 1, Qt.AlignmentFlag.AlignLeft)
                n += 1
        self.box.addWidget(card)
        self.tips = QFrame()
        self.tips.setObjectName("card")
        self.tv = QVBoxLayout(self.tips)
        self.tv.setContentsMargins(16, 12, 16, 14)
        self.box.addWidget(self.tips)
        self.end = button("Готово, к обзору", lambda: self.go.emit("home"), "pri")
        self.box.addWidget(self.end, alignment=Qt.AlignmentFlag.AlignLeft)
        self.box.addStretch(1)
        self.shape: Any = None
        self.live(st, self.refresh)
        st.replaced.connect(self.refresh)

    # ------------------------------------------------------------ значения
    def value(self, k: str) -> Any:
        d = self.st.project.data
        if k == "*u":
            return int(sum(c.get("u") or 0 for c in d["consumers"])) or None
        if k == "*h":
            return d["zones"][-1]["h_c"] if d["zones"] else None
        g, f = k.split(".")
        return d[g][f]

    def put(self, k: str, v: Any) -> None:
        p = self.st.project
        if k == "*u":
            zoning.set_people(p, v, self.st.norms.data["consumers"]["value"][0]["name"])
        elif k == "*h":
            for z in p.data["zones"]:
                z["h_c"] = v
        else:
            p.set(k, v)
            n = len(p.data["zones"])
            if k == "bld.floors" and v and v >= n and any(z["floors"] for z in p.data["zones"]):      # набрана первая цифра из двух — зоны не трогаем
                zoning.split(p, [round(v * (i + 1) / n) for i in range(n)])
        self.st.touch()

    def do(self, tip: zoning.Tip) -> None:
        if tip.do:
            tip.do(self.st.project)
            self.st.touch()
            self.st.flush()

    def refresh(self) -> None:
        p, r = self.st.project, self.st.result
        used = {g.key: g.used for g in r.gaps}
        for k, e in self.eds.items():
            v = self.value(k)
            if e.value != v and not (e.w.hasFocus() and e.w.property("st") == "bad"):
                e.put(v)
            if k != "gvs.scheme":
                e.w.setPlaceholderText(used.get({"*u": "new0.u", "*h": "zone0.h_c"}.get(k, k), ""))
                set_st(e.w, "miss" if v is None and k in ("bld.floors", "*u", "tu.h_gar", "*h") else "")
        flats, u = p.data["bld"]["flats"], self.value("*u")
        self.b_people.setVisible(bool(flats and not u))
        self.b_people.setText(f"Взять ориентир: {zoning.people(flats)} — по 2,5 на квартиру" if flats else "")
        ts = zoning.tips(p, self.st.norms)
        shape = [(t.title, t.why, t.button) for t in ts], self.st.style
        if shape == self.shape:
            return
        self.shape = shape
        clear(self.tv)
        self.tv.addWidget(label("Программа предлагает", "h2"))
        for t in ts:
            row = QHBoxLayout()
            v = QVBoxLayout()
            v.setSpacing(0)
            a = label(t.title, "", True)
            a.setStyleSheet("font-weight: 600")
            v.addWidget(a)
            v.addWidget(label(t.why, "sub", True))
            row.addLayout(v, 1)
            if t.button:
                row.addWidget(button(t.button, lambda t=t: self.do(t)), alignment=Qt.AlignmentFlag.AlignTop)
            elif self.st.project.data["bld"]["floors"]:
                ok = label("учтено")
                ok.setStyleSheet(f"color: {C.OK}")
                row.addWidget(ok, alignment=Qt.AlignmentFlag.AlignTop)
            self.tv.addLayout(row)

    def guess(self) -> None:
        self.put("*u", zoning.people(self.st.project.data["bld"]["flats"]))
        self.st.flush()

